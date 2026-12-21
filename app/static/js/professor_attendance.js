/**
 * professor_attendance.js — Professor attendance view with filters
 */

function applyFilters() {
    const dateFrom = document.getElementById("filterDateFrom").value;
    const dateTo = document.getElementById("filterDateTo").value;
    const search = document.getElementById("filterSearch").value.toLowerCase();

    const rows = document.querySelectorAll("#attendanceTable tbody tr");

    rows.forEach(row => {
        const cells = row.querySelectorAll("td");
        if (cells.length < 7) return;

        const studentName = cells[1].textContent.toLowerCase();
        const academicNum = cells[2].textContent.toLowerCase();
        const timestamp = cells[6].textContent;

        let show = true;

        // Date filter
        if (dateFrom && timestamp < dateFrom) show = false;
        if (dateTo && timestamp > dateTo) show = false;

        // Search filter
        if (search && !studentName.includes(search) && !academicNum.includes(search)) {
            show = false;
        }

        row.style.display = show ? "" : "none";
    });

    showToast("Filters applied", "success");
}

function clearFilters() {
    document.getElementById("filterDateFrom").value = "";
    document.getElementById("filterDateTo").value = "";
    document.getElementById("filterSearch").value = "";

    const rows = document.querySelectorAll("#attendanceTable tbody tr");
    rows.forEach(row => row.style.display = "");

    showToast("Filters cleared", "info");
}

function exportData() {
    // Redirect to API export endpoint (would need to be filtered by professor's subjects)
    window.location.href = `/api/attendance/export?X-API-Key=${encodeURIComponent(API_KEY)}`;
}

