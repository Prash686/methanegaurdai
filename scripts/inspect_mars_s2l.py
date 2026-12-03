#!/usr/bin/env python3
"""Inspect MARS-S2L metadata and prepare a Sentinel-2 sample manifest.

Only the documented metadata CSV ``validated_images_all.csv`` is fetched. Its
exact size is checked against the hard cap before opening the download URL.
Image, mask, archive, Parquet, and model files are never downloaded.
"""

from __future__ import annotations

import csv
import json
import random
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


DATASET = "UNEP-IMEO/MARS-S2L"
REVISION = "main"
MAX_METADATA_SIZE_MB = 100
MAX_METADATA_SIZE_BYTES = MAX_METADATA_SIZE_MB * 1_000_000
METADATA_FILE = "validated_images_all.csv"
TARGET_PER_CLASS = 500
RANDOM_SEED = 42
BASE_DIR = Path(__file__).resolve().parents[1]
OUTPUT_DIR = BASE_DIR / "dataset" / "mars_s2l"
SUMMARY_PATH = OUTPUT_DIR / "metadata_inspection.json"
FILTERED_PATH = OUTPUT_DIR / "mars_s2l_filtered_1000.csv"
MANIFEST_PATH = OUTPUT_DIR / "image_download_manifest.csv"
README_PATH = OUTPUT_DIR / "README.md"
USER_AGENT = "MethaneGuardAI-MARS-S2L-metadata-inspector/1.0"


def api_url(path: str = "") -> str:
    quoted_repo = urllib.parse.quote(DATASET, safe="/")
    quoted_path = urllib.parse.quote(path, safe="/")
    suffix = f"/{quoted_path}" if quoted_path else ""
    return (
        f"https://huggingface.co/api/datasets/{quoted_repo}"
        f"/tree/{REVISION}{suffix}?expand=true&recursive=false"
    )


def http_request(url: str, *, method: str = "GET") -> urllib.request.Request:
    return urllib.request.Request(
        url,
        method=method,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*"},
    )


def get_json(url: str) -> Any:
    with urllib.request.urlopen(http_request(url), timeout=60) as response:
        return json.load(response)


def list_repository_entries() -> list[dict[str, Any]]:
    """List the root and immediate directory contents, without walking imagery."""
    root = get_json(api_url())
    if not isinstance(root, list):
        raise RuntimeError("Hugging Face returned an unexpected repository listing.")

    entries = list(root)
    top_level_dirs = {
        item.get("path")
        for item in root
        if item.get("type") == "directory" and item.get("path")
    }
    # These are the only useful metadata directories documented by the repo.
    # Their immediate listings identify metadata tables and bulky data/model
    # directories; the image/model trees themselves are intentionally not walked.
    for directory in sorted(top_level_dirs & {"cloudsen12_data", "data", "trained_models"}):
        children = get_json(api_url(directory))
        if isinstance(children, list):
            entries.extend(children)
    return entries


def mb(size_bytes: int | None) -> float | None:
    return round(size_bytes / (1024 * 1024), 3) if size_bytes is not None else None


def summarize_entry(item: dict[str, Any]) -> dict[str, Any]:
    size = item.get("size")
    name = str(item.get("path", ""))
    suffix = Path(name).suffix.lower()
    return {
        "path": name,
        "type": item.get("type"),
        "size_bytes": size,
        "size_mb": mb(size) if isinstance(size, int) else None,
        "extension": suffix or None,
    }


def download_metadata(path: str, expected_bytes: int, destination: Path) -> int:
    """Download one explicitly allowed CSV, enforcing the cap while streaming."""
    if path != METADATA_FILE or Path(path).suffix.lower() != ".csv":
        raise RuntimeError(f"Refusing to download unapproved metadata path: {path}")
    if not isinstance(expected_bytes, int) or expected_bytes < 0:
        raise RuntimeError("Remote metadata size is missing; refusing to download.")
    if expected_bytes > MAX_METADATA_SIZE_BYTES:
        raise RuntimeError(
            f"{path} is {expected_bytes} bytes, above the "
            f"{MAX_METADATA_SIZE_MB} MB metadata limit."
        )

    quoted_repo = urllib.parse.quote(DATASET, safe="/")
    quoted_path = urllib.parse.quote(path, safe="/")
    url = f"https://huggingface.co/datasets/{quoted_repo}/resolve/{REVISION}/{quoted_path}"
    total = 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(http_request(url), timeout=120) as response:
        header_size = response.headers.get("Content-Length")
        if header_size and int(header_size) > MAX_METADATA_SIZE_BYTES:
            raise RuntimeError("Download response exceeds the metadata size limit.")
        with destination.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_METADATA_SIZE_BYTES or total > expected_bytes:
                    raise RuntimeError("Download exceeded its preflight size limit.")
                output.write(chunk)
    if total != expected_bytes:
        raise RuntimeError(
            f"Downloaded {total} bytes but repository metadata advertised "
            f"{expected_bytes} bytes."
        )
    return total


def missing(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def value_kind(value: str) -> str:
    text = value.strip()
    if not text:
        return "empty"
    if text.casefold() in {"true", "false"}:
        return "boolean"
    try:
        int(text)
        return "integer"
    except ValueError:
        pass
    try:
        float(text)
        return "number"
    except ValueError:
        return "string"


def inferred_kind(kinds: set[str]) -> str:
    kinds = kinds - {"empty"}
    if not kinds:
        return "empty"
    if len(kinds) == 1:
        return next(iter(kinds))
    if kinds <= {"integer", "number"}:
        return "number"
    return "mixed"


def parse_plume_label(value: Any) -> bool | None:
    text = str(value).strip().casefold()
    if text in {"true", "1"}:
        return True
    if text in {"false", "0"}:
        return False
    return None


def parse_datetime(value: Any) -> datetime | None:
    if missing(value):
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed


def documented_class(value: Any) -> tuple[str, str] | None:
    parsed = parse_plume_label(value)
    if parsed is True:
        return "methane plume present in image", "positive"
    if parsed is False:
        return "no methane plume present in image", "control"
    return None


def observed_schema(csv_path: Path) -> dict[str, Any]:
    row_count = 0
    type_values: dict[str, set[str]] = defaultdict(set)
    satellite_values: Counter[str] = Counter()
    label_values: Counter[str] = Counter()
    sectors: Counter[str] = Counter()
    countries: Counter[str] = Counter()
    split_values: Counter[str] = Counter()
    sentinel_counts: Counter[str] = Counter()
    sentinel_sectors: Counter[str] = Counter()
    sentinel_groups: set[str] = set()
    dates: list[datetime] = []
    reference_counts: Counter[str] = Counter()
    invalid_coordinate_rows = 0
    columns: list[str] = []

    with csv_path.open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        columns = list(reader.fieldnames or [])
        required = {"satellite", "isplume"}
        absent = sorted(required - set(columns))
        if absent:
            raise RuntimeError(
                "The downloaded metadata is missing documented fields: "
                + ", ".join(absent)
            )

        for row in reader:
            row_count += 1
            for column, value in row.items():
                type_values[column].add(value_kind(value or ""))

            satellite = (row.get("satellite") or "").strip()
            label = (row.get("isplume") or "").strip()
            sector = (row.get("sector") or "").strip()
            country = (row.get("country") or "").strip()
            split_name = (row.get("split_name") or "").strip()
            for reference_field in ("s2path", "plumepath", "cloudmaskpath", "ch4path"):
                if not missing(row.get(reference_field)):
                    reference_counts[reference_field] += 1
            if satellite:
                satellite_values[satellite] += 1
            if label:
                label_values[label] += 1
            if sector:
                sectors[sector] += 1
            if country:
                countries[country] += 1
            if split_name:
                split_values[split_name] += 1

            is_s2 = satellite.upper() in {"S2A", "S2B", "S2C"}
            if not is_s2:
                continue
            if missing(row.get("lat")) or missing(row.get("lon")):
                invalid_coordinate_rows += 1
            else:
                sentinel_counts[label] += 1
                sentinel_sectors[sector or "(missing)"] += 1
                group_id = row.get("id_location")
                if not missing(group_id):
                    sentinel_groups.add(str(group_id).strip())
                parsed_date = parse_datetime(row.get("tile_date"))
                if parsed_date:
                    dates.append(parsed_date)

    sat_values = sorted(satellite_values)
    label_field = "isplume" if "isplume" in columns else None
    geo_fields = [field for field in ("lat", "lon", "country") if field in columns]
    sector_fields = [field for field in ("sector", "id_location", "location_name") if field in columns]
    image_fields = [field for field in ("s2path", "tile", "background_image_tile") if field in columns]
    mask_fields = [
        field for field in ("plumepath", "cloudmaskpath", "plume") if field in columns
    ]

    return {
        "metadata_records_inspected": row_count,
        "columns": columns,
        "data_types": {key: inferred_kind(value) for key, value in type_values.items()},
        "unique_satellite_platform_values": sat_values,
        "satellite_platform_row_counts": dict(sorted(satellite_values.items())),
        "unique_label_values": sorted(label_values),
        "label_row_counts": dict(sorted(label_values.items())),
        "label_field": label_field,
        "unique_sector_values": sorted(sectors),
        "sector_row_counts": dict(sorted(sectors.items())),
        "split_row_counts": dict(sorted(split_values.items())),
        "geographic_fields_available": geo_fields,
        "country_count": len(countries),
        "countries": sorted(countries),
        "sector_source_fields_available": sector_fields,
        "image_reference_fields_available": image_fields,
        "mask_or_plume_reference_fields_available": mask_fields,
        "nonempty_image_reference_row_counts": dict(sorted(reference_counts.items())),
        "mask_reference_types": {
            "plumepath": "plume-mask reference for positive samples",
            "cloudmaskpath": "cloud-mask reference",
            "plume": "plume extent geometry in WKT",
        },
        "sentinel2_platform_values": sorted(
            value for value in sat_values if value.upper() in {"S2A", "S2B", "S2C"}
        ),
        "sentinel2_row_counts_by_original_label": dict(sorted(sentinel_counts.items())),
        "sentinel2_sector_row_counts": dict(sorted(sentinel_sectors.items())),
        "sentinel2_group_count": len(sentinel_groups),
        "sentinel2_rows_missing_coordinates": invalid_coordinate_rows,
        "sentinel2_date_range": {
            "start": min(dates).date().isoformat() if dates else None,
            "end": max(dates).date().isoformat() if dates else None,
        },
        "mining_specific_filtering_possible": False,
        "mining_filter_note": (
            "The metadata has a Coal sector value but no mine or facility identifier. "
            "Coal-sector rows can be counted/prioritized; samples cannot be verified "
            "as mining-specific from these fields alone."
        ),
    }


def reservoir_add(
    bucket: list[dict[str, str]],
    item: dict[str, str],
    seen: int,
    limit: int,
    rng: random.Random,
) -> None:
    if len(bucket) < limit:
        bucket.append(item)
        return
    index = rng.randrange(seen)
    if index < limit:
        bucket[index] = item


def select_samples(csv_path: Path, schema: dict[str, Any]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Take a balanced, deterministic, group-aware sample without image duplicates."""
    class_counts = Counter()
    coal_counts = Counter()
    group_keys: dict[str, set[str]] = {"positive": set(), "control": set()}
    representatives: dict[tuple[str, str], dict[str, dict[str, str]]] = defaultdict(dict)
    extras: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    extra_seen: Counter[tuple[str, str]] = Counter()
    rng = random.Random(RANDOM_SEED)
    eligible_rows = 0

    with csv_path.open("r", newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        for row_number, row in enumerate(reader, start=1):
            satellite = (row.get("satellite") or "").strip().upper()
            if satellite not in {"S2A", "S2B", "S2C"}:
                continue
            if missing(row.get("lat")) or missing(row.get("lon")):
                continue
            original = (row.get("isplume") or "").strip()
            parsed_label = parse_plume_label(original)
            our_class = (
                "positive" if parsed_label is True
                else "control" if parsed_label is False
                else None
            )
            if our_class is None:
                continue

            eligible_rows += 1
            class_counts[our_class] += 1
            sector = (row.get("sector") or "").strip()
            bucket_name = "coal_sector" if sector.casefold() == "coal" else "other_sector"
            if bucket_name == "coal_sector":
                coal_counts[our_class] += 1
            group_id = (row.get("id_location") or "").strip()
            sample_id = (row.get("id_loc_image") or "").strip()
            if not sample_id:
                sample_id = f"metadata-row-{row_number}"
            group_key = group_id or sample_id
            group_keys[our_class].add(group_key)
            key = (our_class, bucket_name)
            output_row = dict(row)
            output_row["__sample_id"] = sample_id
            output_row["__group_id"] = group_id or sample_id
            output_row["__our_class"] = our_class
            output_row["__label_meaning"] = (
                "methane plume present in image"
                if our_class == "positive"
                else "no methane plume present in image"
            )

            group_rows = representatives[key]
            if group_key not in group_rows:
                group_rows[group_key] = output_row
            else:
                extra_seen[key] += 1
                reservoir_add(
                    extras[key], output_row, extra_seen[key], TARGET_PER_CLASS, rng
                )

    quota = min(
        TARGET_PER_CLASS,
        class_counts["positive"],
        class_counts["control"],
    )
    chosen: list[dict[str, str]] = []
    selected_class_counts = Counter()
    selected_ids: set[str] = set()
    selected_groups: dict[str, set[str]] = {"positive": set(), "control": set()}

    for label in ("positive", "control"):
        remaining = quota
        # First take distinct location groups, giving the verified Coal sector
        # category priority while retaining the actual sector value per row.
        candidate_groups: list[tuple[str, str, dict[str, str]]] = []
        for bucket_name in ("coal_sector", "other_sector"):
            candidates = list(representatives[(label, bucket_name)].items())
            rng.shuffle(candidates)
            candidate_groups.extend(
                (group_key, bucket_name, row) for group_key, row in candidates
            )
        for group_key, _bucket_name, row in candidate_groups:
            if remaining <= 0:
                break
            sample_id = row["__sample_id"]
            if sample_id in selected_ids:
                continue
            chosen.append(row)
            selected_ids.add(sample_id)
            selected_groups[label].add(group_key)
            selected_class_counts[label] += 1
            remaining -= 1

        # If fewer than 500 distinct locations exist, fill from additional
        # acquisitions while retaining the same group identifier in outputs.
        if remaining:
            for bucket_name in ("coal_sector", "other_sector"):
                candidates = list(extras[(label, bucket_name)])
                rng.shuffle(candidates)
                for row in candidates:
                    if remaining <= 0:
                        break
                    sample_id = row["__sample_id"]
                    if sample_id in selected_ids:
                        continue
                    chosen.append(row)
                    selected_ids.add(sample_id)
                    selected_groups[label].add(row["__group_id"])
                    selected_class_counts[label] += 1
                    remaining -= 1

    chosen.sort(key=lambda row: (row["__our_class"], row["__sample_id"]))
    selection = {
        "eligible_sentinel2_rows_with_known_labels": eligible_rows,
        "eligible_class_counts": dict(sorted(class_counts.items())),
        "eligible_coal_sector_counts": dict(sorted(coal_counts.items())),
        "eligible_group_counts_by_class": {
            label: len(values) for label, values in group_keys.items()
        },
        "target_per_class": TARGET_PER_CLASS,
        "selected_per_class": dict(sorted(selected_class_counts.items())),
        "selected_count": len(chosen),
        "selected_coal_sector_count": sum(
            1 for row in chosen if (row.get("sector") or "").strip().casefold() == "coal"
        ),
        "selected_group_count": len(
            {row["__group_id"] for row in chosen}
        ),
        "selected_group_count_by_class": {
            label: len(values) for label, values in selected_groups.items()
        },
        "random_seed": RANDOM_SEED,
    }
    return chosen, selection


def source_output_fields(columns: list[str]) -> list[tuple[str, str]]:
    aliases = [
        ("sample_id", "id_loc_image"),
        ("scene_id", "tile"),
        ("image_id", "id_loc_image"),
        ("satellite", "satellite"),
        ("acquisition_datetime", "tile_date"),
        ("latitude", "lat"),
        ("longitude", "lon"),
        ("sector", "sector"),
        ("group_id", "id_location"),
        ("image_reference", "s2path"),
        ("mask_reference", "cloudmaskpath"),
        ("plume_mask_reference", "plumepath"),
        ("plume_geometry", "plume"),
        ("methane_enhancement_reference", "ch4path"),
        ("split_name", "split_name"),
        ("country", "country"),
        ("case_study", "case_study"),
        ("offshore", "offshore"),
        ("observability", "observability"),
    ]
    return [(output, source) for output, source in aliases if source in columns]


def write_outputs(
    selected: list[dict[str, str]],
    schema: dict[str, Any],
    repository_entries: list[dict[str, Any]],
    download_bytes: int,
    cumulative_download_bytes: int,
    selection: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    columns = schema["columns"]
    aliases = source_output_fields(columns)
    output_columns = [output for output, _source in aliases]
    has_label = "isplume" in columns
    filtered_header = output_columns + ["original_label", "label_meaning", "our_class"]
    manifest_header = [
        column
        for column in (
            "sample_id",
            "image_id",
            "image_reference",
            "mask_reference",
            "plume_mask_reference",
            "satellite",
            "acquisition_datetime",
            "latitude",
            "longitude",
            "sector",
            "original_label",
            "label_meaning",
            "label",
            "group_id",
            "methane_enhancement_reference",
        )
        if column in filtered_header
        or column in {"original_label", "label_meaning", "label"}
    ]
    preview: list[dict[str, Any]] = []
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with FILTERED_PATH.open("w", newline="", encoding="utf-8") as filtered_file, \
            MANIFEST_PATH.open("w", newline="", encoding="utf-8") as manifest_file:
        filtered_writer = csv.DictWriter(filtered_file, fieldnames=filtered_header)
        manifest_writer = csv.DictWriter(manifest_file, fieldnames=manifest_header)
        filtered_writer.writeheader()
        manifest_writer.writeheader()
        for item in selected:
            output = {
                output_name: item.get(source_name, "")
                for output_name, source_name in aliases
            }
            output["original_label"] = item.get("isplume", "") if has_label else ""
            output["label_meaning"] = item["__label_meaning"]
            output["our_class"] = item["__our_class"]
            filtered_writer.writerow(output)

            manifest = {key: output.get(key, "") for key in manifest_header}
            manifest["label"] = item["__our_class"]
            manifest_writer.writerow(manifest)
            if len(preview) < 5:
                preview.append(
                    {
                        key: output.get(key, "")
                        for key in (
                            "sample_id",
                            "satellite",
                            "acquisition_datetime",
                            "latitude",
                            "longitude",
                            "original_label",
                            "label_meaning",
                            "our_class",
                            "sector",
                            "group_id",
                            "image_reference",
                            "mask_reference",
                            "plume_mask_reference",
                        )
                        if key in output
                    }
                )

    summarized_entries = [summarize_entry(item) for item in repository_entries]
    large_file_entries = [
        entry
        for entry in summarized_entries
        if entry["type"] == "file"
        and isinstance(entry["size_bytes"], int)
        and entry["size_bytes"] > MAX_METADATA_SIZE_BYTES
    ]
    excluded_data_dirs = [
        entry["path"]
        for entry in summarized_entries
        if entry["type"] == "directory"
        and (
            entry["path"].startswith("data/")
            or entry["path"] == "trained_models"
            or entry["path"].startswith("trained_models/")
        )
    ]
    all_columns = set(columns)
    mining_field_candidates = {
        "mine_id": "mine_id" in all_columns,
        "facility_type": "facility_type" in all_columns,
        "source_type": "source_type" in all_columns,
        "sector": "sector" in all_columns,
    }
    summary = {
        "dataset_name": DATASET,
        "dataset_url": f"https://huggingface.co/datasets/{DATASET}",
        "revision": REVISION,
        "inspection_method": "Hugging Face repository API plus validated_images_all.csv",
        "metadata_file_downloaded": METADATA_FILE,
        "metadata_downloaded_this_run_bytes": download_bytes,
        "total_metadata_downloaded_bytes": cumulative_download_bytes,
        "total_metadata_downloaded_mb": mb(cumulative_download_bytes),
        "max_metadata_size_mb": MAX_METADATA_SIZE_MB,
        "image_bytes_downloaded": 0,
        "metadata_records_inspected": schema["metadata_records_inspected"],
        "available_repository_files": summarized_entries,
        "metadata_candidate_files_below_limit": [
            entry["path"]
            for entry in summarized_entries
            if entry["type"] == "file"
            and entry["extension"] in {".csv", ".json", ".md"}
            and isinstance(entry["size_bytes"], int)
            and entry["size_bytes"] <= MAX_METADATA_SIZE_BYTES
        ],
        "large_files_skipped_count_in_listed_entries": len(large_file_entries),
        "large_files_skipped": large_file_entries,
        "untraversed_data_or_model_directories": sorted(set(excluded_data_dirs)),
        "columns": schema["columns"],
        "data_types": schema["data_types"],
        "row_counts_by_split": schema["split_row_counts"],
        "satellite_platform_values": schema["unique_satellite_platform_values"],
        "satellite_platform_row_counts": schema["satellite_platform_row_counts"],
        "label_field": schema["label_field"],
        "label_values": schema["unique_label_values"],
        "label_row_counts": schema["label_row_counts"],
        "label_meanings": {
            "True": "methane plume present in image",
            "False": "no methane plume present in image",
        },
        "geographic_field_availability": schema["geographic_fields_available"],
        "geographic_coverage": {
            "country_count": schema["country_count"],
            "countries": schema["countries"],
        },
        "sector_source_field_availability": schema["sector_source_fields_available"],
        "sector_values": schema["unique_sector_values"],
        "image_reference_field_availability": schema["image_reference_fields_available"],
        "mask_or_plume_reference_field_availability": schema[
            "mask_or_plume_reference_fields_available"
        ],
        "nonempty_image_reference_row_counts": schema[
            "nonempty_image_reference_row_counts"
        ],
        "mask_reference_types": schema["mask_reference_types"],
        "mining_fields_present": mining_field_candidates,
        "mining_specific_filtering_possible": schema[
            "mining_specific_filtering_possible"
        ],
        "mining_filter_note": schema["mining_filter_note"],
        "sentinel2": {
            "platform_values": schema["sentinel2_platform_values"],
            "row_counts_by_original_label": schema[
                "sentinel2_row_counts_by_original_label"
            ],
            "sector_row_counts": schema["sentinel2_sector_row_counts"],
            "group_count": schema["sentinel2_group_count"],
            "rows_missing_coordinates": schema["sentinel2_rows_missing_coordinates"],
            "date_range": schema["sentinel2_date_range"],
        },
        "selection": selection,
        "selected_sample_preview": preview,
        "outputs": [
            str(SUMMARY_PATH.relative_to(BASE_DIR)),
            str(FILTERED_PATH.relative_to(BASE_DIR)),
            str(MANIFEST_PATH.relative_to(BASE_DIR)),
            str(README_PATH.relative_to(BASE_DIR)),
        ],
    }

    with SUMMARY_PATH.open("w", encoding="utf-8") as output:
        json.dump(summary, output, indent=2, ensure_ascii=False)
        output.write("\n")

    selected_counts = selection["selected_per_class"]
    dates = schema["sentinel2_date_range"]
    date_range = f"{dates['start'] or 'unknown'} to {dates['end'] or 'unknown'}"
    mining_note = (
        "Mining-specific filtering cannot be reliably performed from the available "
        "MARS-S2L metadata. Coal-sector rows are preserved/tagged, but there is no "
        "mine or facility identifier."
    )
    readme = f"""# MARS-S2L metadata selection

Source: UNEP-IMEO [MARS-S2L](https://huggingface.co/datasets/{DATASET})

## Inspection

- Metadata records inspected: {schema['metadata_records_inspected']:,}
- Sentinel-2 rows with Earth coordinates: {sum(schema['sentinel2_row_counts_by_original_label'].values()):,}
- Sentinel-2 rows missing coordinates: {schema['sentinel2_rows_missing_coordinates']:,}
- Selected samples: {selection['selected_count']:,}
- Positive (plume present): {selected_counts.get('positive', 0):,}
- Control (no plume present): {selected_counts.get('control', 0):,}
- Selected Coal-sector samples: {selection['selected_coal_sector_count']:,}
- Mine-verified samples: 0 (the metadata has no mine/facility identifier)
- General Earth methane samples selected: {selection['selected_count']:,}
- Date range: {date_range}
- Countries represented: {schema['country_count']:,} ({', '.join(schema['countries'])})
- Group field: `id_location` (emitted as `group_id`)
- Images downloaded: 0 bytes
- Metadata downloaded this run: {download_bytes:,} bytes from `{METADATA_FILE}`
- Cumulative metadata transfer: {cumulative_download_bytes:,} bytes across completed runs

{mining_note}

## Label meanings

The source field is `isplume`. `True` means the image contains a methane plume and
maps to `positive`. `False` means no methane plume is present in the image and maps
to `control`. Original values are retained in the output. The source provides
`plumepath` (a plume-mask reference for positive examples), `cloudmaskpath` (a cloud
mask reference), and `plume` geometry in WKT. None of these files were downloaded.

## Selection

The metadata supports a balanced {selected_counts.get('positive', 0)} positive / \
{selected_counts.get('control', 0)} control subset. Coal-sector records were
prioritized where available, with other sectors filling the class quotas. Samples
were selected without duplicate image IDs, with location group IDs preserved. No
train/validation/test split was made.

## Files created

- `metadata_inspection.json`: repository listing, schema, data types, counts, labels,
  date/geographic coverage, safe-download accounting, and a five-row preview.
- `mars_s2l_filtered_1000.csv`: selected metadata and source references only.
- `image_download_manifest.csv`: references for a later, separately approved image
  download step.
- `README.md`: this summary.

The full repository is approximately 96 GB. Only a metadata CSV below the configured
100 MB cap was downloaded. Image, mask, archive, Parquet, and model files were not
downloaded. Large data/model directory contents were not recursively enumerated.
"""
    README_PATH.write_text(readme, encoding="utf-8")
    return preview, summary


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    previous_download_bytes = 0
    if SUMMARY_PATH.exists():
        try:
            previous_summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
            previous_download_bytes = int(
                previous_summary.get("total_metadata_downloaded_bytes", 0)
            )
        except (ValueError, TypeError, OSError):
            previous_download_bytes = 0
    entries = list_repository_entries()
    target_entry = next(
        (
            item
            for item in entries
            if item.get("type") == "file" and item.get("path") == METADATA_FILE
        ),
        None,
    )
    if target_entry is None or not isinstance(target_entry.get("size"), int):
        raise RuntimeError(
            f"Could not verify the repository size of {METADATA_FILE}; refusing download."
        )

    with tempfile.TemporaryDirectory(prefix="mars_s2l_metadata_") as temporary:
        metadata_path = Path(temporary) / METADATA_FILE
        downloaded_bytes = download_metadata(
            METADATA_FILE, target_entry["size"], metadata_path
        )
        schema = observed_schema(metadata_path)
        selected, selection = select_samples(metadata_path, schema)
        cumulative_download_bytes = previous_download_bytes + downloaded_bytes
        preview, summary = write_outputs(
            selected,
            schema,
            entries,
            downloaded_bytes,
            cumulative_download_bytes,
            selection,
        )

    s2_count = sum(schema["sentinel2_row_counts_by_original_label"].values())
    selected_counts = selection["selected_per_class"]
    listed_large = summary["large_files_skipped_count_in_listed_entries"]
    print("=" * 40)
    print("MARS-S2L DATASET INSPECTION")
    print("=" * 40)
    print(f"Dataset: {DATASET}")
    print(f"Metadata inspected: {schema['metadata_records_inspected']:,} records")
    print(f"Sentinel-2: {s2_count:,}")
    print(f"Positive: {selected_counts.get('positive', 0):,}")
    print(f"Control: {selected_counts.get('control', 0):,}")
    print(f"Selected: {selection['selected_count']:,}")
    print(f"Mining-specific: 0 (no mine/facility identifier)")
    print(f"Coal-sector selected: {selection['selected_coal_sector_count']:,}")
    print(f"General methane: {selection['selected_count']:,}")
    date_range = schema["sentinel2_date_range"]
    print(f"Date range: {date_range['start']} to {date_range['end']}")
    print(f"Groups: {selection['selected_group_count']:,} selected groups")
    print("Images downloaded: 0 bytes")
    print(
        "Large files skipped: "
        f"{listed_large} oversize files in the bounded repository listing; "
        f"{len(summary['untraversed_data_or_model_directories'])} data/model directories "
        "left untraversed"
    )
    print("=" * 40)
    print("Columns:", ", ".join(schema["columns"]))
    print("Label values:", json.dumps(schema["unique_label_values"]))
    print("Label meanings:", json.dumps(summary["label_meanings"]))
    print("Satellite/platform values:", json.dumps(schema["unique_satellite_platform_values"]))
    print("Mining-specific filtering possible: No")
    print(
        "Metadata downloaded (cumulative):",
        f"{cumulative_download_bytes:,} bytes ({mb(cumulative_download_bytes)} MiB)",
    )
    print("Metadata downloaded this run:", f"{downloaded_bytes:,} bytes")
    print("First 5 selected records:")
    print(json.dumps(preview, indent=2, ensure_ascii=False))
    print("Created:")
    for output in summary["outputs"]:
        print(f"  {output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as error:
        raise SystemExit(f"MARS-S2L inspection failed safely: {error}")
