import os
import json
import base64
import time
import queue
import threading
import traceback
import numpy as np

# Audio Processing
import math
import struct
from faster_whisper import WhisperModel

# TTS
import edge_tts

# Flask
from flask_sock import Sock

# Import NEXERA logic
from app.nexera import chat_with_nexera, build_db_context

sock = Sock()

# ---------------------------------------------------------------------------
# GLOBAL ML MODELS (Loaded once to save Time to First Audio)
# ---------------------------------------------------------------------------
print("[VOICE] Loading Faster-Whisper Model (Tiny.en)...")
whisper_model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
print("[VOICE] Whisper loaded.")

# Audio Configuration
VAD_FRAME_MS = 30
SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
VAD_FRAME_BYTES = int(SAMPLE_RATE * (VAD_FRAME_MS / 1000.0) * BYTES_PER_SAMPLE)

# VAD aggressiveness via Energy Thresholding
ENERGY_THRESHOLD = 500  # Adjust if it's too sensitive or not sensitive enough

def compute_rms(audio_bytes):
    """Compute the Root Mean Square energy of the audio chunk."""
    if not audio_bytes:
        return 0
    # unpack 16-bit PCM
    count = len(audio_bytes) // 2
    try:
        format_str = f"<{count}h"
        shorts = struct.unpack(format_str, audio_bytes)
    except struct.error:
        return 0
    
    sum_squares = sum(s * s for s in shorts)
    return math.sqrt(sum_squares / count)

def is_speech_energy(audio_bytes):
    """Simple energy-based VAD."""
    rms = compute_rms(audio_bytes)
    return rms > ENERGY_THRESHOLD


class VoiceSession:
    """Holds state for a single active WebSocket Voice connection."""
    def __init__(self, ws):
        self.ws = ws
        
        # Audio Buffers
        self.audio_buffer = bytearray()
        self.speech_buffer = bytearray()
        
        # State
        self.is_speaking = False
        self.silence_frames = 0
        self.speech_frames = 0
        self.is_ai_speaking = False
        self.is_processing = False
        
        # Thread sync
        self.send_lock = threading.Lock()
        self.generation_aborted = threading.Event()
        self.tts_queue = queue.Queue()
        
        # Nexera Memory
        self.chat_history = []
        self.system_context = build_db_context()

    def process_audio_chunk(self, data: bytes):
        """Called when a binary audio fragment arrives from the client (16kHz PCM Int16)"""
        if self.is_ai_speaking or self.is_processing:
            # BARGE-IN DETECTION: Cancel if AI is thinking or speaking
            try:
                # Check the entire incoming chunk for voice energy, not just the first 30ms
                if is_speech_energy(data):
                    print("[BARGE-IN] User interrupted NEXERA!")
                    self.handle_barge_in()
            except Exception:
                pass # Ignore malformed frames
                
        self.audio_buffer.extend(data)
        
        while len(self.audio_buffer) >= VAD_FRAME_BYTES:
            frame = self.audio_buffer[:VAD_FRAME_BYTES]
            self.audio_buffer = self.audio_buffer[VAD_FRAME_BYTES:]
            
            try:
                is_speech = is_speech_energy(frame)
            except Exception:
                continue

            if is_speech:
                self.speech_frames += 1
                self.silence_frames = 0
                self.speech_buffer.extend(frame)
                if not self.is_speaking and self.speech_frames > 3:
                    self.is_speaking = True
                    self._send_meta("listening")
            else:
                self.silence_frames += 1
                if self.is_speaking:
                    self.speech_buffer.extend(frame)
                    
                    if self.silence_frames * VAD_FRAME_MS > 1500:
                        self.is_speaking = False
                        self._process_speech_buffer()

    def handle_barge_in(self):
        """Immediately abort all generation and playback, and discard pre-interruption noise."""
        if self.generation_aborted.is_set():
            return
            
        self.generation_aborted.set()
        self.is_ai_speaking = False
        self.is_processing = False
        
        # Clear out any room noise that accumulated while the AI was speaking
        self.speech_buffer.clear()
        self.speech_frames = 0
        self.silence_frames = 0
        
        self._send_meta("barge_in") # Drop frontend queues
        
        while not self.tts_queue.empty():
            try:
                self.tts_queue.get_nowait()
            except queue.Empty:
                break

    def _process_speech_buffer(self):
        """Run STT on the buffered speech audio."""
        if len(self.speech_buffer) < SAMPLE_RATE * 1:
            self.speech_buffer.clear()
            self._send_meta("listening")
            return

        print(f"[VOICE] Processing {len(self.speech_buffer)} bytes of speech...")
        self._send_meta("processing")
        self.is_processing = True
        self.generation_aborted.clear()

        audio_np = np.frombuffer(self.speech_buffer, dtype=np.int16).astype(np.float32) / 32768.0
        self.speech_buffer.clear()

        try:
            segments, info = whisper_model.transcribe(
                audio_np, 
                beam_size=1, 
                language="en",
                condition_on_previous_text=False
            )
            transcript = "".join([segment.text for segment in segments]).strip()
            
            if not transcript or len(transcript) < 2:
                self.is_processing = False
                self._send_meta("listening")
                return
                
            print(f"[USER] {transcript}")
            self._send_meta("transcript", transcript)
            
            threading.Thread(target=self._generate_nexera_response, args=(transcript,)).start()

        except Exception as e:
            print(f"[STT Error] {e}")
            self.is_processing = False
            self._send_meta("error", "Transcription failed.")
            self._send_meta("listening")

    def _generate_nexera_response(self, text: str):
        """Calls Groq LLM + Database Tools, then runs TTS"""
        if self.generation_aborted.is_set():
            return

        try:
            # LLM executes (UI still shows 'Thinking...')
            response = chat_with_nexera(text, self.chat_history, readonly=False, extra_context=self.system_context)
            
            if self.generation_aborted.is_set():
                return
                
            reply_text = response.get("reply", "I'm sorry, I encountered an error.")
            print(f"[NEXERA] {reply_text}")
            
            # Now we are officially speaking
            self.is_processing = False
            self.is_ai_speaking = True
            self._send_meta("speaking")
            self._send_meta("transcript_ai", reply_text)
            
            self.chat_history.append({"role": "user", "content": text})
            self.chat_history.append({"role": "assistant", "content": reply_text})
            
            import asyncio
            asyncio.run(self._stream_tts(reply_text))
            
        except Exception as e:
            traceback.print_exc()
            self._send_meta("error", str(e))
        finally:
            if not self.generation_aborted.is_set():
                self.is_ai_speaking = False
                self.is_processing = False
                self._send_meta("listening")

    async def _stream_tts(self, text: str):
        """Uses Edge-TTS to stream audio back per sentence to ensure stable MP3 decoding."""
        import re
        # Split text into sentences to stream progressively while ensuring valid MP3 files
        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]
        if not sentences:
            sentences = [text]
            
        for sentence in sentences:
            if self.generation_aborted.is_set():
                break
                
            # Voice options: en-US-GuyNeural, en-US-AriaNeural, en-GB-SoniaNeural
            communicate = edge_tts.Communicate(sentence, "en-US-AriaNeural") 
            audio_buffer = bytearray()
            
            try:
                async for chunk in communicate.stream():
                    if self.generation_aborted.is_set():
                        break
                    if chunk["type"] == "audio":
                        audio_buffer.extend(chunk["data"])
                
                # Send the entire sentence's MP3 bytes as one complete binary frame
                if audio_buffer and not self.generation_aborted.is_set():
                    with self.send_lock:
                        self.ws.send(bytes(audio_buffer))
            except Exception as e:
                print(f"[TTS Error] {e}")

    def _send_meta(self, status: str, text: str = ""):
        """Sends JSON metadata to frontend (driving UX)"""
        try:
            msg = {"status": status, "text": text}
            with self.send_lock:
                self.ws.send(json.dumps(msg))
        except Exception:
            pass

def register_voice_routes(app):
    sock.init_app(app)

    @sock.route('/voice-stream')
    def voice_stream(ws):
        print("[WS] Client connected to Voice Stream.")
        session = VoiceSession(ws)
        session._send_meta("connected", "Connected to NEXERA Voice Engine")
        
        try:
            # We want this connection to stay open forever
            while True:
                # receive(timeout) prevents blocking forever if connection silently drops
                data = ws.receive()
                
                # If data is None and the connection is closed, break.
                # If we use just ws.receive(), it blocks until message or close, 
                # which is actually fine for keeping it alive endlessly as long as the client doesn't close it!
                if data is None:
                    break
                    
                if isinstance(data, bytes):
                    # Handle raw PCM audio from mic
                    session.process_audio_chunk(data)
                else:
                    # Handle JSON control messages from client
                    try:
                        cmd = json.loads(data)
                        if cmd.get("action") == "stop":
                            session.handle_barge_in()
                    except json.JSONDecodeError:
                        pass
        except Exception as e:
            print(f"[WS] Error or disconnect: {e}")
        finally:
            print("[WS] Client disconnected.")
