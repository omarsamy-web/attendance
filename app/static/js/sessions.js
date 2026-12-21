/**
 * sessions.js — Session management: start, end, delete, search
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
        const res = await fetch("/api/sessions", {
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

            // Show active banner
            document.getElementById("activeBanner").classList.remove("d-none");
            document.getElementById("activeSessionName").textContent = data.session.full_name;
            document.getElementById("endActiveBtn").dataset.id = data.session.id;
            document.getElementById("startBtnText").textContent = "Session in Progress";
            document.getElementById("activeCount").textContent = "1";

            // Add row to table
            addSessionRow(data.session);
            updateTotalCount();
        } else {
            showToast(`❌ ${data.message}`, "danger");
            btn.disabled = false;
        }
    } catch (err) {
        showToast("Network error. Is the server running?", "danger");
        btn.disabled = false;
    }
});

// ── Add session row ──────────────────────────────────────────────────────────
function addSessionRow(s) {
    const empty = document.getElementById("emptyRow");
    if (empty) empty.remove();

    const tbody = document.getElementById("sessionBody");
    const tr = document.createElement("tr");
    tr.dataset.id = s.id;
    tr.dataset.subject = s.subject.toLowerCase();
    tr.dataset.type = s.session_type.toLowerCase();

    const typeIcon = s.session_type === "Lecture" ? "book" : "journal-code";
    const typeBadge = s.session_type === "Lecture" ? "badge-lecture" : "badge-section";
    const now = new Date();
    const time = now.toLocaleDateString("en-US", { month: "short", day: "2-digit" }) +
        ", " + now.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false });

    tr.innerHTML = `
        <td>${s.id}</td>
        <td class="fw-600">${s.subject}</td>
        <td>
          <span class="session-type-badge ${typeBadge}">
            <i class="bi bi-${typeIcon} me-1"></i>${s.session_type}
          </span>
        </td>
        <td><span class="status-live"><span class="live-dot-sm"></span>Active</span></td>
        <td><span class="scan-count-badge">0</span></td>
        <td class="text-muted-c">${time}</td>
        <td>
          <button class="btn-danger-sm" onclick="endSession(${s.id})" title="End session">
            <i class="bi bi-stop-circle-fill"></i>
          </button>
        </td>`;

    // Insert at top (before first row)
    tbody.insertBefore(tr, tbody.firstChild);
}

// ── End session ──────────────────────────────────────────────────────────────
async function endSession(id) {
    if (!confirm("End this session?")) return;

    try {
        const res = await fetch(`/api/sessions/${id}/end`, {
            method: "POST",
            headers: { "X-API-Key": API_KEY },
        });

        const data = await res.json();

        if (res.ok) {
            showToast(`🔴 ${data.message}`, "success");

            // Update the table row
            const row = document.querySelector(`tr[data-id="${id}"]`);
            if (row) {
                // Update status cell
                const statusCell = row.children[3];
                statusCell.innerHTML = '<span class="status-ended">Ended</span>';

                // Replace action button
                const actionCell = row.children[6];
                actionCell.innerHTML = `
                  <button class="btn-danger-sm" onclick="deleteSession(${id})" title="Delete session">
                    <i class="bi bi-trash3-fill"></i>
                  </button>`;
            }

            // Hide active banner and re-enable start button
            document.getElementById("activeBanner").classList.add("d-none");
            document.getElementById("startBtn").disabled = false;
            document.getElementById("startBtnText").textContent = "Start Session";
            document.getElementById("activeCount").textContent = "0";
        } else {
            showToast(`❌ ${data.message}`, "danger");
        }
    } catch (err) {
        showToast("Network error.", "danger");
    }
}

// ── Delete session ───────────────────────────────────────────────────────────
async function deleteSession(id) {
    if (!confirm("Delete this session and all its attendance records?")) return;

    try {
        const res = await fetch(`/api/sessions/${id}`, {
            method: "DELETE",
            headers: { "X-API-Key": API_KEY },
        });

        const data = await res.json();

        if (res.ok) {
            showToast(`🗑️ ${data.message}`, "success");
            const row = document.querySelector(`tr[data-id="${id}"]`);
            if (row) row.remove();
            updateTotalCount();

            if (document.getElementById("sessionBody").children.length === 0) {
                document.getElementById("sessionBody").innerHTML =
                    '<tr id="emptyRow"><td colspan="7" class="text-center text-muted py-4">No sessions yet</td></tr>';
            }
        } else {
            showToast(`❌ ${data.message}`, "danger");
        }
    } catch (err) {
        showToast("Network error.", "danger");
    }
}

// ── Search / filter ──────────────────────────────────────────────────────────
function filterSessions() {
    const q = document.getElementById("sessionSearch").value.toLowerCase();
    const rows = document.querySelectorAll("#sessionBody tr[data-id]");

    rows.forEach(row => {
        const subj = row.dataset.subject || "";
        const type = row.dataset.type || "";
        row.style.display = (subj.includes(q) || type.includes(q)) ? "" : "none";
    });
}

// ── Count helper ─────────────────────────────────────────────────────────────
function updateTotalCount() {
    const count = document.querySelectorAll("#sessionBody tr[data-id]").length;
    document.getElementById("totalSessionsCount").textContent = count;
}
