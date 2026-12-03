/* =====================================================
   METHANEVISION AI - DASHBOARD JAVASCRIPT
   Reads real analysis data from FastAPI & PostgreSQL
===================================================== */

import {
    onAuthStateChanged,
    signOut
} from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";

import { auth } from "./firebase-config.js";

const API_BASE = "http://127.0.0.1:8000";

let emissionChartInstance = null;

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

// ==========================================
// INITIALIZATION
// ==========================================

document.addEventListener("DOMContentLoaded", () => {
    initAuth();
    initMobileMenu();
    initQuickActions();
    initChart();
    fetchDashboardData();
    fetchAlertBadge();
});

// ==========================================
// FIREBASE AUTHENTICATION
// ==========================================

function initAuth() {
    onAuthStateChanged(auth, (user) => {
        if (!user) {
            window.location.href = "index.html";
            return;
        }

        const userName = document.getElementById("userName");
        if (userName) {
            userName.textContent =
                user.displayName ||
                user.email?.split("@")[0] ||
                "Researcher";
        }
    });

    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", async () => {
            try {
                await signOut(auth);
                window.location.href = "index.html";
            } catch (error) {
                console.error("Logout error:", error);
                window.location.href = "index.html";
            }
        });
    }
}

// ==========================================
// MOBILE MENU
// ==========================================

function initMobileMenu() {
    const mobileMenu = document.querySelector(".mobile-menu");
    const sidebar = document.querySelector(".sidebar");

    if (mobileMenu && sidebar) {
        mobileMenu.addEventListener("click", () => {
            sidebar.classList.toggle("mobile-open");
        });
    }
}

// ==========================================
// SIDEBAR & TOPBAR BADGE
// ==========================================

async function fetchAlertBadge() {
    try {
        const res = await fetch(`${API_BASE}/api/alerts/count`);
        if (res.ok) {
            const data = await res.json();
            const badge = document.getElementById("sidebarAlertBadge");
            const topDot = document.getElementById("topNotificationDot");
            if (badge) badge.textContent = data.unread ?? data.total ?? "0";
            if (topDot) topDot.textContent = data.unread ?? data.total ?? "0";
        }
    } catch (e) {
        console.warn("Could not fetch alert badge:", e);
    }
}

// ==========================================
// FETCH REAL DASHBOARD SUMMARY
// ==========================================

async function fetchDashboardData() {
    try {
        const res = await fetch(`${API_BASE}/api/dashboard/summary`);
        if (!res.ok) throw new Error("Failed to fetch dashboard summary");
        const data = await res.json();

        // Update KPI Cards
        const totalHotspotsEl = document.getElementById("dashTotalHotspots");
        const totalAreaEl = document.getElementById("dashTotalArea");
        const emissionsEl = document.getElementById("dashMethaneEmissions");
        const avgConfEl = document.getElementById("dashAvgConfidence");

        if (totalHotspotsEl) totalHotspotsEl.textContent = data.total_hotspots ?? 0;
        if (totalAreaEl) totalAreaEl.innerHTML = `${(data.monitored_area_km2 || 2450).toLocaleString()} <small>km²</small>`;
        if (emissionsEl) emissionsEl.innerHTML = `${data.emissions_tons_per_hr ?? 1.37} <small>tons/hr</small>`;
        if (avgConfEl) avgConfEl.textContent = `${data.avg_confidence ?? 0}%`;

        // Render Recent Alerts
        renderRecentAlerts(data.recent_alerts || []);

        // Update Chart
        updateEmissionChart(data.emissions_trend || []);

    } catch (err) {
        console.error("Dashboard data load error:", err);
    }
}

// ==========================================
// RENDER RECENT ALERTS
// ==========================================

function renderRecentAlerts(alerts) {
    const alertList = document.getElementById("dashAlertList");
    if (!alertList) return;

    if (alerts.length === 0) {
        alertList.innerHTML = `
            <div style="padding: 24px; text-align: center; color: var(--text-light); font-size: 13px;">
                <i class="fa-solid fa-check-circle" style="color: var(--green); font-size: 22px; margin-bottom: 6px; display: block;"></i>
                No active anomaly alerts in PostgreSQL database.
            </div>
        `;
        return;
    }

    alertList.innerHTML = "";

    alerts.forEach((alert) => {
        const severity = alert.severity || "Medium";
        const sevClass = severity.toLowerCase();
        const confText = alert.confidence != null ? `${Number(alert.confidence).toFixed(1)}%` : "--";

        const item = document.createElement("div");
        item.className = "alert-item";
        item.innerHTML = `
            <div class="alert-icon ${sevClass}">
                <i class="fa-solid ${sevClass === 'high' ? 'fa-fire' : 'fa-triangle-exclamation'}"></i>
            </div>
            <div class="alert-content">
                <div class="alert-title-row">
                    <strong>${escapeHtml(alert.title)}</strong>
                    <span class="severity ${sevClass}">${escapeHtml(severity)}</span>
                </div>
                <p>${escapeHtml(alert.location_name)}${alert.country ? ', ' + escapeHtml(alert.country) : ''}</p>
                <div class="alert-meta">
                    Confidence ${confText}
                    <span>•</span>
                    Status: ${escapeHtml(alert.status || 'Active')}
                </div>
                <small>${escapeHtml(alert.created_at || 'Recent')}</small>
            </div>
        `;

        item.style.cursor = "pointer";
        item.addEventListener("click", () => {
            window.location.href = "alerts.html";
        });

        alertList.appendChild(item);
    });
}

// ==========================================
// METHANE EMISSION CHART
// ==========================================

function initChart() {
    const chartElement = document.getElementById("emissionChart");
    if (!chartElement) return;

    const ctx = chartElement.getContext("2d");
    const gradient = ctx.createLinearGradient(0, 0, 0, 220);
    gradient.addColorStop(0, "rgba(22, 135, 245, 0.25)");
    gradient.addColorStop(1, "rgba(22, 135, 245, 0)");

    emissionChartInstance = new Chart(ctx, {
        type: "line",
        data: {
            labels: ["Aug 29"],
            datasets: [
                {
                    label: "Methane Emissions (tons/hr)",
                    data: [1.37],
                    borderColor: "#1687f5",
                    backgroundColor: gradient,
                    borderWidth: 2,
                    pointBackgroundColor: "#ffffff",
                    pointBorderColor: "#1687f5",
                    pointBorderWidth: 2,
                    pointRadius: 4,
                    pointHoverRadius: 6,
                    tension: 0.4,
                    fill: true
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false },
                tooltip: {
                    backgroundColor: "#06244d",
                    padding: 10,
                    titleFont: { size: 11 },
                    bodyFont: { size: 10 },
                    displayColors: false,
                    callbacks: {
                        label: (ctx) => `${ctx.parsed.y} tons/hr`
                    }
                }
            },
            scales: {
                x: {
                    grid: { display: false },
                    ticks: { color: "#8191a4", font: { size: 9 } },
                    border: { display: false }
                },
                y: {
                    beginAtZero: true,
                    grid: { color: "#edf1f5", drawBorder: false },
                    ticks: { color: "#8191a4", font: { size: 9 } },
                    border: { display: false }
                }
            }
        }
    });
}

function updateEmissionChart(trendData) {
    if (!emissionChartInstance || !trendData || trendData.length === 0) return;

    const labels = trendData.map(t => t.date);
    const data = trendData.map(t => t.emissions);

    emissionChartInstance.data.labels = labels;
    emissionChartInstance.data.datasets[0].data = data;
    emissionChartInstance.update();
}

// ==========================================
// QUICK ACTIONS
// ==========================================

function initQuickActions() {
    const analysisBtn = document.getElementById("analysisBtn");
    if (analysisBtn) {
        analysisBtn.addEventListener("click", () => {
            window.location.href = "analysis.html";
        });
    }

    const reportBtn = document.getElementById("reportBtn");
    if (reportBtn) {
        reportBtn.addEventListener("click", () => {
            window.location.href = "reports.html";
        });
    }

    const viewAlerts = document.getElementById("viewAlerts");
    if (viewAlerts) {
        viewAlerts.addEventListener("click", () => {
            window.location.href = "alerts.html";
        });
    }

    const quickCards = document.querySelectorAll(".quick-actions .quick-card");
    if (quickCards.length >= 3) {
        quickCards[0].addEventListener("click", () => {
            window.location.href = "hotspot.html";
        });
        quickCards[1].addEventListener("click", () => {
            window.location.href = "analysis.html";
        });
        quickCards[2].addEventListener("click", () => {
            window.location.href = "reports.html";
        });
    }
}