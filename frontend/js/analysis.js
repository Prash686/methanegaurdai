/* =====================================================
   METHANEVISION AI - ANALYSIS MODULE JAVASCRIPT
   Satellite Observation & Random Forest Classification
===================================================== */

import { onAuthStateChanged, signOut } from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";
import { auth } from "./firebase-config.js";

const API_BASE = "http://127.0.0.1:8000";

let currentUser = null;
let currentPredictionData = null;
let currentAnalysisSaved = false;
let selectedScene = null;
let selectedSceneContext = null;
let bandsChartInstance = null;
let indicesChartInstance = null;
const SCENE_AOI_HALF_EXTENT = 0.01;

function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[character]);
}

// =====================================================
// AUTHENTICATION & INITIALIZATION
// =====================================================

document.addEventListener("DOMContentLoaded", () => {
    initAuth();
    initMobileMenu();
    initTabs();
    initSliders();
    initEventListeners();
    initCharts();
    initMiningAreaControls();
    loadLinkedAnalysis();
    fetchModelInfo();
    fetchAnalysisHistory();
    fetchAlertBadge();
});

function initAuth() {
    onAuthStateChanged(auth, (user) => {
        if (!user) {
            window.location.href = "index.html";
            return;
        }
        currentUser = user;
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
// DYNAMIC SIDEBAR ALERT BADGE
// =====================================================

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
        console.warn("Could not fetch alert badge count:", e);
    }
}

// =====================================================
// TABS & SLIDERS
// =====================================================

function initTabs() {
    const tabBtns = document.querySelectorAll(".tab-btn");
    tabBtns.forEach(btn => {
        btn.addEventListener("click", () => {
            tabBtns.forEach(b => b.classList.remove("active"));
            document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));

            btn.classList.add("active");
            const targetPane = document.getElementById(btn.dataset.tab);
            if (targetPane) targetPane.classList.add("active");
        });
    });

    // Patch type radio cards
    const radioCards = document.querySelectorAll(".radio-card");
    radioCards.forEach(card => {
        card.addEventListener("click", () => {
            radioCards.forEach(c => c.classList.remove("active"));
            card.classList.add("active");
            const radio = card.querySelector("input[type='radio']");
            if (radio) radio.checked = true;
        });
    });
}

function initSliders() {
    const b02 = document.getElementById("b02Slider");
    const b03 = document.getElementById("b03Slider");
    const b04 = document.getElementById("b04Slider");
    const b08 = document.getElementById("b08Slider");

    const updateSliderVals = () => {
        const v2 = parseFloat(b02.value);
        const v3 = parseFloat(b03.value);
        const v4 = parseFloat(b04.value);
        const v8 = parseFloat(b08.value);

        document.getElementById("b02Val").textContent = v2;
        document.getElementById("b03Val").textContent = v3;
        document.getElementById("b04Val").textContent = v4;
        document.getElementById("b08Val").textContent = v8;

        // Recalculate preview indices
        const ndvi = (v8 - v4) / (v8 + v4 || 1);
        const ndwi = (v3 - v8) / (v3 + v8 || 1);
        const r84 = v8 / (v4 || 1);
        const r43 = v4 / (v3 || 1);

        document.getElementById("previewNdvi").textContent = (ndvi >= 0 ? "+" : "") + ndvi.toFixed(3);
        document.getElementById("previewNdwi").textContent = (ndwi >= 0 ? "+" : "") + ndwi.toFixed(3);

        updateChartsPreview({
            B02_mean: v2,
            B03_mean: v3,
            B04_mean: v4,
            B08_mean: v8,
            NDVI: ndvi,
            NDWI: ndwi,
            B08_B04_ratio: r84,
            B04_B03_ratio: r43
        });
    };

    [b02, b03, b04, b08].forEach(slider => {
        if (slider) slider.addEventListener("input", updateSliderVals);
    });

    document.querySelectorAll("[data-preset]").forEach(button => {
        button.addEventListener("click", () => {
            const presets = {
                vegetation: [600, 1100, 550, 2800],
                soil: [1400, 1600, 1800, 2200],
                water: [800, 650, 500, 500],
                reset: [1050, 1020, 1040, 1180]
            };
            const values = presets[button.dataset.preset];
            if (!values) return;
            [b02, b03, b04, b08].forEach((slider, index) => {
                slider.value = values[index];
            });
            updateSliderVals();
        });
    });

    updateSliderVals();
}

// =====================================================
// MINING AREA AND LIVE SCENE SEARCH
// =====================================================

function initMiningAreaControls() {
    const today = new Date();
    const start = new Date(today);
    start.setDate(start.getDate() - 30);
    document.getElementById("sceneEndDate").value = formatDateInput(today);
    document.getElementById("sceneStartDate").value = formatDateInput(start);

    const params = new URLSearchParams(window.location.search);
    const location = params.get("location");
    if (location) document.getElementById("miningAreaSearch").value = location;

    const searchButton = document.getElementById("searchScenesBtn");
    searchButton.addEventListener("click", searchLatestScene);

    ["miningAreaSearch", "miningCountry", "miningType", "miningLatitude", "miningLongitude",
        "sceneStartDate", "sceneEndDate", "maxCloudCover"].forEach(id => {
        document.getElementById(id).addEventListener("input", clearSelectedScene);
        document.getElementById(id).addEventListener("change", clearSelectedScene);
    });
}

async function loadLinkedAnalysis() {
    const analysisId = new URLSearchParams(window.location.search).get("analysis_id");
    if (!analysisId) return;

    try {
        const response = await fetch(`${API_BASE}/api/analysis/${encodeURIComponent(analysisId)}`);
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Could not load the saved analysis.");
        currentPredictionData = result;
        currentAnalysisSaved = true;
        displayPredictionResults(result);
        if (result.features) updateChartsWithPrediction(result.features);
        const saveButton = document.getElementById("saveAnalysisBtn");
        saveButton.disabled = true;
        saveButton.querySelector("span").textContent = "Saved to History";
        document.getElementById("generateReportFromAnalysisBtn").disabled = false;
        document.getElementById("triggerAlertFromAnalysisBtn").disabled = false;
    } catch (error) {
        document.getElementById("sceneSearchStatus").textContent = error.message;
    }
}

function formatDateInput(date) {
    const offset = date.getTimezoneOffset();
    return new Date(date.getTime() - offset * 60000).toISOString().slice(0, 10);
}

function getAreaContext() {
    const name = document.getElementById("miningAreaSearch").value.trim();
    const country = document.getElementById("miningCountry").value.trim();
    const type = document.getElementById("miningType").value;
    const latitudeInput = document.getElementById("miningLatitude").value.trim();
    const longitudeInput = document.getElementById("miningLongitude").value.trim();
    const latitude = Number(latitudeInput);
    const longitude = Number(longitudeInput);

    if (!name || !country || !type) {
        throw new Error("Enter the mining area name, country, and mining type.");
    }
    if (!latitudeInput || !Number.isFinite(latitude) || latitude < -90 || latitude > 90) {
        throw new Error("Enter a valid latitude between -90 and 90.");
    }
    if (!longitudeInput || !Number.isFinite(longitude) || longitude < -180 || longitude > 180) {
        throw new Error("Enter a valid longitude between -180 and 180.");
    }

    return { name, country, type, latitude, longitude };
}

function buildSceneSearchContext() {
    const area = getAreaContext();
    const startDate = document.getElementById("sceneStartDate").value;
    const endDate = document.getElementById("sceneEndDate").value;
    const cloudCoverInput = document.getElementById("maxCloudCover").value.trim();
    const maxCloudCover = Number(cloudCoverInput);

    if (!startDate || !endDate || startDate > endDate) {
        throw new Error("Choose a valid observation date range.");
    }
    if (!cloudCoverInput || !Number.isFinite(maxCloudCover) || maxCloudCover < 0 || maxCloudCover > 100) {
        throw new Error("Maximum cloud coverage must be between 0 and 100 percent.");
    }

    const { latitude, longitude } = area;
    return {
        area,
        startDate,
        endDate,
        maxCloudCover,
        bbox: [
            Math.max(-180, longitude - SCENE_AOI_HALF_EXTENT),
            Math.max(-90, latitude - SCENE_AOI_HALF_EXTENT),
            Math.min(180, longitude + SCENE_AOI_HALF_EXTENT),
            Math.min(90, latitude + SCENE_AOI_HALF_EXTENT)
        ]
    };
}

function clearSelectedScene() {
    selectedScene = null;
    selectedSceneContext = null;
    document.getElementById("metaSatellite").textContent = "Not searched";
    document.getElementById("metaSceneId").textContent = "--";
    document.getElementById("metaDate").textContent = "--";
    document.getElementById("metaCloudCover").textContent = "--";
    document.getElementById("metaTile").textContent = "--";
    document.getElementById("sceneSearchStatus").textContent =
        "Search Copernicus again after changing the mining area or filters.";
}

function setSceneMetadata(scene) {
    const properties = scene.properties || {};
    const sceneId = scene.scene_id || "";
    const platform = String(properties.platform || "").toLowerCase();
    const platformMatch = platform.match(/sentinel[-_ ]?2[a-b]/) || sceneId.match(/S2[AB]/i);
    const satellite = platformMatch
        ? `Sentinel-2${platformMatch[0].slice(-1).toUpperCase()}`
        : "Not reported";
    const tile = properties["s2:mgrs_tile"] || "--";

    document.getElementById("metaSatellite").textContent = satellite;
    document.getElementById("metaSceneId").textContent = sceneId || "--";
    document.getElementById("metaDate").textContent = scene.datetime
        ? new Date(scene.datetime).toLocaleString()
        : "--";
    const cloudCover = scene.cloud_cover;
    document.getElementById("metaCloudCover").textContent =
        cloudCover !== null && cloudCover !== undefined && Number.isFinite(Number(cloudCover))
            ? `${Number(cloudCover).toFixed(1)}%`
            : "--";
    document.getElementById("metaTile").textContent = tile;
    document.getElementById("metaProcessingLevel").textContent =
        scene.collection === "sentinel-2-l2a" ? "Level-2A" : "Not reported";
    document.getElementById("metaDataSource").textContent = "Copernicus Data Space";
}

async function searchLatestScene() {
    const button = document.getElementById("searchScenesBtn");
    const status = document.getElementById("sceneSearchStatus");
    const originalHtml = button.innerHTML;

    try {
        const context = buildSceneSearchContext();
        button.disabled = true;
        button.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Searching...';
        status.textContent = "Searching Copernicus Data Space for Sentinel-2 Level-2A scenes...";

        const response = await fetch(`${API_BASE}/api/copernicus/sentinel2/search`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                bbox: context.bbox,
                start_date: context.startDate,
                end_date: context.endDate,
                max_cloud_cover: context.maxCloudCover
            })
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Scene search failed.");

        selectedScene = result.latest_scene || result.scenes?.[0] || null;
        selectedSceneContext = context;
        if (!selectedScene) {
            status.textContent = "No Sentinel-2 scenes match this area, date range, and cloud filter.";
            clearSceneMetadata();
            return;
        }

        setSceneMetadata(selectedScene);
        status.textContent = `Latest suitable scene found${result.number_of_scenes > 1 ? ` · ${result.number_of_scenes} scenes match` : ""}.`;
    } catch (error) {
        selectedScene = null;
        selectedSceneContext = null;
        clearSceneMetadata();
        status.textContent = error.message;
    } finally {
        button.innerHTML = originalHtml;
        button.disabled = false;
    }
}

function clearSceneMetadata() {
    document.getElementById("metaSatellite").textContent = "Not available";
    document.getElementById("metaSceneId").textContent = "--";
    document.getElementById("metaDate").textContent = "--";
    document.getElementById("metaCloudCover").textContent = "--";
    document.getElementById("metaTile").textContent = "--";
}

// =====================================================
// RUN PREDICTION
// =====================================================

async function runPrediction() {
    const runBtn = document.getElementById("runPredictionBtn");
    const originalText = runBtn.innerHTML;
    runBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> <span>Running anomaly screening...</span>';
    runBtn.disabled = true;

    try {
        const activeTab = document.querySelector(".tab-btn.active")?.dataset.tab;
        const patchType = document.querySelector("input[name='patchType']:checked")?.value || "plume";
        let data;

        if (activeTab === "observation-tab") {
            const area = getAreaContext();
            if (!selectedScene || !selectedSceneContext) {
                throw new Error("Search for a suitable Copernicus scene before running screening.");
            }
            const sceneDate = String(selectedScene.datetime || "").slice(0, 10);
            if (!sceneDate) throw new Error("The selected scene has no acquisition date.");

            const downloadResponse = await fetch(`${API_BASE}/api/copernicus/sentinel2/download`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    bbox: selectedSceneContext.bbox,
                    start_date: sceneDate,
                    end_date: sceneDate,
                    max_cloud_cover: selectedSceneContext.maxCloudCover,
                    scene_id: selectedScene.scene_id,
                    width: 512,
                    height: 512
                })
            });
            const downloadResult = await downloadResponse.json();
            if (!downloadResponse.ok) {
                throw new Error(downloadResult.detail || "Could not download the selected satellite scene.");
            }
            if (!downloadResult.download_url || downloadResult.scene_id !== selectedScene.scene_id) {
                throw new Error("The downloaded raster does not match the selected scene.");
            }

            const filename = decodeURIComponent(downloadResult.download_url.split("/").pop());
            const analysisResponse = await fetch(`${API_BASE}/api/copernicus/sentinel2/analyze`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    filename,
                    location_name: area.name,
                    country: area.country,
                    latitude: area.latitude,
                    longitude: area.longitude,
                    scene_id: selectedScene.scene_id,
                    satellite: document.getElementById("metaSatellite").textContent,
                    tile_id: selectedScene.properties?.["s2:mgrs_tile"] || null,
                    observation_date: downloadResult.acquisition_datetime,
                    create_alert: false
                })
            });
            const analysisResult = await analysisResponse.json();
            if (!analysisResponse.ok) {
                throw new Error(analysisResult.detail || "Raster feature extraction or screening failed.");
            }

            data = {
                ...analysisResult,
                location_name: area.name,
                country: area.country,
                latitude: area.latitude,
                longitude: area.longitude,
                tile_id: selectedScene.properties?.["s2:mgrs_tile"] || null,
                observation_date: downloadResult.acquisition_datetime,
                satellite: document.getElementById("metaSatellite").textContent,
                sample_id: null,
                patch_type: patchType
            };
            currentAnalysisSaved = true;
        } else {
            const b02 = parseFloat(document.getElementById("b02Slider").value);
            const b03 = parseFloat(document.getElementById("b03Slider").value);
            const b04 = parseFloat(document.getElementById("b04Slider").value);
            const b08 = parseFloat(document.getElementById("b08Slider").value);
            if (![b02, b03, b04, b08].every(Number.isFinite)) {
                throw new Error("Set a valid value for each manual band input.");
            }

            const response = await fetch(`${API_BASE}/api/analysis/predict`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                bands: {
                    B02_mean: b02,
                    B03_mean: b03,
                    B04_mean: b04,
                    B08_mean: b08
                },
                    location_name: "Illustrative manual test inputs"
                })
            });
            const prediction = await response.json();
            if (!response.ok) {
                throw new Error(prediction.detail || "Manual-input model screening failed.");
            };

            data = {
                ...prediction,
                manual_input: true,
                location_name: "Illustrative manual test inputs",
                country: null,
                latitude: null,
                longitude: null,
                tile_id: null,
                observation_date: null,
                patch_type: patchType
            };
            currentAnalysisSaved = false;
        }

        currentPredictionData = data;
        displayPredictionResults(data);
        updateChartsWithPrediction(data.features);

        const isManual = Boolean(data.manual_input);
        const saveButton = document.getElementById("saveAnalysisBtn");
        saveButton.disabled = isManual || currentAnalysisSaved;
        saveButton.querySelector("span").textContent = currentAnalysisSaved ? "Saved to History" : "Save to History";
        document.getElementById("generateReportFromAnalysisBtn").disabled = isManual;
        document.getElementById("triggerAlertFromAnalysisBtn").disabled = isManual;
        const viewHotspotBtn = document.getElementById("viewHotspotFromAnalysisBtn");
        viewHotspotBtn.hidden = isManual || data.prediction !== 1;
        viewHotspotBtn.disabled = isManual || data.prediction !== 1;
        if (!isManual) fetchAnalysisHistory();

    } catch (err) {
        console.error("Prediction error:", err);
        document.getElementById("sceneSearchStatus").textContent = err.message;
        alert("Anomaly screening failed: " + err.message);
    } finally {
        runBtn.innerHTML = originalText;
        runBtn.disabled = false;
    }
}

function displayPredictionResults(data) {
    const isAnomaly = data.prediction === 1;

    // Header status
    const statusWrap = document.querySelector(".result-header-status");
    const resultIcon = document.getElementById("resultIcon");
    const resultTitle = document.getElementById("resultTitle");
    const resultSubtitle = document.getElementById("resultSubtitle");
    const resultCat = document.getElementById("resultCategory");

    statusWrap.classList.remove("anomaly", "baseline");
    if (isAnomaly) {
        statusWrap.classList.add("anomaly");
        resultIcon.className = "fa-solid fa-triangle-exclamation";
        resultCat.textContent = data.manual_input ? "ILLUSTRATIVE MANUAL INPUT" : "AI MULTISPECTRAL SCREENING";
        resultTitle.textContent = "Potential Methane Anomaly";
        resultTitle.style.color = "#dc2626";
        resultSubtitle.textContent = data.manual_input
            ? `Illustrative manual-input model output (${data.confidence}% confidence); this is not a satellite observation.`
            : `The model identified a multispectral pattern for further investigation (${data.confidence}% confidence).`;
    } else {
        statusWrap.classList.add("baseline");
        resultIcon.className = "fa-solid fa-circle-check";
        resultCat.textContent = data.manual_input ? "ILLUSTRATIVE MANUAL INPUT" : "AI MULTISPECTRAL SCREENING";
        resultTitle.textContent = "Baseline / Control (No Anomaly)";
        resultTitle.style.color = "#15803d";
        resultSubtitle.textContent = data.manual_input
            ? `Illustrative manual-input model output (${data.confidence}% confidence); this is not a satellite observation.`
            : `The model classified the multispectral pattern as baseline (${data.confidence}% confidence).`;
    }

    // Probability meters
    document.getElementById("anomalyProbText").textContent = `${data.anomaly_probability}%`;
    document.getElementById("anomalyProbFill").style.width = `${data.anomaly_probability}%`;

    document.getElementById("baselineProbText").textContent = `${data.baseline_probability}%`;
    document.getElementById("baselineProbFill").style.width = `${data.baseline_probability}%`;

    document.getElementById("confidenceScoreText").textContent = `${data.confidence}%`;
    document.getElementById("anomalyStatusText").textContent = isAnomaly ? "Potential Hotspot" : "Normal Baseline";

    // Top KPI card
    document.getElementById("currentProbabilityDisplay").textContent = `${data.anomaly_probability}%`;
    const predBadge = document.getElementById("currentPredictionBadge");
    predBadge.className = isAnomaly ? "badge badge-anomaly" : "badge badge-baseline";
    predBadge.textContent = isAnomaly ? "Potential Anomaly" : "Baseline";

    // Timestamp
    document.getElementById("predictionTimestamp").textContent = new Date().toLocaleTimeString();

    // Disclaimer
    document.getElementById("scientificDisclaimerText").textContent =
        "Sentinel-2 is not a methane-specific sensor. Results represent AI-based screening of multispectral patterns associated with potential methane-related anomalies and require independent validation.";

    const viewHotspotBtn = document.getElementById("viewHotspotFromAnalysisBtn");
    if (viewHotspotBtn) {
        viewHotspotBtn.hidden = !isAnomaly;
        viewHotspotBtn.disabled = !isAnomaly;
    }
}

// =====================================================
// SAVE ANALYSIS TO POSTGRESQL HISTORY
// =====================================================

async function saveCurrentAnalysis() {
    if (!currentPredictionData) return false;
    if (currentPredictionData.manual_input) return false;
    if (currentAnalysisSaved) return true;

    const btn = document.getElementById("saveAnalysisBtn");
    const orig = btn.innerHTML;
    btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Saving...';
    btn.disabled = true;

    try {
        const payload = {
            sample_id: currentPredictionData.sample_id,
            location_name: currentPredictionData.location_name,
            country: currentPredictionData.country,
            latitude: currentPredictionData.latitude || 0.0,
            longitude: currentPredictionData.longitude || 0.0,
            satellite: "Sentinel-2 L2A",
            tile_id: currentPredictionData.tile_id,
            observation_date: currentPredictionData.observation_date,
            prediction: currentPredictionData.prediction,
            prediction_label: currentPredictionData.prediction_label,
            confidence: currentPredictionData.confidence,
            anomaly_probability: currentPredictionData.anomaly_probability,
            baseline_probability: currentPredictionData.baseline_probability,
            features: currentPredictionData.features,
            notes: "Automated analysis run via MethaneVision AI console.",
            create_alert: true
        };

        const res = await fetch(`${API_BASE}/api/analysis/save`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });

        if (!res.ok) throw new Error("Failed to save analysis");
        const data = await res.json();
        currentAnalysisSaved = true;

        alert("✅ Analysis successfully recorded in PostgreSQL database!" + (data.alert_created ? `\nAlert triggered: ${data.alert_created}` : ''));
        fetchAnalysisHistory();
        fetchAlertBadge();
        return true;
    } catch (err) {
        console.error("Save error:", err);
        alert("Failed to save: " + err.message);
        return false;
    } finally {
        btn.innerHTML = orig;
        btn.disabled = false;
    }
}

// =====================================================
// FETCH HISTORY
// =====================================================

async function fetchAnalysisHistory() {
    try {
        const res = await fetch(`${API_BASE}/api/analysis/history`);
        if (!res.ok) throw new Error("Failed to load history");
        const history = await res.json();

        const tbody = document.getElementById("historyTableBody");
        if (!tbody) return;

        if (history.length === 0) {
            tbody.innerHTML = '<tr><td colspan="8" class="text-center" style="padding: 24px;">No historical analyses recorded yet.</td></tr>';
            return;
        }

        tbody.innerHTML = "";
        history.forEach(item => {
            const tr = document.createElement("tr");
            const isAnomaly = item.prediction === 1;
            const badgeClass = isAnomaly ? "badge badge-anomaly" : "badge badge-baseline";

            tr.innerHTML = `
                <td><strong>#${item.id}</strong></td>
                    <td>${escapeHtml(item.created_at || "--")}</td>
                <td>
                    <strong>${escapeHtml(item.location_name)}</strong><br>
                    <small style="color: var(--text-light);">${escapeHtml(item.country || "Global")}</small>
                </td>
                <td><span class="tag-pill">${escapeHtml(item.satellite)}</span></td>
                <td><span class="${badgeClass}">${escapeHtml(item.prediction_label)}</span></td>
                <td><strong>${Number(item.confidence).toFixed(1)}%</strong></td>
                <td>${Number(item.anomaly_probability).toFixed(1)}%</td>
                <td>
                    <button class="table-action-btn" title="Generate Report" onclick="window.location.href='reports.html?analysis_id=${item.id}'">
                        <i class="fa-regular fa-file-lines"></i>
                    </button>
                    <button class="table-action-btn delete-btn" title="Delete" onclick="deleteAnalysisHistoryItem(${item.id})">
                        <i class="fa-solid fa-trash-can"></i>
                    </button>
                </td>
            `;
            tbody.appendChild(tr);
        });
    } catch (err) {
        console.error("History fetch error:", err);
    }
}

window.deleteAnalysisHistoryItem = async function(id) {
    if (!confirm(`Are you sure you want to remove analysis record #${id}?`)) return;
    try {
        const res = await fetch(`${API_BASE}/api/analysis/${id}`, { method: "DELETE" });
        if (res.ok) {
            fetchAnalysisHistory();
        } else {
            alert("Could not delete record.");
        }
    } catch (err) {
        console.error("Delete error:", err);
    }
};

// =====================================================
// CHARTS & TELEMETRY
// =====================================================

function initCharts() {
    const ctxBands = document.getElementById("spectralBandsChart")?.getContext("2d");
    const ctxIndices = document.getElementById("spectralIndicesChart")?.getContext("2d");

    if (ctxBands) {
        bandsChartInstance = new Chart(ctxBands, {
            type: "bar",
            data: {
                labels: ["B02 (Blue)", "B03 (Green)", "B04 (Red)", "B08 (NIR)"],
                datasets: [
                    {
                        label: "Illustrative Manual Inputs",
                        data: [1050, 1020, 1040, 1180],
                        backgroundColor: "#1687f5",
                        borderRadius: 6
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    title: { display: true, text: "Sentinel-2 Surface Reflectance (DN)", font: { size: 12 } }
                },
                scales: {
                    y: { beginAtZero: false, min: 800 }
                }
            }
        });
    }

    if (ctxIndices) {
        indicesChartInstance = new Chart(ctxIndices, {
            type: "bar",
            data: {
                labels: ["NDVI", "NDWI", "B08/B04", "B04/B03"],
                datasets: [
                    {
                        label: "Computed Ratio / Index",
                        data: [0.063, -0.072, 1.135, 1.020],
                        backgroundColor: "#10a875",
                        borderRadius: 6
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    title: { display: true, text: "Spectral Ratios & Normalized Indices", font: { size: 12 } }
                }
            }
        });
    }
}

function updateChartsWithPrediction(features) {
    if (!features) return;

    if (bandsChartInstance) {
        bandsChartInstance.data.datasets[0].data = [
            features.B02_mean ?? null,
            features.B03_mean ?? null,
            features.B04_mean ?? null,
            features.B08_mean ?? null
        ];
        bandsChartInstance.update();
    }

    if (indicesChartInstance) {
        indicesChartInstance.data.datasets[0].data = [
            features.NDVI || 0,
            features.NDWI || 0,
            features.B08_B04_ratio || 1,
            features.B04_B03_ratio || 1
        ];
        indicesChartInstance.update();
    }
}

function updateChartsPreview(preview) {
    if (bandsChartInstance) {
        bandsChartInstance.data.datasets[0].data = [
            preview.B02_mean,
            preview.B03_mean,
            preview.B04_mean,
            preview.B08_mean
        ];
        bandsChartInstance.update();
    }
    if (indicesChartInstance) {
        indicesChartInstance.data.datasets[0].data = [
            preview.NDVI,
            preview.NDWI,
            preview.B08_B04_ratio,
            preview.B04_B03_ratio
        ];
        indicesChartInstance.update();
    }
}

// =====================================================
// MODEL SPECS MODAL & TRANSPARENCY
// =====================================================

async function fetchModelInfo() {
    try {
        const res = await fetch(`${API_BASE}/api/analysis/model-info`);
        if (!res.ok) return;
        const info = await res.json();

        // Update Stat Cards
        const statTrees = document.getElementById("statTrees");
        if (statTrees && info.n_estimators) {
            statTrees.innerHTML = `${info.n_estimators} <small>Trees</small>`;
        }

        const statDatasetSummary = document.getElementById("statDatasetSummary");
        if (statDatasetSummary && info.dataset_summary) {
            const count = info.dataset_summary.total_samples || info.dataset_summary.total_patches || 1000;
            statDatasetSummary.textContent = `${info.dataset_summary.dataset || 'MARS-S2L'} (${count} Samples)`;
        }

        const statFeatures = document.getElementById("statFeatures");
        if (statFeatures && info.features_count) {
            statFeatures.innerHTML = `${info.features_count} <small>Features</small>`;
        }

        const statAccuracy = document.getElementById("statAccuracy");
        if (statAccuracy && info.test_results?.accuracy) {
            statAccuracy.textContent = `${Number(info.test_results.accuracy).toFixed(2)}%`;
        }

        const statPrecisionF1 = document.getElementById("statPrecisionF1");
        if (statPrecisionF1 && info.test_results) {
            const p = Number(info.test_results.precision || 0).toFixed(2);
            const f1 = Number(info.test_results.f1 || 0).toFixed(2);
            statPrecisionF1.textContent = `Precision: ${p}% | F1: ${f1}%`;
        }

        const featuresSectionTitle = document.getElementById("featuresSectionTitle");
        if (featuresSectionTitle && info.features_count) {
            featuresSectionTitle.textContent = `${info.features_count}-Feature Reflectance & Spectral Indices`;
        }

        // Update Model Specs Modal
        const modalAlgorithm = document.getElementById("modalAlgorithm");
        if (modalAlgorithm) {
            modalAlgorithm.textContent = `${info.model_name || 'Random Forest'} (${info.model_version || 'mars_s2l'})`;
        }

        const modalTrees = document.getElementById("modalTrees");
        if (modalTrees) {
            modalTrees.textContent = `${info.n_estimators || 300} Trees (class_weight='${info.class_weight || 'balanced'}')`;
        }

        const modalDataset = document.getElementById("modalDataset");
        if (modalDataset && info.dataset_summary) {
            const ds = info.dataset_summary;
            const count = ds.total_samples || ds.total_patches || 1000;
            modalDataset.textContent = `${ds.dataset || 'UNEP-IMEO/MARS-S2L'} (${count} Samples: ${ds.positive_samples || 500} Plume, ${ds.control_samples || 500} Control)`;
        }

        const modalSplit = document.getElementById("modalSplit");
        if (modalSplit && info.dataset_summary?.split_strategy) {
            modalSplit.textContent = info.dataset_summary.split_strategy;
        }

        const modalAccuracy = document.getElementById("modalAccuracy");
        if (modalAccuracy && info.test_results?.accuracy) {
            modalAccuracy.textContent = `${Number(info.test_results.accuracy).toFixed(2)}%`;
        }

        const modalPrecisionRecall = document.getElementById("modalPrecisionRecall");
        if (modalPrecisionRecall && info.test_results) {
            const p = Number(info.test_results.precision || 0).toFixed(2);
            const r = Number(info.test_results.recall || 0).toFixed(2);
            modalPrecisionRecall.textContent = `${p}% / ${r}%`;
        }

        const modalF1 = document.getElementById("modalF1");
        if (modalF1 && info.test_results) {
            const f1 = Number(info.test_results.f1 || 0).toFixed(2);
            const roc = info.test_results.roc_auc ? ` | ROC-AUC: ${Number(info.test_results.roc_auc).toFixed(2)}%` : '';
            modalF1.textContent = `${f1}%${roc}`;
        }

        const modalFeatures = document.getElementById("modalFeatures");
        if (modalFeatures && info.features_count) {
            modalFeatures.textContent = `${info.features_count} Multi-Band Features (Exact Pipeline Order)`;
        }

        const modalFeaturesListTitle = document.getElementById("modalFeaturesListTitle");
        if (modalFeaturesListTitle && info.features_count) {
            modalFeaturesListTitle.textContent = `Enforced ${info.features_count} Features List (Exact Loading Sequence):`;
        }

        const modalNoticeText = document.getElementById("modalNoticeText");
        if (modalNoticeText) {
            modalNoticeText.textContent = `Active model loaded from backend (${info.model_name}). Sentinel-2 MSI multispectral reflectance pipeline.`;
        }

        // Render Feature Tags
        const tagsContainer = document.getElementById("featureTagsList");
        if (tagsContainer && info.features) {
            tagsContainer.innerHTML = "";
            info.features.forEach((feat, idx) => {
                const tag = document.createElement("span");
                tag.className = "feature-tag";
                tag.textContent = `${idx + 1}. ${feat}`;
                tagsContainer.appendChild(tag);
            });
        }
    } catch (e) {
        console.warn("Could not fetch model info:", e);
    }
}

// =====================================================
// EVENT LISTENERS
// =====================================================

function initEventListeners() {
    const runBtn = document.getElementById("runPredictionBtn");
    if (runBtn) {
        runBtn.addEventListener("click", runPrediction);
    }

    const saveBtn = document.getElementById("saveAnalysisBtn");
    if (saveBtn) {
        saveBtn.addEventListener("click", saveCurrentAnalysis);
    }

    const genReportBtn = document.getElementById("generateReportFromAnalysisBtn");
    if (genReportBtn) {
        genReportBtn.addEventListener("click", () => {
            if (!currentPredictionData) return;
            const location = encodeURIComponent(currentPredictionData.location_name || "");
            const conf = currentPredictionData.confidence || "";
            const pred = encodeURIComponent(currentPredictionData.prediction_label || "");
            window.location.href = `reports.html?location=${location}&confidence=${conf}&pred=${pred}`;
        });
    }

    const triggerAlertBtn = document.getElementById("triggerAlertFromAnalysisBtn");
    if (triggerAlertBtn) {
        triggerAlertBtn.addEventListener("click", () => {
            if (!currentPredictionData) return;
            const location = encodeURIComponent(currentPredictionData.location_name || "");
            const conf = currentPredictionData.confidence || "";
            window.location.href = `alerts.html?create=1&location=${location}&conf=${conf}`;
        });
    }

    const viewHotspotBtn = document.getElementById("viewHotspotFromAnalysisBtn");
    if (viewHotspotBtn) {
        viewHotspotBtn.addEventListener("click", async () => {
            if (!currentPredictionData || currentPredictionData.prediction !== 1) return;
            const saved = await saveCurrentAnalysis();
            if (!saved) return;
            const sampleId = currentPredictionData.sample_id;
            const query = sampleId ? `?sample=${encodeURIComponent(sampleId)}` : "";
            window.location.href = `hotspot.html${query}`;
        });
    }

    // Refresh history
    const refreshHistory = document.getElementById("refreshHistoryBtn");
    if (refreshHistory) {
        refreshHistory.addEventListener("click", fetchAnalysisHistory);
    }

    // Modal
    const openModalBtn = document.getElementById("openModelSpecsBtn");
    const closeModalBtn = document.getElementById("closeModelSpecsBtn");
    const modal = document.getElementById("modelSpecsModal");

    if (openModalBtn && modal) {
        openModalBtn.addEventListener("click", () => modal.classList.add("show"));
    }
    if (closeModalBtn && modal) {
        closeModalBtn.addEventListener("click", () => modal.classList.remove("show"));
    }
    window.addEventListener("click", (e) => {
        if (e.target === modal) modal.classList.remove("show");
    });

    // History search filter
    const searchInput = document.getElementById("historySearchInput");
    const clearBtn = document.getElementById("clearHistorySearch");
    if (searchInput) {
        searchInput.addEventListener("input", () => {
            const q = searchInput.value.toLowerCase();
            document.querySelectorAll("#historyTableBody tr").forEach(row => {
                row.style.display = row.textContent.toLowerCase().includes(q) ? "" : "none";
            });
        });
    }
    if (clearBtn && searchInput) {
        clearBtn.addEventListener("click", () => {
            searchInput.value = "";
            document.querySelectorAll("#historyTableBody tr").forEach(row => row.style.display = "");
        });
    }
}
