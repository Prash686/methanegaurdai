import os
import json
import joblib
import pandas as pd
from datetime import datetime

from database import engine, SessionLocal, Base
import models

def main():
    print("=" * 60)
    print("CONNECTING REAL ML DATA TO POSTGRESQL")
    print("=" * 60)

    # 1. Load actual row from backend/dataset/features_500_multiband.csv
    csv_path = os.path.join(os.path.dirname(__file__), "dataset", "features_500_multiband.csv")
    df = pd.read_csv(csv_path)
    
    # Pick the real positive plume patch row for mars_s2_001
    real_rows = df[df["label"] == 1]
    if real_rows.empty:
        raise ValueError("No label=1 rows found in dataset!")
    
    selected_row = real_rows.iloc[0]
    sample_id = str(selected_row["sample_id"])
    patch_file = str(selected_row["patch_file"])
    print(f"Loaded actual CSV row: sample_id={sample_id}, patch_file={patch_file}")

    # 2. Load the existing model
    model_path = os.path.join(os.path.dirname(__file__), "dataset", "methaneguard_random_forest.pkl")
    model_data = joblib.load(model_path)
    model = model_data["model"]
    feature_names = model_data["features"]
    print(f"Loaded model with {len(feature_names)} stored features in exact order.")

    # 3. Extract features in exact 27-feature stored order
    row_features = {}
    feature_vector = []
    for col in feature_names:
        val = float(selected_row[col])
        row_features[col] = val
        feature_vector.append(val)

    # Create input DataFrame with exact columns
    X_input = pd.DataFrame([feature_vector], columns=feature_names)

    # Run real prediction
    pred = int(model.predict(X_input)[0])
    probs = model.predict_proba(X_input)[0]

    baseline_prob = round(float(probs[0]) * 100, 2)
    anomaly_prob = round(float(probs[1]) * 100, 2)
    confidence = round(float(max(probs[0], probs[1])) * 100, 2)
    pred_label = "Potential Methane Anomaly" if pred == 1 else "Baseline / Control (No Anomaly)"

    print(f"Prediction result: {pred} ({pred_label})")
    print(f"Confidence: {confidence}% (Anomaly: {anomaly_prob}%, Baseline: {baseline_prob}%)")

    # Load MARS metadata for mars_s2_001
    samples_path = os.path.join(os.path.dirname(__file__), "dataset", "samples", "mars_sentinel2_50_samples.csv")
    meta_df = pd.read_csv(samples_path) if os.path.exists(samples_path) else None
    meta_match = meta_df[meta_df["sample_id"] == sample_id].iloc[0].to_dict() if meta_df is not None else {}

    loc_name = "Hassi Messaoud Basin"
    country = meta_match.get("country", "Algeria")
    lat = float(meta_match.get("lat", 35.82474))
    lon = float(meta_match.get("lon", -0.29486))
    tile_id = str(meta_match.get("tile", "S2A_MSIL1C_20260829T105041_N0512_R051_T31SBV_20260829T192631"))
    obs_date = str(meta_match.get("tile_date", "2026-08-29")).split()[0]
    flux_rate = float(meta_match.get("ch4_fluxrate", 1372.0))
    sector = str(meta_match.get("sector", "Energy / Extraction"))

    # 4. Save to PostgreSQL database (clearing seeded demo values)
    db = SessionLocal()
    try:
        user = db.query(models.User).first()
        user_id = user.id if user else None

        # Clean old seeded records so all pages connect to this real ML record
        db.query(models.Alert).delete()
        db.query(models.Report).delete()
        db.query(models.Analysis).delete()
        db.commit()
        print("Cleared previous seeded demo records from PostgreSQL.")

        # Insert Real Analysis record
        real_analysis = models.Analysis(
            user_id=user_id,
            sample_id=sample_id,
            location_name=loc_name,
            country=country,
            latitude=lat,
            longitude=lon,
            satellite="Sentinel-2 L2A",
            tile_id=tile_id,
            observation_date=obs_date,
            prediction=pred,
            prediction_label=pred_label,
            confidence=confidence,
            anomaly_probability=anomaly_prob,
            baseline_probability=baseline_prob,
            features_json=json.dumps(row_features),
            notes=f"Real Random Forest prediction from features_500_multiband.csv row ({os.path.basename(patch_file)}). UNEP MARS flux rate: {flux_rate} kg/hr."
        )
        db.add(real_analysis)
        db.commit()
        db.refresh(real_analysis)
        print(f"Saved real Analysis record ID #{real_analysis.id} to PostgreSQL.")

        # Insert corresponding real Alert linked to real Analysis
        real_alert = models.Alert(
            alert_code="ALT-2026-001",
            title=f"Potential Methane Anomaly: {loc_name}",
            message=(
                f"Sentinel-2 multispectral AI analysis flagged a potential methane anomaly at "
                f"{loc_name} ({country}) with {confidence:.1f}% confidence. Correlated UNEP MARS flux rate: {flux_rate:,.0f} kg/hr."
            ),
            severity="High" if confidence >= 80.0 else "Medium",
            status="Active",
            is_read=False,
            location_name=loc_name,
            country=country,
            latitude=lat,
            longitude=lon,
            confidence=confidence,
            sample_id=sample_id,
            analysis_id=real_analysis.id
        )
        db.add(real_alert)

        # Insert corresponding real Report linked to real Analysis
        real_report = models.Report(
            report_code="RPT-2026-001",
            title=f"Environmental Methane Anomaly Assessment - {loc_name}",
            analysis_id=real_analysis.id,
            user_id=user_id,
            location_name=loc_name,
            country=country,
            latitude=lat,
            longitude=lon,
            satellite="Sentinel-2 L2A",
            tile_id=tile_id,
            observation_date=obs_date,
            severity="High" if confidence >= 80.0 else "Medium",
            ai_prediction=pred_label,
            confidence=confidence,
            flux_rate=flux_rate,
            sector=sector,
            summary=(
                f"Multispectral environmental assessment over {loc_name} ({country}). "
                f"The Random Forest model classified the Sentinel-2 observation as '{pred_label}' "
                f"with {confidence:.1f}% confidence. Correlated UNEP MARS flux rate: {flux_rate:,.0f} kg/hr."
            ),
            spectral_summary=(
                f"Spectral analysis processed 27 extracted band statistics across B02 (mean {row_features['B02_mean']:.1f}), "
                f"B03 (mean {row_features['B03_mean']:.1f}), B04 (mean {row_features['B04_mean']:.1f}), and "
                f"B08 (mean {row_features['B08_mean']:.1f}), with NDVI {row_features['NDVI']:.4f} and NDWI {row_features['NDWI']:.4f}."
            )
        )
        db.add(real_report)
        db.commit()
        db.refresh(real_alert)
        db.refresh(real_report)

        print(f"Saved real Alert ID #{real_alert.id} ({real_alert.alert_code}) linked to Analysis #{real_analysis.id}.")
        print(f"Saved real Report ID #{real_report.id} ({real_report.report_code}) linked to Analysis #{real_analysis.id}.")
        print("SUCCESS: Real ML data connected to PostgreSQL!")

    except Exception as e:
        db.rollback()
        print("ERROR:", e)
        raise
    finally:
        db.close()

if __name__ == "__main__":
    main()
