/**
 * nexera.js — NEXERA AI assistant chat frontend
 * Sends messages to /api/nexera, renders markdown-lite replies,
 * maintains conversation history for context continuity.
 */

const chatWindow = document.getElementById("chatWindow");
const chatInput = document.getElementById("chatInput");
const sendBtn = document.getElementById("sendBtn");
const statusDot = document.getElementById("statusDot");
const statusText = document.getElementById("statusText");

// Conversation history sent to backend for context
let history = [];

// ── Auto-grow textarea ───────────────────────────────────────────────────────
chatInput.addEventListener("input", () => {
    chatInput.style.height = "auto";
    chatInput.style.height = Math.min(chatInput.scrollHeight, 160) + "px";
});

// ── Send on Enter (Shift+Enter = newline) ────────────────────────────────────
function handleKey(e) {
    if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
    }
}

// ── Quick prompt buttons ─────────────────────────────────────────────────────
function sendQuickPrompt(text) {
    chatInput.value = text;
    sendMessage();
}

// ── Clear conversation ───────────────────────────────────────────────────────
document.getElementById("clearBtn").addEventListener("click", () => {
    history = [];
    // Keep only the welcome message
    const messages = chatWindow.querySelectorAll(".msg");
    messages.forEach((m, i) => { if (i > 0) m.remove(); });
    chatInput.value = "";
    chatInput.style.height = "auto";
});

// ── Main send function ───────────────────────────────────────────────────────
async function sendMessage() {
    const text = chatInput.value.trim();
    if (!text || sendBtn.disabled) return;

    // Append user bubble
    appendMessage("user", text);
    history.push({ role: "user", content: text });

    chatInput.value = "";
    chatInput.style.height = "auto";

    // Show typing indicator
    const typingId = appendTyping();
    setSending(true);

    try {
        const res = await fetch("/api/nexera", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-API-Key": API_KEY,
            },
            body: JSON.stringify({ message: text, history: history.slice(-10) }),
        });

        const data = await res.json();
        removeTyping(typingId);

        if (res.ok && data.reply) {
            appendMessage("nexera", data.reply);
            history.push({ role: "assistant", content: data.reply });
            nexeraSpeak(data.reply);   // 🔊 speak the reply
            setStatus("online");
        } else if (data.error) {
            appendError(data.error);
            setStatus("error");
        } else {
            appendError(data.message || "Unknown error from NEXERA AI.");
            setStatus("error");
        }
    } catch (err) {
        removeTyping(typingId);
        appendError("Network error — is the server running?");
        setStatus("error");
        console.error(err);
    }

    setSending(false);
}

// ── DOM helpers ──────────────────────────────────────────────────────────────

function now() {
    return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function appendMessage(role, text) {
    const isNexera = role === "nexera";
    const div = document.createElement("div");
    div.className = `msg ${isNexera ? "msg-nexera" : "msg-user"}`;

    div.innerHTML = `
      ${isNexera ? `<div class="msg-avatar"><i class="bi bi-cpu-fill"></i></div>` : ""}
      <div class="msg-bubble">
        <div class="msg-name">${isNexera ? "NEXERA AI" : "You"}</div>
        <div class="msg-text">${renderText(text)}</div>
        <div class="msg-time">${now()}</div>
      </div>
      ${!isNexera ? `<div class="msg-avatar user-avatar"><i class="bi bi-person-fill"></i></div>` : ""}
    `;

    chatWindow.appendChild(div);
    scrollBottom();
    return div;
}

function appendTyping() {
    const id = "typing-" + Date.now();
    const div = document.createElement("div");
    div.className = "msg msg-nexera";
    div.id = id;
    div.innerHTML = `
      <div class="msg-avatar"><i class="bi bi-cpu-fill"></i></div>
      <div class="msg-bubble">
        <div class="typing-dots"><span></span><span></span><span></span></div>
      </div>`;
    chatWindow.appendChild(div);
    scrollBottom();
    return id;
}

function removeTyping(id) {
    const el = document.getElementById(id);
    if (el) el.remove();
}

function appendError(msg) {
    const div = document.createElement("div");
    div.className = "msg msg-nexera";
    div.innerHTML = `
      <div class="msg-avatar" style="background:var(--accent-red)20;color:var(--accent-red)">
        <i class="bi bi-exclamation-triangle-fill"></i>
      </div>
      <div class="msg-bubble" style="border-color:var(--accent-red)40">
        <div class="msg-name" style="color:var(--accent-red)">Error</div>
        <div class="msg-text">${escapeHtml(msg)}</div>
        <div class="msg-time">${now()}</div>
      </div>`;
    chatWindow.appendChild(div);
    scrollBottom();
}

// Simple markdown-lite renderer: bold, code, bullet lists, newlines
function renderText(text) {
    return escapeHtml(text)
        // ```code blocks```
        .replace(/```([\s\S]*?)```/g, "<pre><code>$1</code></pre>")
        // `inline code`
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        // **bold**
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        // *italic*
        .replace(/\*(.+?)\*/g, "<em>$1</em>")
        // - bullet list items
        .replace(/^- (.+)/gm, "<li>$1</li>")
        .replace(/(<li>[\s\S]+?<\/li>)/g, "<ul>$1</ul>")
        // Line breaks
        .replace(/\n/g, "<br>");
}

function escapeHtml(s) {
    return s
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function scrollBottom() {
    chatWindow.scrollTop = chatWindow.scrollHeight;
}

function setSending(state) {
    sendBtn.disabled = state;
    sendBtn.innerHTML = state
        ? `<span class="spinner-border spinner-border-sm"></span>`
        : `<i class="bi bi-send-fill"></i>`;
}

function setStatus(s) {
    if (s === "online") {
        statusDot.style.color = "var(--accent-green)";
        statusText.textContent = "System online";
    } else {
        statusDot.style.color = "var(--accent-red)";
        statusText.textContent = "Connection issue";
        setTimeout(() => setStatus("online"), 5000);
    }
}

// ── Pre-load voices as soon as the browser has them ──────────────────────────
let _voices = [];
function loadVoices() {
    _voices = window.speechSynthesis.getVoices();
}
loadVoices();
if (window.speechSynthesis) {
    window.speechSynthesis.addEventListener("voiceschanged", loadVoices);
}

/**
 * Returns the best available voice from a priority list.
 * Order matters: first match wins.
 */
function pickBestVoice() {
    const priority = [
        "Google UK English Female",
        "Microsoft Libby Online (Natural) - English (United Kingdom)",
        "Microsoft Sonia Online (Natural) - English (United Kingdom)",
        "Microsoft Jenny Online (Natural) - English (United States)",
        "Microsoft Aria Online (Natural) - English (United States)",
        "Google US English Female",
        "Microsoft Zira Desktop - English (United States)",
        "Google UK English Male",
        "Microsoft David Desktop - English (United States)",
    ];
    for (const name of priority) {
        const v = _voices.find(v => v.name === name);
        if (v) return v;
    }
    // Fallback: any English voice
    return _voices.find(v => v.lang.startsWith("en")) || null;
}

// ── Toggle button ─────────────────────────────────────────────────────────────
const ttsToggleBtn = document.getElementById("ttsToggleBtn");
const ttsIcon = document.getElementById("ttsIcon");

let ttsEnabled = true;

if (ttsToggleBtn) {
    ttsToggleBtn.addEventListener("click", () => {
        ttsEnabled = !ttsEnabled;
        if (ttsEnabled) {
            ttsIcon.className = "bi bi-volume-up-fill";
            ttsToggleBtn.style.color = "";
            ttsToggleBtn.title = "Voice ON — click to mute";
        } else {
            window.speechSynthesis.cancel();
            ttsIcon.className = "bi bi-volume-mute-fill";
            ttsToggleBtn.style.color = "var(--accent-red)";
            ttsToggleBtn.title = "Voice OFF — click to unmute";
        }
    });
}

/**
 * Speak a NEXERA reply — strips markdown first so it sounds natural.
 */
function nexeraSpeak(text) {
    if (!ttsEnabled || !window.speechSynthesis) return;

    window.speechSynthesis.cancel();

    // Strip markdown formatting
    const clean = text
        .replace(/```[\s\S]*?```/g, "")
        .replace(/`[^`]+`/g, "")
        .replace(/\*\*(.+?)\*\*/g, "$1")
        .replace(/\*(.+?)\*/g, "$1")
        .replace(/^#{1,6}\s+/gm, "")
        .replace(/^[-*]\s+/gm, "")
        .replace(/\n+/g, " ")
        .replace(/\s{2,}/g, " ")
        .trim();

    if (!clean) return;

    const utter = new SpeechSynthesisUtterance(clean);
    utter.lang = "en-US";
    utter.rate = 1.05;   // ~5% faster = crisp & energetic
    utter.pitch = 1.2;    // higher pitch = upbeat & enthusiastic
    utter.volume = 1.0;

    // Assign best voice (may be null if voices not loaded yet; browser falls back gracefully)
    const best = pickBestVoice();
    if (best) utter.voice = best;

    window.speechSynthesis.speak(utter);
}

// ── Chat Interface Real-Time Voice Interaction ──────────────────────────────
const chatPageMicBtn = document.getElementById("micBtn");
let chatVoiceClient = null;

if (chatPageMicBtn) {
    chatPageMicBtn.addEventListener('click', () => {
        if (typeof NexeraVoiceClient === 'undefined') {
            appendError("Voice client not loaded.");
            return;
        }

        if (chatVoiceClient && chatVoiceClient.isConnected) {
            if (chatVoiceClient.isRecording) {
                chatVoiceClient.suspendMic();
                chatPageMicBtn.classList.remove('mic-active');
                setStatus("online");
            } else {
                chatVoiceClient.resumeMic();
                chatPageMicBtn.classList.add('mic-active');
                statusText.innerText = "Listening...";
                statusDot.style.color = "var(--brand)";
            }
        } else {
            // Start stream
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const wsUrl = `${protocol}//${window.location.host}/voice-stream`;

            chatVoiceClient = new NexeraVoiceClient();
            chatVoiceClient.connect(wsUrl, (state, text) => {
                if (state === 'listening') {
                    chatPageMicBtn.classList.add('mic-active');
                    statusText.innerText = "Listening...";
                    statusDot.style.color = "var(--brand)";
                }
                else if (state === 'processing') {
                    chatPageMicBtn.classList.remove('mic-active');
                    statusText.innerText = "Thinking...";
                    statusDot.style.color = "var(--brand)";
                }
                else if (state === 'speaking') {
                    statusText.innerText = "NEXERA Speaking";
                    statusDot.style.color = "var(--brand)";
                }
                else if (state === 'transcript_ai') {
                    if (chatWindow) {
                        appendMessage("nexera", text);
                        history.push({ role: "assistant", content: text });
                    }
                }
                else if (state === 'transcript') {
                    if (chatInput) {
                        chatInput.value = "";
                        chatInput.style.height = "auto";
                    }
                    if (chatWindow) {
                        appendMessage("user", text);
                        history.push({ role: "user", content: text });
                    }
                }
                else if (state === 'disconnected' || state === 'error') {
                    chatPageMicBtn.classList.remove('mic-active');
                    setStatus("online");
                }
            });
        }
    });
}
