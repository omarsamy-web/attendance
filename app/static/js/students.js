/**
 * students.js — Student registration, delete, and search filter
 */

// ── Register student ─────────────────────────────────────────────────────────

document.getElementById("registerForm").addEventListener("submit", async (e) => {
    e.preventDefault();

    const name = document.getElementById("rName").value.trim();
    const academic_number = document.getElementById("rAcadNum").value.trim();
    const nfc_uid = document.getElementById("rUid").value.trim().toUpperCase();
    const department = document.getElementById("rDept").value;

    if (!name || !academic_number || !nfc_uid || !department) {
        showToast("All fields are required.", "warning");
        return;
    }

    try {
        const res = await fetch("/api/students", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-API-Key": API_KEY,
            },
            body: JSON.stringify({ name, academic_number, nfc_uid, department }),
        });

        const data = await res.json();

        if (res.ok) {
            showToast(`✅ ${data.student.name} registered!`, "success");
            addStudentRow(data.student);
            document.getElementById("registerForm").reset();
        } else {
            showToast(`❌ ${data.message}`, "danger");
        }
    } catch (err) {
        showToast("Network error. Is the server running?", "danger");
    }
});

// ── Add row to table ─────────────────────────────────────────────────────────

function addStudentRow(s) {
    // Remove "empty" placeholder row if present
    const emptyRow = document.getElementById("emptyRow");
    if (emptyRow) emptyRow.remove();

    const tbody = document.getElementById("studentBody");
    const tr = document.createElement("tr");
    tr.dataset.name = s.name.toLowerCase();
    tr.dataset.acad = s.academic_number;
    tr.dataset.dept = s.department.toLowerCase();
    tr.setAttribute("data-id", s.id);

    tr.innerHTML = `
    <td>${s.id}</td>
    <td>${s.name}</td>
    <td>${s.academic_number}</td>
    <td><code class="uid-code">${s.nfc_uid}</code></td>
    <td><span class="dept-badge">${s.department}</span></td>
    <td>
      <button class="btn-danger-sm" onclick="deleteStudent(${s.id}, '${s.name.replace(/'/g, "\\'")}')">
        <i class="bi bi-trash3-fill"></i>
      </button>
    </td>`;

    tbody.prepend(tr);
    updateCount();
}

// ── Delete student ────────────────────────────────────────────────────────────

let pendingDeleteId = null;

// Create the modal instance ONCE so Bootstrap can track and hide it correctly.
// IMPORTANT: we also move the modal element directly to <body> before init.
// The modal was inside .main-wrapper which has children with backdrop-filter —
// that creates a CSS stacking context that traps position:fixed elements,
// making Bootstrap's body-level backdrop (z-index 1040) render ON TOP of the
// modal dialog (z-index 1055). Moving the modal to body fixes this entirely.
let deleteModal = null;
document.addEventListener("DOMContentLoaded", () => {
    const modalEl = document.getElementById("deleteModal");
    document.body.appendChild(modalEl);          // ← lift out of stacking context
    deleteModal = new bootstrap.Modal(modalEl, {
        backdrop: true,
        keyboard: true,
    });
});

function deleteStudent(id, name) {
    pendingDeleteId = id;
    document.getElementById("deleteStudentName").textContent = name;
    deleteModal.show();
}

document.getElementById("confirmDeleteBtn").addEventListener("click", async () => {
    if (!pendingDeleteId) return;

    try {
        const res = await fetch(`/api/students/${pendingDeleteId}`, {
            method: "DELETE",
            headers: { "X-API-Key": API_KEY },
        });

        const data = await res.json();

        if (res.ok) {
            showToast(`🗑️ ${data.message}`, "success");
            // Remove row from table
            const row = document.querySelector(`[data-id="${pendingDeleteId}"]`);
            if (row) row.remove();
            updateCount();

            if (document.getElementById("studentBody").children.length === 0) {
                document.getElementById("studentBody").innerHTML =
                    `<tr id="emptyRow"><td colspan="6" class="text-center text-muted py-4">No students registered yet</td></tr>`;
            }
        } else {
            showToast(`❌ ${data.message}`, "danger");
        }
    } catch (err) {
        showToast("Network error.", "danger");
    }

    deleteModal.hide();
    pendingDeleteId = null;
});

// ── Live search filter ────────────────────────────────────────────────────────

function filterStudents() {
    const query = document.getElementById("searchInput").value.toLowerCase();
    const rows = document.querySelectorAll("#studentBody tr[data-name]");

    rows.forEach(row => {
        const name = row.dataset.name || "";
        const acad = row.dataset.acad || "";
        const dept = row.dataset.dept || "";
        const match = name.includes(query) || acad.includes(query) || dept.includes(query);
        row.style.display = match ? "" : "none";
    });
}

// ── Update displayed count ────────────────────────────────────────────────────

function updateCount() {
    const count = document.querySelectorAll("#studentBody tr[data-name]").length;
    const el = document.getElementById("studentCount");
    if (el) el.textContent = count;
}
