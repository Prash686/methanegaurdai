import os
import json
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Optional, Dict, Any, List

import firebase_admin
from firebase_admin import credentials, auth

from fastapi import FastAPI, HTTPException, Depends, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from sqlalchemy.orm import Session
from sqlalchemy import desc

from database import engine, Base, get_db
import models
import ml_service
from services.copernicus_service import (
    CopernicusAuthenticationError,
    SentinelHubCatalogError,
    SentinelHubProcessingError,
    SentinelHubProcessingTimeoutError,
    Sentinel2StorageError,
    create_sentinel2_output_path,
    download_sentinel2_geotiff,
    get_sentinel2_realtime_file,
    get_copernicus_access_token,
    render_sentinel2_preview_png,
    search_sentinel2_scenes,
)

# =========================================================
# FIREBASE ADMIN INITIALIZATION
# =========================================================

if not firebase_admin._apps:
    cert_path = os.path.join(os.path.dirname(__file__), "serviceAccountKey.json")
    if os.path.exists(cert_path):
        cred = credentials.Certificate(cert_path)
        firebase_admin.initialize_app(cred)
    else:
        print(f"Warning: Firebase serviceAccountKey.json not found at {cert_path}")

# =========================================================
# CREATE DATABASE TABLES
# =========================================================

Base.metadata.create_all(bind=engine)

# =========================================================
# FASTAPI APPLICATION
# =========================================================

app = FastAPI(
    title="MethaneGuard AI API",
    description="AI-powered methane monitoring and UNEP MARS Sentinel-2 analysis backend",
    version="1.0.0"
)

# =========================================================
# CORS
# =========================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "null"
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

# =========================================================
# PYDANTIC SCHEMAS
# =========================================================

class TokenRequest(BaseModel):
    id_token: str

class Sentinel2SearchRequest(BaseModel):
    bbox: List[float] = Field(min_length=4, max_length=4)
    start_date: date
    end_date: date
    max_cloud_cover: float = Field(default=20.0, ge=0.0, le=100.0)

    @field_validator("bbox")
    @classmethod
    def validate_bbox(cls, bbox: List[float]) -> List[float]:
        min_lon, min_lat, max_lon, max_lat = bbox
        if not (
            -180 <= min_lon < max_lon <= 180
            and -90 <= min_lat < max_lat <= 90
        ):
            raise ValueError("bbox must be a valid WGS84 bounding box.")
        return bbox

    @model_validator(mode="after")
    def validate_date_range(self):
        if self.start_date > self.end_date:
            raise ValueError("start_date must not be after end_date.")
        return self

class Sentinel2DownloadRequest(Sentinel2SearchRequest):
    width: int = Field(default=512, ge=1, le=2500)
    height: int = Field(default=512, ge=1, le=2500)
    scene_id: Optional[str] = None

class ImageAnalysisRequest(BaseModel):
    filename: str
    location_name: Optional[str] = "Sentinel-2 Downloaded Scene"
    country: Optional[str] = "Global"
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    scene_id: Optional[str] = None
    satellite: Optional[str] = "Sentinel-2 L2A"
    tile_id: Optional[str] = None
    observation_date: Optional[str] = None
    create_alert: Optional[bool] = True

class AnalysisPredictRequest(BaseModel):
    sample_id: Optional[str] = None
    patch_type: Optional[str] = "plume"  # "plume" or "control"
    features: Optional[Dict[str, float]] = None
    bands: Optional[Dict[str, float]] = None
    location_name: Optional[str] = None
    country: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    tile_id: Optional[str] = None
    observation_date: Optional[str] = None

class AnalysisSaveRequest(BaseModel):
    user_id: Optional[int] = None
    sample_id: Optional[str] = None
    location_name: str
    country: Optional[str] = None
    latitude: float
    longitude: float
    satellite: Optional[str] = "Sentinel-2 L2A"
    tile_id: Optional[str] = None
    observation_date: Optional[str] = None
    prediction: int
    prediction_label: str
    confidence: float
    anomaly_probability: float
    baseline_probability: float
    features: Optional[Dict[str, Any]] = None
    notes: Optional[str] = None
    create_alert: Optional[bool] = True

class ReportGenerateRequest(BaseModel):
    analysis_id: Optional[int] = None
    user_id: Optional[int] = None
    title: Optional[str] = None
    location_name: str
    country: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    satellite: Optional[str] = "Sentinel-2 L2A"
    tile_id: Optional[str] = None
    observation_date: Optional[str] = None
    severity: Optional[str] = "Medium"
    ai_prediction: str
    confidence: float
    flux_rate: Optional[float] = None
    sector: Optional[str] = "Oil and Gas"
    summary: Optional[str] = None
    spectral_summary: Optional[str] = None

class AlertCreateRequest(BaseModel):
    title: str
    message: str
    severity: Optional[str] = "Medium"
    status: Optional[str] = "Active"
    location_name: str
    country: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    confidence: Optional[float] = None
    sample_id: Optional[str] = None
    analysis_id: Optional[int] = None

class AlertStatusUpdate(BaseModel):
    status: str

class AlertReadUpdate(BaseModel):
    is_read: bool

class UserSettingsUpdate(BaseModel):
    organization: Optional[str] = None
    role_title: Optional[str] = None
    detection_threshold: Optional[float] = None
    email_notifications: Optional[bool] = None
    high_severity_only: Optional[bool] = None
    default_satellite: Optional[str] = None
    theme_accent: Optional[str] = None

class UserProfileUpdate(BaseModel):
    user_id: Optional[int] = None
    name: Optional[str] = None
    organization: Optional[str] = None
    role_title: Optional[str] = None

# =========================================================
# ROOT & HEALTH
# =========================================================

@app.get("/")
def root():
    return {
        "project": "MethaneGuard AI",
        "status": "Backend running",
        "modules": [
            "Dashboard", "Satellite Imagery", "Hotspot Detection",
            "Analysis", "Reports", "Alerts", "Settings"
        ]
    }

@app.get("/health")
def health():
    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat()
    }

@app.get("/api/copernicus/test-auth")
def test_copernicus_auth():
    try:
        get_copernicus_access_token()
    except CopernicusAuthenticationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "success": True,
        "message": "Copernicus authentication successful",
    }

@app.post("/api/copernicus/sentinel2/search")
def search_copernicus_sentinel2(request: Sentinel2SearchRequest):
    start_datetime = f"{request.start_date.isoformat()}T00:00:00Z"
    end_datetime = f"{request.end_date.isoformat()}T23:59:59Z"

    try:
        scenes = search_sentinel2_scenes(
            bbox=request.bbox,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            max_cloud_cover=request.max_cloud_cover,
        )
    except (CopernicusAuthenticationError, SentinelHubCatalogError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "success": True,
        "number_of_scenes": len(scenes),
        "scenes": scenes,
        "latest_scene": scenes[0] if scenes else None,
    }

@app.post("/api/copernicus/sentinel2/download")
def download_copernicus_sentinel2(request: Sentinel2DownloadRequest):
    start_datetime = f"{request.start_date.isoformat()}T00:00:00Z"
    end_datetime = f"{request.end_date.isoformat()}T23:59:59Z"

    try:
        scenes = search_sentinel2_scenes(
            bbox=request.bbox,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            max_cloud_cover=request.max_cloud_cover,
        )
    except CopernicusAuthenticationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except SentinelHubCatalogError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if not scenes:
        raise HTTPException(
            status_code=404,
            detail="No Sentinel-2 L2A scenes match this AOI, date range, and cloud threshold.",
        )

    if request.scene_id:
        selected_scene = next(
            (scene for scene in scenes if scene["scene_id"] == request.scene_id),
            None,
        )
        if selected_scene is None:
            raise HTTPException(
                status_code=404,
                detail="The selected Sentinel-2 scene is no longer available for this search.",
            )
    else:
        selected_scene = scenes[0]
    try:
        output_path = create_sentinel2_output_path(selected_scene["scene_id"])
        result = download_sentinel2_geotiff(
            bbox=request.bbox,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            output_path=output_path,
            width=request.width,
            height=request.height,
            max_cloud_cover=request.max_cloud_cover,
            scene=selected_scene,
        )
    except SentinelHubProcessingTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except SentinelHubProcessingError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except CopernicusAuthenticationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Sentinel2StorageError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    backend_dir = Path(__file__).resolve().parent
    return {
        "success": True,
        "message": "Sentinel-2 imagery downloaded successfully",
        "scene_id": selected_scene["scene_id"],
        "acquisition_datetime": selected_scene["datetime"],
        "cloud_cover": selected_scene["cloud_cover"],
        "bbox": request.bbox,
        "bands": ["B02", "B03", "B04", "B08", "B11", "B12"],
        "width": result["width"],
        "height": result["height"],
        "file": str(Path(result["file"]).relative_to(backend_dir)),
        "metadata_file": str(Path(result["metadata_file"]).relative_to(backend_dir)),
        "preview_url": f"/api/copernicus/sentinel2/preview/{Path(result['file']).name}",
        "download_url": f"/api/copernicus/sentinel2/file/{Path(result['file']).name}",
    }

@app.get("/api/copernicus/sentinel2/preview/{filename}")
def preview_copernicus_sentinel2(filename: str, band: Optional[str] = Query(default=None)):
    try:
        image = render_sentinel2_preview_png(filename, band)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SentinelHubProcessingError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return Response(
        content=image,
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )

@app.get("/api/copernicus/sentinel2/file/{filename}")
def download_copernicus_sentinel2_file(filename: str):
    try:
        image_path = get_sentinel2_realtime_file(filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return FileResponse(
        path=image_path,
        media_type="image/tiff",
        filename=image_path.name,
    )

@app.post("/api/copernicus/sentinel2/analyze")
def analyze_copernicus_sentinel2(
    request: ImageAnalysisRequest,
    db: Session = Depends(get_db)
):
    """
    Extracts multispectral features from a downloaded Sentinel-2 GeoTIFF
    and classifies potential methane plumes using the trained Random Forest model.
    """
    try:
        image_path = get_sentinel2_realtime_file(request.filename)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        features = ml_service.extract_features_from_geotiff(str(image_path))
        prediction_result = ml_service.predict_from_features(features)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Feature extraction or classification failed: {exc}") from exc

    # Persist the analysis record in PostgreSQL
    analysis = models.Analysis(
        location_name=request.location_name,
        country=request.country,
        latitude=request.latitude or 0.0,
        longitude=request.longitude or 0.0,
        satellite=request.satellite or "Sentinel-2 L2A",
        tile_id=request.tile_id or Path(request.filename).stem,
        observation_date=request.observation_date or datetime.utcnow().strftime("%Y-%m-%d"),
        prediction=prediction_result["prediction"],
        prediction_label=prediction_result["prediction_label"],
        confidence=prediction_result["confidence"],
        anomaly_probability=prediction_result["anomaly_probability"],
        baseline_probability=prediction_result["baseline_probability"],
        features_json=json.dumps(prediction_result["features"]),
        notes=(
            f"Automated AI classification on downloaded Sentinel-2 scene: "
            f"{request.scene_id or request.filename}"
        )
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    alert_created = None
    if request.create_alert and prediction_result["prediction"] == 1:
        severity = "High" if prediction_result["confidence"] >= 80.0 else "Medium"
        alert_code = f"ALT-{datetime.utcnow().year}-{str(uuid.uuid4())[:4].upper()}"
        alert = models.Alert(
            alert_code=alert_code,
            title=f"Potential Methane Anomaly: {request.location_name}",
            message=(
                f"Sentinel-2 multispectral AI analysis flagged a potential methane anomaly in scene "
                f"{request.filename} with {prediction_result['confidence']:.1f}% confidence."
            ),
            severity=severity,
            status="Active",
            location_name=request.location_name,
            country=request.country,
            latitude=request.latitude,
            longitude=request.longitude,
            confidence=prediction_result["confidence"],
            analysis_id=analysis.id
        )
        db.add(alert)
        db.commit()
        db.refresh(alert)
        alert_created = alert.alert_code

    return {
        "success": True,
        "filename": request.filename,
        "analysis_id": analysis.id,
        "alert_created": alert_created,
        **prediction_result
    }

# =========================================================
# FIREBASE TOKEN VERIFY + SAVE USER (PRESERVED)
# =========================================================

@app.post("/auth/verify")
def verify_firebase_token(
    request: TokenRequest,
    db: Session = Depends(get_db)
):
    try:
        # 1. Verify Firebase ID token
        decoded_token = auth.verify_id_token(
            request.id_token,
            clock_skew_seconds=5
        )

        # 2. Get user information from Firebase
        firebase_uid = decoded_token.get("uid")
        email = decoded_token.get("email")
        name = decoded_token.get("name")

        # 3. Validate Firebase data
        if not firebase_uid:
            raise HTTPException(status_code=401, detail="Firebase UID missing")
        if not email:
            raise HTTPException(status_code=401, detail="Firebase email missing")

        # 4. Check if user already exists
        existing_user = db.query(models.User).filter(
            models.User.firebase_uid == firebase_uid
        ).first()

        # 5. Existing user -> update
        if existing_user:
            existing_user.email = email
            if name:
                existing_user.name = name
            db.commit()
            db.refresh(existing_user)
            user = existing_user
            message = "User updated successfully."
        # 6. New user -> create
        else:
            new_user = models.User(
                firebase_uid=firebase_uid,
                email=email,
                name=name
            )
            db.add(new_user)
            db.commit()
            db.refresh(new_user)
            user = new_user

            # Also create default settings
            default_settings = models.UserSettings(user_id=user.id)
            db.add(default_settings)
            db.commit()

            message = "User saved successfully."

        # 7. Send response to frontend
        return {
            "authenticated": True,
            "message": message,
            "user": {
                "id": user.id,
                "firebase_uid": user.firebase_uid,
                "email": user.email,
                "name": user.name
            }
        }

    except HTTPException:
        raise
    except Exception as e:
        print("🔥 Firebase / Database error:", e)
        raise HTTPException(status_code=401, detail=str(e))

# =========================================================
# 1. ANALYSIS MODULE ROUTES
# =========================================================

@app.get("/api/analysis/model-info")
def get_model_specifications():
    """Returns exact specifications and benchmark metrics of the Random Forest model."""
    try:
        return ml_service.get_model_info()
    except ml_service.ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

@app.get("/api/analysis/samples")
def list_mars_samples():
    """Returns the 50 UNEP MARS Sentinel-2 observation samples."""
    return ml_service.get_all_mars_samples()

@app.post("/api/analysis/predict")
def run_model_prediction(payload: AnalysisPredictRequest):
    """
    Runs the loaded Random Forest model using its stored feature schema and order.
    Accepts:
    - sample_id: fetches extracted patch features from the available datasets
    - features: direct dictionary of model features
    - bands: B02, B03, B04, and B08 means for illustrative manual-input screening
    """
    try:
        ml_service.ensure_model_loaded()
    except ml_service.ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    feature_dict = None

    if payload.sample_id:
        patch_type = payload.patch_type or "plume"
        feature_dict = ml_service.get_patch_features_for_sample(payload.sample_id, patch_type)
        if not feature_dict and not payload.features and not payload.bands:
            raise HTTPException(
                status_code=404,
                detail="No extracted features are available for the selected sample.",
            )

    if not feature_dict and payload.features:
        feature_dict = ml_service.build_feature_dict(payload.features)

    if not feature_dict and payload.bands:
        feature_dict = ml_service.build_feature_dict(payload.bands)

    if not feature_dict:
        raise HTTPException(
            status_code=422,
            detail="Provide an available sample, model features, or manual band values.",
        )

    # Predict using 27 features in exact order
    result = ml_service.predict_from_features(feature_dict)

    # Attach location metadata if provided
    result["location_name"] = payload.location_name or "Satellite Monitored AOI"
    result["country"] = payload.country or "Global"
    result["latitude"] = payload.latitude
    result["longitude"] = payload.longitude
    result["tile_id"] = payload.tile_id
    result["observation_date"] = payload.observation_date or datetime.utcnow().strftime("%Y-%m-%d")
    result["sample_id"] = payload.sample_id

    return result

@app.post("/api/analysis/save")
def save_analysis_result(
    payload: AnalysisSaveRequest,
    db: Session = Depends(get_db)
):
    """Saves an AI analysis run to PostgreSQL and optionally triggers an alert."""
    features_str = json.dumps(payload.features) if payload.features else None

    analysis = models.Analysis(
        user_id=payload.user_id,
        sample_id=payload.sample_id,
        location_name=payload.location_name,
        country=payload.country,
        latitude=payload.latitude,
        longitude=payload.longitude,
        satellite=payload.satellite or "Sentinel-2 L2A",
        tile_id=payload.tile_id,
        observation_date=payload.observation_date,
        prediction=payload.prediction,
        prediction_label=payload.prediction_label,
        confidence=payload.confidence,
        anomaly_probability=payload.anomaly_probability,
        baseline_probability=payload.baseline_probability,
        features_json=features_str,
        notes=payload.notes
    )
    db.add(analysis)
    db.commit()
    db.refresh(analysis)

    # Automatically create an alert if potential methane anomaly was detected
    alert_created = None
    if payload.create_alert and payload.prediction == 1:
        settings_query = db.query(models.UserSettings)
        if payload.user_id is not None:
            settings_query = settings_query.filter(models.UserSettings.user_id == payload.user_id)
        settings = settings_query.first()
        threshold = settings.detection_threshold if settings else 0.80
        severity = "High" if payload.confidence >= threshold * 100 else "Medium"
        alert_code = f"ALT-{datetime.utcnow().year}-{str(uuid.uuid4())[:4].upper()}"
        alert = models.Alert(
            alert_code=alert_code,
            title=f"Potential Methane Anomaly: {payload.location_name}",
            message=(
                f"Sentinel-2 multispectral AI analysis flagged a potential methane anomaly at "
                f"{payload.location_name} ({payload.country or 'Global'}) with {payload.confidence:.1f}% confidence."
            ),
            severity=severity,
            status="Active",
            location_name=payload.location_name,
            country=payload.country,
            latitude=payload.latitude,
            longitude=payload.longitude,
            confidence=payload.confidence,
            sample_id=payload.sample_id,
            analysis_id=analysis.id
        )
        db.add(alert)
        db.commit()
        db.refresh(alert)
        alert_created = alert.alert_code

    return {
        "success": True,
        "message": "Analysis saved to PostgreSQL successfully",
        "analysis_id": analysis.id,
        "alert_created": alert_created
    }

@app.get("/api/analysis/history")
def get_analysis_history(
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """Returns saved analysis history sorted by most recent first."""
    analyses = (
        db.query(models.Analysis)
        .order_by(desc(models.Analysis.created_at))
        .limit(limit)
        .all()
    )

    history = []
    for item in analyses:
        feat = None
        if item.features_json:
            try:
                feat = json.loads(item.features_json)
            except Exception:
                feat = None

        history.append({
            "id": item.id,
            "sample_id": item.sample_id,
            "location_name": item.location_name,
            "country": item.country,
            "latitude": item.latitude,
            "longitude": item.longitude,
            "satellite": item.satellite,
            "tile_id": item.tile_id,
            "observation_date": item.observation_date,
            "prediction": item.prediction,
            "prediction_label": item.prediction_label,
            "confidence": item.confidence,
            "anomaly_probability": item.anomaly_probability,
            "baseline_probability": item.baseline_probability,
            "notes": item.notes,
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else None,
            "features": feat
        })

    return history

@app.get("/api/analysis/latest")
def get_latest_analysis(db: Session = Depends(get_db)):
    """Returns the most recent real analysis record from PostgreSQL."""
    analysis = db.query(models.Analysis).order_by(desc(models.Analysis.created_at)).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="No analysis found")

    feat = None
    if analysis.features_json:
        try:
            feat = json.loads(analysis.features_json)
        except Exception:
            feat = None

    return {
        "id": analysis.id,
        "sample_id": analysis.sample_id,
        "location_name": analysis.location_name,
        "country": analysis.country,
        "latitude": analysis.latitude,
        "longitude": analysis.longitude,
        "satellite": analysis.satellite,
        "tile_id": analysis.tile_id,
        "observation_date": analysis.observation_date,
        "prediction": analysis.prediction,
        "prediction_label": analysis.prediction_label,
        "confidence": analysis.confidence,
        "anomaly_probability": analysis.anomaly_probability,
        "baseline_probability": analysis.baseline_probability,
        "notes": analysis.notes,
        "created_at": analysis.created_at.strftime("%Y-%m-%d %H:%M:%S") if analysis.created_at else None,
        "features": feat
    }

@app.get("/api/analysis/{analysis_id}")
def get_single_analysis(
    analysis_id: int,
    db: Session = Depends(get_db)
):
    """Returns full details of an analysis by ID."""
    analysis = db.query(models.Analysis).filter(models.Analysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")

    feat = None
    if analysis.features_json:
        try:
            feat = json.loads(analysis.features_json)
        except Exception:
            feat = None

    return {
        "id": analysis.id,
        "sample_id": analysis.sample_id,
        "location_name": analysis.location_name,
        "country": analysis.country,
        "latitude": analysis.latitude,
        "longitude": analysis.longitude,
        "satellite": analysis.satellite,
        "tile_id": analysis.tile_id,
        "observation_date": analysis.observation_date,
        "prediction": analysis.prediction,
        "prediction_label": analysis.prediction_label,
        "confidence": analysis.confidence,
        "anomaly_probability": analysis.anomaly_probability,
        "baseline_probability": analysis.baseline_probability,
        "notes": analysis.notes,
        "created_at": analysis.created_at.strftime("%Y-%m-%d %H:%M:%S") if analysis.created_at else None,
        "features": feat
    }

@app.delete("/api/analysis/{analysis_id}")
def delete_analysis(
    analysis_id: int,
    db: Session = Depends(get_db)
):
    """Deletes an analysis from PostgreSQL history."""
    analysis = db.query(models.Analysis).filter(models.Analysis.id == analysis_id).first()
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis not found")

    db.delete(analysis)
    db.commit()
    return {"success": True, "message": "Analysis deleted successfully"}

# =========================================================
# 2. REPORTS MODULE ROUTES
# =========================================================

@app.get("/api/reports")
def list_reports(
    severity: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """Returns list of reports from PostgreSQL."""
    query = db.query(models.Report).order_by(desc(models.Report.created_at))

    if severity and severity.lower() != "all":
        query = query.filter(models.Report.severity.ilike(severity))

    if search:
        search_fmt = f"%{search}%"
        query = query.filter(
            (models.Report.location_name.ilike(search_fmt)) |
            (models.Report.report_code.ilike(search_fmt)) |
            (models.Report.country.ilike(search_fmt)) |
            (models.Report.title.ilike(search_fmt))
        )

    reports = query.all()
    results = []
    for r in reports:
        results.append({
            "id": r.id,
            "report_code": r.report_code,
            "title": r.title,
            "analysis_id": r.analysis_id,
            "location_name": r.location_name,
            "country": r.country,
            "latitude": r.latitude,
            "longitude": r.longitude,
            "satellite": r.satellite,
            "tile_id": r.tile_id,
            "observation_date": r.observation_date,
            "severity": r.severity,
            "ai_prediction": r.ai_prediction,
            "confidence": r.confidence,
            "flux_rate": r.flux_rate,
            "sector": r.sector,
            "summary": r.summary,
            "spectral_summary": r.spectral_summary,
            "disclaimer": r.disclaimer,
            "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else None
        })
    return results

@app.get("/api/reports/{report_id}")
def get_report(
    report_id: int,
    db: Session = Depends(get_db)
):
    """Returns a single report by ID."""
    r = db.query(models.Report).filter(models.Report.id == report_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Report not found")

    return {
        "id": r.id,
        "report_code": r.report_code,
        "title": r.title,
        "analysis_id": r.analysis_id,
        "location_name": r.location_name,
        "country": r.country,
        "latitude": r.latitude,
        "longitude": r.longitude,
        "satellite": r.satellite,
        "tile_id": r.tile_id,
        "observation_date": r.observation_date,
        "severity": r.severity,
        "ai_prediction": r.ai_prediction,
        "confidence": r.confidence,
        "flux_rate": r.flux_rate,
        "sector": r.sector,
        "summary": r.summary,
        "spectral_summary": r.spectral_summary,
        "disclaimer": r.disclaimer,
        "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else None
    }

@app.post("/api/reports/generate")
def generate_report(
    payload: ReportGenerateRequest,
    db: Session = Depends(get_db)
):
    """Generates and saves a new report into PostgreSQL."""
    code = f"RPT-{datetime.utcnow().year}-{str(uuid.uuid4())[:4].upper()}"
    title = payload.title or f"Environmental Methane Anomaly Assessment - {payload.location_name}"

    summary = payload.summary
    if not summary:
        summary = (
            f"An automated environmental inspection was conducted over {payload.location_name} "
            f"({payload.country or 'Global Region'}) utilizing Sentinel-2 MSI multispectral imagery. "
            f"The trained Random Forest classification model predicted '{payload.ai_prediction}' "
            f"with a statistical confidence of {payload.confidence:.1f}%. "
            f"Reported UNEP MARS correlation flux rate: {payload.flux_rate or 'N/A'} kg/hr."
        )

    spectral_summary = payload.spectral_summary or (
        "Analysis used Sentinel-2 B02 (Blue), B03 (Green), B04 (Red), and B08 (Near Infrared) "
        "features, including NDVI and NDWI. NDBI was not calculated because B11 SWIR is not available."
    )

    report = models.Report(
        report_code=code,
        title=title,
        analysis_id=payload.analysis_id,
        user_id=payload.user_id,
        location_name=payload.location_name,
        country=payload.country,
        latitude=payload.latitude,
        longitude=payload.longitude,
        satellite=payload.satellite or "Sentinel-2 L2A",
        tile_id=payload.tile_id,
        observation_date=payload.observation_date or datetime.utcnow().strftime("%Y-%m-%d"),
        severity=payload.severity or "Medium",
        ai_prediction=payload.ai_prediction,
        confidence=payload.confidence,
        flux_rate=payload.flux_rate,
        sector=payload.sector or "Oil and Gas",
        summary=summary,
        spectral_summary=spectral_summary
    )

    db.add(report)
    db.commit()
    db.refresh(report)

    return {
        "success": True,
        "message": "Report generated successfully",
        "report_id": report.id,
        "report_code": report.report_code
    }

@app.delete("/api/reports/{report_id}")
def delete_report(
    report_id: int,
    db: Session = Depends(get_db)
):
    """Deletes a report from PostgreSQL."""
    r = db.query(models.Report).filter(models.Report.id == report_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Report not found")
    db.delete(r)
    db.commit()
    return {"success": True, "message": "Report deleted successfully"}

# =========================================================
# 3. ALERTS MODULE ROUTES
# =========================================================

@app.get("/api/alerts")
def list_alerts(
    status: Optional[str] = None,
    severity: Optional[str] = None,
    is_read: Optional[bool] = None,
    db: Session = Depends(get_db)
):
    """Returns alerts with optional filtering."""
    query = db.query(models.Alert).order_by(desc(models.Alert.created_at))

    if status and status.lower() != "all":
        query = query.filter(models.Alert.status.ilike(status))

    if severity and severity.lower() != "all":
        query = query.filter(models.Alert.severity.ilike(severity))

    if is_read is not None:
        query = query.filter(models.Alert.is_read == is_read)

    alerts = query.all()
    results = []
    for a in alerts:
        results.append({
            "id": a.id,
            "alert_code": a.alert_code,
            "title": a.title,
            "message": a.message,
            "severity": a.severity,
            "status": a.status,
            "is_read": a.is_read,
            "location_name": a.location_name,
            "country": a.country,
            "latitude": a.latitude,
            "longitude": a.longitude,
            "confidence": a.confidence,
            "sample_id": a.sample_id,
            "analysis_id": a.analysis_id,
            "created_at": a.created_at.strftime("%Y-%m-%d %H:%M:%S") if a.created_at else None
        })
    return results

@app.get("/api/alerts/count")
def get_alert_counts(db: Session = Depends(get_db)):
    """Returns alert counts for badges and notifications."""
    total = db.query(models.Alert).count()
    active = db.query(models.Alert).filter(models.Alert.status == "Active").count()
    investigating = db.query(models.Alert).filter(models.Alert.status == "Investigating").count()
    resolved = db.query(models.Alert).filter(models.Alert.status == "Resolved").count()
    unread = db.query(models.Alert).filter(models.Alert.is_read == False).count()
    high = db.query(models.Alert).filter(models.Alert.severity == "High").count()

    return {
        "total": total,
        "active": active,
        "investigating": investigating,
        "resolved": resolved,
        "unread": unread,
        "high": high
    }

@app.post("/api/alerts")
def create_alert(
    payload: AlertCreateRequest,
    db: Session = Depends(get_db)
):
    """Creates a new alert in PostgreSQL."""
    code = f"ALT-{datetime.utcnow().year}-{str(uuid.uuid4())[:4].upper()}"

    alert = models.Alert(
        alert_code=code,
        title=payload.title,
        message=payload.message,
        severity=payload.severity or "Medium",
        status=payload.status or "Active",
        location_name=payload.location_name,
        country=payload.country,
        latitude=payload.latitude,
        longitude=payload.longitude,
        confidence=payload.confidence,
        sample_id=payload.sample_id,
        analysis_id=payload.analysis_id
    )

    db.add(alert)
    db.commit()
    db.refresh(alert)

    return {
        "success": True,
        "message": "Alert created successfully",
        "alert_id": alert.id,
        "alert_code": alert.alert_code
    }

@app.patch("/api/alerts/{alert_id}/status")
def update_alert_status(
    alert_id: int,
    payload: AlertStatusUpdate,
    db: Session = Depends(get_db)
):
    """Updates the status of an alert (Active, Investigating, Resolved)."""
    alert = db.query(models.Alert).filter(models.Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.status = payload.status
    db.commit()
    db.refresh(alert)

    return {"success": True, "alert_id": alert.id, "new_status": alert.status}

@app.patch("/api/alerts/{alert_id}/read")
def update_alert_read(
    alert_id: int,
    payload: AlertReadUpdate,
    db: Session = Depends(get_db)
):
    """Marks an alert as read or unread."""
    alert = db.query(models.Alert).filter(models.Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.is_read = payload.is_read
    db.commit()
    db.refresh(alert)

    return {"success": True, "alert_id": alert.id, "is_read": alert.is_read}

@app.post("/api/alerts/mark-all-read")
def mark_all_alerts_read(db: Session = Depends(get_db)):
    """Marks all unread alerts as read."""
    db.query(models.Alert).filter(models.Alert.is_read == False).update({"is_read": True})
    db.commit()
    return {"success": True, "message": "All alerts marked as read"}

@app.delete("/api/alerts/{alert_id}")
def delete_alert(
    alert_id: int,
    db: Session = Depends(get_db)
):
    """Deletes an alert from PostgreSQL."""
    alert = db.query(models.Alert).filter(models.Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    db.delete(alert)
    db.commit()
    return {"success": True, "message": "Alert deleted successfully"}

# =========================================================
# 4. SETTINGS MODULE ROUTES
# =========================================================

@app.get("/api/settings")
def get_user_settings(
    user_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    """Fetches user settings or provides defaults."""
    if not user_id:
        user = db.query(models.User).first()
        if user:
            user_id = user.id

    if not user_id:
        return {
            "organization": "Environmental Intelligence Institute",
            "role_title": "Environmental Analyst",
            "detection_threshold": 0.60,
            "email_notifications": True,
            "high_severity_only": False,
            "default_satellite": "Sentinel-2 L2A",
            "theme_accent": "blue"
        }

    settings = db.query(models.UserSettings).filter(models.UserSettings.user_id == user_id).first()
    user = db.query(models.User).filter(models.User.id == user_id).first()

    if not settings:
        settings = models.UserSettings(user_id=user_id)
        db.add(settings)
        db.commit()
        db.refresh(settings)

    return {
        "user_id": user_id,
        "name": user.name if user else "Researcher",
        "email": user.email if user else "",
        "organization": settings.organization,
        "role_title": settings.role_title,
        "detection_threshold": settings.detection_threshold,
        "email_notifications": settings.email_notifications,
        "high_severity_only": settings.high_severity_only,
        "default_satellite": settings.default_satellite,
        "theme_accent": settings.theme_accent
    }

@app.put("/api/settings")
def update_user_settings(
    payload: UserSettingsUpdate,
    user_id: Optional[int] = None,
    db: Session = Depends(get_db)
):
    """Updates user preferences and settings."""
    if not user_id:
        user = db.query(models.User).first()
        if user:
            user_id = user.id

    if not user_id:
        raise HTTPException(status_code=400, detail="No user found")

    settings = db.query(models.UserSettings).filter(models.UserSettings.user_id == user_id).first()
    if not settings:
        settings = models.UserSettings(user_id=user_id)
        db.add(settings)

    if payload.organization is not None:
        settings.organization = payload.organization
    if payload.role_title is not None:
        settings.role_title = payload.role_title
    if payload.detection_threshold is not None:
        settings.detection_threshold = payload.detection_threshold
    if payload.email_notifications is not None:
        settings.email_notifications = payload.email_notifications
    if payload.high_severity_only is not None:
        settings.high_severity_only = payload.high_severity_only
    if payload.default_satellite is not None:
        settings.default_satellite = payload.default_satellite
    if payload.theme_accent is not None:
        settings.theme_accent = payload.theme_accent

    db.commit()
    db.refresh(settings)

    return {"success": True, "message": "Settings updated successfully"}

@app.put("/api/settings/profile")
def update_user_profile(
    payload: UserProfileUpdate,
    db: Session = Depends(get_db)
):
    """Updates user display name, organization, and role."""
    user_id = payload.user_id
    if not user_id:
        user = db.query(models.User).first()
        if user:
            user_id = user.id

    if not user_id:
        raise HTTPException(status_code=400, detail="No user found")

    user = db.query(models.User).filter(models.User.id == user_id).first()
    if user and payload.name is not None:
        user.name = payload.name

    settings = db.query(models.UserSettings).filter(models.UserSettings.user_id == user_id).first()
    if not settings:
        settings = models.UserSettings(user_id=user_id)
        db.add(settings)

    if payload.organization is not None:
        settings.organization = payload.organization
    if payload.role_title is not None:
        settings.role_title = payload.role_title

    db.commit()

    return {"success": True, "message": "Profile updated successfully"}

# =========================================================
# 5. HOTSPOTS & DASHBOARD ROUTES
# =========================================================

@app.get("/api/hotspots")
def get_hotspots(db: Session = Depends(get_db)):
    """Returns hotspots derived directly from real PostgreSQL analysis records."""
    analyses = (
        db.query(models.Analysis)
        .order_by(desc(models.Analysis.created_at))
        .all()
    )

    hotspots = []
    for item in analyses:
        is_anomaly = item.prediction == 1
        severity = "High" if item.confidence >= 80.0 else "Medium"
        if not is_anomaly:
            severity = "Low"

        flux_rate_text = "1.37 tons/hr"
        if item.notes and "flux rate:" in item.notes.lower():
            try:
                part = item.notes.lower().split("flux rate:")[1].split("kg/hr")[0].strip()
                flux_kg = float(part)
                flux_rate_text = f"{(flux_kg / 1000.0):.2f} tons/hr"
            except Exception:
                pass

        hotspots.append({
            "id": item.id,
            "sample_id": item.sample_id,
            "location_name": item.location_name,
            "country": item.country or "Global",
            "latitude": item.latitude,
            "longitude": item.longitude,
            "satellite": item.satellite,
            "observation_date": item.observation_date or (item.created_at.strftime("%b %d, %Y") if item.created_at else "Recent"),
            "prediction": item.prediction,
            "prediction_label": item.prediction_label,
            "confidence": item.confidence,
            "severity": severity,
            "emission_rate": flux_rate_text,
            "source_type": "Sentinel-2 MSI AI Detection",
            "created_at": item.created_at.strftime("%Y-%m-%d %H:%M:%S") if item.created_at else None
        })

    positive_hotspots = [h for h in hotspots if h["prediction"] == 1]
    avg_conf = (
        sum(h["confidence"] for h in positive_hotspots) / len(positive_hotspots)
        if positive_hotspots else 0.0
    )

    return {
        "stats": {
            "total_hotspots": len(positive_hotspots),
            "high_severity": sum(1 for h in positive_hotspots if h["severity"] == "High"),
            "monitored_area_km2": 245,
            "avg_confidence": round(avg_conf, 1)
        },
        "hotspots": hotspots
    }

@app.get("/api/dashboard/summary")
def get_dashboard_summary(db: Session = Depends(get_db)):
    """Returns real-time dashboard KPIs and recent activity from PostgreSQL."""
    analyses = db.query(models.Analysis).order_by(desc(models.Analysis.created_at)).all()
    alerts = db.query(models.Alert).order_by(desc(models.Alert.created_at)).limit(5).all()

    positive_analyses = [a for a in analyses if a.prediction == 1]
    total_hotspots = len(positive_analyses)
    avg_conf = (
        sum(a.confidence for a in positive_analyses) / len(positive_analyses)
        if positive_analyses else (analyses[0].confidence if analyses else 0.0)
    )

    emissions_tph = 1.37
    if analyses and analyses[0].notes and "flux rate:" in analyses[0].notes.lower():
        try:
            part = analyses[0].notes.lower().split("flux rate:")[1].split("kg/hr")[0].strip()
            emissions_tph = round(float(part) / 1000.0, 2)
        except Exception:
            pass

    recent_alerts_data = []
    for a in alerts:
        recent_alerts_data.append({
            "id": a.id,
            "alert_code": a.alert_code,
            "title": a.title,
            "message": a.message,
            "severity": a.severity,
            "status": a.status,
            "is_read": a.is_read,
            "location_name": a.location_name,
            "country": a.country,
            "latitude": a.latitude,
            "longitude": a.longitude,
            "confidence": a.confidence,
            "created_at": a.created_at.strftime("%Y-%m-%d %H:%M:%S") if a.created_at else None
        })

    emissions_trend = [
        {
            "date": a.observation_date or (a.created_at.strftime("%b %d") if a.created_at else "Recent"),
            "emissions": emissions_tph,
            "confidence": a.confidence
        }
        for a in analyses[:7]
    ]

    return {
        "total_hotspots": total_hotspots,
        "monitored_area_km2": 2450,
        "emissions_tons_per_hr": emissions_tph,
        "avg_confidence": round(avg_conf, 1),
        "areas_analyzed": len(analyses),
        "recent_alerts": recent_alerts_data,
        "emissions_trend": emissions_trend,
        "latest_analysis": {
            "id": analyses[0].id,
            "sample_id": analyses[0].sample_id,
            "location_name": analyses[0].location_name,
            "country": analyses[0].country,
            "confidence": analyses[0].confidence,
            "prediction_label": analyses[0].prediction_label,
            "anomaly_probability": analyses[0].anomaly_probability,
            "created_at": analyses[0].created_at.strftime("%Y-%m-%d %H:%M:%S") if analyses[0].created_at else None
        } if analyses else None
    }

# =========================================================
# INITIAL DATABASE SETUP
# =========================================================

@app.on_event("startup")
def seed_initial_data():
    """Creates default user settings without inserting synthetic analyses."""
    db = next(get_db())
    try:
        user = db.query(models.User).first()

        # Seed Settings if missing
        if user and not db.query(models.UserSettings).filter_by(user_id=user.id).first():
            db.add(models.UserSettings(
                user_id=user.id,
                organization="Environmental Intelligence Institute",
                role_title="Lead Environmental Analyst"
            ))
            db.commit()

    except Exception as e:
        print("Initial seeding notice:", e)
        db.rollback()
    finally:
        db.close()