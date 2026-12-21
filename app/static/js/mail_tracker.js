/* ══════════════════════════════════════════════════════════════════════
   Mail Tracker & Sender — JavaScript
   ══════════════════════════════════════════════════════════════════════ */

/* ── Tab Switching ──────────────────────────────────────────────────── */
function switchTab(tabId, btn) {
    // Deactivate all tabs & panels
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));

    // Activate selected
    btn.classList.add('active');
    const panel = document.getElementById(`tab-${tabId}`);
    if (panel) panel.classList.add('active');
}

/* ── Search / Filter ────────────────────────────────────────────────── */
function filterLogs() {
    const q = document.getElementById('logSearch').value.toLowerCase();
    document.querySelectorAll('#logBody tr').forEach(row => {
        const text = row.dataset.search || '';
        row.style.display = text.includes(q) ? '' : 'none';
    });
}

/* ── Quick Templates ────────────────────────────────────────────────── */
const TEMPLATES = {
    announcement: {
        subject: '[NEXERA] Important Announcement',
        body: `Dear Recipient,

We would like to inform you about an important update regarding the NEXERA Academic Monitoring System.

[Your announcement details here]

If you have any questions, please don't hesitate to reach out.

Best regards,
NEXERA Academic Monitoring System`
    },
    reminder: {
        subject: '[NEXERA] Attendance Reminder',
        body: `Dear Student,

This is a friendly reminder about your attendance in the upcoming session.

Regular attendance is crucial for your academic success. Please make sure to be present and scan your NFC card upon arrival.

If you are unable to attend, please inform your professor in advance.

Best regards,
NEXERA Academic Monitoring System`
    },
    welcome: {
        subject: '[NEXERA] Welcome to the Platform',
        body: `Dear New User,

Welcome to the NEXERA Smart University Attendance & Academic Monitoring platform!

Your account has been set up and you can now access the student portal to track your attendance and academic performance in real time.

If you need any assistance getting started, please contact your department administrator.

Best regards,
NEXERA Academic Monitoring System`
    }
};

function loadTemplate(name) {
    const tpl = TEMPLATES[name];
    if (!tpl) return;

    // Switch to compose tab
    const composeBtn = document.querySelectorAll('.tab-btn')[1];
    switchTab('compose', composeBtn);

    // Fill fields
    document.getElementById('composeSubject').value = tpl.subject;
    document.getElementById('composeBody').value = tpl.body;

    // Focus on To field
    document.getElementById('composeTo').focus();
}

/* ── Compose & Send ─────────────────────────────────────────────────── */
document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('composeForm');
    if (!form) return;

    form.addEventListener('submit', async (e) => {
        e.preventDefault();

        const btn = document.getElementById('sendBtn');
        const statusEl = document.getElementById('sendStatus');
        const to = document.getElementById('composeTo').value.trim();
        const subject = document.getElementById('composeSubject').value.trim();
        const body = document.getElementById('composeBody').value.trim();

        if (!to || !subject || !body) {
            showToast('Please fill in all fields.', 'warning');
            return;
        }

        // Loading state
        btn.disabled = true;
        btn.classList.add('loading');
        statusEl.innerHTML = '<span style="color: rgba(255,255,255,0.5);">Sending…</span>';

        try {
            const res = await fetch('/mail-tracker/send', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ to, subject, body })
            });

            const data = await res.json();

            if (data.status === 'success') {
                showToast('Email sent successfully!', 'success');
                statusEl.innerHTML = '<span style="color: #4ade80;"><i class="bi bi-check-circle-fill me-1"></i>Sent!</span>';

                // Clear form
                document.getElementById('composeTo').value = '';
                document.getElementById('composeSubject').value = '';
                document.getElementById('composeBody').value = '';

                // Auto-clear status after 4s
                setTimeout(() => { statusEl.innerHTML = ''; }, 4000);
            } else {
                const msg = data.message || data.error || 'Failed to send email.';
                showToast(msg, 'danger');
                statusEl.innerHTML = `<span style="color: #ff5c5c;"><i class="bi bi-x-circle-fill me-1"></i>${msg}</span>`;
            }
        } catch (err) {
            showToast('Network error. Please try again.', 'danger');
            statusEl.innerHTML = '<span style="color: #ff5c5c;">Network error</span>';
        } finally {
            btn.disabled = false;
            btn.classList.remove('loading');
        }
    });
});
