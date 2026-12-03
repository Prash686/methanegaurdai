/* =====================================================
   METHANEVISION AI - ALERTS MODULE JAVASCRIPT
===================================================== */

import { onAuthStateChanged, signOut } from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";
import { auth } from "./firebase-config.js";

const API_BASE = "http://127.0.0.1:8000";

let alertsData = [];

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
    initEventListeners();
    fetchAlerts();
    checkUrlParams();
});

function initAuth() {
    onAuthStateChanged(auth, (user) => {
        if (!user) {
            window.location.href = "index.html";
            return;
        }
        const userNameElem = document.getElementById("userName");
        if (userNameElem) {
            userNameElem.textContent = user.displayName || user.email?.split("@")[0] || "Researcher";
        }
    });

    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", async () => {
            try {
                await signOut(auth);
                window.location.href = "index.html";
            } catch (err) {
                console.error("Logout error:", err);
                window.location.href = "index.html";
            }
        });
    }
}

function initMobileMenu() {
    const mobileMenu = document.getElementById("mobileMenu");
    const sidebar = document.querySelector(".sidebar");
    if (mobileMenu && sidebar) {
        mobileMenu.addEventListener("click", () => {
            sidebar.classList.toggle("mobile-open");
        });
    }
}

// =====================================================
// FETCH & RENDER ALERTS
// =====================================================

async function fetchAlerts() {
    try {
        const statusFilter = document.getElementById("alertStatusFilter")?.value || "all";
        const sevFilter = document.getElementById("alertSeverityFilter")?.value || "all";
        const readFilter = document.getElementById("alertReadFilter")?.value || "all";

        let url = `${API_BASE}/api/alerts`;
        const params = new URLSearchParams();
        if (statusFilter && statusFilter !== "all") params.append("status", statusFilter);
        if (sevFilter && sevFilter !== "all") params.append("severity", sevFilter);
        if (readFilter === "unread") params.append("is_read", "false");
        if (readFilter === "read") params.append("is_read", "true");

        if (params.toString()) url += `?${params.toString()}`;

        const res = await fetch(url);
        if (!res.ok) throw new Error("Failed to fetch alerts");
        alertsData = await res.json();

        await updateAlertStats();
        renderAlerts(alertsData);
    } catch (err) {
        console.error("Error loading alerts:", err);
        const feed = document.getElementById("alertsFeed");
        if (feed) {
            feed.innerHTML = `
                <div class="loading-state-card" style="color: var(--red);">
                    <i class="fa-solid fa-triangle-exclamation"></i>
                    <span>Could not load alerts from PostgreSQL backend.</span>
                </div>
            `;
        }
    }
}

async function updateAlertStats() {
    try {
        const res = await fetch(`${API_BASE}/api/alerts/count`);
        if (!res.ok) throw new Error("Failed to fetch alert counts");
        const data = await res.json();
        document.getElementById("statActiveAlerts").textContent = data.active ?? 0;
        document.getElementById("statInvestigatingAlerts").textContent = data.investigating ?? 0;
        document.getElementById("statResolvedAlerts").textContent = data.resolved ?? 0;
        document.getElementById("statUnreadAlerts").textContent = data.unread ?? 0;
        document.getElementById("sidebarAlertBadge").textContent = data.unread ?? data.total ?? 0;
        document.getElementById("topNotificationDot").textContent = data.unread ?? data.total ?? 0;
    } catch (e) {
        console.warn("Could not fetch alert counts:", e);
        document.getElementById("statActiveAlerts").textContent = alertsData.filter(a => a.status?.toLowerCase() === "active").length;
        document.getElementById("statInvestigatingAlerts").textContent = alertsData.filter(a => a.status?.toLowerCase() === "investigating").length;
        document.getElementById("statResolvedAlerts").textContent = alertsData.filter(a => a.status?.toLowerCase() === "resolved").length;
        document.getElementById("statUnreadAlerts").textContent = alertsData.filter(a => a.is_read === false).length;
    }
}

function renderAlerts(alerts) {
    const feed = document.getElementById("alertsFeed");
    if (!feed) return;

    const searchVal = document.getElementById("alertSearchInput")?.value.toLowerCase().trim() || "";
    let filtered = alerts;
    if (searchVal) {
        filtered = alerts.filter(a =>
            a.title?.toLowerCase().includes(searchVal) ||
            a.location_name?.toLowerCase().includes(searchVal) ||
            a.alert_code?.toLowerCase().includes(searchVal) ||
            a.country?.toLowerCase().includes(searchVal)
        );
    }

    if (filtered.length === 0) {
        feed.innerHTML = `
            <div class="loading-state-card" style="padding: 40px; text-align: center;">
                <i class="fa-regular fa-bell-slash" style="font-size: 36px; color: var(--text-light); margin-bottom: 12px;"></i>
                <h3 style="font-size: 16px; color: var(--text-dark);">No anomaly alerts match your filter criteria</h3>
                <p style="font-size: 13px; color: var(--text-light); margin-top: 6px;">Adjust your filters or dispatch a new alert.</p>
            </div>
        `;
        return;
    }

    feed.innerHTML = "";
    filtered.forEach(a => {
        const card = document.createElement("div");
        const isUnread = !a.is_read;
        card.className = `alert-feed-card ${isUnread ? 'unread' : ''}`;

        const sevClass = ["high", "medium", "low"].includes((a.severity || "").toLowerCase())
            ? a.severity.toLowerCase()
            : "medium";
        let iconName = "fa-triangle-exclamation";
        if (sevClass === "high") iconName = "fa-fire";
        else if (sevClass === "low") iconName = "fa-circle-info";

        const statusValue = ["Active", "Investigating", "Resolved"].includes(a.status) ? a.status : "Active";
        const statusClass = `status-${statusValue.toLowerCase()}`;

        card.innerHTML = `
            ${isUnread ? '<span class="alert-unread-dot" title="Unread Alert"></span>' : ''}

            <div class="alert-icon-col ${sevClass}">
                <i class="fa-solid ${iconName}"></i>
            </div>

            <div class="alert-main-col">
                <div class="alert-top-row">
                    <span class="alert-code-pill">${escapeHtml(a.alert_code)}</span>
                    <span class="severity-pill ${sevClass}">${escapeHtml(a.severity || "Medium")} Severity</span>
                    <span class="alert-date"><i class="fa-regular fa-clock"></i> ${escapeHtml(a.created_at || "Recent")}</span>

                    <select class="status-pill-select ${statusClass}" onchange="changeAlertStatus(${a.id}, this.value)">
                        <option value="Active" ${statusValue === "Active" ? "selected" : ""}>Active</option>
                        <option value="Investigating" ${statusValue === "Investigating" ? "selected" : ""}>Investigating</option>
                        <option value="Resolved" ${statusValue === "Resolved" ? "selected" : ""}>Resolved</option>
                    </select>
                </div>

                <h3 class="alert-title">${escapeHtml(a.title)}</h3>
                <p class="alert-message">${escapeHtml(a.message)}</p>

                <div class="alert-meta-bar">
                    <div class="alert-meta-item">
                        <i class="fa-solid fa-location-dot" style="color: var(--red);"></i>
                        <strong>${escapeHtml(a.location_name)}</strong> (${escapeHtml(a.country || "Global")})
                    </div>

                    ${a.latitude != null && a.longitude != null ? `
                    <div class="alert-meta-item">
                        <i class="fa-solid fa-compass"></i>
                        <span>${Number(a.latitude).toFixed(4)}°, ${Number(a.longitude).toFixed(4)}°</span>
                    </div>` : ''}

                    <div class="alert-meta-item">
                        <i class="fa-solid fa-shield-halved" style="color: var(--blue);"></i>
                        <span>Model Confidence: <strong>${Number.isFinite(Number(a.confidence)) ? Number(a.confidence).toFixed(1) + "%" : "--"}</strong></span>
                    </div>
                </div>
            </div>

            <div class="alert-actions-col">
                <button class="action-btn-small investigate" title="Investigate in Analysis Module" onclick="investigateAlert('${encodeURIComponent(a.location_name)}')">
                    <i class="fa-solid fa-chart-column"></i> Analyze
                </button>
                <button class="action-btn-small" title="Generate Audit Report" onclick="generateReportFromAlert('${encodeURIComponent(a.location_name)}', ${a.confidence || 84})">
                    <i class="fa-regular fa-file-lines"></i> Report
                </button>
                <button class="action-btn-small" title="Toggle Read Status" onclick="toggleAlertRead(${a.id}, ${!a.is_read})">
                    <i class="fa-regular ${a.is_read ? 'fa-envelope' : 'fa-envelope-open'}"></i> ${a.is_read ? 'Unread' : 'Read'}
                </button>
                <button class="action-btn-small delete-action" title="Delete Alert" onclick="deleteAlertItem(${a.id})">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            </div>
        `;

        feed.appendChild(card);
    });
}

// =====================================================
// ALERT ACTIONS: STATUS, READ, DELETE
// =====================================================

window.changeAlertStatus = async function(id, newStatus) {
    try {
        const res = await fetch(`${API_BASE}/api/alerts/${id}/status`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: newStatus })
        });
        if (res.ok) {
            fetchAlerts();
        } else {
            alert("Could not update alert status.");
        }
    } catch (e) {
        console.error("Status update error:", e);
    }
};

window.toggleAlertRead = async function(id, isRead) {
    try {
        const res = await fetch(`${API_BASE}/api/alerts/${id}/read`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_read: isRead })
        });
        if (res.ok) {
            fetchAlerts();
        }
    } catch (e) {
        console.error("Read toggle error:", e);
    }
};

window.deleteAlertItem = async function(id) {
    if (!confirm("Are you sure you want to dismiss and delete this alert?")) return;
    try {
        const res = await fetch(`${API_BASE}/api/alerts/${id}`, { method: "DELETE" });
        if (res.ok) {
            fetchAlerts();
        }
    } catch (e) {
        console.error("Delete error:", e);
    }
};

window.investigateAlert = function(location) {
    window.location.href = `analysis.html?location=${location}`;
};

window.generateReportFromAlert = function(location, conf) {
    window.location.href = `reports.html?location=${location}&confidence=${conf}&pred=Potential%20Methane%20Anomaly`;
};

async function markAllAlertsRead() {
    try {
        const res = await fetch(`${API_BASE}/api/alerts/mark-all-read`, { method: "POST" });
        if (res.ok) {
            fetchAlerts();
        }
    } catch (e) {
        console.error("Mark all read error:", e);
    }
}

// =====================================================
// CREATE MANUAL ALERT MODAL
// =====================================================

async function handleCreateAlertSubmit(e) {
    e.preventDefault();

    const submitBtn = document.getElementById("submitAlertBtn");
    const orig = submitBtn.innerHTML;
    submitBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Dispatching...';
    submitBtn.disabled = true;

    try {
        const payload = {
            title: document.getElementById("altTitleInput").value.trim(),
            location_name: document.getElementById("altLocationInput").value.trim(),
            country: document.getElementById("altCountryInput").value.trim() || "Global AOI",
            latitude: parseFloat(document.getElementById("altLatInput").value) || null,
            longitude: parseFloat(document.getElementById("altLonInput").value) || null,
            severity: document.getElementById("altSeveritySelect").value,
            status: document.getElementById("altStatusSelect").value,
            confidence: parseFloat(document.getElementById("altConfidenceInput").value) || 84.0,
            message: document.getElementById("altMessageInput").value.trim()
        };

        const res = await fetch(`${API_BASE}/api/alerts`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (!res.ok) throw new Error("Alert creation failed");
        const data = await res.json();

        document.getElementById("createAlertModal").classList.remove("show");
        document.getElementById("createAlertForm").reset();

        fetchAlerts();
        alert(`✅ Alert dispatched!\nAlert Code: ${data.alert_code}`);
    } catch (err) {
        console.error("Create alert error:", err);
        alert("Failed to create alert: " + err.message);
    } finally {
        submitBtn.innerHTML = orig;
        submitBtn.disabled = false;
    }
}

function checkUrlParams() {
    const params = new URLSearchParams(window.location.search);
    const create = params.get("create");
    const location = params.get("location");
    const conf = params.get("conf");

    if (create === "1") {
        const modal = document.getElementById("createAlertModal");
        if (modal) modal.classList.add("show");
        if (location) {
            document.getElementById("altLocationInput").value = location;
            document.getElementById("altTitleInput").value = `Potential Methane Anomaly Flag - ${location}`;
        }
        if (conf) document.getElementById("altConfidenceInput").value = parseFloat(conf);
    }
}

// =====================================================
// EVENT LISTENERS
// =====================================================

function initEventListeners() {
    const searchInput = document.getElementById("alertSearchInput");
    const statusFilter = document.getElementById("alertStatusFilter");
    const sevFilter = document.getElementById("alertSeverityFilter");
    const readFilter = document.getElementById("alertReadFilter");
    const clearBtn = document.getElementById("clearAlertFilters");

    if (searchInput) searchInput.addEventListener("input", () => renderAlerts(alertsData));
    if (statusFilter) statusFilter.addEventListener("change", fetchAlerts);
    if (sevFilter) sevFilter.addEventListener("change", fetchAlerts);
    if (readFilter) readFilter.addEventListener("change", fetchAlerts);
    if (clearBtn) {
        clearBtn.addEventListener("click", () => {
            if (searchInput) searchInput.value = "";
            if (statusFilter) statusFilter.value = "all";
            if (sevFilter) sevFilter.value = "all";
            if (readFilter) readFilter.value = "all";
            fetchAlerts();
        });
    }

    const markAllBtn = document.getElementById("markAllReadBtn");
    if (markAllBtn) markAllBtn.addEventListener("click", markAllAlertsRead);

    // Modal
    const openCreateBtn = document.getElementById("openCreateAlertModalBtn");
    const closeCreateBtn = document.getElementById("closeCreateModalBtn");
    const createModal = document.getElementById("createAlertModal");
    const createForm = document.getElementById("createAlertForm");

    if (openCreateBtn && createModal) {
        openCreateBtn.addEventListener("click", () => createModal.classList.add("show"));
    }
    if (closeCreateBtn && createModal) {
        closeCreateBtn.addEventListener("click", () => createModal.classList.remove("show"));
    }
    if (createForm) createForm.addEventListener("submit", handleCreateAlertSubmit);

    window.addEventListener("click", (e) => {
        if (e.target === createModal) createModal.classList.remove("show");
    });
}
