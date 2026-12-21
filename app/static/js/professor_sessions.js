/**
 * professor_sessions.js — Professor session management
 */

// ── Start session ────────────────────────────────────────────────────────────
document.getElementById("sessionForm").addEventListener("submit", async (e) => {
    e.preventDefault();

    const subject = document.getElementById("sSubject").value;
    const session_type = document.querySelector('input[name="session_type"]:checked').value;

    if (!subject) {
        showToast("Please select a subject.", "warning");
        return;
    }

    const btn = document.getElementById("startBtn");
    btn.disabled = true;

    try {
        const res = await fetch("/professor/sessions/create", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-API-Key": API_KEY,
            },
            body: JSON.stringify({ subject, session_type }),
        });

        const data = await res.json();

        if (res.ok) {
            showToast(`🟢 Session started: ${data.session.full_name}`, "success");
            location.reload(); // Reload to show updated session list
        } else {
            showToast(`❌ ${data.message}`, "danger");
            btn.disabled = false;
        }
    } catch (err) {
        showToast("Network error. Is the server running?", "danger");
        btn.disabled = false;
    }
});

// ── End session ───────────────────────────────────────────────────────────────
async function endSession(id) {
    if (!confirm("End this session? Attendance will be finalized.")) return;

    try {
        const res = await fetch(`/professor/sessions/${id}/end`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-API-Key": API_KEY,
            },
        });

        const data = await res.json();

        if (res.ok) {
            showToast(`✅ Session ended: ${data.session.full_name}`, "success");
            location.reload();
        } else {
            showToast(`❌ ${data.message}`, "danger");
        }
    } catch (err) {
        showToast("Network error.", "danger");
    }
}

// ── Search filter ────────────────────────────────────────────────────────────
function filterSessions() {
    const query = document.getElementById("sessionSearch").value.toLowerCase();
    const rows = document.querySelectorAll("#sessionTableBody tr");

    rows.forEach(row => {
        const text = row.textContent.toLowerCase();
        row.style.display = text.includes(query) ? "" : "none";
    });
}

