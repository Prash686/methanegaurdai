/* =====================================================
   METHANEVISION AI - REPORTS MODULE JAVASCRIPT
===================================================== */

import { onAuthStateChanged, signOut } from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";
import { auth } from "./firebase-config.js";

const API_BASE = "http://127.0.0.1:8000";

let reportsData = [];
let selectedReport = null;
let sourceAnalyses = [];

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

function openModal(modal) {
    modal.classList.add("show");
    document.body.classList.add("modal-open");
}

function closeModal(modal) {
    modal.classList.remove("show");
    if (!document.querySelector(".modal-backdrop.show")) {
        document.body.classList.remove("modal-open");
    }
}

document.addEventListener("DOMContentLoaded", () => {
    initAuth();
    initMobileMenu();
    initEventListeners();
    fetchReports();
    fetchAlertBadge();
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
        console.warn("Could not fetch badge count:", e);
    }
}

// =====================================================
// FETCH & RENDER REPORTS
// =====================================================

async function fetchReports() {
    try {
        const severityFilter = document.getElementById("reportSeverityFilter")?.value || "all";
        const searchVal = document.getElementById("reportSearchInput")?.value || "";

        let url = `${API_BASE}/api/reports`;
        const params = new URLSearchParams();
        if (severityFilter && severityFilter !== "all") params.append("severity", severityFilter);
        if (searchVal.trim()) params.append("search", searchVal.trim());
        if (params.toString()) url += `?${params.toString()}`;

        const res = await fetch(url);
        if (!res.ok) throw new Error("Failed to fetch reports");
        reportsData = await res.json();

        updateStats(reportsData);
        renderReports(reportsData);
    } catch (err) {
        console.error("Error loading reports:", err);
        const grid = document.getElementById("reportsGrid");
        if (grid) {
            grid.innerHTML = `
                <div class="loading-state-card" style="color: var(--red);">
                    <i class="fa-solid fa-triangle-exclamation"></i>
                    <span>Could not load reports from PostgreSQL backend.</span>
                </div>
            `;
        }
    }
}

function updateStats(reports) {
    const total = reports.length;
    const high = reports.filter(r => r.severity?.toLowerCase() === "high").length;
    let avgConf = 0;
    if (total > 0) {
        const sum = reports.reduce((acc, r) => acc + (parseFloat(r.confidence) || 0), 0);
        avgConf = (sum / total).toFixed(1);
    }

    document.getElementById("statTotalReports").textContent = total;
    document.getElementById("statHighSeverity").textContent = high;
    document.getElementById("statAvgConfidence").textContent = `${avgConf}%`;
}

function renderReports(reports) {
    const grid = document.getElementById("reportsGrid");
    if (!grid) return;

    if (reports.length === 0) {
        grid.innerHTML = `
            <div class="loading-state-card" style="grid-column: 1 / -1; padding: 40px; text-align: center;">
                <i class="fa-regular fa-folder-open" style="font-size: 36px; color: var(--text-light); margin-bottom: 12px;"></i>
                <h3 style="font-size: 16px; color: var(--text-dark);">No environmental reports found</h3>
                <p style="font-size: 13px; color: var(--text-light); margin-top: 6px;">Adjust your filters or click Generate New Report to create one.</p>
            </div>
        `;
        return;
    }

    grid.innerHTML = "";

    // Sort
    const sortVal = document.getElementById("reportSortSelect")?.value || "newest";
    let sorted = [...reports];
    if (sortVal === "confidence") {
        sorted.sort((a, b) => b.confidence - a.confidence);
    } else if (sortVal === "location") {
        sorted.sort((a, b) => a.location_name.localeCompare(b.location_name));
    }

    sorted.forEach((r) => {
        const card = document.createElement("div");
        card.className = "report-card";

        const sevClass = ["high", "medium", "low"].includes((r.severity || "").toLowerCase())
            ? r.severity.toLowerCase()
            : "medium";
        const confidence = Number(r.confidence);
        const fluxRate = Number(r.flux_rate);

        card.innerHTML = `
            <div class="report-card-top">
                <span class="report-code-badge">${escapeHtml(r.report_code)}</span>
                <span class="severity-pill ${sevClass}">${escapeHtml(r.severity || "Medium")} Severity</span>
            </div>

            <h3 class="report-card-title">${escapeHtml(r.title)}</h3>

            <div class="report-location-line">
                <i class="fa-solid fa-location-dot"></i>
                <span>${escapeHtml(r.location_name)} (${escapeHtml(r.country || "Global")})</span>
            </div>

            <div class="report-card-metrics">
                <div class="metric-cell">
                    <span>AI Model Classification</span>
                    <strong style="color: ${r.ai_prediction.includes('Anomaly') ? 'var(--red)' : 'var(--green)'};">
                        ${escapeHtml(r.ai_prediction)}
                    </strong>
                </div>
                <div class="metric-cell">
                    <span>Model Confidence</span>
                    <strong>${Number.isFinite(confidence) ? confidence.toFixed(1) : "--"}%</strong>
                </div>
                <div class="metric-cell">
                    <span>UNEP MARS Flux</span>
                    <strong>${Number.isFinite(fluxRate) && fluxRate !== 0 ? fluxRate.toLocaleString() + " kg/hr" : "N/A"}</strong>
                </div>
                <div class="metric-cell">
                    <span>Obs. Date</span>
                    <strong>${escapeHtml(r.observation_date || "--")}</strong>
                </div>
            </div>

            <p class="report-summary-snippet">${escapeHtml(r.summary || "Environmental assessment based on Sentinel-2 multispectral MSI surface reflectance.")}</p>

            <div class="report-card-actions">
                <button class="primary-btn view-btn" onclick="openReportViewModal(${r.id})">
                    <i class="fa-regular fa-eye"></i> View Report
                </button>
                <button class="table-action-btn" title="Print / PDF" onclick="printReportDirectly(${r.id})">
                    <i class="fa-solid fa-print"></i>
                </button>
                <button class="table-action-btn" title="Download JSON" onclick="downloadReportJsonDirectly(${r.id})">
                    <i class="fa-solid fa-download"></i>
                </button>
                <button class="table-action-btn delete-btn" title="Delete" onclick="deleteReportItem(${r.id})">
                    <i class="fa-solid fa-trash-can"></i>
                </button>
            </div>
        `;
        grid.appendChild(card);
    });
}

// =====================================================
// VIEW MODAL & PRINT/EXPORT
// =====================================================

window.openReportViewModal = function(id) {
    const report = reportsData.find(r => r.id === id);
    if (!report) return;
    selectedReport = report;

    document.getElementById("docCodeHeader").textContent = report.report_code;
    document.getElementById("docReportCode").textContent = report.report_code;
    document.getElementById("docCreatedAt").textContent = report.created_at ? report.created_at.split(" ")[0] : new Date().toISOString().split("T")[0];

    const sevBadge = document.getElementById("docSeverityBadge");
    sevBadge.className = `severity-pill ${(report.severity || 'medium').toLowerCase()}`;
    sevBadge.textContent = `${report.severity} Severity`;

    document.getElementById("docTitle").textContent = report.title;
    document.getElementById("docLocationText").textContent = `${report.location_name}, ${report.country || 'Global Region'}`;
    document.getElementById("docCoordsText").textContent = `${report.latitude ? report.latitude.toFixed(4) + '°' : '--'}, ${report.longitude ? report.longitude.toFixed(4) + '°' : '--'}`;

    document.getElementById("docSummaryText").textContent = report.summary;
    document.getElementById("docSatellite").textContent = report.satellite || "Sentinel-2 L2A (MSI)";
    document.getElementById("docObsDate").textContent = report.observation_date || "2026-08-29";
    document.getElementById("docTileId").textContent = report.tile_id || "Sentinel-2 Tile";
    document.getElementById("docSector").textContent = report.sector || "Oil and Gas";
    document.getElementById("docFluxRate").textContent = report.flux_rate ? `${report.flux_rate.toLocaleString()} kg/hr` : "N/A";

    document.getElementById("docAiPrediction").textContent = report.ai_prediction;
    document.getElementById("docConfidence").textContent = `${report.confidence ? report.confidence.toFixed(1) : '--'}%`;
    document.getElementById("docSpectralSummaryText").textContent = report.spectral_summary || "Multispectral analysis calculated B02, B03, B04, B08 reflectance levels, band ratios, and normalized indices (NDVI, NDWI, NDBI).";
    document.getElementById("docDisclaimerText").textContent = report.disclaimer || "Sentinel-2 is not a methane-specific sensor. Findings reflect AI model anomaly classification based on Sentinel-2 multispectral reflectance patterns correlated with UNEP MARS events.";

    document.getElementById("docHash").textContent = `MV-${report.report_code}-SHA256`;

    const reportModal = document.getElementById("viewReportModal");
    document.getElementById("printableReportContent").scrollTop = 0;
    openModal(reportModal);
};

window.printReportDirectly = function(id) {
    window.openReportViewModal(id);
    setTimeout(() => {
        window.print();
    }, 400);
};

window.downloadReportJsonDirectly = function(id) {
    const report = reportsData.find(r => r.id === id);
    if (!report) return;

    const dataStr = "data:text/json;charset=utf-8," + encodeURIComponent(JSON.stringify(report, null, 2));
    const dlAnchor = document.createElement("a");
    dlAnchor.setAttribute("href", dataStr);
    dlAnchor.setAttribute("download", `${report.report_code}_Report.json`);
    dlAnchor.click();
};

window.deleteReportItem = async function(id) {
    if (!confirm("Are you sure you want to permanently delete this report?")) return;
    try {
        const res = await fetch(`${API_BASE}/api/reports/${id}`, { method: "DELETE" });
        if (res.ok) {
            fetchReports();
        } else {
            alert("Could not delete report.");
        }
    } catch (e) {
        console.error("Delete error:", e);
    }
};

// =====================================================
// EXPORT ALL TO CSV
// =====================================================

function exportAllToCsv() {
    if (reportsData.length === 0) {
        alert("No reports available to export.");
        return;
    }

    const csvCell = value => {
        const text = String(value ?? "");
        const protectedText = /^[\s]*[=+@\-]/.test(text) ? `'${text}` : text;
        return `"${protectedText.replace(/"/g, '""')}"`;
    };
    const headers = ["Report Code", "Title", "Location", "Country", "Severity", "AI Prediction", "Confidence", "Flux Rate", "Observation Date", "Created At"];
    const rows = reportsData.map(r => [
        r.report_code,
        r.title,
        r.location_name,
        r.country,
        r.severity,
        r.ai_prediction,
        r.confidence,
        r.flux_rate,
        r.observation_date,
        r.created_at
    ].map(csvCell));

    const csvContent = [headers.map(csvCell).join(","), ...rows.map(row => row.join(","))].join("\n");
    const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.setAttribute("href", url);
    link.setAttribute("download", `MethaneVision_Reports_${new Date().toISOString().split("T")[0]}.csv`);
    link.click();
    URL.revokeObjectURL(url);
}

// =====================================================
// GENERATE REPORT MODAL
// =====================================================

async function loadSourceAnalyses(preselectedId = "") {
    try {
        const res = await fetch(`${API_BASE}/api/analysis/history`);
        if (!res.ok) return;
        sourceAnalyses = await res.json();

        const select = document.getElementById("genSourceAnalysisSelect");
        if (!select) return;

        select.innerHTML = '<option value="">-- Manual Entry / Custom Hotspot --</option>';
        sourceAnalyses.forEach(a => {
            const opt = document.createElement("option");
            opt.value = a.id;
            opt.textContent = `#${a.id} - ${a.location_name} (${a.prediction_label} - ${a.confidence}%)`;
            select.appendChild(opt);
        });

        select.value = String(preselectedId || "");
        const selected = sourceAnalyses.find(item => String(item.id) === select.value);
        if (selected) populateReportFromAnalysis(selected);
    } catch (e) {
        console.warn("Could not load analyses for report source:", e);
    }
}

function populateReportFromAnalysis(analysis) {
    document.getElementById("genTitleInput").value = `Environmental Methane Assessment - ${analysis.location_name}`;
    document.getElementById("genLocationInput").value = analysis.location_name || "";
    document.getElementById("genCountryInput").value = analysis.country || "";
    document.getElementById("genLatInput").value = analysis.latitude ?? "";
    document.getElementById("genLonInput").value = analysis.longitude ?? "";
    document.getElementById("genPredictionSelect").value = analysis.prediction === 1
        ? "Potential Methane Anomaly"
        : "Baseline / Control (No Anomaly)";
    document.getElementById("genConfidenceInput").value = analysis.confidence ?? 0;
    document.getElementById("genSeveritySelect").value = analysis.confidence >= 80 ? "High" : "Medium";
}

async function handleGenerateSubmit(e) {
    e.preventDefault();

    const submitBtn = document.getElementById("submitReportBtn");
    const orig = submitBtn.innerHTML;
    submitBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Generating...';
    submitBtn.disabled = true;

    try {
        const analysisId = document.getElementById("genSourceAnalysisSelect").value;
        const payload = {
            analysis_id: analysisId ? parseInt(analysisId) : null,
            title: document.getElementById("genTitleInput").value.trim(),
            location_name: document.getElementById("genLocationInput").value.trim(),
            country: document.getElementById("genCountryInput").value.trim(),
            latitude: parseFloat(document.getElementById("genLatInput").value) || null,
            longitude: parseFloat(document.getElementById("genLonInput").value) || null,
            ai_prediction: document.getElementById("genPredictionSelect").value,
            confidence: parseFloat(document.getElementById("genConfidenceInput").value) || 80.0,
            severity: document.getElementById("genSeveritySelect").value,
            flux_rate: parseFloat(document.getElementById("genFluxInput").value) || null,
            sector: document.getElementById("genSectorInput").value.trim() || "Oil and Gas",
            summary: document.getElementById("genSummaryInput").value.trim() || null
        };

        const res = await fetch(`${API_BASE}/api/reports/generate`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (!res.ok) throw new Error("Report creation failed");
        const data = await res.json();

        closeModal(document.getElementById("generateReportModal"));
        document.getElementById("generateReportForm").reset();

        fetchReports();
        alert(`✅ Report generated successfully!\nReport Code: ${data.report_code}`);
    } catch (err) {
        console.error("Generate error:", err);
        alert("Failed to generate report: " + err.message);
    } finally {
        submitBtn.innerHTML = orig;
        submitBtn.disabled = false;
    }
}

// Check URL Params
async function checkUrlParams() {
    const params = new URLSearchParams(window.location.search);
    const analysisId = params.get("analysis_id");
    const location = params.get("location");
    const conf = params.get("confidence");
    const pred = params.get("pred");

    if (analysisId || location || conf) {
        // Automatically open generate modal
        const modal = document.getElementById("generateReportModal");
        if (modal) openModal(modal);
        if (analysisId) await loadSourceAnalyses(analysisId);
        if (location) document.getElementById("genLocationInput").value = location;
        if (conf) document.getElementById("genConfidenceInput").value = parseFloat(conf);
        if (pred) document.getElementById("genPredictionSelect").value = pred;
    }
}

// =====================================================
// EVENT LISTENERS
// =====================================================

function initEventListeners() {
    // Search & Filter
    const searchInput = document.getElementById("reportSearchInput");
    const sevFilter = document.getElementById("reportSeverityFilter");
    const sortSelect = document.getElementById("reportSortSelect");
    const clearBtn = document.getElementById("clearReportFilters");

    if (searchInput) searchInput.addEventListener("input", fetchReports);
    if (sevFilter) sevFilter.addEventListener("change", fetchReports);
    if (sortSelect) sortSelect.addEventListener("change", () => renderReports(reportsData));
    if (clearBtn) {
        clearBtn.addEventListener("click", () => {
            if (searchInput) searchInput.value = "";
            if (sevFilter) sevFilter.value = "all";
            fetchReports();
        });
    }

    // Export All CSV
    const exportCsvBtn = document.getElementById("exportAllCsvBtn");
    if (exportCsvBtn) exportCsvBtn.addEventListener("click", exportAllToCsv);

    // Modals
    const openGenBtn = document.getElementById("openGenerateModalBtn");
    const closeGenBtn = document.getElementById("closeGenerateModalBtn");
    const genModal = document.getElementById("generateReportModal");
    const genForm = document.getElementById("generateReportForm");
    const sourceAnalysisSelect = document.getElementById("genSourceAnalysisSelect");

    if (sourceAnalysisSelect) {
        sourceAnalysisSelect.addEventListener("change", () => {
            const selected = sourceAnalyses.find(item => String(item.id) === sourceAnalysisSelect.value);
            if (selected) populateReportFromAnalysis(selected);
        });
    }

    if (openGenBtn && genModal) {
        openGenBtn.addEventListener("click", () => {
            loadSourceAnalyses();
            openModal(genModal);
        });
    }
    if (closeGenBtn && genModal) {
        closeGenBtn.addEventListener("click", () => closeModal(genModal));
    }
    if (genForm) genForm.addEventListener("submit", handleGenerateSubmit);

    // View Modal
    const viewModal = document.getElementById("viewReportModal");
    const closeViewBtn = document.getElementById("closeViewModalBtn");
    const printBtn = document.getElementById("printReportBtn");
    const jsonBtn = document.getElementById("downloadReportJsonBtn");

    if (closeViewBtn && viewModal) {
        closeViewBtn.addEventListener("click", () => closeModal(viewModal));
    }
    if (printBtn) {
        printBtn.addEventListener("click", () => window.print());
    }
    if (jsonBtn) {
        jsonBtn.addEventListener("click", () => {
            if (selectedReport) downloadReportJsonDirectly(selectedReport.id);
        });
    }

    window.addEventListener("click", (e) => {
        if (e.target === genModal) closeModal(genModal);
        if (e.target === viewModal) closeModal(viewModal);
    });
}
