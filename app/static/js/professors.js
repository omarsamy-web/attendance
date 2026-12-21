/**
 * professors.js — Admin professor management with enhanced UI/UX
 */

// ── Enhanced Toast Notification ────────────────────────────────────────────────────────────
function showEnhancedToast(message, type = "success", duration = 4000) {
    const toast = document.getElementById("appToast");
    const body = document.getElementById("toastBody");
    
    // Remove any modal backdrop that might exist
    const existingBackdrop = document.querySelector('.modal-backdrop');
    if (existingBackdrop && !document.querySelector('.modal.show')) {
        existingBackdrop.remove();
    }
    
    // Ensure body scroll is enabled and unlocked
    document.body.style.overflow = '';
    document.body.style.paddingRight = '';
    document.body.classList.remove('modal-open');
    
    // Clear existing content
    body.innerHTML = '';
    
    // Create icon based on type
    let icon = '';
    switch(type) {
        case 'success':
            icon = '<i class="bi bi-check-circle-fill toast-icon"></i>';
            break;
        case 'danger':
            icon = '<i class="bi bi-x-circle-fill toast-icon"></i>';
            break;
        case 'warning':
            icon = '<i class="bi bi-exclamation-triangle-fill toast-icon"></i>';
            break;
        case 'info':
            icon = '<i class="bi bi-info-circle-fill toast-icon"></i>';
            break;
        default:
            icon = '<i class="bi bi-bell-fill toast-icon"></i>';
    }
    
    // Create message content
    body.innerHTML = icon + '<span>' + message + '</span>';
    
    // Update toast class
    toast.className = `toast toast-enhanced align-items-center border-0 text-bg-${type}`;
    
    // Force center positioning
    const toastContainer = document.querySelector('.toast-container');
    if (toastContainer) {
        toastContainer.style.position = 'fixed';
        toastContainer.style.top = '50%';
        toastContainer.style.left = '50%';
        toastContainer.style.transform = 'translate(-50%, -50%)';
        toastContainer.style.bottom = 'auto';
        toastContainer.style.right = 'auto';
        toastContainer.style.zIndex = '1060';
        toastContainer.style.pointerEvents = 'none';
    }
    toast.style.pointerEvents = 'auto';
    toast.style.zIndex = '1061';
    
    // Show toast
    const toastInstance = bootstrap.Toast.getOrCreateInstance(toast, { 
        delay: duration,
        autohide: true 
    });
    toastInstance.show();
    
    // Remove backdrop after a short delay to ensure it's removed
    setTimeout(() => {
        const backdrop = document.querySelector('.modal-backdrop');
        if (backdrop && !document.querySelector('.modal.show')) {
            backdrop.remove();
            document.body.style.overflow = '';
            document.body.style.paddingRight = '';
            document.body.classList.remove('modal-open');
        }
    }, 100);
}

// ── Register Professor ────────────────────────────────────────────────────────────
document.getElementById("registerForm").addEventListener("submit", async (e) => {
    e.preventDefault();

    const name = document.getElementById("rName").value.trim();
    const username = document.getElementById("rUsername").value.trim().toLowerCase();
    const password = document.getElementById("rPassword").value;
    const employeeId = document.getElementById("rEmployeeId").value.trim();
    const department = document.getElementById("rDept").value.trim();

    const subjects = Array.from(document.querySelectorAll(".subject-checkbox:checked")).map(cb => cb.value);
    const canCreateSession = document.getElementById("rCanCreateSession").checked;
    const canViewAttendance = document.getElementById("rCanViewAttendance").checked;
    const canExportData = document.getElementById("rCanExportData").checked;

    // Validation
    if (!name || !username || !password || !employeeId || !department) {
        showEnhancedToast("Please fill all required fields.", "warning");
        return;
    }

    if (password.length < 6) {
        showEnhancedToast("Password must be at least 6 characters.", "warning");
        return;
    }

    if (subjects.length === 0) {
        showEnhancedToast("Please select at least one subject.", "warning");
        return;
    }

    const btn = document.getElementById("registerBtn");
    const originalText = btn.innerHTML;
    btn.disabled = true;
    btn.classList.add("btn-loading");

    try {
        const res = await fetch("/professors/register", {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-API-Key": API_KEY,
            },
            body: JSON.stringify({
                name, username, password, employee_id: employeeId, department,
                subjects, can_create_session: canCreateSession,
                can_view_attendance: canViewAttendance, can_export_data: canExportData
            }),
        });

        const data = await res.json();

        if (res.ok) {
            showEnhancedToast(`Professor '${name}' registered successfully!`, "success");
            e.target.reset();
            // Reset checkboxes
            document.querySelectorAll(".subject-checkbox").forEach(cb => cb.checked = false);
            document.getElementById("rCanCreateSession").checked = true;
            document.getElementById("rCanViewAttendance").checked = true;
            document.getElementById("rCanExportData").checked = false;
            
            setTimeout(() => location.reload(), 1500);
        } else {
            const errorMsg = data.errors ? data.errors.join(", ") : (data.message || "Registration failed");
            showEnhancedToast(errorMsg, "danger");
            btn.disabled = false;
            btn.classList.remove("btn-loading");
            btn.innerHTML = originalText;
        }
    } catch (err) {
        showEnhancedToast("Network error. Please check your connection.", "danger");
        btn.disabled = false;
        btn.classList.remove("btn-loading");
        btn.innerHTML = originalText;
    }
});

// ── Edit Professor ─────────────────────────────────────────────────────────────
function editProfessor(id) {
    // Navigate to edit page instead of opening modal
    window.location.href = `/professors/${id}/edit`;
}


// ── Delete Professor ─────────────────────────────────────────────────────────────
async function deleteProfessor(id) {
    // Get professor name from table row
    const row = document.querySelector(`tr[data-id="${id}"]`);
    const name = row ? row.querySelector('td:nth-child(2) strong')?.textContent || 'this professor' : 'this professor';

    // Enhanced confirmation dialog
    const confirmed = await showConfirmDialog(
        "Delete Professor?",
        `Are you sure you want to delete <strong>${name}</strong>?<br><small class="text-muted">This action cannot be undone.</small>`,
        "danger"
    );

    if (!confirmed) return;

    try {
        const res = await fetch(`/professors/${id}/delete`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-API-Key": API_KEY,
            },
        });

        const data = await res.json();

        if (res.ok) {
            showEnhancedToast(`Professor '${name}' deleted successfully!`, "success");
            setTimeout(() => location.reload(), 1500);
        } else {
            const errorMsg = data.message || "Delete failed";
            showEnhancedToast(errorMsg, "danger");
        }
    } catch (err) {
        showEnhancedToast("Network error. Please check your connection.", "danger");
    }
}

// ── Enhanced Confirmation Dialog ─────────────────────────────────────────────────
function showConfirmDialog(title, message, type = "warning") {
    return new Promise((resolve) => {
        // Create modal HTML
        const modalHtml = `
            <div class="modal fade" id="confirmModal" tabindex="-1">
                <div class="modal-dialog modal-dialog-centered modal-enhanced">
                    <div class="modal-content">
                        <div class="modal-header">
                            <h5 class="modal-title">
                                <i class="bi bi-exclamation-triangle-fill"></i> ${title}
                            </h5>
                            <button type="button" class="btn-close btn-close-white" data-bs-dismiss="modal"></button>
                        </div>
                        <div class="modal-body">
                            ${message}
                        </div>
                        <div class="modal-footer">
                            <button type="button" class="btn-secondary-enhanced" data-bs-dismiss="modal" id="confirmCancel">
                                <i class="bi bi-x-circle"></i> Cancel
                            </button>
                            <button type="button" class="btn-enhanced ${type === 'danger' ? 'btn-danger-enhanced' : ''}" id="confirmOk">
                                <i class="bi bi-check-circle"></i> Confirm
                            </button>
                        </div>
                    </div>
                </div>
            </div>
        `;

        // Remove existing modal if any
        const existingModal = document.getElementById("confirmModal");
        if (existingModal) existingModal.remove();

        // Add modal to body
        document.body.insertAdjacentHTML('beforeend', modalHtml);

        const modal = new bootstrap.Modal(document.getElementById("confirmModal"));
        
        document.getElementById("confirmOk").addEventListener("click", () => {
            modal.hide();
            resolve(true);
            setTimeout(() => document.getElementById("confirmModal")?.remove(), 300);
        });

        document.getElementById("confirmCancel").addEventListener("click", () => {
            modal.hide();
            resolve(false);
            setTimeout(() => document.getElementById("confirmModal")?.remove(), 300);
        });

        modal.show();
    });
}

// ── Search Filter ────────────────────────────────────────────────────────────────
function filterProfessors() {
    const query = document.getElementById("searchInput").value.toLowerCase();
    const rows = document.querySelectorAll("#professorBody tr");

    let visibleCount = 0;
    rows.forEach(row => {
        const name = row.dataset.name || "";
        const username = row.dataset.username || "";
        const text = (name + " " + username).toLowerCase();
        const isVisible = text.includes(query);
        row.style.display = isVisible ? "" : "none";
        if (isVisible) visibleCount++;
    });

    // Update count badge
    const countBadge = document.querySelector('.glass-card-header .badge');
    if (countBadge) {
        countBadge.textContent = query ? `${visibleCount} found` : rows.length;
    }
}
