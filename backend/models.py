from datetime import datetime
from sqlalchemy import Column, Integer, String, Float, Boolean, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    firebase_uid = Column(
        String,
        unique=True,
        index=True,
        nullable=False
    )

    email = Column(
        String,
        unique=True,
        nullable=False
    )

    name = Column(
        String,
        nullable=True
    )

    # Relationships
    analyses = relationship("Analysis", back_populates="user", cascade="all, delete-orphan")
    reports = relationship("Report", back_populates="user", cascade="all, delete-orphan")
    settings = relationship("UserSettings", back_populates="user", uselist=False, cascade="all, delete-orphan")


class Analysis(Base):
    __tablename__ = "analyses"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    sample_id = Column(String, index=True, nullable=True)
    location_name = Column(String, nullable=False)
    country = Column(String, nullable=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    satellite = Column(String, default="Sentinel-2 L2A")
    tile_id = Column(String, nullable=True)
    observation_date = Column(String, nullable=True)

    # AI Model Prediction
    prediction = Column(Integer, nullable=False)  # 0 or 1
    prediction_label = Column(String, nullable=False)  # "Potential Methane Anomaly" or "Baseline / No Anomaly"
    confidence = Column(Float, nullable=False)  # e.g. 96.3
    anomaly_probability = Column(Float, nullable=False)
    baseline_probability = Column(Float, nullable=False)

    # Spectral Features (stored as JSON text containing the 27 features)
    features_json = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    user = relationship("User", back_populates="analyses")
    reports = relationship("Report", back_populates="analysis")
    alerts = relationship("Alert", back_populates="analysis")


class Report(Base):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True, index=True)
    report_code = Column(String, unique=True, index=True, nullable=False)
    title = Column(String, nullable=False)
    analysis_id = Column(Integer, ForeignKey("analyses.id", ondelete="SET NULL"), nullable=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    location_name = Column(String, nullable=False)
    country = Column(String, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    satellite = Column(String, default="Sentinel-2 L2A")
    tile_id = Column(String, nullable=True)
    observation_date = Column(String, nullable=True)

    severity = Column(String, default="Medium")  # High, Medium, Low
    ai_prediction = Column(String, nullable=False)
    confidence = Column(Float, nullable=False)
    flux_rate = Column(Float, nullable=True)  # UNEP MARS reported rate (e.g. kg/hr)
    sector = Column(String, nullable=True)  # Oil and Gas, etc.
    summary = Column(Text, nullable=True)
    spectral_summary = Column(Text, nullable=True)
    disclaimer = Column(
        Text,
        default="Sentinel-2 is not a methane-specific sensor. Findings reflect AI model anomaly classification based on Sentinel-2 multispectral reflectance patterns correlated with UNEP MARS events."
    )
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    analysis = relationship("Analysis", back_populates="reports")
    user = relationship("User", back_populates="reports")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, index=True)
    alert_code = Column(String, unique=True, index=True, nullable=False)
    title = Column(String, nullable=False)
    message = Column(Text, nullable=False)
    severity = Column(String, default="Medium")  # High, Medium, Low
    status = Column(String, default="Active")  # Active, Investigating, Resolved
    is_read = Column(Boolean, default=False)

    location_name = Column(String, nullable=False)
    country = Column(String, nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    confidence = Column(Float, nullable=True)
    sample_id = Column(String, nullable=True)
    analysis_id = Column(Integer, ForeignKey("analyses.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Relationships
    analysis = relationship("Analysis", back_populates="alerts")


class UserSettings(Base):
    __tablename__ = "user_settings"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    organization = Column(String, default="Environmental Intelligence Institute")
    role_title = Column(String, default="Environmental Analyst")
    detection_threshold = Column(Float, default=0.60)
    email_notifications = Column(Boolean, default=True)
    high_severity_only = Column(Boolean, default=False)
    default_satellite = Column(String, default="Sentinel-2 L2A")
    theme_accent = Column(String, default="blue")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    user = relationship("User", back_populates="settings")