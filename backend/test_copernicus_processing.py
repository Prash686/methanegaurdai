"""Live integration check for Copernicus Catalog and Processing APIs."""

import argparse
import json
from datetime import date
from pathlib import Path

import rasterio

from services.copernicus_service import (
    SENTINEL_2_BANDS,
    create_sentinel2_output_path,
    download_sentinel2_geotiff,
    search_sentinel2_scenes,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download a real Sentinel-2 L2A scene and validate its GeoTIFF."
    )
    parser.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        required=True,
        metavar=("MIN_LON", "MIN_LAT", "MAX_LON", "MAX_LAT"),
    )
    parser.add_argument("--start-date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--end-date", required=True, help="YYYY-MM-DD")
    parser.add_argument("--max-cloud-cover", type=float, default=20.0)
    parser.add_argument("--width", type=int, default=512)
    parser.add_argument("--height", type=int, default=512)
    args = parser.parse_args()

    try:
        start_date = date.fromisoformat(args.start_date)
        end_date = date.fromisoformat(args.end_date)
    except ValueError as exc:
        parser.error(f"Dates must use YYYY-MM-DD format: {exc}")
    if start_date > end_date:
        parser.error("--start-date must not be after --end-date")
    return args


def main() -> None:
    args = parse_args()
    start_datetime = f"{args.start_date}T00:00:00Z"
    end_datetime = f"{args.end_date}T23:59:59Z"

    scenes = search_sentinel2_scenes(
        bbox=args.bbox,
        start_datetime=start_datetime,
        end_datetime=end_datetime,
        max_cloud_cover=args.max_cloud_cover,
    )
    if not scenes:
        raise SystemExit("No suitable Sentinel-2 L2A scene matched this request.")

    scene = scenes[0]
    result = download_sentinel2_geotiff(
        bbox=args.bbox,
        start_datetime=start_datetime,
        end_datetime=end_datetime,
        output_path=create_sentinel2_output_path(scene["scene_id"]),
        width=args.width,
        height=args.height,
        max_cloud_cover=args.max_cloud_cover,
        scene=scene,
    )

    raster_path = Path(result["file"])
    metadata_path = Path(result["metadata_file"])
    assert raster_path.is_file() and raster_path.stat().st_size > 0
    assert metadata_path.is_file() and metadata_path.stat().st_size > 0
    with rasterio.open(raster_path) as raster:
        assert raster.count == len(SENTINEL_2_BANDS)
        assert (raster.width, raster.height) == (args.width, args.height)
        assert raster.descriptions == SENTINEL_2_BANDS
        assert raster.crs is not None
        assert not raster.transform.is_identity

    with metadata_path.open(encoding="utf-8") as metadata_file:
        metadata = json.load(metadata_file)
    assert metadata["scene_id"] == scene["scene_id"]
    assert metadata["bands"] == list(SENTINEL_2_BANDS)
    assert metadata["cloud_cover"] <= args.max_cloud_cover

    print(json.dumps({
        "success": True,
        "scene_id": scene["scene_id"],
        "acquisition_datetime": scene["datetime"],
        "cloud_cover": scene["cloud_cover"],
        "bands": list(SENTINEL_2_BANDS),
        "width": result["width"],
        "height": result["height"],
        "file": str(raster_path),
        "metadata_file": str(metadata_path),
    }, indent=2))


if __name__ == "__main__":
    main()