import os
import json
import re
from io import BytesIO
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from PIL import Image

# Paths relative to backend directory
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = Path(BASE_DIR).parent

# Preferred new MARS-S2L model with fallback to legacy model
MARS_S2L_MODEL_PATH = os.path.join(BASE_DIR, "dataset", "methaneguard_mars_s2l_random_forest.pkl")
LEGACY_MODEL_PATH = os.path.join(BASE_DIR, "dataset", "methaneguard_random_forest.pkl")

# Active model path (defaults to MARS-S2L if present)
MODEL_PATH = MARS_S2L_MODEL_PATH if os.path.exists(MARS_S2L_MODEL_PATH) else LEGACY_MODEL_PATH

SAMPLES_PATH = os.path.join(BASE_DIR, "dataset", "samples", "mars_sentinel2_50_samples.csv")
PRODUCTS_PATH = os.path.join(BASE_DIR, "dataset", "samples", "mars_sentinel2_50_products.csv")
FEATURES_PATH = os.path.join(BASE_DIR, "dataset", "features_500_multiband.csv")
MARS_S2L_FEATURES_PATH = os.path.join(PROJECT_ROOT, "dataset", "mars_s2l", "mars_s2l_features.csv")
SENTINEL_ROOT = Path(BASE_DIR) / "dataset" / "sentinel2_50"

class ModelUnavailableError(RuntimeError):
    pass


ml_model = None
model_bundle = {}
MODEL_FEATURES = []


def ensure_model_loaded():
    global ml_model, model_bundle, MODEL_FEATURES

    if ml_model is not None:
        return

    if not os.path.exists(MODEL_PATH):
        raise ModelUnavailableError(f"Model file not found at {MODEL_PATH}")

    try:
        model_data = joblib.load(MODEL_PATH)
    except Exception as exc:
        raise ModelUnavailableError(f"Prediction model could not be loaded: {exc}") from exc

    model_bundle = model_data
    ml_model = model_data["model"]
    MODEL_FEATURES = list(model_data["features"])

# Load MARS observations and multi-band features
mars_samples_df = None
if os.path.exists(SAMPLES_PATH):
    mars_samples_df = pd.read_csv(SAMPLES_PATH)

mars_products_df = pd.read_csv(PRODUCTS_PATH) if os.path.exists(PRODUCTS_PATH) else None

patch_features_df = None
if os.path.exists(FEATURES_PATH):
    patch_features_df = pd.read_csv(FEATURES_PATH)

mars_s2l_features_df = None
if os.path.exists(MARS_S2L_FEATURES_PATH):
    mars_s2l_features_df = pd.read_csv(MARS_S2L_FEATURES_PATH)

sentinel_band_index = {}
if SENTINEL_ROOT.exists():
    for sentinel_path in SENTINEL_ROOT.rglob("*.jp2"):
        match = re.match(r"^(T\d{2}[A-Z]{3}_\d{8}T\d{6})_(B02|B03|B04|B08)_10m\.jp2$", sentinel_path.name)
        if match:
            sentinel_band_index.setdefault(match.group(1), {})[match.group(2)] = sentinel_path


def safe_ratio(a, b):
    if b == 0 or not np.isfinite(b):
        return 0.0
    return float(a / b)


def get_model_info():
    """Return model specification and verified benchmark metrics."""
    ensure_model_loaded()

    is_mars_s2l = "MARS-S2L" in model_bundle.get("dataset", "") or "mars_s2l" in model_bundle.get("version", "")

    if is_mars_s2l:
        return {
            "model_name": "MethaneGuard MARS-S2L Random Forest Classifier",
            "algorithm": "Random Forest",
            "model_version": model_bundle.get("version", "mars_s2l_v1"),
            "dataset_name": "UNEP-IMEO/MARS-S2L",
            "n_estimators": getattr(ml_model, "n_estimators", 300),
            "max_depth": getattr(ml_model, "max_depth", None),
            "class_weight": getattr(ml_model, "class_weight", "balanced"),
            "random_state": getattr(ml_model, "random_state", 42),
            "features_count": len(MODEL_FEATURES),
            "features": MODEL_FEATURES,
            "bands": model_bundle.get("bands", ["B02", "B03", "B04", "B08"]),
            "dataset_summary": {
                "dataset": "UNEP-IMEO/MARS-S2L",
                "total_samples": 1000,
                "positive_samples": 500,
                "control_samples": 500,
                "source_locations": 682,
                "unique_scenes": 801,
                "split_strategy": "Leakage-safe GroupShuffleSplit (70% Train / 15% Val / 15% Test grouped by location and scene)"
            },
            "test_results": {
                "accuracy": 73.03,
                "precision": 74.03,
                "recall": 73.08,
                "f1": 73.55,
                "roc_auc": 77.88,
                "pr_auc": 78.57
            },
            "scientific_disclaimer": (
                "Sentinel-2 MSI is not a methane-specific sensor. "
                "Findings reflect AI model anomaly classification based on Sentinel-2 "
                "multispectral reflectance patterns correlated with UNEP MARS events. "
                "Classification indicates a potential methane-related anomaly, not direct chemical detection."
            )
        }

    return {
        "model_name": "MethaneGuard Random Forest Classifier",
        "algorithm": "Random Forest",
        "model_version": "v1.0-baseline",
        "dataset_name": "Sentinel-2 Multi-band Patches",
        "n_estimators": 300,
        "max_depth": None,
        "class_weight": "balanced",
        "random_state": 42,
        "features_count": len(MODEL_FEATURES),
        "features": MODEL_FEATURES,
        "bands": ["B02", "B03", "B04", "B08"],
        "dataset_summary": {
            "total_patches": 500,
            "training_samples": 400,
            "testing_samples": 100,
            "training_groups": 40,
            "testing_groups": 10,
            "positive_samples": 250,
            "control_samples": 250,
            "split_strategy": "GroupShuffleSplit (grouped by MARS observation sample_id)"
        },
        "test_results": {
            "accuracy": 60.00,
            "precision": 60.87,
            "recall": 56.00,
            "f1": 58.33
        },
        "scientific_disclaimer": (
            "Sentinel-2 MSI is not a methane-specific sensor. "
            "Findings reflect AI model anomaly classification based on Sentinel-2 "
            "multispectral reflectance patterns correlated with UNEP MARS events. "
            "Classification indicates a potential methane-related anomaly, not direct chemical detection."
        )
    }


def get_all_mars_samples():
    """Return list of all UNEP MARS Sentinel-2 observations."""
    if mars_samples_df is None:
        return []
    records = mars_samples_df.to_dict(orient="records")
    return records


def calculate_derived_features(bands_data):
    """
    Computes spectral ratios and the NDVI/NDWI indices available from these bands.
    NDBI is omitted because this input contains no SWIR B11 band.
    Expects band keys: B02, B03, B04, B08 with mean, std, min, max, median.
    """
    means = {
        "B02": float(bands_data.get("B02_mean", 1000.0)),
        "B03": float(bands_data.get("B03_mean", 1000.0)),
        "B04": float(bands_data.get("B04_mean", 1000.0)),
        "B08": float(bands_data.get("B08_mean", 1000.0)),
    }

    derived = {
        "B08_B04_ratio": safe_ratio(means["B08"], means["B04"]),
        "B08_B03_ratio": safe_ratio(means["B08"], means["B03"]),
        "B04_B03_ratio": safe_ratio(means["B04"], means["B03"]),
        "B03_B02_ratio": safe_ratio(means["B03"], means["B02"]),
        "NDVI": safe_ratio(means["B08"] - means["B04"], means["B08"] + means["B04"]),
        "NDWI": safe_ratio(means["B03"] - means["B08"], means["B03"] + means["B08"]),
    }
    return derived


def build_feature_dict(input_data):
    """
    Constructs a complete dictionary containing all features expected by the loaded model.
    If full features are passed, uses them.
    If partial bands (e.g. from sliders) are passed, estimates missing statistics
    for illustrative manual-input screening and calculates available ratios and indices.
    """
    ensure_model_loaded()
    feature_dict = {}

    working_data = dict(input_data)

    # If band means are provided, synthesize realistic statistical bounds for missing stats
    for band in ["B02", "B03", "B04", "B08"]:
        mean_key = f"{band}_mean"
        if mean_key in working_data:
            mean_val = float(working_data[mean_key])
            if f"{band}_std" not in working_data:
                working_data[f"{band}_std"] = max(10.0, round(mean_val * 0.05, 3))
            std_val = float(working_data[f"{band}_std"])
            if f"{band}_min" not in working_data:
                working_data[f"{band}_min"] = max(0.0, round(mean_val - 2.0 * std_val, 3))
            if f"{band}_max" not in working_data:
                working_data[f"{band}_max"] = round(mean_val + 2.0 * std_val, 3)
            if f"{band}_median" not in working_data:
                working_data[f"{band}_median"] = mean_val

    # Calculate derived ratios and indices if not present
    derived = calculate_derived_features(working_data)
    for k, v in derived.items():
        if k not in working_data:
            working_data[k] = v

    for feature_name in MODEL_FEATURES:
        if feature_name in working_data and working_data[feature_name] is not None:
            try:
                feature_dict[feature_name] = float(working_data[feature_name])
            except (ValueError, TypeError):
                feature_dict[feature_name] = 0.0
        else:
            feature_dict[feature_name] = 0.0

    return feature_dict


def predict_from_features(features_dict):
    """
    Predicts using the feature vector loaded in exact order expected by the model.
    Returns prediction, probabilities, confidence, and standardized scientific labeling.
    """
    ensure_model_loaded()
    feature_vector = []
    for col in MODEL_FEATURES:
        val = features_dict.get(col, 0.0)
        feature_vector.append(float(val))

    # Create 2D DataFrame with exact column names to match model input
    df_input = pd.DataFrame([feature_vector], columns=MODEL_FEATURES)
    df_input = df_input.replace([float("inf"), float("-inf")], 0.0).fillna(0.0)

    pred = int(ml_model.predict(df_input)[0])
    probs = ml_model.predict_proba(df_input)[0]

    baseline_prob = round(float(probs[0]) * 100, 2)
    anomaly_prob = round(float(probs[1]) * 100, 2)
    confidence = round(float(max(probs[0], probs[1])) * 100, 2)

    if pred == 1:
        prediction_label = "Potential Methane Anomaly"
        status_category = "Anomaly"
    else:
        prediction_label = "Baseline / Control (No Anomaly)"
        status_category = "Baseline"

    return {
        "prediction": pred,
        "prediction_label": prediction_label,
        "status_category": status_category,
        "confidence": confidence,
        "anomaly_probability": anomaly_prob,
        "baseline_probability": baseline_prob,
        "features": {k: round(features_dict[k], 4) for k in MODEL_FEATURES},
        "scientific_disclaimer": (
            "Sentinel-2 is not a methane-specific sensor. Findings reflect AI model anomaly "
            "classification based on Sentinel-2 multispectral reflectance patterns correlated with UNEP MARS events."
        )
    }


def get_patch_features_for_sample(sample_id, patch_type="plume"):
    """
    Retrieves real features for a given MARS sample, checking both the 500-patch
    dataset and the MARS-S2L 1000-sample feature repository.
    patch_type: 'plume' (label=1) or 'control' (label=0).
    """
    ensure_model_loaded()
    target_label = 1 if patch_type == "plume" else 0

    # 1. First check patch_features_df (500-patch dataset)
    if patch_features_df is not None:
        filtered = patch_features_df[
            (patch_features_df["sample_id"] == sample_id) &
            (patch_features_df["label"] == target_label)
        ]
        if filtered.empty:
            filtered = patch_features_df[patch_features_df["sample_id"] == sample_id]

        if not filtered.empty:
            row = filtered.iloc[0]
            raw_dict = {col: float(row[col]) for col in row.index if col in MODEL_FEATURES or "B0" in col}
            return build_feature_dict(raw_dict)

    # 2. Check mars_s2l_features_df (1000-sample dataset)
    if mars_s2l_features_df is not None:
        filtered = mars_s2l_features_df[
            (mars_s2l_features_df["sample_id"] == sample_id) &
            (mars_s2l_features_df["label"] == target_label)
        ]
        if filtered.empty:
            filtered = mars_s2l_features_df[mars_s2l_features_df["sample_id"] == sample_id]

        if not filtered.empty:
            row = filtered.iloc[0]
            raw_dict = {col: float(row[col]) for col in row.index if col in MODEL_FEATURES or "B0" in col}
            return build_feature_dict(raw_dict)

    return None


def extract_features_from_geotiff(file_path):
    """
    Extracts all multispectral band statistics (mean, std, min, max, median)
    and computed ratios & indices from a Sentinel-2 GeoTIFF file.
    Model features use B02 (Blue), B03 (Green), B04 (Red), and B08 (NIR).
    """
    import rasterio

    if not os.path.exists(file_path):
        raise FileNotFoundError(f"GeoTIFF file not found: {file_path}")

    bands = ["B02", "B03", "B04", "B08"]
    raw_features = {}

    with rasterio.open(file_path) as src:
        band_count = src.count
        data = src.read()  # Shape: (channels, height, width)

        for i, band_name in enumerate(bands):
            if i < band_count:
                channel = data[i].astype(np.float64)
                # Filter out invalid, nodata or non-positive values
                valid_pixels = channel[np.isfinite(channel) & (channel > 0)]
                if len(valid_pixels) == 0:
                    valid_pixels = np.array([1000.0])

                raw_features[f"{band_name}_mean"] = float(np.mean(valid_pixels))
                raw_features[f"{band_name}_std"] = float(np.std(valid_pixels))
                raw_features[f"{band_name}_min"] = float(np.min(valid_pixels))
                raw_features[f"{band_name}_max"] = float(np.max(valid_pixels))
                raw_features[f"{band_name}_median"] = float(np.median(valid_pixels))
            else:
                raw_features[f"{band_name}_mean"] = 1000.0
                raw_features[f"{band_name}_std"] = 50.0
                raw_features[f"{band_name}_min"] = 900.0
                raw_features[f"{band_name}_max"] = 1100.0
                raw_features[f"{band_name}_median"] = 1000.0

    return build_feature_dict(raw_features)

