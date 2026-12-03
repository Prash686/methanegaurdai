import json
import logging
import math
import os
import re
import tempfile
import uuid
from io import BytesIO
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, TypeAlias
from urllib.parse import urljoin, urlparse

import rasterio
import numpy as np
import requests
from dotenv import load_dotenv
from PIL import Image
from rasterio.errors import RasterioError


TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/"
    "protocol/openid-connect/token"
)
CATALOG_SEARCH_URL = "https://sh.dataspace.copernicus.eu/catalog/v1/search"
PROCESSING_API_URL = "https://sh.dataspace.copernicus.eu/process/v1"
SENTINEL_2_COLLECTION = "sentinel-2-l2a"
SENTINEL_2_BANDS = ("B02", "B03", "B04", "B08", "B11", "B12")
SENTINEL_2_REALTIME_DIR = (
        Path(__file__).resolve().parents[1] / "dataset" / "sentinel2_realtime"
)
PROCESSING_EVALSCRIPT = """//VERSION=3
function setup() {
    return {
        input: [{
            bands: ["B02", "B03", "B04", "B08", "B11", "B12"],
            units: "DN"
        }],
        output: {
            id: "default",
            bands: 6,
            sampleType: SampleType.FLOAT32
        }
    };
}

function evaluatePixel(sample) {
    return [sample.B02, sample.B03, sample.B04, sample.B08, sample.B11, sample.B12];
}
"""
REQUEST_TIMEOUT: TypeAlias = float | tuple[float, float]
logger = logging.getLogger(__name__)

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


class CopernicusAuthenticationError(RuntimeError):
    """Raised when CDSE credentials or token service are unavailable."""


class SentinelHubCatalogError(RuntimeError):
    """Raised when the Sentinel Hub Catalog API cannot complete a search."""


class SentinelHubProcessingError(RuntimeError):
    """Raised when the Sentinel Hub Processing API cannot return an image."""


class SentinelHubProcessingTimeoutError(SentinelHubProcessingError):
    """Raised when a Processing API request times out."""


class Sentinel2RasterValidationError(SentinelHubProcessingError):
    """Raised when the Processing API response is not a valid Sentinel-2 raster."""


class Sentinel2StorageError(RuntimeError):
    """Raised when downloaded imagery or metadata cannot be saved safely."""


def _get_credential(*names: str) -> str | None:
    for name in names:
        value = os.getenv(name)
        if value and value.strip():
            return value.strip()
    return None


def get_copernicus_access_token(
    timeout: REQUEST_TIMEOUT = (5.0, 20.0),
) -> str:
    """Request an OAuth2 client-credentials token from Copernicus Data Space."""
    client_id = _get_credential("COPERNICUS_CLIENT_ID", "COPERNICUS_Client_ID")
    client_secret = _get_credential(
        "COPERNICUS_CLIENT_SECRET",
        "COPERNICUS_Client_Secret",
    )
    if not client_id or not client_secret:
        raise CopernicusAuthenticationError(
            "Copernicus credentials are not configured in backend/.env."
        )

    try:
        response = requests.post(
            TOKEN_URL,
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Accept": "application/json"},
            timeout=timeout,
        )
    except requests.exceptions.Timeout as exc:
        raise CopernicusAuthenticationError(
            "Timed out while contacting the Copernicus identity service."
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise CopernicusAuthenticationError(
            "Could not reach the Copernicus identity service."
        ) from exc

    if not response.ok:
        raise CopernicusAuthenticationError(
            f"Copernicus authentication failed (HTTP {response.status_code})."
        )

    try:
        token_response = response.json()
    except (ValueError, requests.exceptions.JSONDecodeError) as exc:
        raise CopernicusAuthenticationError(
            "Copernicus identity service returned an invalid response."
        ) from exc

    if not isinstance(token_response, dict):
        raise CopernicusAuthenticationError(
            "Copernicus identity service returned an invalid response."
        )

    access_token = token_response.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise CopernicusAuthenticationError(
            "Copernicus identity service did not return an access token."
        )

    return access_token


def _catalog_request(
    method: str,
    url: str,
    access_token: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/geo+json, application/json",
    }

    try:
        if method == "POST":
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=(5.0, 30.0),
            )
        else:
            response = requests.get(
                url,
                headers=headers,
                timeout=(5.0, 30.0),
            )
    except requests.exceptions.Timeout as exc:
        logger.warning("Sentinel Hub Catalog request timed out.")
        raise SentinelHubCatalogError(
            "Timed out while searching the Sentinel Hub Catalog."
        ) from exc
    except requests.exceptions.RequestException as exc:
        logger.warning(
            "Sentinel Hub Catalog request failed (%s).",
            type(exc).__name__,
        )
        raise SentinelHubCatalogError(
            "Could not reach the Sentinel Hub Catalog."
        ) from exc

    if not response.ok:
        logger.warning(
            "Sentinel Hub Catalog returned HTTP %s.",
            response.status_code,
        )
        raise SentinelHubCatalogError(
            f"Sentinel Hub Catalog search failed (HTTP {response.status_code})."
        )

    try:
        data = response.json()
    except (ValueError, requests.exceptions.JSONDecodeError) as exc:
        logger.warning("Sentinel Hub Catalog returned invalid JSON.")
        raise SentinelHubCatalogError(
            "Sentinel Hub Catalog returned an invalid response."
        ) from exc

    if not isinstance(data, dict) or not isinstance(data.get("features", []), list):
        logger.warning("Sentinel Hub Catalog returned an invalid feature collection.")
        raise SentinelHubCatalogError(
            "Sentinel Hub Catalog returned an invalid response."
        )
    return data


def _next_catalog_request(
    data: dict[str, Any],
    current_payload: dict[str, Any],
) -> tuple[str, str, dict[str, Any] | None] | None:
    context = data.get("context")
    if isinstance(context, dict) and context.get("next") is not None:
        next_payload = dict(current_payload)
        next_payload["next"] = context["next"]
        return "POST", CATALOG_SEARCH_URL, next_payload

    next_link = next(
        (
            link
            for link in data.get("links", [])
            if isinstance(link, dict) and link.get("rel") == "next"
        ),
        None,
    )
    if not next_link or not isinstance(next_link.get("href"), str):
        return None

    next_url = urljoin(CATALOG_SEARCH_URL, next_link["href"])
    parsed_url = urlparse(next_url)
    catalog_url = urlparse(CATALOG_SEARCH_URL)
    if parsed_url.scheme != "https" or parsed_url.netloc != catalog_url.netloc:
        raise SentinelHubCatalogError(
            "Catalog returned an invalid pagination link."
        )

    method = str(next_link.get("method", "GET")).upper()
    if method == "GET":
        return method, next_url, None
    if method == "POST":
        body = next_link.get("body")
        return method, next_url, body if isinstance(body, dict) else current_payload
    raise SentinelHubCatalogError("Catalog returned an unsupported pagination method.")


def _scene_metadata(feature: dict[str, Any], max_cloud_cover: float) -> dict[str, Any] | None:
    properties = feature.get("properties")
    if not isinstance(properties, dict):
        return None

    try:
        cloud_cover = float(properties["eo:cloud_cover"])
    except (KeyError, TypeError, ValueError):
        return None
    if not math.isfinite(cloud_cover) or cloud_cover > max_cloud_cover:
        return None

    scene_id = feature.get("id")
    acquisition_datetime = properties.get("datetime") or properties.get("start_datetime")
    if not scene_id or not acquisition_datetime:
        return None

    property_keys = (
        "datetime",
        "start_datetime",
        "end_datetime",
        "eo:cloud_cover",
        "platform",
        "constellation",
        "instruments",
        "s2:mgrs_tile",
        "s2:product_uri",
        "s2:datatake_id",
        "s2:processing_baseline",
        "s2:datastrip_id",
        "s2:relative_orbit",
        "processing:version",
    )
    metadata = {key: properties[key] for key in property_keys if key in properties}

    source_assets = feature.get("assets")
    assets = {}
    if isinstance(source_assets, dict):
        for name, asset in source_assets.items():
            if isinstance(asset, dict):
                assets[name] = {
                    key: asset[key]
                    for key in ("href", "type", "title", "roles")
                    if key in asset
                }

    return {
        "scene_id": scene_id,
        "product_id": properties.get("s2:product_uri") or scene_id,
        "collection": feature.get("collection", SENTINEL_2_COLLECTION),
        "datetime": acquisition_datetime,
        "cloud_cover": cloud_cover,
        "bbox": feature.get("bbox"),
        "geometry": feature.get("geometry"),
        "properties": metadata,
        "assets": assets,
    }


def _scene_sort_key(scene: dict[str, Any]) -> datetime:
    value = scene.get("datetime")
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return datetime.min.replace(tzinfo=timezone.utc)


def search_sentinel2_scenes(
    bbox: list[float],
    start_datetime: str,
    end_datetime: str,
    max_cloud_cover: float = 20,
) -> list[dict[str, Any]]:
    """Search Sentinel-2 L2A Catalog scenes and return processing metadata."""
    if len(bbox) != 4:
        raise ValueError("bbox must contain [min_lon, min_lat, max_lon, max_lat].")

    min_lon, min_lat, max_lon, max_lat = map(float, bbox)
    if not (
        -180 <= min_lon < max_lon <= 180
        and -90 <= min_lat < max_lat <= 90
    ):
        raise ValueError("bbox must be a valid WGS84 bounding box.")
    if not math.isfinite(max_cloud_cover) or not 0 <= max_cloud_cover <= 100:
        raise ValueError("max_cloud_cover must be between 0 and 100.")

    try:
        start = datetime.fromisoformat(start_datetime.replace("Z", "+00:00"))
        end = datetime.fromisoformat(end_datetime.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("start_datetime and end_datetime must be ISO-8601 values.") from exc
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if start > end:
        raise ValueError("start_datetime must not be after end_datetime.")

    payload: dict[str, Any] = {
        "collections": [SENTINEL_2_COLLECTION],
        "bbox": [min_lon, min_lat, max_lon, max_lat],
        "datetime": f"{start.isoformat().replace('+00:00', 'Z')}/{end.isoformat().replace('+00:00', 'Z')}",
        "limit": 100,
        "filter": {
            "op": "<=",
            "args": [{"property": "eo:cloud_cover"}, max_cloud_cover],
        },
        "filter-lang": "cql2-json",
    }

    access_token = get_copernicus_access_token()
    request_state: tuple[str, str, dict[str, Any] | None] | None = (
        "POST",
        CATALOG_SEARCH_URL,
        payload,
    )
    seen_requests: set[tuple[str, str, str]] = set()
    scenes: list[dict[str, Any]] = []
    page_count = 0

    while request_state:
        method, url, request_payload = request_state
        request_key = (
            method,
            url,
            repr(sorted((request_payload or {}).items())),
        )
        if request_key in seen_requests:
            raise SentinelHubCatalogError("Catalog returned a repeated pagination link.")
        seen_requests.add(request_key)

        data = _catalog_request(method, url, access_token, request_payload)
        page_count += 1
        for feature in data.get("features", []):
            if isinstance(feature, dict):
                scene = _scene_metadata(feature, max_cloud_cover)
                if scene:
                    scenes.append(scene)

        request_state = _next_catalog_request(
            data,
            request_payload if request_payload is not None else payload,
        )

    scenes.sort(key=_scene_sort_key, reverse=True)
    logger.info(
        "Sentinel-2 Catalog search completed: %d scenes across %d page(s).",
        len(scenes),
        page_count,
    )
    return scenes


def create_sentinel2_output_path(scene_id: str) -> Path:
    """Create a unique output path under the realtime Sentinel-2 dataset folder."""
    safe_scene_id = re.sub(r"[^A-Za-z0-9._-]+", "_", scene_id).strip("._-")
    if not safe_scene_id:
        safe_scene_id = "scene"
    safe_scene_id = safe_scene_id[:120]

    try:
        SENTINEL_2_REALTIME_DIR.mkdir(parents=True, exist_ok=True)
        while True:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            unique_id = uuid.uuid4().hex[:8]
            output_path = SENTINEL_2_REALTIME_DIR / (
                f"sentinel2_{safe_scene_id}_{timestamp}_{unique_id}.tif"
            )
            if not output_path.exists() and not output_path.with_suffix(".json").exists():
                return output_path
    except OSError as exc:
        logger.exception("Could not prepare the realtime Sentinel-2 output directory.")
        raise Sentinel2StorageError(
            "Could not prepare storage for Sentinel-2 imagery."
        ) from exc


def _parse_utc_datetime(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("Datetime values must be valid ISO-8601 strings.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_utc_datetime(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def _processing_time_range(
    start_datetime: str,
    end_datetime: str,
    scene: dict[str, Any] | None,
) -> tuple[str, str]:
    start = _parse_utc_datetime(start_datetime)
    end = _parse_utc_datetime(end_datetime)
    if start > end:
        raise ValueError("start_datetime must not be after end_datetime.")

    if scene is None:
        return _format_utc_datetime(start), _format_utc_datetime(end)

    acquisition_datetime = scene.get("datetime")
    if not acquisition_datetime:
        raise ValueError("The selected Catalog scene has no acquisition datetime.")
    acquisition = _parse_utc_datetime(acquisition_datetime)
    if not start <= acquisition <= end:
        raise ValueError("The selected Catalog scene is outside the requested date range.")

    return (
        _format_utc_datetime(acquisition - timedelta(seconds=1)),
        _format_utc_datetime(acquisition + timedelta(seconds=1)),
    )


def _build_processing_payload(
    bbox: list[float],
    from_datetime: str,
    to_datetime: str,
    width: int,
    height: int,
    max_cloud_cover: float,
) -> dict[str, Any]:
    return {
        "input": {
            "bounds": {
                "properties": {
                    "crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
                },
                "bbox": bbox,
            },
            "data": [
                {
                    "type": SENTINEL_2_COLLECTION,
                    "dataFilter": {
                        "timeRange": {
                            "from": from_datetime,
                            "to": to_datetime,
                        },
                        "maxCloudCoverage": max_cloud_cover,
                        "mosaickingOrder": "mostRecent",
                    },
                    "processing": {"harmonizeValues": "false"},
                }
            ],
        },
        "output": {
            "width": width,
            "height": height,
            "responses": [
                {
                    "identifier": "default",
                    "format": {"type": "image/tiff"},
                }
            ],
        },
        "evalscript": PROCESSING_EVALSCRIPT,
    }


def _validate_and_tag_raster(
    raster_path: Path,
    width: int,
    height: int,
    scene: dict[str, Any],
) -> dict[str, Any]:
    if not raster_path.exists() or raster_path.stat().st_size <= 0:
        raise Sentinel2RasterValidationError(
            "Processing API returned an empty GeoTIFF."
        )

    try:
        with rasterio.open(raster_path, "r+") as raster:
            if raster.count not in (4, len(SENTINEL_2_BANDS)):
                raise Sentinel2RasterValidationError(
                    "Downloaded GeoTIFF must contain four or six Sentinel-2 bands."
                )
            if raster.width != width or raster.height != height:
                raise Sentinel2RasterValidationError(
                    "Downloaded GeoTIFF dimensions do not match the request."
                )
            if any(dtype != "float32" for dtype in raster.dtypes):
                raise Sentinel2RasterValidationError(
                    "Downloaded GeoTIFF does not contain FLOAT32 bands."
                )
            if raster.crs is None:
                raise Sentinel2RasterValidationError(
                    "Downloaded GeoTIFF has no coordinate reference system."
                )
            if raster.transform.is_identity or raster.transform.determinant == 0:
                raise Sentinel2RasterValidationError(
                    "Downloaded GeoTIFF has invalid georeferencing."
                )

            for index, band_name in enumerate(SENTINEL_2_BANDS, start=1):
                raster.set_band_description(index, band_name)
            raster.update_tags(
                source="Copernicus Data Space",
                scene_id=str(scene.get("scene_id", "")),
                band_order=",".join(SENTINEL_2_BANDS),
            )
            return {
                "width": raster.width,
                "height": raster.height,
                "crs": raster.crs.to_string(),
                "transform": list(raster.transform),
                "band_descriptions": list(raster.descriptions),
                "dtypes": list(raster.dtypes),
            }
    except Sentinel2RasterValidationError:
        raise
    except (RasterioError, OSError, ValueError) as exc:
        logger.warning("Rasterio could not validate the Processing API response (%s).", type(exc).__name__)
        raise Sentinel2RasterValidationError(
            "Processing API response is not a valid GeoTIFF."
        ) from exc


def download_sentinel2_geotiff(
    bbox: list[float],
    start_datetime: str,
    end_datetime: str,
    output_path: str | Path,
    width: int = 512,
    height: int = 512,
    max_cloud_cover: float = 20.0,
    scene: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Download a Catalog-selected scene as a six-band GeoTIFF.

    Processing API selects by AOI and time range rather than STAC item ID, so a
    Catalog scene is pinned with a one-second window around its acquisition time.
    """
    if len(bbox) != 4:
        raise ValueError("bbox must contain [min_lon, min_lat, max_lon, max_lat].")
    min_lon, min_lat, max_lon, max_lat = map(float, bbox)
    if not (
        -180 <= min_lon < max_lon <= 180
        and -90 <= min_lat < max_lat <= 90
    ):
        raise ValueError("bbox must be a valid WGS84 bounding box.")
    if not 1 <= width <= 2500 or not 1 <= height <= 2500:
        raise ValueError("width and height must be between 1 and 2500 pixels.")
    if not math.isfinite(max_cloud_cover) or not 0 <= max_cloud_cover <= 100:
        raise ValueError("max_cloud_cover must be between 0 and 100.")
    if scene is not None:
        try:
            scene_cloud_cover = float(scene["cloud_cover"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("The selected Catalog scene has no valid cloud coverage.") from exc
        if not math.isfinite(scene_cloud_cover) or scene_cloud_cover > max_cloud_cover:
            raise ValueError("The selected Catalog scene exceeds max_cloud_cover.")

    from_datetime, to_datetime = _processing_time_range(
        start_datetime,
        end_datetime,
        scene,
    )
    normalized_bbox = [min_lon, min_lat, max_lon, max_lat]
    payload = _build_processing_payload(
        normalized_bbox,
        from_datetime,
        to_datetime,
        width,
        height,
        max_cloud_cover,
    )
    access_token = get_copernicus_access_token()

    try:
        response = requests.post(
            PROCESSING_API_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "image/tiff",
            },
            json=payload,
            timeout=(10.0, 120.0),
        )
    except requests.exceptions.Timeout as exc:
        logger.warning("Sentinel Hub Processing API request timed out.")
        raise SentinelHubProcessingTimeoutError(
            "Timed out while requesting Sentinel-2 imagery."
        ) from exc
    except requests.exceptions.RequestException as exc:
        logger.warning(
            "Sentinel Hub Processing API request failed (%s).",
            type(exc).__name__,
        )
        raise SentinelHubProcessingError(
            "Could not reach the Sentinel Hub Processing API."
        ) from exc

    if not response.ok:
        logger.warning(
            "Sentinel Hub Processing API returned HTTP %s.",
            response.status_code,
        )
        raise SentinelHubProcessingError(
            f"Sentinel Hub Processing API failed (HTTP {response.status_code})."
        )
    if not response.content:
        logger.warning("Sentinel Hub Processing API returned an empty response.")
        raise Sentinel2RasterValidationError(
            "Processing API returned an empty response."
        )

    output_path = Path(output_path)
    metadata_path = output_path.with_suffix(".json")
    temporary_raster: Path | None = None
    temporary_metadata: Path | None = None
    output_created = False
    metadata_created = False
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.exists() or metadata_path.exists():
            raise Sentinel2StorageError(
                "The requested output path already exists; refusing to overwrite it."
            )

        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".tif",
            prefix=".sentinel2-",
            dir=output_path.parent,
            delete=False,
        ) as temporary_file:
            temporary_raster = Path(temporary_file.name)
            temporary_file.write(response.content)

        raster_info = _validate_and_tag_raster(
            temporary_raster,
            width,
            height,
            scene or {},
        )
        os.rename(temporary_raster, output_path)
        temporary_raster = None
        output_created = True

        metadata = {
            "scene_id": scene.get("scene_id") if scene else None,
            "product_id": scene.get("product_id") if scene else None,
            "collection": SENTINEL_2_COLLECTION,
            "acquisition_datetime": scene.get("datetime") if scene else None,
            "cloud_cover": scene.get("cloud_cover") if scene else max_cloud_cover,
            "bbox": normalized_bbox,
            "bands": list(SENTINEL_2_BANDS),
            "width": raster_info["width"],
            "height": raster_info["height"],
            "crs": raster_info["crs"],
            "transform": raster_info["transform"],
            "band_descriptions": raster_info["band_descriptions"],
            "source": "Copernicus Data Space",
            "processing_level": "Sentinel-2 L2A",
        }
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".json",
            prefix=".sentinel2-metadata-",
            dir=output_path.parent,
            delete=False,
        ) as temporary_file:
            temporary_metadata = Path(temporary_file.name)
            json.dump(metadata, temporary_file, indent=2, allow_nan=False)
            temporary_file.write("\n")
        os.rename(temporary_metadata, metadata_path)
        temporary_metadata = None
        metadata_created = True
    except Sentinel2RasterValidationError:
        raise
    except Sentinel2StorageError:
        if output_created:
            output_path.unlink(missing_ok=True)
        if metadata_created:
            metadata_path.unlink(missing_ok=True)
        raise
    except (OSError, TypeError, ValueError) as exc:
        logger.exception("Could not save Sentinel-2 imagery or scene metadata.")
        if output_created:
            output_path.unlink(missing_ok=True)
        if metadata_created:
            metadata_path.unlink(missing_ok=True)
        raise Sentinel2StorageError(
            "Could not save Sentinel-2 imagery or scene metadata."
        ) from exc
    finally:
        if temporary_raster is not None:
            temporary_raster.unlink(missing_ok=True)
        if temporary_metadata is not None:
            temporary_metadata.unlink(missing_ok=True)

    return {
        "file": str(output_path),
        "metadata_file": str(metadata_path),
        **raster_info,
    }


def get_sentinel2_realtime_file(filename: str) -> Path:
    """Resolve a TIFF filename without allowing access outside the realtime folder."""
    if Path(filename).name != filename or Path(filename).suffix.lower() != ".tif":
        raise ValueError("Invalid Sentinel-2 image filename.")

    output_root = SENTINEL_2_REALTIME_DIR.resolve()
    image_path = (output_root / filename).resolve()
    if image_path.parent != output_root:
        raise ValueError("Invalid Sentinel-2 image filename.")
    if not image_path.is_file():
        raise FileNotFoundError("Sentinel-2 image was not found.")
    return image_path


def render_sentinel2_preview_png(filename: str, band: str | None = None) -> bytes:
    """Render a true-color preview or one Sentinel-2 band as a grayscale PNG."""
    image_path = get_sentinel2_realtime_file(filename)
    try:
        with rasterio.open(image_path) as raster:
            if raster.count not in (4, len(SENTINEL_2_BANDS)):
                raise Sentinel2RasterValidationError(
                    "Sentinel-2 image must contain four or six bands."
                )
            available_bands = SENTINEL_2_BANDS[:raster.count]
            if raster.descriptions != available_bands:
                raise Sentinel2RasterValidationError(
                    "Sentinel-2 image band order is invalid."
                )

            if band is not None and band not in available_bands:
                raise Sentinel2RasterValidationError(
                    f"Sentinel-2 image does not contain band {band}."
                )
            indexes = (
                [available_bands.index(band) + 1]
                if band is not None
                else [
                    available_bands.index(name) + 1
                    for name in ("B04", "B03", "B02")
                ]
            )
            channels = [
                raster.read(index, masked=True).filled(np.nan).astype(np.float32)
                for index in indexes
            ]

        preview_channels = []
        for channel in channels:
            valid = np.isfinite(channel)
            if not valid.any():
                raise Sentinel2RasterValidationError(
                    "Sentinel-2 image contains no valid pixels for preview."
                )
            low, high = np.percentile(channel[valid], (2, 98))
            if not np.isfinite(low) or not np.isfinite(high) or high <= low:
                stretched = np.zeros(channel.shape, dtype=np.uint8)
            else:
                normalized = np.clip((channel - low) / (high - low), 0, 1)
                normalized = np.nan_to_num(normalized, nan=0.0)
                stretched = (np.power(normalized, 1 / 2.2) * 255).astype(np.uint8)
            preview_channels.append(stretched)

        rgb = (
                np.repeat(preview_channels[0][..., np.newaxis], 3, axis=-1)
                if band is not None
                else np.stack(preview_channels, axis=-1)
        )
        preview = Image.fromarray(rgb)
        buffer = BytesIO()
        preview.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()
    except Sentinel2RasterValidationError:
        raise
    except (RasterioError, OSError, ValueError) as exc:
        logger.warning(
            "Could not render Sentinel-2 preview (%s).",
            type(exc).__name__,
        )
        raise Sentinel2RasterValidationError(
            "Could not render a preview for this Sentinel-2 image."
        ) from exc