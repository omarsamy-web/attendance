/**
 * NEXERA Voice Chat Engine
 * Handles full-duplex audio streaming over WebSockets.
 * 
 * Flow:
 * 1. Capture 16kHz audio from mic via MediaRecorder / Web Audio API.
 * 2. Send 100-300ms chunks of Int16 PCM to the backend socket (`voice_socket.py`).
 * 3. Receive binary MP3 chunks from backend (TTS).
 * 4. Queue and play incoming TTS audio seamlessly.
 * 5. Handle Barge-In: instantly abort playback when user interrupts.
 */

class NexeraVoiceClient {
    constructor() {
        this.ws = null;
        this.mediaRecorder = null;
        this.audioContext = null;
        this.stream = null;
        this.isRecording = false;

        // TTS Playback State
        this.audioQueue = [];
        this.isPlayingQueue = false;
        this.currentSourceNode = null;
        this.nextStartTime = 0;

        // Connection State
        this.isConnected = false;

        // UI Callbacks
        this.onStateChange = (state, text) => { };
    }

    async connect(websocketUrl, onStateChangeCallback) {
        this.onStateChange = onStateChangeCallback;

        try {
            // Need audio context to decode incoming MP3s
            this.audioContext = new (window.AudioContext || window.webkitAudioContext)({
                sampleRate: 24000 // Edge TTS default for Aria is 24k
            });

            this.ws = new WebSocket(websocketUrl);
            this.ws.binaryType = 'arraybuffer'; // Crucial for receiving binary audio

            this.ws.onopen = () => {
                this.isConnected = true;
                this.onStateChange('connected', 'System ready.');
                this.startMicrophone();
            };

            this.ws.onmessage = async (event) => {
                if (typeof event.data === 'string') {
                    // JSON Metadata Action
                    const data = JSON.parse(event.data);
                    this.handleBackendMessage(data);
                } else if (event.data instanceof ArrayBuffer) {
                    // Binary MP3 Audio Chunk from Edge-TTS
                    this.queueAudioChunk(event.data);
                }
            };

            this.ws.onclose = () => {
                this.isConnected = false;
                this.stopAll();
                this.onStateChange('disconnected', 'Connection lost.');
            };

        } catch (error) {
            console.error('[Voice] Connection failed:', error);
            this.onStateChange('error', 'Microphone access denied or connection failed.');
        }
    }

    handleBackendMessage(data) {
        console.log('[Voice Meta]', data);

        if (data.status === 'barge_in') {
            // Instantly kill TTS queue
            this.abortPlayback();
            this.onStateChange('listening', '');
        }
        else if (data.status === 'transcript') {
            this.onStateChange('transcript', data.text);
        }
        else if (data.status === 'transcript_ai') {
            this.onStateChange('transcript_ai', data.text);
        }
        else {
            this.onStateChange(data.status, data.text || '');
        }
    }

    async startMicrophone() {
        try {
            this.stream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true
                }
            });

            this.isRecording = true;

            // We need 16kHz PCM Int16 for WEBRTCVad/Faster-Whisper. 
            // The browser's AudioContext allows downsampling easily via ScriptProcessor.
            const recordContext = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: 16000 });
            const source = recordContext.createMediaStreamSource(this.stream);

            // ScriptProcessor is deprecated but highly reliable for simple raw PCM extraction across all browsers
            const processor = recordContext.createScriptProcessor(4096, 1, 1);

            source.connect(processor);
            processor.connect(recordContext.destination);

            processor.onaudioprocess = (e) => {
                if (!this.isConnected || !this.isRecording) return;

                const float32Array = e.inputBuffer.getChannelData(0);
                const int16Array = new Int16Array(float32Array.length);

                // Convert Float32 (-1 to 1) to Int16 (-32768 to 32767)
                for (let i = 0; i < float32Array.length; i++) {
                    let s = Math.max(-1, Math.min(1, float32Array[i]));
                    int16Array[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
                }

                // Send binary frame
                if (this.ws.readyState === WebSocket.OPEN) {
                    this.ws.send(int16Array.buffer);
                }
            };

        } catch (error) {
            console.error('[Voice] Mic setup failed:', error);
            this.onStateChange('error', 'Microphone error.');
        }
    }

    // --- Audio Playback Queue (Gapless Streaming) ---

    async queueAudioChunk(arrayBuffer) {
        try {
            // Decode the MP3 chunk
            const audioBuffer = await this.audioContext.decodeAudioData(arrayBuffer);
            this.audioQueue.push(audioBuffer);

            if (!this.isPlayingQueue) {
                this.playNextChunk();
            }
        } catch (err) {
            console.error('[Voice] Failed to decode audio chunk:', err);
        }
    }

    playNextChunk() {
        if (this.audioQueue.length === 0) {
            this.isPlayingQueue = false;
            return;
        }

        this.isPlayingQueue = true;
        const buffer = this.audioQueue.shift();

        const source = this.audioContext.createBufferSource();
        source.buffer = buffer;
        source.connect(this.audioContext.destination);

        const currentTime = this.audioContext.currentTime;

        // Ensure seamless playback
        if (this.nextStartTime < currentTime) {
            this.nextStartTime = currentTime;
        }

        source.start(this.nextStartTime);
        this.nextStartTime += buffer.duration;
        this.currentSourceNode = source;

        // When this chunk finishes, play the next one
        source.onended = () => {
            if (this.audioQueue.length === 0) {
                this.isPlayingQueue = false;
            } else {
                this.playNextChunk();
            }
        };
    }

    abortPlayback() {
        // Stops TTS instantly on barge-in
        this.audioQueue = []; // Clear queue
        this.isPlayingQueue = false;

        if (this.currentSourceNode) {
            try {
                this.currentSourceNode.stop();
                this.currentSourceNode.disconnect();
            } catch (e) { }
            this.currentSourceNode = null;
        }

        this.nextStartTime = this.audioContext ? this.audioContext.currentTime : 0;
    }

    triggerBargeIn() {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify({ action: "stop" }));
        }
        this.abortPlayback();
    }

    suspendMic() {
        // Just unflag the recording state to pause sending logic 
        // without destroying the streams (faster resume)
        this.isRecording = false;
    }

    resumeMic() {
        this.isRecording = true;
    }

    stopAll() {
        this.isRecording = false;
        this.abortPlayback();
        if (this.ws) {
            this.ws.close();
        }
        if (this.stream) {
            this.stream.getTracks().forEach(track => {
                track.stop();
            });
        }
        if (this.audioContext && this.audioContext.state !== 'closed') {
            this.audioContext.close();
        }
    }
}
