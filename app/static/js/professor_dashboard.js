/**
 * professor_dashboard.js — Professor dashboard with filtered data
 */

const REFRESH_INTERVAL = 5;
let countdown = REFRESH_INTERVAL;
let autoRefreshTimer = null;

const PALETTE = [
    "#4f8ef7", "#a78bfa", "#34d399", "#fb923c", "#f87171",
    "#38bdf8", "#f472b6", "#facc15", "#4ade80", "#818cf8"
];

let chartSubjects = null;
let chartDepts = null;

function initCharts(subjects, depts) {
    const ctxS = document.getElementById("chartSubjects");
    const ctxD = document.getElementById("chartDepts");
    if (!ctxS || !ctxD) return;

    const baseOptions = {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
            legend: { 
                labels: { 
                    color: "rgba(255, 255, 255, 0.6)", 
                    font: { size: 10 } 
                } 
            },
            tooltip: {
                backgroundColor: 'rgba(0, 0, 0, 0.8)',
                titleColor: '#c8f135',
                bodyColor: '#fff',
                borderColor: '#c8f135',
                borderWidth: 1,
                titleFont: { size: 11 },
                bodyFont: { size: 11 },
                padding: 8
            }
        },
    };

    // Enhanced gradient colors for subjects
    const subjectGradients = subjects.map((_, i) => {
        const colors = [
            ['#c8f135', '#a8d12a'],
            ['#4f8ef7', '#3d6fd6'],
            ['#a78bfa', '#8b6cf5'],
            ['#34d399', '#22b883'],
            ['#fb923c', '#e67a1f'],
            ['#f87171', '#e55a5a'],
            ['#38bdf8', '#26a5d6'],
            ['#f472b6', '#e25aa0'],
        ];
        const [color1, color2] = colors[i % colors.length];
        return { color1, color2 };
    });

    chartSubjects = new Chart(ctxS, {
        type: "bar",
        data: {
            labels: subjects.map(s => {
                const maxLength = 25;
                return s.label.length > maxLength ? s.label.substring(0, maxLength) + '...' : s.label;
            }),
            datasets: [{
                label: "Attendance",
                data: subjects.map(s => s.count),
                backgroundColor: (context) => {
                    const chart = context.chart;
                    const {ctx, chartArea} = chart;
                    if (!chartArea) return '#c8f135';
                    const index = context.dataIndex;
                    const gradient = ctx.createLinearGradient(0, chartArea.bottom, 0, chartArea.top);
                    const {color1, color2} = subjectGradients[index];
                    gradient.addColorStop(0, color1);
                    gradient.addColorStop(1, color2);
                    return gradient;
                },
                borderColor: subjects.map((_, i) => subjectGradients[i].color1),
                borderWidth: 2,
                borderRadius: {
                    topLeft: 8,
                    topRight: 8,
                    bottomLeft: 8,
                    bottomRight: 8,
                },
                borderSkipped: false,
                barThickness: 'flex',
                maxBarThickness: 50,
            }],
        },
        options: {
            ...baseOptions,
            indexAxis: 'y', // Horizontal bars
            plugins: {
                ...baseOptions.plugins,
                legend: { display: false },
                tooltip: {
                    ...baseOptions.plugins.tooltip,
                    callbacks: {
                        title: function(context) {
                            return subjects[context[0].dataIndex].label;
                        },
                        label: function(context) {
                            return `Attendance: ${context.parsed.x} sessions`;
                        }
                    }
                }
            },
            scales: {
                x: { 
                    ticks: { 
                        color: "rgba(255, 255, 255, 0.7)",
                        font: { size: 11, weight: '600' },
                        precision: 0,
                        padding: 8
                    }, 
                    grid: { 
                        color: "rgba(255,255,255,0.08)",
                        drawBorder: false,
                        lineWidth: 1
                    },
                    beginAtZero: true
                },
                y: { 
                    ticks: { 
                        color: "rgba(255, 255, 255, 0.8)", 
                        font: { size: 10, weight: '500' },
                        padding: 6,
                        callback: function(value, index) {
                            const label = this.getLabelForValue(value);
                            return label.length > 25 ? label.substring(0, 22) + '...' : label;
                        }
                    }, 
                    grid: { 
                        display: false,
                        drawBorder: false
                    },
                },
            },
            layout: {
                padding: {
                    left: 0,
                    right: 10,
                    top: 5,
                    bottom: 5
                }
            }
        },
    });

    chartDepts = new Chart(ctxD, {
        type: "doughnut",
        data: {
            labels: depts.map(d => d.label),
            datasets: [{
                data: depts.map(d => d.count),
                backgroundColor: depts.map((_, i) => PALETTE[i % PALETTE.length]),
                borderWidth: 1,
                borderColor: "rgba(0,0,0,0.3)",
            }],
        },
        options: {
            ...baseOptions,
            cutout: "65%",
            plugins: {
                ...baseOptions.plugins,
                legend: {
                    ...baseOptions.plugins.legend,
                    position: 'bottom'
                }
            }
        },
    });
}

function updateCharts(records) {
    const subjectMap = {};
    const deptMap = {};
    records.forEach(r => {
        subjectMap[r.subject] = (subjectMap[r.subject] || 0) + 1;
        deptMap[r.department] = (deptMap[r.department] || 0) + 1;
    });

    const subjects = Object.entries(subjectMap).map(([k, v]) => ({ label: k, count: v }));
    const depts = Object.entries(deptMap).map(([k, v]) => ({ label: k, count: v }));

    if (!chartSubjects) {
        initCharts(subjects, depts);
        return;
    }

    chartSubjects.data.labels = subjects.map(s => s.label);
    chartSubjects.data.datasets[0].data = subjects.map(s => s.count);
    chartSubjects.data.datasets[0].backgroundColor = subjects.map((_, i) => PALETTE[i % PALETTE.length]);
    chartSubjects.update("none");

    chartDepts.data.labels = depts.map(d => d.label);
    chartDepts.data.datasets[0].data = depts.map(d => d.count);
    chartDepts.data.datasets[0].backgroundColor = depts.map((_, i) => PALETTE[i % PALETTE.length]);
    chartDepts.update("none");
}

function formatDate(iso) {
    return new Date(iso).toLocaleString("en-GB", {
        year: "numeric", month: "2-digit", day: "2-digit",
        hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
}

let lastRecordId = 0;

async function refreshAttendance() {
    try {
        // Get all attendance and filter by professor's subjects
        const res = await fetch("/api/attendance", {
            headers: { "X-API-Key": API_KEY },
        });
        if (!res.ok) return;

        const allRecords = await res.json();
        
        // Filter records by professor's subjects only
        const professorSubjects = typeof PROFESSOR_SUBJECTS !== 'undefined' ? PROFESSOR_SUBJECTS : [];
        const records = professorSubjects.length > 0 
            ? allRecords.filter(r => professorSubjects.includes(r.subject))
            : allRecords;

        // Update stat counters (only for filtered records)
        const statTotalEl = document.getElementById("statTotal");
        if (statTotalEl) statTotalEl.textContent = records.length;

        const today = new Date().toISOString().slice(0, 10);
        const todayCount = records.filter(r => r.timestamp.startsWith(today)).length;
        const statTodayEl = document.getElementById("statToday");
        if (statTodayEl) statTodayEl.textContent = todayCount;

        // Update table
        const tbody = document.getElementById("liveBody");
        if (!tbody) return;
        
        const top20 = records.slice(0, 20);

        if (top20.length === 0) {
            tbody.innerHTML = `<tr><td colspan="7" class="text-center text-muted py-4">No records yet</td></tr>`;
        } else {
            const newestId = top20[0]?.id || 0;
            if (newestId !== lastRecordId) {
                lastRecordId = newestId;
                tbody.innerHTML = top20.map(r => `
                    <tr class="${r.id === newestId && lastRecordId !== 0 ? 'new-row' : ''}">
                        <td>${r.id}</td>
                        <td>${r.student_name}</td>
                        <td>${r.academic_number}</td>
                        <td><span class="dept-badge">${r.department}</span></td>
                        <td>${r.subject}</td>
                        <td>${r.session_type ? `<span class="badge badge-${r.session_type === 'Lecture' ? 'lecture' : 'section'}">${r.session_type}</span>` : '—'}</td>
                        <td>${formatDate(r.timestamp)}</td>
                    </tr>`).join("");
            }
        }

        updateCharts(records);
    } catch (err) {
        console.warn("Refresh error:", err);
    }
}

function startCountdown() {
    clearInterval(autoRefreshTimer);
    countdown = REFRESH_INTERVAL;
    updateCountdown();

    autoRefreshTimer = setInterval(() => {
        countdown--;
        updateCountdown();
        if (countdown <= 0) {
            refreshAttendance();
            countdown = REFRESH_INTERVAL;
        }
    }, 1000);
}

function updateCountdown() {
    const el = document.getElementById("countdown");
    if (el) el.textContent = countdown;
}

window.addEventListener("DOMContentLoaded", () => {
    refreshAttendance();
    startCountdown();
});

