/* =====================================================
   METHANEVISION AI - HOTSPOT DETECTION JAVASCRIPT
   Reads real analysis data from FastAPI & PostgreSQL
===================================================== */

import { onAuthStateChanged, signOut } from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";
import { auth } from "./firebase-config.js";

const API_BASE = "http://127.0.0.1:8000";

let hotspotsData = [];

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

document.addEventListener("DOMContentLoaded", () => {
    initAuth();
    initMobileMenu();
    initFilters();
    fetchHotspots();
    fetchAlertBadge();
    initScanButton();
    initExportButton();
});

/* ==========================================
   AUTHENTICATION
========================================== */

function initAuth() {
    onAuthStateChanged(auth, (user) => {
        if (!user) {
            window.location.href = "index.html";
            return;
        }
        const userName = document.getElementById("userName");
        if (userName) {
            userName.textContent = user.displayName || user.email?.split("@")[0] || "Researcher";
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

function initMobileMenu() {
    const mobileMenu = document.querySelector(".mobile-menu");
    const sidebar = document.querySelector(".sidebar");
    if (mobileMenu && sidebar) {
        mobileMenu.addEventListener("click", () => {
            sidebar.classList.toggle("mobile-open");
        });
    }
}

/* ==========================================
   SIDEBAR & TOPBAR BADGE
========================================== */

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

/* ==========================================
   FETCH & RENDER REAL HOTSPOTS
========================================== */

async function fetchHotspots() {
    try {
        const res = await fetch(`${API_BASE}/api/hotspots`);
        if (!res.ok) throw new Error("Failed to fetch hotspots from backend");
        const data = await res.json();

        // Update stats
        if (data.stats) {
            const totalEl = document.getElementById("statTotalHotspots");
            const highEl = document.getElementById("statHighSeverity");
            const areaEl = document.getElementById("statAreaAnalyzed");
            const confEl = document.getElementById("statAvgConfidence");

            if (totalEl) totalEl.textContent = data.stats.total_hotspots;
            if (highEl) highEl.textContent = data.stats.high_severity;
            if (areaEl) areaEl.innerHTML = `${data.stats.monitored_area_km2} <small>km²</small>`;
            if (confEl) confEl.textContent = `${data.stats.avg_confidence}%`;
        }

        hotspotsData = data.hotspots || [];
        const selectedSample = new URLSearchParams(window.location.search).get("sample");
        const selectedHotspot = selectedSample
            ? hotspotsData.filter(item => item.sample_id === selectedSample && item.prediction === 1)
            : hotspotsData;
        renderHotspots(selectedHotspot);

    } catch (err) {
        console.error("Error loading hotspots:", err);
        const listContainer = document.getElementById("hotspotList");
        if (listContainer) {
            listContainer.innerHTML = `
                <div style="padding: 30px; text-align: center; color: var(--red);">
                    <i class="fa-solid fa-triangle-exclamation" style="font-size: 28px; margin-bottom: 10px;"></i>
                    <p>Could not connect to PostgreSQL backend to load hotspots.</p>
                </div>
            `;
        }
    }
}

function renderHotspots(list) {
    const container = document.getElementById("hotspotList");
    if (!container) return;

    if (list.length === 0) {
        container.innerHTML = `
            <div style="padding: 40px; text-align: center; color: var(--text-light);">
                <i class="fa-solid fa-check-circle" style="font-size: 32px; color: var(--green); margin-bottom: 10px;"></i>
                <p>No active methane hotspots detected matching your criteria.</p>
            </div>
        `;
        return;
    }

    container.innerHTML = "";

    list.forEach((item, index) => {
        const num = String(index + 1).padStart(2, "0");
        const sevClass = (item.severity || "medium").toLowerCase();
        const confNum = Number(item.confidence || 0).toFixed(1);
        const lat = item.latitude != null ? Number(item.latitude).toFixed(4) : "--";
        const lon = item.longitude != null ? Number(item.longitude).toFixed(4) : "--";

        const row = document.createElement("div");
        row.className = "hotspot-row";
        row.dataset.severity = sevClass;

        row.innerHTML = `
            <div class="hotspot-number">${num}</div>

            <div class="hotspot-location">
                <div class="hotspot-icon ${sevClass}-icon">
                    <i class="fa-solid fa-location-dot"></i>
                </div>
                <div>
                    <strong>${escapeHtml(item.location_name)}</strong>
                    <span>${lat}, ${lon}${item.country ? ` (${escapeHtml(item.country)})` : ''}</span>
                </div>
            </div>

            <div class="hotspot-data">
                <span>Detected</span>
                <strong>${escapeHtml(item.observation_date || 'Recent')}</strong>
            </div>

            <div class="hotspot-data">
                <span>Emission Rate</span>
                <strong>${escapeHtml(item.emission_rate || '1.37 tons/hr')}</strong>
            </div>

            <div class="hotspot-confidence">
                <span>${confNum}%</span>
                <div class="confidence-bar">
                    <div style="width:${confNum}%"></div>
                </div>
            </div>

            <span class="severity-badge ${sevClass}">
                ${escapeHtml(item.severity || 'Medium')}
            </span>

            <div class="source-type">
                <span>Source</span>
                <strong>${escapeHtml(item.source_type || 'Sentinel-2 MSI AI Detection')}</strong>
            </div>

            <button class="view-btn" onclick="viewHotspot('${escapeHtml(item.sample_id || '')}', '${escapeHtml(item.location_name)}')">
                View
                <i class="fa-solid fa-arrow-right"></i>
            </button>
        `;

        container.appendChild(row);
    });
}

/* ==========================================
   VIEW HOTSPOT DETAILS
========================================== */

window.viewHotspot = function(sampleId, locationName) {
    if (sampleId) {
        window.location.href = `analysis.html?sample=${encodeURIComponent(sampleId)}`;
    } else {
        window.location.href = `analysis.html?location=${encodeURIComponent(locationName)}`;
    }
};

/* ==========================================
   FILTERS & SEARCH
========================================== */

function initFilters() {
    const searchInput = document.getElementById("searchInput");
    const severityFilter = document.getElementById("severityFilter");
    const clearFilters = document.getElementById("clearFilters");

    function applyFilters() {
        const query = (searchInput?.value || "").toLowerCase().trim();
        const sev = (severityFilter?.value || "all").toLowerCase();

        const filtered = hotspotsData.filter(item => {
            const matchesSearch = !query ||
                (item.location_name && item.location_name.toLowerCase().includes(query)) ||
                (item.country && item.country.toLowerCase().includes(query)) ||
                (item.sample_id && item.sample_id.toLowerCase().includes(query));

            const matchesSev = sev === "all" || (item.severity || "").toLowerCase() === sev;

            return matchesSearch && matchesSev;
        });

        renderHotspots(filtered);
    }

    if (searchInput) searchInput.addEventListener("input", applyFilters);
    if (severityFilter) severityFilter.addEventListener("change", applyFilters);

    if (clearFilters) {
        clearFilters.addEventListener("click", () => {
            if (searchInput) searchInput.value = "";
            if (severityFilter) severityFilter.value = "all";
            renderHotspots(hotspotsData);
        });
    }
}

/* ==========================================
   START DETECTION SCAN
========================================== */

function initScanButton() {
    const scanBtn = document.getElementById("scanBtn");
    if (!scanBtn) return;

    scanBtn.addEventListener("click", async () => {
        const orig = scanBtn.innerHTML;
        scanBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Scanning Multispectral Telemetry...';
        scanBtn.disabled = true;

        try {
            await fetchHotspots();
            await fetchAlertBadge();
            scanBtn.innerHTML = '<i class="fa-solid fa-check"></i> Scan Complete';
            setTimeout(() => {
                scanBtn.innerHTML = orig;
                scanBtn.disabled = false;
            }, 1400);
        } catch (e) {
            scanBtn.innerHTML = orig;
            scanBtn.disabled = false;
        }
    });
}

/* ==========================================
   EXPORT RESULTS
========================================== */

function initExportButton() {
    const exportBtn = document.getElementById("exportBtn");
    if (!exportBtn) return;

    exportBtn.addEventListener("click", () => {
        const total = hotspotsData.length;
        const high = hotspotsData.filter(h => (h.severity || "").toLowerCase() === "high").length;
        const avgConf = total > 0 ? (hotspotsData.reduce((a, b) => a + (b.confidence || 0), 0) / total).toFixed(1) : "0.0";

        let text = `METHANEGUARD AI - HOTSPOT DETECTION REPORT\n`;
        text += `Generated: ${new Date().toLocaleString()}\n`;
        text += `Total Hotspots: ${total}\n`;
        text += `High Severity: ${high}\n`;
        text += `Average Confidence: ${avgConf}%\n`;
        text += `Source: PostgreSQL Analysis Database & Sentinel-2 Random Forest\n\n`;
        text += `HOTSPOT RECORDS:\n`;
        text += `------------------------------------------------------------\n`;

        hotspotsData.forEach((h, i) => {
            text += `[${i + 1}] ${h.location_name} (${h.country || 'Global'})\n`;
            text += `    Coordinates: ${h.latitude}, ${h.longitude}\n`;
            text += `    Detected: ${h.observation_date} | Severity: ${h.severity}\n`;
            text += `    Confidence: ${h.confidence}% | Emission Rate: ${h.emission_rate}\n`;
            text += `    Satellite: ${h.satellite}\n\n`;
        });

        const blob = new Blob([text], { type: "text/plain" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `methaneguard-hotspots-${new Date().toISOString().split("T")[0]}.txt`;
        link.click();
        URL.revokeObjectURL(url);
    });
}