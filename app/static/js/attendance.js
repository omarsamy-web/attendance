/**
 * attendance.js — Client-side filter/search and CSV export trigger
 */

// ── Filter table ─────────────────────────────────────────────────────────────

function filterAttendance() {
    const query = (document.getElementById("attSearch").value || "").toLowerCase();
    const dateVal = (document.getElementById("attDate").value || "").trim();
    const rows = document.querySelectorAll("#attBody tr[data-name]");

    rows.forEach(row => {
        const name = row.dataset.name || "";
        const subj = row.dataset.subj || "";
        const dept = row.dataset.dept || "";
        const date = row.dataset.date || "";

        const textMatch = name.includes(query) || subj.includes(query) || dept.includes(query);
        const dateMatch = !dateVal || date === dateVal;

        row.style.display = (textMatch && dateMatch) ? "" : "none";
    });
}

// ── CSV Export ────────────────────────────────────────────────────────────────

function exportCSV() {
    // Trigger the server-side CSV download
    const link = document.createElement("a");
    link.href = `/api/attendance/export`;

    // We need to pass the API key — use a query param workaround via a hidden form POST
    // but since it's a GET download, we'll add it as a header via fetch and blob.
    fetch("/api/attendance/export", {
        headers: { "X-API-Key": API_KEY },
    })
        .then(res => {
            if (!res.ok) throw new Error("Export failed");
            return res.blob();
        })
        .then(blob => {
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `attendance_${new Date().toISOString().slice(0, 10)}.csv`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
            showToast("✅ CSV downloaded!", "success");
        })
        .catch(() => showToast("❌ Failed to export CSV.", "danger"));
}
