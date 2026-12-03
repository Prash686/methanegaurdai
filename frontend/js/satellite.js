import {
    onAuthStateChanged,
    signOut
} from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";


import {
    auth
} from "./firebase-config.js";

const API_BASE = "http://127.0.0.1:8000";


// ==========================================
// FIREBASE AUTHENTICATION
// ==========================================

onAuthStateChanged(auth, (user) => {

    if (!user) {

        window.location.href = "index.html";

        return;
    }


    const userName =
        document.getElementById("userName");


    if (userName) {

        userName.textContent =
            user.displayName ||
            user.email?.split("@")[0] ||
            "Researcher";

    }

});



// ==========================================
// LOGOUT
// ==========================================

const logoutBtn =
    document.getElementById("logoutBtn");


if (logoutBtn) {

    logoutBtn.addEventListener(
        "click",
        async () => {

            try {

                await signOut(auth);

                window.location.href =
                    "index.html";

            } catch (error) {

                console.error(
                    "Logout error:",
                    error
                );

                alert(
                    "Unable to logout. Please try again."
                );

            }

        }
    );

}



// ==========================================
// MOBILE SIDEBAR
// ==========================================

const mobileMenu =
    document.getElementById("mobileMenu");


const sidebar =
    document.querySelector(".sidebar");


if (
    mobileMenu &&
    sidebar
) {

    mobileMenu.addEventListener(
        "click",
        () => {

            sidebar.classList.toggle(
                "mobile-open"
            );

        }
    );

}



// ==========================================
// SATELLITE SELECT
// ==========================================

const satelliteSelect =
    document.getElementById(
        "satelliteSelect"
    );


const metaSatellite =
    document.getElementById(
        "metaSatellite"
    );


if (satelliteSelect) {

    satelliteSelect.addEventListener(
        "change",
        () => {

            if (metaSatellite) {

                metaSatellite.textContent =
                    satelliteSelect.value;

            }

        }
    );

}



// ==========================================
// DATE RANGE
// ==========================================

const startDateInput = document.getElementById("startDateInput");
const endDateInput = document.getElementById("endDateInput");
const today = new Date();
const defaultEndDate = today.toISOString().slice(0, 10);
const defaultStart = new Date(today);
defaultStart.setUTCDate(defaultStart.getUTCDate() - 10);
if (startDateInput) startDateInput.value = defaultStart.toISOString().slice(0, 10);
if (endDateInput) endDateInput.value = defaultEndDate;



// ==========================================
// LOAD SATELLITE IMAGE
// ==========================================

const loadImageBtn =
    document.getElementById(
        "loadImageBtn"
    );


const locationInput =
    document.getElementById(
        "locationInput"
    );

const bboxInput = document.getElementById("bboxInput");
const maxCloudCoverInput = document.getElementById("maxCloudCoverInput");
const loadStatus = document.getElementById("loadStatus");
const satelliteImage = document.getElementById("satelliteImage");
const imagePlaceholder = document.getElementById("imagePlaceholder");
const imageOverlay = document.getElementById("imageOverlay");
const imageCoordinates = document.getElementById("imageCoordinates");
let currentDownloadUrl = null;
let currentImageSelection = null;
let selectedBand = null;
let bandPreviewRequestId = 0;
let currentBandPreviewObjectUrl = null;

function setLoadStatus(message, state = "info") {
    if (!loadStatus) return;
    loadStatus.textContent = message;
    loadStatus.dataset.state = state;
}

function formatCoordinate(value, positiveLabel, negativeLabel) {
    return `${Math.abs(value).toFixed(4)}° ${value >= 0 ? positiveLabel : negativeLabel}`;
}

function formatAcquisitionDate(value) {
    return `${new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "UTC"
    }).format(new Date(value))} UTC`;
}

function setComparisonImage(side, scene) {
    const image = document.getElementById(`${side}Image`);
    const placeholder = document.getElementById(`${side}Placeholder`);
    const label = document.getElementById(`${side}Label`);
    image.src = `${API_BASE}${scene.preview_url}?v=${encodeURIComponent(scene.scene_id)}`;
    image.alt = `${side === "before" ? "Before" : "After"} Sentinel-2 image for ${scene.scene_id}`;
    image.title = scene.scene_id;
    image.hidden = false;
    placeholder.hidden = true;
    label.textContent = `${side === "before" ? "Before" : "After"} · ${formatAcquisitionDate(scene.acquisition_datetime)}`;
}

if (loadImageBtn) {

    loadImageBtn.addEventListener(
        "click",
        async () => {
            if (satelliteSelect?.value !== "Sentinel-2") {
                setLoadStatus("Realtime image loading currently supports Sentinel-2 L2A.", "error");
                return;
            }

            const bbox = (bboxInput?.value || "")
                .trim()
                .split(/[\s,]+/)
                .map(Number);
            if (bbox.length !== 4 || bbox.some(value => !Number.isFinite(value))) {
                setLoadStatus("Enter four AOI values: min longitude, min latitude, max longitude, max latitude.", "error");
                return;
            }

            const [minLon, minLat, maxLon, maxLat] = bbox;
            if (minLon < -180 || maxLon > 180 || minLat < -90 || maxLat > 90 || minLon >= maxLon || minLat >= maxLat) {
                setLoadStatus("Enter a valid WGS84 bounding box.", "error");
                return;
            }

            const startDate = startDateInput?.value;
            const endDate = endDateInput?.value;
            if (!startDate || !endDate || startDate > endDate) {
                setLoadStatus("Choose a valid start and end date.", "error");
                return;
            }

            const cloudValue = maxCloudCoverInput?.value.trim() || "";
            const maxCloudCover = Number(cloudValue);
            if (!cloudValue || !Number.isFinite(maxCloudCover) || maxCloudCover < 0 || maxCloudCover > 100) {
                setLoadStatus("Maximum cloud cover must be between 0 and 100 percent.", "error");
                return;
            }

            const originalText = loadImageBtn.innerHTML;
            bandPreviewRequestId += 1;
            loadImageBtn.disabled = true;
            loadImageBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Loading...';
            setLoadStatus("Searching Sentinel-2 scenes and processing the newest suitable image...", "info");

            try {
                const response = await fetch(`${API_BASE}/api/copernicus/sentinel2/download`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        bbox,
                        start_date: startDate,
                        end_date: endDate,
                        max_cloud_cover: maxCloudCover,
                        width: 512,
                        height: 512
                    })
                });
                const result = await response.json();
                if (!response.ok) {
                    throw new Error(result.detail || "Could not load Sentinel-2 imagery.");
                }

                const displayDate = formatAcquisitionDate(result.acquisition_datetime);
                const centerLat = (minLat + maxLat) / 2;
                const centerLon = (minLon + maxLon) / 2;
                const bboxLabel = bbox.map(value => value.toFixed(4)).join(", ");
                const previewUrl = `${API_BASE}${result.preview_url}?v=${encodeURIComponent(result.scene_id)}`;

                currentDownloadUrl = `${API_BASE}${result.download_url}`;
                bandPreviewRequestId += 1;
                if (currentBandPreviewObjectUrl) {
                    URL.revokeObjectURL(currentBandPreviewObjectUrl);
                    currentBandPreviewObjectUrl = null;
                }
                selectedBand = null;
                bandCards.forEach((card) => {
                    card.classList.remove("active");
                    card.setAttribute("aria-pressed", "false");
                });
                satelliteImage.alt = `Sentinel-2 true-color preview for ${result.scene_id}`;
                satelliteImage.title = result.scene_id;
                satelliteImage.onload = () => {
                    const previewStatus = selectedBand
                        ? `${selectedBand} spectral channel ready`
                        : "Image ready";
                    setLoadStatus(`${previewStatus} · ${Number(result.cloud_cover).toFixed(1)}% cloud · ${displayDate}.`, "success");
                };
                satelliteImage.onerror = () => {
                    const previewError = selectedBand
                        ? `Could not load the ${selectedBand} spectral channel.`
                        : "The GeoTIFF downloaded, but its browser preview could not be loaded.";
                    setLoadStatus(previewError, "error");
                };
                satelliteImage.src = previewUrl;
                satelliteImage.hidden = false;
                imagePlaceholder.hidden = true;
                imageOverlay.hidden = false;
                imageCoordinates.hidden = false;

                document.getElementById("selectedImageDate").textContent = displayDate;
                document.getElementById("imageLatitude").textContent = formatCoordinate(centerLat, "N", "S");
                document.getElementById("imageLongitude").textContent = formatCoordinate(centerLon, "E", "W");
                document.getElementById("imageLocationName").textContent = locationInput?.value.trim() || "Selected AOI";
                document.getElementById("imageLocationBounds").textContent = `WGS84 bounds: ${bboxLabel}`;
                document.getElementById("imageQuality").textContent = `${Number(result.cloud_cover).toFixed(1)}% cloud cover`;
                document.getElementById("metaSatellite").textContent = "Sentinel-2 L2A";
                document.getElementById("metaDate").textContent = displayDate;
                document.getElementById("metaResolution").textContent = `${result.width} × ${result.height} px`;
                document.getElementById("metaCoverage").textContent = bboxLabel;
                document.getElementById("metaCloudCover").textContent = `${Number(result.cloud_cover).toFixed(1)}%`;
                document.getElementById("metaProcessing").textContent = "6-band GeoTIFF ready";
                currentImageSelection = { bbox, startDate, endDate, maxCloudCover, result };
                setComparisonImage("after", result);
                document.getElementById("beforeImage").hidden = true;
                document.getElementById("beforePlaceholder").hidden = false;
                document.getElementById("beforePlaceholderText").textContent = "Choose a period and compare to load an earlier scene.";
                document.getElementById("beforeLabel").textContent = "Before";
                document.getElementById("compareStatus").textContent = "After image selected. Choose an earlier period to compare.";
                document.getElementById("compareImagesBtn").disabled = false;
                if (zoomBtn) zoomBtn.disabled = false;
                if (downloadBtn) downloadBtn.disabled = false;
                if (analysisBtn) analysisBtn.disabled = false;
            } catch (error) {
                console.error("Satellite imagery error:", error);
                setLoadStatus(error.message, "error");
            } finally {
                loadImageBtn.innerHTML = originalText;
                loadImageBtn.disabled = false;
            }
        }
    );

}



// ==========================================
// AI ANALYSIS & CLASSIFICATION
// ==========================================

const analysisBtn = document.getElementById("analysisBtn");
const openAnalysisConsoleBtn = document.getElementById("openAnalysisConsoleBtn");
let lastAnalyzedId = null;

if (analysisBtn) {
    analysisBtn.addEventListener("click", async () => {
        // If an image is currently loaded from Copernicus, run real AI prediction
        if (currentImageSelection && currentImageSelection.result && currentImageSelection.result.download_url) {
            const filename = currentImageSelection.result.download_url.split("/").pop();
            const origHtml = analysisBtn.innerHTML;
            analysisBtn.disabled = true;
            analysisBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Classifying 27 Features...';

            try {
                const centerLat = (currentImageSelection.bbox[1] + currentImageSelection.bbox[3]) / 2;
                const centerLon = (currentImageSelection.bbox[0] + currentImageSelection.bbox[2]) / 2;
                const locationName = locationInput?.value.trim() || "Sentinel-2 AOI";

                const res = await fetch(`${API_BASE}/api/copernicus/sentinel2/analyze`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                        filename: filename,
                        location_name: locationName,
                        country: "Global",
                        latitude: centerLat,
                        longitude: centerLon,
                        create_alert: true
                    })
                });

                if (!res.ok) {
                    const err = await res.json();
                    throw new Error(err.detail || "Analysis failed");
                }

                const data = await res.json();
                lastAnalyzedId = data.analysis_id;

                // Render result card in Satellite viewer
                const resultBox = document.getElementById("aiClassificationResult");
                const badge = document.getElementById("aiResultBadge");
                const conf = document.getElementById("aiResultConfidence");
                const detail = document.getElementById("aiResultDetail");

                if (resultBox && badge && conf && detail) {
                    resultBox.style.display = "block";
                    const isAnomaly = data.prediction === 1;
                    badge.className = isAnomaly ? "badge badge-anomaly" : "badge badge-baseline";
                    badge.textContent = isAnomaly ? "Potential Methane Anomaly" : "Baseline Surface (Normal)";
                    badge.style.color = isAnomaly ? "#dc2626" : "#15803d";
                    conf.textContent = `${data.confidence}% Conf`;

                    let alertMsg = data.alert_created ? ` | Triggered: ${data.alert_created}` : '';
                    detail.textContent = `Anomaly Prob: ${data.anomaly_probability}% · Baseline: ${data.baseline_probability}% · Saved #${data.analysis_id}${alertMsg}`;
                }

                // Update alert count badge in sidebar
                if (typeof fetchAlertBadge === "function") {
                    fetchAlertBadge();
                }

            } catch (err) {
                console.error("AI Analysis error:", err);
                alert("Classification error: " + err.message);
            } finally {
                analysisBtn.disabled = false;
                analysisBtn.innerHTML = origHtml;
            }
        } else {
            // No image currently loaded, forward to Analysis Console
            const loc = locationInput?.value.trim() || "Permian Basin";
            window.location.href = `analysis.html?location=${encodeURIComponent(loc)}`;
        }
    });
}

if (openAnalysisConsoleBtn) {
    openAnalysisConsoleBtn.addEventListener("click", () => {
        if (lastAnalyzedId) {
            window.location.href = `analysis.html?analysis_id=${lastAnalyzedId}`;
        } else {
            const loc = locationInput?.value.trim() || "Sentinel-2 AOI";
            window.location.href = `analysis.html?location=${encodeURIComponent(loc)}`;
        }
    });
}



// ==========================================
// IMAGE DOWNLOAD
// ==========================================

const downloadBtn =
    document.getElementById(
        "downloadBtn"
    );


if (downloadBtn) {

    downloadBtn.addEventListener(
        "click",
        () => {
            if (!currentDownloadUrl) {
                setLoadStatus("Load a satellite image before downloading.", "error");
                return;
            }
            window.location.href = currentDownloadUrl;
        }
    );

}



// ==========================================
// IMAGE ZOOM
// ==========================================

const zoomBtn =
    document.getElementById(
        "zoomBtn"
    );


if (
    zoomBtn &&
    satelliteImage
) {

    zoomBtn.addEventListener(
        "click",
        () => {

            if (
                satelliteImage.requestFullscreen
            ) {

                satelliteImage.requestFullscreen();

            }

        }
    );

}



// ==========================================
// SPECTRAL BAND SELECTION
// ==========================================

const bandCards =
    document.querySelectorAll(
        ".band-card"
    );


bandCards.forEach((card) => {

    const showBand = async () => {
        if (!currentImageSelection || !satelliteImage) {
            setLoadStatus("Load a Sentinel-2 image before viewing its spectral bands.", "error");
            return;
        }

        const band = card.dataset.band;
        if (!band) return;

        const previewUrl = new URL(
            `${API_BASE}${currentImageSelection.result.preview_url}`,
            window.location.href
        );
        previewUrl.searchParams.set("band", band);
        previewUrl.searchParams.set("v", currentImageSelection.result.scene_id);
        const requestId = ++bandPreviewRequestId;
        setLoadStatus(`Loading ${band} spectral channel...`, "info");

        try {
            const response = await fetch(previewUrl);
            if (!response.ok) {
                let detail = `Could not load the ${band} spectral channel.`;
                try {
                    const errorBody = await response.json();
                    detail = errorBody.detail || detail;
                } catch (error) {
                    console.error("Could not read spectral preview error:", error);
                }
                throw new Error(detail);
            }

            const previewBlob = await response.blob();
            if (requestId !== bandPreviewRequestId) return;

            const previousPreviewUrl = currentBandPreviewObjectUrl;
            const previewObjectUrl = URL.createObjectURL(previewBlob);
            currentBandPreviewObjectUrl = previewObjectUrl;
            satelliteImage.onload = () => {
                if (previousPreviewUrl) URL.revokeObjectURL(previousPreviewUrl);
                const scene = currentImageSelection.result;
                setLoadStatus(
                    `${band} spectral channel ready · ${Number(scene.cloud_cover).toFixed(1)}% cloud · ${formatAcquisitionDate(scene.acquisition_datetime)}.`,
                    "success"
                );
            };
            satelliteImage.onerror = () => {
                URL.revokeObjectURL(previewObjectUrl);
                currentBandPreviewObjectUrl = null;
                if (previousPreviewUrl) URL.revokeObjectURL(previousPreviewUrl);
                setLoadStatus(`Could not display the ${band} spectral channel.`, "error");
            };

            selectedBand = band;
            bandCards.forEach((item) => {
                const isSelected = item === card;
                item.classList.toggle("active", isSelected);
                item.setAttribute("aria-pressed", String(isSelected));
            });
            satelliteImage.alt = `Sentinel-2 ${band} spectral channel for ${currentImageSelection.result.scene_id}`;
            satelliteImage.src = previewObjectUrl;
        } catch (error) {
            if (requestId === bandPreviewRequestId) {
                setLoadStatus(error.message, "error");
            }
        }
    };

    card.addEventListener("click", showBand);
    card.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            showBand();
        }
    });

});



// ==========================================
// BEFORE / AFTER COMPARISON
// ==========================================

const periodSelect =
    document.querySelector(
        ".period-select"
    );
const compareImagesBtn = document.getElementById("compareImagesBtn");
const compareStatus = document.getElementById("compareStatus");

if (compareImagesBtn && periodSelect) {
    compareImagesBtn.addEventListener("click", async () => {
        if (!currentImageSelection) {
            compareStatus.textContent = "Load an after image before comparing.";
            return;
        }

        const periodDays = Number(periodSelect.value);
        const afterStart = new Date(`${currentImageSelection.startDate}T00:00:00Z`);
        const beforeEnd = new Date(afterStart);
        beforeEnd.setUTCDate(beforeEnd.getUTCDate() - 1);
        const beforeStart = new Date(beforeEnd);
        beforeStart.setUTCDate(beforeStart.getUTCDate() - periodDays + 1);
        const dateString = value => value.toISOString().slice(0, 10);
        const originalText = compareImagesBtn.innerHTML;
        compareImagesBtn.disabled = true;
        compareImagesBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Loading';
        document.getElementById("beforeImage").hidden = true;
        document.getElementById("beforePlaceholder").hidden = false;
        document.getElementById("beforePlaceholderText").textContent = "Searching for a matching earlier scene...";
        compareStatus.textContent = `Searching ${periodDays} days before ${currentImageSelection.startDate}...`;

        try {
            const response = await fetch(`${API_BASE}/api/copernicus/sentinel2/download`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    bbox: currentImageSelection.bbox,
                    start_date: dateString(beforeStart),
                    end_date: dateString(beforeEnd),
                    max_cloud_cover: currentImageSelection.maxCloudCover,
                    width: 512,
                    height: 512
                })
            });
            const result = await response.json();
            if (response.status === 404) {
                document.getElementById("beforeImage").hidden = true;
                document.getElementById("beforePlaceholder").hidden = false;
                document.getElementById("beforePlaceholderText").textContent = "No suitable Sentinel-2 scene found in this period.";
                compareStatus.textContent = `No suitable scene found in the previous ${periodDays} days.`;
                return;
            }
            if (!response.ok) {
                throw new Error(result.detail || "Could not load the earlier satellite image.");
            }

            setComparisonImage("before", result);
            compareStatus.textContent = `Before ${Number(result.cloud_cover).toFixed(1)}% cloud · After ${Number(currentImageSelection.result.cloud_cover).toFixed(1)}% cloud.`;
        } catch (error) {
            console.error("Before/after comparison error:", error);
            document.getElementById("beforePlaceholderText").textContent = error.message;
            compareStatus.textContent = error.message;
        } finally {
            compareImagesBtn.innerHTML = originalText;
            compareImagesBtn.disabled = false;
        }
    });
}



// ==========================================
// SIDEBAR NAVIGATION
// ==========================================

const navItems =
    document.querySelectorAll(
        ".nav-item"
    );


navItems.forEach((item) => {

    item.addEventListener(
        "click",
        function () {

            navItems.forEach((nav) => {

                nav.classList.remove(
                    "active"
                );

            });


            this.classList.add(
                "active"
            );

        }
    );

});