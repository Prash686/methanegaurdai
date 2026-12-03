#!/usr/bin/env python3
"""Train an image-level methane-related anomaly classifier on selected MARS-S2L data.

Run from any working directory with:
    python scripts/train_methaneguard_mars_s2l.py

The script downloads only the image and mask paths named in the local selection
manifest. It does not download the complete MARS-S2L repository. It needs NumPy,
pandas, scikit-learn, rasterio, requests, joblib, and Pillow. If the launching
Python lacks one of them, it uses the existing backend virtual environment when
available.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]

import argparse
import json
import math
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import local
from typing import Any
from urllib.parse import quote, urlparse

try:
    import joblib
    import numpy as np
    import pandas as pd
    import rasterio
    import requests
    from PIL import Image as _PillowImage  # dependency check for requested PNG plots
    from requests.adapters import HTTPAdapter
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import (
        accuracy_score,
        average_precision_score,
        confusion_matrix,
        f1_score,
        precision_score,
        recall_score,
        roc_auc_score,
        roc_curve,
        precision_recall_curve,
    )
    from sklearn.model_selection import GroupShuffleSplit
    from urllib3.util.retry import Retry
except (ImportError, OSError) as dependency_error:
    venv_candidates = (
        ROOT / "backend" / ".venv" / "Scripts" / "python.exe",
        ROOT / "backend" / ".venv" / "bin" / "python",
    )
    current_python = Path(sys.executable).resolve()
    fallback_python = next(
        (path for path in venv_candidates if path.is_file() and path.resolve() != current_python),
        None,
    )
    if fallback_python is not None:
        print(
            f"The launching Python lacks a required geospatial dependency; restarting with {fallback_python}",
            flush=True,
        )
        completed = subprocess.run(
            [str(fallback_python), str(Path(__file__).resolve()), *sys.argv[1:]],
            check=False,
        )
        raise SystemExit(completed.returncode)
    raise RuntimeError(
        "Missing or blocked dependency (NumPy, pandas, scikit-learn, rasterio, requests, "
        "joblib, or Pillow), and no backend virtual environment was found."
    ) from dependency_error


DATASET_DIR = ROOT / "dataset" / "mars_s2l"
METADATA_PATH = DATASET_DIR / "mars_s2l_filtered_1000.csv"
MANIFEST_PATH = DATASET_DIR / "image_download_manifest.csv"
INSPECTION_PATH = DATASET_DIR / "metadata_inspection.json"
IMAGE_DIR = DATASET_DIR / "images"
FEATURES_PATH = DATASET_DIR / "mars_s2l_features.csv"
SUMMARY_PATH = DATASET_DIR / "training_summary.json"
EVALUATION_DIR = DATASET_DIR / "evaluation"
MODEL_PATH = ROOT / "backend" / "dataset" / "methaneguard_mars_s2l_random_forest.pkl"
OLD_MODEL_PATH = ROOT / "backend" / "dataset" / "methaneguard_random_forest.pkl"

DATASET_NAME = "UNEP-IMEO/MARS-S2L"
DATASET_URL = "https://huggingface.co/datasets/UNEP-IMEO/MARS-S2L"
SOURCE_LOADERS_URL = "https://github.com/UNEP-IMEO-MARS/marss2l/blob/main/marss2l/loaders.py"
API_PATHS_INFO = "https://huggingface.co/api/datasets/UNEP-IMEO/MARS-S2L/paths-info/main"
DOWNLOAD_BASE = "https://huggingface.co/datasets/UNEP-IMEO/MARS-S2L/resolve/main/"

# The official MARS-S2L loader defines this Sentinel-2 order, then stores a
# same-order background reference after the first pass of six bands.
S2_BANDS = ["B02", "B03", "B04", "B08", "B11", "B12"]
CHANNELS_PER_PASS = len(S2_BANDS)
EXPECTED_CHANNELS = CHANNELS_PER_PASS * 2
MODEL_BANDS = ["B02", "B03", "B04", "B08"]
CHANNEL_INDEX = {name: i for i, name in enumerate(S2_BANDS)}

FEATURE_NAMES = [
    f"{band}_{stat}"
    for band in MODEL_BANDS
    for stat in ("mean", "std", "min", "max", "median")
]
FEATURE_NAMES += [
    "B08_B04_ratio",
    "B08_B03_ratio",
    "B04_B03_ratio",
    "B03_B02_ratio",
    "NDVI",
    "NDWI",
]

MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_MASK_BYTES = 10 * 1024 * 1024
MAX_SELECTED_BYTES = 3 * 1024 * 1024 * 1024
LABEL_TO_INT = {"control": 0, "positive": 1}
OLD_BASELINE = {"accuracy": 0.60, "precision": 0.6087, "recall": 0.56, "f1": 0.5833}
_THREAD_LOCAL = local()


def progress(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def make_http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=4,
        connect=4,
        read=4,
        status=4,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET", "POST"}),
        respect_retry_after_header=True,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
    session.mount("https://", adapter)
    session.headers.update({"User-Agent": "MethaneGuardAI-MARS-S2L/1.0"})
    return session


def thread_http_session() -> requests.Session:
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        session = make_http_session()
        _THREAD_LOCAL.session = session
    return session


def parse_bool(value: Any) -> bool:
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    raise ValueError(f"Cannot interpret source boolean value {value!r}")


def inspect_local_dataset() -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    progress("Loading selected metadata, download manifest, and schema report")
    for path in (METADATA_PATH, MANIFEST_PATH, INSPECTION_PATH):
        if not path.is_file():
            raise FileNotFoundError(f"Required prepared dataset file is missing: {path}")

    metadata = pd.read_csv(METADATA_PATH, dtype=str, keep_default_na=False)
    manifest = pd.read_csv(MANIFEST_PATH, dtype=str, keep_default_na=False)
    inspection = json.loads(INSPECTION_PATH.read_text(encoding="utf-8"))

    required_metadata = {
        "sample_id", "scene_id", "satellite", "acquisition_datetime", "latitude",
        "longitude", "sector", "group_id", "image_reference", "mask_reference",
        "plume_mask_reference", "country", "original_label", "label_meaning", "our_class",
    }
    required_manifest = {
        "sample_id", "image_reference", "mask_reference", "plume_mask_reference",
        "label", "group_id", "satellite",
    }
    missing_meta = sorted(required_metadata - set(metadata.columns))
    missing_manifest = sorted(required_manifest - set(manifest.columns))
    if missing_meta or missing_manifest:
        raise ValueError(
            f"Unexpected metadata schema. Missing metadata fields={missing_meta}; "
            f"missing manifest fields={missing_manifest}"
        )
    if metadata.empty or metadata["sample_id"].duplicated().any():
        raise ValueError("Selected metadata is empty or contains duplicate sample IDs")
    if manifest["sample_id"].duplicated().any():
        raise ValueError("Download manifest contains duplicate sample IDs")
    if set(metadata["sample_id"]) != set(manifest["sample_id"]):
        raise ValueError("Selected metadata and download manifest sample IDs do not match")

    label_meanings = inspection.get("label_meanings", {})
    if inspection.get("label_field") != "isplume":
        raise ValueError("Schema report does not identify the source label field as isplume")
    if "True" not in label_meanings or "False" not in label_meanings:
        raise ValueError("Schema report does not document both isplume label meanings")
    if "plume" not in label_meanings["True"].lower() or "no" not in label_meanings["False"].lower():
        raise ValueError(f"Unexpected isplume definitions in metadata inspection: {label_meanings}")

    for row in metadata.itertuples(index=False):
        source_positive = parse_bool(row.original_label)
        expected_class = "positive" if source_positive else "control"
        expected_meaning = label_meanings["True" if source_positive else "False"]
        if row.our_class != expected_class or row.label_meaning != expected_meaning:
            raise ValueError(f"Label mapping mismatch for sample {row.sample_id}")
        if not row.group_id or not row.scene_id:
            raise ValueError(f"Reliable location/scene grouping is missing for {row.sample_id}")
        if not row.image_reference or not row.mask_reference:
            raise ValueError(f"Image or cloud-mask reference is missing for {row.sample_id}")
        if source_positive and (not row.plume_mask_reference or not row.plume_geometry):
            raise ValueError(f"Positive sample lacks a plume mask/geometry: {row.sample_id}")
        if not source_positive and row.plume_mask_reference:
            raise ValueError(f"Control sample unexpectedly has a plume-mask reference: {row.sample_id}")

    manifest_by_id = manifest.set_index("sample_id")
    for row in metadata.itertuples(index=False):
        mrow = manifest_by_id.loc[row.sample_id]
        if (
            mrow["image_reference"] != row.image_reference
            or mrow["mask_reference"] != row.mask_reference
            or mrow["plume_mask_reference"] != row.plume_mask_reference
            or mrow["label"] != row.our_class
            or mrow["group_id"] != row.group_id
        ):
            raise ValueError(f"Manifest references/labels disagree with metadata for {row.sample_id}")

    platforms = sorted(metadata["satellite"].unique().tolist())
    if any(not platform.startswith("S2") for platform in platforms):
        raise ValueError(f"Selection contains non-Sentinel-2 platform values: {platforms}")
    label_counts = metadata["our_class"].value_counts().to_dict()
    print("\nDATASET SUMMARY")
    print(f"Source: {DATASET_NAME}")
    print(f"Samples: {len(metadata)}; labels: {label_counts}")
    print(f"Platforms: {metadata['satellite'].value_counts().to_dict()}")
    print("References: Sentinel-2 image + cloud mask for every row; plume mask for positives")
    print(f"Dates: {metadata['acquisition_datetime'].min()} through {metadata['acquisition_datetime'].max()}")
    print(f"Geographic fields: latitude, longitude, country ({metadata['country'].nunique()} countries)")
    print(f"IDs/groups: sample_id, scene_id, group_id ({metadata['group_id'].nunique()} location groups)")
    sectors = metadata["sector"].value_counts().to_dict()
    coal = metadata[metadata["sector"].str.casefold() == "coal"]
    print(f"Sectors: {sectors}; Coal-tagged={len(coal)} (positive={int((coal['our_class'] == 'positive').sum())})")
    print("Mining-specific verification: unavailable (no mine/facility ID in source metadata)")
    print(f"Documented source labels: True={label_meanings['True']}; False={label_meanings['False']}")

    return metadata, manifest, inspection


def checked_remote_path(reference: str) -> str:
    ref = str(reference).replace("\\", "/").strip()
    path = PurePosixPath(ref)
    if path.is_absolute() or not path.parts or path.parts[0] != "data" or ".." in path.parts:
        raise ValueError(f"Unsafe/unexpected repository reference: {reference!r}")
    if path.suffix.lower() not in {".tif", ".tiff"}:
        raise ValueError(f"Selected data reference is not a TIFF image/mask: {reference!r}")
    return str(path)


def selected_references(metadata: pd.DataFrame) -> dict[str, dict[str, str]]:
    """Return remote path -> {kind, local relative path}; only manifest-selected refs."""
    references: dict[str, dict[str, str]] = {}
    for row in metadata.itertuples(index=False):
        entries = [
            (row.image_reference, "s2"),
            (row.mask_reference, "cloudmask"),
        ]
        if row.plume_mask_reference:
            entries.append((row.plume_mask_reference, "plume_mask"))
        for reference, kind in entries:
            remote_path = checked_remote_path(reference)
            if remote_path in references and references[remote_path]["kind"] != kind:
                raise ValueError(f"A remote path is reused as different file types: {remote_path}")
            references[remote_path] = {
                "kind": kind,
                "local": remote_path,
            }
    return references


def api_paths_info(session: requests.Session, paths: list[str]) -> list[dict[str, Any]]:
    response = session.post(API_PATHS_INFO, json={"paths": paths}, timeout=(15, 60))
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, list):
        raise ValueError("Unexpected response from the public repository paths-info API")
    return payload


def preflight_remote_files(
    refs: dict[str, dict[str, str]], session: requests.Session
) -> dict[str, dict[str, Any]]:
    progress(f"Verifying {len(refs)} selected image/mask references and remote file sizes (metadata only)")
    verified: dict[str, dict[str, Any]] = {}
    paths = sorted(refs)
    chunk_size = 500
    chunks = [paths[i : i + chunk_size] for i in range(0, len(paths), chunk_size)]
    for number, chunk in enumerate(chunks, start=1):
        entries = api_paths_info(session, chunk)
        by_path = {entry.get("path"): entry for entry in entries if entry.get("type") == "file"}
        for path in chunk:
            entry = by_path.get(path)
            if entry is None:
                raise FileNotFoundError(f"Selected path is not a file in the public repository: {path}")
            if PurePosixPath(path).suffix.lower() not in {".tif", ".tiff"}:
                raise ValueError(f"Refusing non-TIFF path: {path}")
            size = int(entry.get("size", -1))
            max_size = MAX_IMAGE_BYTES if refs[path]["kind"] == "s2" else MAX_MASK_BYTES
            if size <= 0 or size > max_size:
                raise ValueError(
                    f"Selected {refs[path]['kind']} has unsafe/unexpected size {size} bytes: {path}"
                )
            verified[path] = {
                "size_bytes": size,
                "oid": entry.get("oid"),
                "type": entry.get("type"),
            }
        progress(f"Remote file metadata: batch {number}/{len(chunks)} ({len(chunk)} selected refs)")

    total = sum(entry["size_bytes"] for entry in verified.values())
    if total > MAX_SELECTED_BYTES:
        raise ValueError(
            f"Selected referenced files total {total:,} bytes, above the {MAX_SELECTED_BYTES:,}-byte cap"
        )
    by_kind = Counter()
    size_by_kind = Counter()
    for path, item in refs.items():
        by_kind[item["kind"]] += 1
        size_by_kind[item["kind"]] += verified[path]["size_bytes"]
    print("\nSELECTED FILE PREFLIGHT")
    for kind in ("s2", "cloudmask", "plume_mask"):
        print(f"{kind}: {by_kind[kind]} files, {size_by_kind[kind]:,} bytes")
    print(f"Total selected TIFF files: {len(verified)}; expected bytes: {total:,}")
    print("Every selected path is listed as a repository file, has a TIFF extension, and is under its type-specific size cap.")
    return verified


def _is_tiff(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            signature = handle.read(4)
        return signature in {b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"}
    except OSError:
        return False


def local_path_for(remote_path: str) -> Path:
    candidate = IMAGE_DIR.joinpath(*PurePosixPath(remote_path).parts)
    resolved_root = IMAGE_DIR.resolve()
    resolved_parent = candidate.parent.resolve()
    if resolved_root != resolved_parent and resolved_root not in resolved_parent.parents:
        raise ValueError(f"Download destination escapes selected image directory: {candidate}")
    return candidate


def download_selected_files(
    refs: dict[str, dict[str, str]],
    verified: dict[str, dict[str, Any]],
    session: requests.Session,
) -> dict[str, Path]:
    del session  # each download worker keeps its own HTTP session
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    local_files: dict[str, Path] = {}
    progress(f"Downloading selected TIFF images and masks into {IMAGE_DIR.relative_to(ROOT)}")

    def download_one(remote_path: str) -> tuple[str, Path, str]:
        local = local_path_for(remote_path)
        local.parent.mkdir(parents=True, exist_ok=True)
        expected_size = verified[remote_path]["size_bytes"]
        if local.exists():
            if local.stat().st_size != expected_size:
                raise ValueError(
                    f"Existing file has a size different from its repository listing; it was not redownloaded: {local}"
                )
            if not _is_tiff(local):
                raise ValueError(f"Existing selected file has an invalid TIFF signature; it was not redownloaded: {local}")
            return remote_path, local, "existing"

        url = DOWNLOAD_BASE + quote(remote_path, safe="/")
        tmp = local.with_name(local.name + ".part")
        failure: Exception | None = None
        for attempt in range(1, 4):
            try:
                with thread_http_session().get(url, stream=True, timeout=(20, 90), allow_redirects=True) as response:
                    response.raise_for_status()
                    for hop in [*response.history, response]:
                        final = urlparse(hop.url)
                        if final.scheme != "https" or not (
                            final.hostname == "huggingface.co"
                            or (final.hostname or "").endswith(".huggingface.co")
                            or (final.hostname or "").endswith(".hf.co")
                        ):
                            raise ValueError(f"Unexpected download redirect host: {hop.url}")
                    written = 0
                    max_size = MAX_IMAGE_BYTES if refs[remote_path]["kind"] == "s2" else MAX_MASK_BYTES
                    with tmp.open("wb") as handle:
                        for chunk in response.iter_content(chunk_size=1024 * 1024):
                            if not chunk:
                                continue
                            written += len(chunk)
                            if written > expected_size or written > max_size:
                                raise ValueError(f"Download exceeded verified file size cap: {remote_path}")
                            handle.write(chunk)
                if written != expected_size or tmp.stat().st_size != expected_size:
                    raise IOError(
                        f"Downloaded {written} bytes; repository listing reported {expected_size}: {remote_path}"
                    )
                if not _is_tiff(tmp):
                    raise ValueError(f"Downloaded content does not have a TIFF signature: {remote_path}")
                os.replace(tmp, local)
                failure = None
                return remote_path, local, "downloaded"
            except Exception as exc:  # retry a failed file without retaining partial data
                failure = exc
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                if attempt < 3:
                    time.sleep(attempt * 1.5)
        if failure is not None:
            raise RuntimeError(f"Could not download selected file {remote_path}: {failure}") from failure
        raise RuntimeError(f"Could not download selected file {remote_path}")

    downloaded = 0
    skipped = 0
    paths = sorted(refs)
    errors: list[tuple[str, Exception]] = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(download_one, path): path for path in paths}
        for number, future in enumerate(as_completed(futures), start=1):
            remote_path = futures[future]
            try:
                path, local, status = future.result()
                local_files[path] = local
                downloaded += int(status == "downloaded")
                skipped += int(status == "existing")
            except Exception as exc:
                errors.append((remote_path, exc))
            if number % 100 == 0 or number == len(paths):
                progress(f"Selected TIFFs: {number}/{len(paths)} checked; {downloaded} downloaded, {skipped} already present")
    if errors:
        path, error = errors[0]
        raise RuntimeError(f"Failed to acquire {len(errors)} selected TIFFs; first failure {path}: {error}") from error

    progress(f"Image/mask download complete: {downloaded} new, {skipped} existing files")
    return local_files


def safe_ratio(numerator: float, denominator: float) -> float:
    if not math.isfinite(numerator) or not math.isfinite(denominator) or denominator == 0:
        return 0.0
    result = numerator / denominator
    return float(result) if math.isfinite(result) else 0.0


def parse_multipolygon_wkt(wkt_text: str) -> dict[str, Any]:
    """Parse the source's 2-D MULTIPOLYGON WKT into a GeoJSON-like geometry."""
    text = str(wkt_text).strip()
    if not text.upper().startswith("MULTIPOLYGON") or text.upper().endswith("EMPTY"):
        raise ValueError("Expected a non-empty 2-D MULTIPOLYGON plume geometry")
    tokens = re.findall(r"\(|\)|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", text)
    index = 0

    def parse_group() -> Any:
        nonlocal index
        if index >= len(tokens) or tokens[index] != "(":
            raise ValueError("Malformed MULTIPOLYGON WKT")
        index += 1
        children: list[Any] = []
        ordinates: list[float] = []
        while index < len(tokens) and tokens[index] != ")":
            if tokens[index] == "(":
                children.append(parse_group())
            else:
                ordinates.append(float(tokens[index]))
                index += 1
        if index >= len(tokens):
            raise ValueError("Unclosed MULTIPOLYGON WKT")
        index += 1
        if children:
            return children
        if len(ordinates) < 6 or len(ordinates) % 2:
            raise ValueError("Malformed MULTIPOLYGON ring coordinates")
        return [(ordinates[i], ordinates[i + 1]) for i in range(0, len(ordinates), 2)]

    coordinates = parse_group()
    if index != len(tokens) or not coordinates:
        raise ValueError("Malformed or empty MULTIPOLYGON WKT")
    return {"type": "MultiPolygon", "coordinates": coordinates}


def component_groups(metadata: pd.DataFrame) -> np.ndarray:
    """Keep shared location IDs and any shared acquisition scenes in one split."""
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        parent.setdefault(node, node)
        if parent[node] != node:
            parent[node] = find(parent[node])
        return parent[node]

    def union(left: str, right: str) -> None:
        a, b = find(left), find(right)
        if a != b:
            # Lexical roots make the component ID deterministic across runs.
            low, high = sorted((a, b))
            parent[high] = low

    row_nodes: list[tuple[str, str]] = []
    for row in metadata.itertuples(index=False):
        location_node = f"location:{row.group_id}"
        scene_node = f"scene:{row.scene_id}"
        union(location_node, scene_node)
        row_nodes.append((location_node, scene_node))
    return np.asarray([find(location) for location, _ in row_nodes], dtype=object)


def group_stratified_split(
    labels: np.ndarray, groups: np.ndarray, random_state: int = 42
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    """Search deterministic grouped splits using only sample/group class counts."""
    all_indices = np.arange(len(labels))
    target = np.asarray(
        [
            [0.70 * int(np.sum(labels == 0)), 0.70 * int(np.sum(labels == 1))],
            [0.15 * int(np.sum(labels == 0)), 0.15 * int(np.sum(labels == 1))],
            [0.15 * int(np.sum(labels == 0)), 0.15 * int(np.sum(labels == 1))],
        ],
        dtype=float,
    )
    best: tuple[float, np.ndarray, np.ndarray, np.ndarray] | None = None
    for outer_seed in range(random_state, random_state + 500):
        outer = GroupShuffleSplit(n_splits=1, test_size=0.30, random_state=outer_seed)
        train_idx, heldout_idx = next(outer.split(all_indices, labels, groups))
        heldout_groups = groups[heldout_idx]
        inner_found = False
        for inner_seed in range(random_state + outer_seed * 3, random_state + outer_seed * 3 + 20):
            inner = GroupShuffleSplit(n_splits=1, test_size=0.50, random_state=inner_seed)
            val_rel, test_rel = next(
                inner.split(heldout_idx, labels[heldout_idx], heldout_groups)
            )
            val_idx, test_idx = heldout_idx[val_rel], heldout_idx[test_rel]
            splits = [train_idx, val_idx, test_idx]
            if any(len(np.unique(labels[idx])) != 2 for idx in splits):
                continue
            observed = np.asarray(
                [[int(np.sum(labels[idx] == 0)), int(np.sum(labels[idx] == 1))] for idx in splits],
                dtype=float,
            )
            # Relative class-count error steers toward 70/15/15 while retaining
            # groups intact. No image features or test predictions are involved.
            score = float(np.square((observed - target) / np.maximum(target, 1)).sum())
            if best is None or score < best[0]:
                best = (score, train_idx.copy(), val_idx.copy(), test_idx.copy())
            inner_found = True
            break
        if not inner_found:
            continue

    if best is None:
        raise ValueError(
            "Could not create train/validation/test sets with both classes while keeping "
            "location and scene groups disjoint. No training was performed."
        )
    _, train_idx, val_idx, test_idx = best
    sets = [set(groups[idx]) for idx in (train_idx, val_idx, test_idx)]
    overlaps = {
        "train_validation": len(sets[0] & sets[1]),
        "train_test": len(sets[0] & sets[2]),
        "validation_test": len(sets[1] & sets[2]),
    }
    if any(overlaps.values()):
        raise AssertionError(f"Group leakage detected: {overlaps}")
    details = {
        "random_state": random_state,
        "target_fractions": {"train": 0.70, "validation": 0.15, "test": 0.15},
        "overlap_counts": overlaps,
        "grouping_rule": "connected components of source id_location and scene_id",
        "group_component_count": int(len(np.unique(groups))),
    }
    return train_idx, val_idx, test_idx, details


def extract_features(
    metadata: pd.DataFrame,
    local_files: dict[str, Path],
) -> tuple[pd.DataFrame, dict[str, Any], list[dict[str, str]]]:
    progress(f"Loading and validating selected GeoTIFFs; extracting {len(FEATURE_NAMES)} features per sample")
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    dimensions: Counter[str] = Counter()
    dtypes: Counter[str] = Counter()
    channel_counts: Counter[str] = Counter()
    plume_pixel_sources: Counter[str] = Counter()
    image_byte_total = 0

    for number, row in enumerate(metadata.itertuples(index=False), start=1):
        try:
            image_path = local_files[checked_remote_path(row.image_reference)]
            cloud_path = local_files[checked_remote_path(row.mask_reference)]
            plume_path = (
                local_files[checked_remote_path(row.plume_mask_reference)]
                if row.plume_mask_reference
                else None
            )
            with rasterio.open(image_path) as image_src:
                if image_src.count != EXPECTED_CHANNELS:
                    raise ValueError(
                        f"Expected {EXPECTED_CHANNELS} channels ({S2_BANDS} plus same-order background); "
                        f"found {image_src.count}"
                    )
                if image_src.width <= 0 or image_src.height <= 0:
                    raise ValueError("Image has invalid dimensions")
                image_shape = (image_src.height, image_src.width)
                image_dtype = str(image_src.dtypes[0])
                if any(dtype != image_dtype for dtype in image_src.dtypes):
                    raise ValueError(f"Mixed channel dtypes in image: {image_src.dtypes}")
                image_byte_total += image_path.stat().st_size

                with rasterio.open(cloud_path) as cloud_src:
                    if cloud_src.count != 1 or (cloud_src.height, cloud_src.width) != image_shape:
                        raise ValueError("Cloud-mask dimensions/channels do not match the Sentinel-2 image")
                    if cloud_src.crs != image_src.crs or cloud_src.transform != image_src.transform:
                        raise ValueError("Cloud-mask georeferencing does not match the Sentinel-2 image")
                    cloud = cloud_src.read(1)
                    # MARS-S2L explicitly defines 0 as clear and >=1 as cloud/shadow.
                    # Some cloud TIFFs also declare 0 as raster nodata, so the
                    # internal GDAL mask must not override this documented meaning.
                    clear = cloud == 0

                plume_pixels = 0
                plume_pixel_source = "none"
                if row.our_class == "positive":
                    if plume_path is None:
                        raise ValueError("Positive sample has no plume-mask file")
                    with rasterio.open(plume_path) as plume_src:
                        if plume_src.count != 1 or (plume_src.height, plume_src.width) != image_shape:
                            raise ValueError("Plume-mask dimensions/channels do not match the Sentinel-2 image")
                        if plume_src.crs != image_src.crs or plume_src.transform != image_src.transform:
                            raise ValueError("Plume-mask georeferencing does not match the Sentinel-2 image")
                        plume = plume_src.read(1)
                        reference_mask_pixels = int(np.count_nonzero(plume > 0))
                    # Match the official loader: it rasterizes the source WKT plume
                    # geometry to the image grid with all_touched=True. This also
                    # handles a linked label TIFF whose pixels are all zero while
                    # the authoritative geometry remains populated.
                    try:
                        from rasterio.features import rasterize
                        from rasterio.warp import transform_geom

                        geometry = parse_multipolygon_wkt(row.plume_geometry)
                        geometry = transform_geom("EPSG:4326", image_src.crs, geometry, precision=-1)
                        rasterized = rasterize(
                            [(geometry, 1)],
                            out_shape=image_shape,
                            transform=image_src.transform,
                            fill=0,
                            all_touched=True,
                            dtype="uint8",
                        )
                        plume_pixels = int(np.count_nonzero(rasterized))
                    except Exception as exc:
                        if reference_mask_pixels == 0:
                            raise ValueError(f"Could not rasterize plume geometry and linked mask is empty: {exc}") from exc
                        plume_pixels = reference_mask_pixels
                        plume_pixel_source = "linked plume-mask TIFF fallback"
                    else:
                        if plume_pixels:
                            plume_pixel_source = "plume WKT rasterized on image grid (official loader approach)"
                        elif reference_mask_pixels:
                            plume_pixels = reference_mask_pixels
                            plume_pixel_source = "linked plume-mask TIFF fallback"
                    if plume_pixels == 0:
                        raise ValueError("Positive sample's plume mask contains no positive pixels")
                    plume_pixel_sources[plume_pixel_source] += 1

                band_arrays: dict[str, np.ndarray] = {}
                valid = clear.copy()
                for band in MODEL_BANDS:
                    band_index = CHANNEL_INDEX[band] + 1  # Rasterio uses one-based indexes.
                    values = image_src.read(band_index)
                    valid &= image_src.read_masks(band_index) > 0
                    band_arrays[band] = values
                valid &= np.logical_and.reduce([np.isfinite(band_arrays[b]) for b in MODEL_BANDS])
                pixel_count = int(np.count_nonzero(valid))
                if pixel_count == 0:
                    raise ValueError("No valid clear pixels remain after cloud/nodata masking")

                values_by_band: dict[str, np.ndarray] = {}
                means: dict[str, float] = {}
                feature_values: dict[str, float] = {}
                for band in MODEL_BANDS:
                    values = np.asarray(band_arrays[band][valid], dtype=np.float64)
                    values_by_band[band] = values
                    means[band] = float(np.mean(values))
                    feature_values.update(
                        {
                            f"{band}_mean": means[band],
                            f"{band}_std": float(np.std(values)),
                            f"{band}_min": float(np.min(values)),
                            f"{band}_max": float(np.max(values)),
                            f"{band}_median": float(np.median(values)),
                        }
                    )

                feature_values.update(
                    {
                        "B08_B04_ratio": safe_ratio(means["B08"], means["B04"]),
                        "B08_B03_ratio": safe_ratio(means["B08"], means["B03"]),
                        "B04_B03_ratio": safe_ratio(means["B04"], means["B03"]),
                        "B03_B02_ratio": safe_ratio(means["B03"], means["B02"]),
                        "NDVI": safe_ratio(means["B08"] - means["B04"], means["B08"] + means["B04"]),
                        "NDWI": safe_ratio(means["B03"] - means["B08"], means["B03"] + means["B08"]),
                    }
                )

            if set(feature_values) != set(FEATURE_NAMES):
                raise AssertionError("Feature calculation did not produce the declared feature list")
            output = {
                "sample_id": row.sample_id,
                "label": LABEL_TO_INT[row.our_class],
                "label_name": row.our_class,
                "group_id": row.group_id,
                "scene_id": row.scene_id,
                "acquisition_datetime": row.acquisition_datetime,
                "satellite": row.satellite,
                "latitude": row.latitude,
                "longitude": row.longitude,
                "country": row.country,
                "sector": row.sector,
                "source_split_name": row.split_name,
                "clear_pixel_count": int(np.count_nonzero(clear)),
                "valid_pixel_count": pixel_count,
                "plume_pixel_count": plume_pixels,
                "plume_pixel_source": plume_pixel_source,
                **feature_values,
            }
            rows.append(output)
            dimensions[f"{image_shape[1]}x{image_shape[0]}"] += 1
            dtypes[image_dtype] += 1
            channel_counts[str(EXPECTED_CHANNELS)] += 1
        except Exception as exc:
            errors.append({"sample_id": row.sample_id, "error": str(exc)})
        if number % 50 == 0 or number == len(metadata):
            progress(f"Feature extraction: {number}/{len(metadata)} samples; usable={len(rows)}, invalid={len(errors)}")

    if not rows:
        raise ValueError("No selected samples passed image/mask validation; no model was trained")
    features = pd.DataFrame(rows)
    if features["sample_id"].duplicated().any():
        raise ValueError("Feature extraction produced duplicate sample IDs")
    inventory = {
        "verified_image_count": int(len(rows)),
        "missing_or_corrupt_or_unusable_count": int(len(errors)),
        "missing_or_corrupt_samples": errors,
        "dimensions_width_by_height_counts": dict(dimensions),
        "channel_count_counts": dict(channel_counts),
        "dtype_counts": dict(dtypes),
        "image_data_bytes": image_byte_total,
        "plume_pixel_source_counts": dict(plume_pixel_sources),
        "band_mapping": {
            "image_channels_1_to_6": S2_BANDS,
            "image_channels_7_to_12": [f"background_{band}" for band in S2_BANDS],
            "feature_channels": {band: CHANNEL_INDEX[band] + 1 for band in MODEL_BANDS},
            "mapping_source": SOURCE_LOADERS_URL,
        },
    }
    print("\nVERIFIED IMAGE DATA")
    print(f"Band/channel mapping (raster channels are 1-based): {inventory['band_mapping']}")
    print(f"Dimensions (width x height): {inventory['dimensions_width_by_height_counts']}")
    print(f"Number of channels: {inventory['channel_count_counts']}")
    print(f"Data types: {inventory['dtype_counts']}")
    print(
        f"Missing/corrupt/unusable selected samples: {inventory['missing_or_corrupt_or_unusable_count']}"
    )
    if errors:
        print("Invalid samples (first 20):")
        for item in errors[:20]:
            print(f"  {item['sample_id']}: {item['error']}")
    return features, inventory, errors


def replace_invalid_features(
    frame: pd.DataFrame, train_idx: np.ndarray
) -> tuple[pd.DataFrame, dict[str, float], list[str]]:
    matrix = frame[FEATURE_NAMES].apply(pd.to_numeric, errors="coerce")
    matrix = matrix.replace([np.inf, -np.inf], np.nan)
    invalid_counts = matrix.isna().sum().to_dict()
    medians = matrix.iloc[train_idx].median(axis=0, skipna=True)
    if medians.isna().any():
        missing = medians[medians.isna()].index.tolist()
        raise ValueError(f"Cannot impute all-invalid training features: {missing}")
    matrix = matrix.fillna(medians)
    if not np.isfinite(matrix.to_numpy(dtype=float)).all():
        raise ValueError("Non-finite feature values remain after train-median imputation")
    for name in FEATURE_NAMES:
        frame[name] = matrix[name].astype(float)
    return frame, {name: float(medians[name]) for name in FEATURE_NAMES}, [k for k, n in invalid_counts.items() if n]


def metric_bundle(y_true: np.ndarray, y_pred: np.ndarray, probability: np.ndarray) -> dict[str, Any]:
    metrics: dict[str, Any] = {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "precision": float(precision_score(y_true, y_pred, zero_division=0)),
        "recall": float(recall_score(y_true, y_pred, zero_division=0)),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=[0, 1]).tolist(),
        "confusion_matrix_labels": ["control", "positive"],
        "roc_auc": None,
        "pr_auc_average_precision": None,
    }
    if len(np.unique(y_true)) == 2:
        metrics["roc_auc"] = float(roc_auc_score(y_true, probability))
        metrics["pr_auc_average_precision"] = float(average_precision_score(y_true, probability))
    return metrics


def save_plots(
    model: RandomForestClassifier,
    features: pd.DataFrame,
    train_idx: np.ndarray,
    y_test: np.ndarray,
    y_pred: np.ndarray,
    y_probability: np.ndarray,
) -> list[str]:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise RuntimeError(
            "Pillow is required to create the requested PNG evaluation plots. "
            "Install it in the active Python environment with: python -m pip install pillow"
        ) from exc

    EVALUATION_DIR.mkdir(parents=True, exist_ok=True)
    outputs: list[str] = []
    try:
        font_path = Path("C:/Windows/Fonts/arial.ttf")
        font = lambda size: ImageFont.truetype(str(font_path), size) if font_path.is_file() else ImageFont.load_default(size=size)
    except Exception:
        font = lambda size: ImageFont.load_default(size=size)

    def new_chart(size: tuple[int, int], title: str, subtitle: str | None = None):
        image = Image.new("RGB", size, "white")
        draw = ImageDraw.Draw(image)
        draw.text((size[0] // 2, 18), title, fill="#17202a", font=font(24), anchor="mt")
        if subtitle:
            draw.text((size[0] // 2, 50), subtitle, fill="#566573", font=font(15), anchor="mt")
        return image, draw

    def save(image, name: str) -> None:
        path = EVALUATION_DIR / name
        image.save(path, format="PNG", optimize=True)
        outputs.append(str(path.relative_to(ROOT)))

    # Confusion matrix calculated from the actual held-out test predictions.
    cm = confusion_matrix(y_test, y_pred, labels=[0, 1])
    image, draw = new_chart((720, 540), "Confusion matrix", "Grouped held-out test set; rows = actual, columns = predicted")
    left, top, cell = 170, 125, 185
    vmax = max(1, int(cm.max()))
    for row in range(2):
        for col in range(2):
            value = int(cm[row, col])
            strength = value / vmax
            fill = (int(242 - 110 * strength), int(248 - 115 * strength), int(255 - 30 * strength))
            x0, y0 = left + col * cell, top + row * cell
            draw.rectangle((x0, y0, x0 + cell, y0 + cell), fill=fill, outline="#34495e", width=2)
            draw.text((x0 + cell // 2, y0 + cell // 2), str(value), fill="#17202a", font=font(30), anchor="mm")
    for col, label in enumerate(("Control", "Positive")):
        draw.text((left + col * cell + cell // 2, top - 24), label, fill="#17202a", font=font(19), anchor="mm")
        draw.text((left - 25, top + col * cell + cell // 2), label, fill="#17202a", font=font(19), anchor="rm")
    draw.text((left + cell, top + 2 * cell + 5), "Predicted class", fill="#17202a", font=font(18), anchor="mt")
    draw.text((35, top + cell), "Actual", fill="#17202a", font=font(18), anchor="mm")
    save(image, "confusion_matrix.png")

    # Feature importance comes from the fitted training-split Random Forest.
    pairs = sorted(zip(FEATURE_NAMES, model.feature_importances_), key=lambda pair: pair[1])[-20:]
    image, draw = new_chart((1100, 820), "Random Forest feature importance", "Top 20 features, fitted on the training split")
    chart_left, chart_right = 310, 1010
    row_top, row_height = 95, 33
    max_importance = max((float(value) for _, value in pairs), default=0.0) or 1.0
    draw.line((chart_left, 82, chart_left, row_top + len(pairs) * row_height), fill="#566573", width=2)
    for index, (name, value) in enumerate(pairs):
        y = row_top + index * row_height
        draw.text((chart_left - 12, y + 11), name, fill="#17202a", font=font(15), anchor="rm")
        width = int((chart_right - chart_left) * float(value) / max_importance)
        draw.rectangle((chart_left, y, chart_left + width, y + 22), fill="#3288bd")
        draw.text((chart_left + width + 8, y + 3), f"{float(value):.4f}", fill="#17202a", font=font(14))
    save(image, "feature_importance.png")

    # Actual labels grouped by the leakage-safe train/validation/test split.
    split_order = ["train", "validation", "test"]
    class_counts = {
        split: {
            label: int(((features["split"] == split) & (features["label_name"] == label)).sum())
            for label in ("control", "positive")
        }
        for split in split_order
    }
    image, draw = new_chart((820, 560), "Class distribution by split", "Actual sample counts; groups are separated across splits")
    x0, y0, width, height = 95, 110, 680, 330
    ymax = max(1, max(v for counts in class_counts.values() for v in counts.values()))
    for tick in range(0, 6):
        y = y0 + height - int(height * tick / 5)
        draw.line((x0, y, x0 + width, y), fill="#e5e7e9", width=1)
        draw.text((x0 - 10, y), str(round(ymax * tick / 5)), fill="#566573", font=font(13), anchor="rm")
    group_width = width // 3
    colors = {"control": "#4daf4a", "positive": "#e41a1c"}
    for split_index, split in enumerate(split_order):
        center = x0 + group_width * split_index + group_width // 2
        for class_index, label in enumerate(("control", "positive")):
            count = class_counts[split][label]
            bar_width = 62
            x = center - 68 + class_index * 76
            bar_height = int(height * count / ymax)
            draw.rectangle((x, y0 + height - bar_height, x + bar_width, y0 + height), fill=colors[label])
            draw.text((x + bar_width // 2, y0 + height - bar_height - 8), str(count), fill="#17202a", font=font(14), anchor="mb")
        draw.text((center, y0 + height + 25), split.title(), fill="#17202a", font=font(17), anchor="mt")
    draw.rectangle((x0 + 165, 492, x0 + 182, 509), fill=colors["control"])
    draw.text((x0 + 190, 490), "Control", fill="#17202a", font=font(15))
    draw.rectangle((x0 + 300, 492, x0 + 317, 509), fill=colors["positive"])
    draw.text((x0 + 325, 490), "Positive", fill="#17202a", font=font(15))
    save(image, "class_distribution.png")

    if len(np.unique(y_test)) == 2:
        def curve_chart(
            filename: str,
            title: str,
            x_label: str,
            y_label: str,
            x_values: np.ndarray,
            y_values: np.ndarray,
            color: str,
            score_label: str,
            diagonal: bool = False,
        ) -> None:
            image, draw = new_chart((760, 590), title, f"Grouped test set; {score_label}")
            left, top, width, height = 95, 100, 590, 390
            for tick in range(6):
                fraction = tick / 5
                x = left + int(width * fraction)
                y = top + height - int(height * fraction)
                draw.line((x, top, x, top + height), fill="#e5e7e9", width=1)
                draw.line((left, y, left + width, y), fill="#e5e7e9", width=1)
                draw.text((x, top + height + 12), f"{fraction:.1f}", fill="#566573", font=font(13), anchor="mt")
                draw.text((left - 10, y), f"{fraction:.1f}", fill="#566573", font=font(13), anchor="rm")
            draw.rectangle((left, top, left + width, top + height), outline="#34495e", width=2)
            if diagonal:
                draw.line((left, top + height, left + width, top), fill="#85929e", width=2)
            points = [
                (left + int(float(x) * width), top + height - int(float(y) * height))
                for x, y in zip(x_values, y_values)
            ]
            if len(points) >= 2:
                draw.line(points, fill=color, width=4, joint="curve")
            draw.text((left + width // 2, top + height + 52), x_label, fill="#17202a", font=font(17), anchor="mt")
            y_label_layer = Image.new("RGBA", (height, 42), (255, 255, 255, 0))
            y_label_draw = ImageDraw.Draw(y_label_layer)
            y_label_draw.text((height // 2, 4), y_label, fill="#17202a", font=font(16), anchor="mt")
            y_label_layer = y_label_layer.rotate(90, expand=True)
            image.paste(y_label_layer, (20, top + (height - y_label_layer.height) // 2), y_label_layer)
            save(image, filename)

        fpr, tpr, _ = roc_curve(y_test, y_probability)
        curve_chart(
            "roc_curve.png", "ROC curve", "False positive rate", "True positive rate",
            fpr, tpr, "#377eb8", f"ROC-AUC = {roc_auc_score(y_test, y_probability):.3f}", diagonal=True,
        )

        precision, recall, _ = precision_recall_curve(y_test, y_probability)
        order = np.argsort(recall)
        curve_chart(
            "precision_recall_curve.png", "Precision-recall curve", "Recall", "Precision",
            recall[order], precision[order], "#984ea3",
            f"Average precision = {average_precision_score(y_test, y_probability):.3f}",
        )
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="Validate selected repository paths and sizes without downloading imagery or training.",
    )
    args = parser.parse_args()

    metadata, manifest, inspection = inspect_local_dataset()
    refs = selected_references(metadata)
    session = make_http_session()
    verified = preflight_remote_files(refs, session)
    if args.preflight_only:
        progress("Preflight finished. No selected image or mask bytes were downloaded.")
        return 0

    local_files = download_selected_files(refs, verified, session)
    features, image_inventory, invalid_samples = extract_features(metadata, local_files)

    # Missing/corrupt/unusable examples are recorded and excluded. Labels and group
    # IDs remain taken only from the validated metadata, never synthesized.
    if not set(features["sample_id"]).issubset(set(metadata["sample_id"])):
        raise AssertionError("Extracted sample IDs do not map back to selected metadata")
    y = features["label"].to_numpy(dtype=int)
    groups = component_groups(features)
    train_idx, val_idx, test_idx, split_info = group_stratified_split(y, groups, random_state=42)
    features["split"] = ""
    features.loc[train_idx, "split"] = "train"
    features.loc[val_idx, "split"] = "validation"
    features.loc[test_idx, "split"] = "test"
    features, imputation_values, invalid_feature_columns = replace_invalid_features(features, train_idx)
    progress(
        f"Group split: train={len(train_idx)}, validation={len(val_idx)}, test={len(test_idx)}; "
        f"location/scene overlap counts={split_info['overlap_counts']}"
    )

    X_train = features.iloc[train_idx][FEATURE_NAMES]
    y_train = y[train_idx]
    X_val = features.iloc[val_idx][FEATURE_NAMES]
    y_val = y[val_idx]
    X_test = features.iloc[test_idx][FEATURE_NAMES]
    y_test = y[test_idx]

    progress("Training baseline 300-tree Random Forest on the training split only")
    model = RandomForestClassifier(
        n_estimators=300,
        random_state=42,
        class_weight="balanced",
        n_jobs=-1,
    )
    model.fit(X_train, y_train)

    progress("Evaluating once on the held-out test split (validation is diagnostic only; no tuning performed)")
    val_pred = model.predict(X_val)
    val_prob = model.predict_proba(X_val)[:, list(model.classes_).index(1)]
    y_pred = model.predict(X_test)
    y_probability = model.predict_proba(X_test)[:, list(model.classes_).index(1)]
    metrics = metric_bundle(y_test, y_pred, y_probability)
    val_metrics = metric_bundle(y_val, val_pred, val_prob)

    progress("Generating requested evaluation plots from actual train/test results")
    plots = save_plots(model, features, train_idx, y_test, y_pred, y_probability)

    progress(f"Saving feature table to {FEATURES_PATH.relative_to(ROOT)}")
    FEATURES_PATH.parent.mkdir(parents=True, exist_ok=True)
    features.to_csv(FEATURES_PATH, index=False)

    # Keep location IDs and connected components in the summary so separation is
    # auditable. No model features are derived from these IDs.
    split_groups = {
        name: sorted({str(groups[i]) for i in indices})
        for name, indices in (("train", train_idx), ("validation", val_idx), ("test", test_idx))
    }
    split_location_ids = {
        name: sorted(features.iloc[indices]["group_id"].astype(str).unique().tolist())
        for name, indices in (("train", train_idx), ("validation", val_idx), ("test", test_idx))
    }
    split_scene_ids = {
        name: sorted(features.iloc[indices]["scene_id"].astype(str).unique().tolist())
        for name, indices in (("train", train_idx), ("validation", val_idx), ("test", test_idx))
    }
    split_keys = ("train", "validation", "test")
    source_group_overlaps = {
        f"{left}_{right}": len(set(split_location_ids[left]) & set(split_location_ids[right]))
        for index, left in enumerate(split_keys)
        for right in split_keys[index + 1 :]
    }
    scene_overlaps = {
        f"{left}_{right}": len(set(split_scene_ids[left]) & set(split_scene_ids[right]))
        for index, left in enumerate(split_keys)
        for right in split_keys[index + 1 :]
    }
    if any(source_group_overlaps.values()) or any(scene_overlaps.values()):
        raise AssertionError(
            f"Source group/scene leakage detected: locations={source_group_overlaps}, scenes={scene_overlaps}"
        )
    split_stats: dict[str, Any] = {}
    for name, indices in (("train", train_idx), ("validation", val_idx), ("test", test_idx)):
        split_stats[name] = {
            "samples": int(len(indices)),
            "controls": int(np.sum(y[indices] == 0)),
            "positives": int(np.sum(y[indices] == 1)),
            "groups": int(len(split_groups[name])),
        }
    download_inventory: dict[str, Any] = {}
    for kind in ("s2", "cloudmask", "plume_mask"):
        kind_paths = [path for path, record in refs.items() if record["kind"] == kind]
        download_inventory[kind] = {
            "files": int(len(kind_paths)),
            "bytes": int(sum(verified[path]["size_bytes"] for path in kind_paths)),
        }
    download_inventory["total_files"] = int(sum(download_inventory[kind]["files"] for kind in ("s2", "cloudmask", "plume_mask")))
    download_inventory["total_bytes"] = int(sum(download_inventory[kind]["bytes"] for kind in ("s2", "cloudmask", "plume_mask")))
    summary: dict[str, Any] = {
        "dataset": DATASET_NAME,
        "dataset_url": DATASET_URL,
        "total_selected_samples": int(len(metadata)),
        "samples_with_valid_features": int(len(features)),
        "unique_source_location_groups": int(features["group_id"].nunique()),
        "unique_scene_ids": int(features["scene_id"].nunique()),
        "unique_leakage_safe_group_components": int(split_info["group_component_count"]),
        "samples_excluded_for_missing_corrupt_or_unusable_data": int(len(invalid_samples)),
        "invalid_samples": invalid_samples,
        "positive_samples": int((features["label"] == 1).sum()),
        "control_samples": int((features["label"] == 0).sum()),
        "platform_distribution": metadata["satellite"].value_counts().to_dict(),
        "sector_distribution": metadata["sector"].value_counts().to_dict(),
        "coal_tagged_samples": int((metadata["sector"].str.casefold() == "coal").sum()),
        "coal_tagged_positive_samples": int(
            ((metadata["sector"].str.casefold() == "coal") & (metadata["our_class"] == "positive")).sum()
        ),
        "mine_verified_samples": 0,
        "acquisition_date_range": {
            "start": str(metadata["acquisition_datetime"].min()),
            "end": str(metadata["acquisition_datetime"].max()),
        },
        "geographic_fields": ["latitude", "longitude", "country"],
        "countries": sorted(metadata["country"].dropna().unique().tolist()),
        "label_definition": {
            "source_field": "isplume (retained as original_label)",
            "positive_label_1": "isplume=True: dataset says a methane plume is present in the image; plume pixels are rasterized from the source WKT geometry",
            "control_label_0": "isplume=False: dataset says no methane plume is present in the image",
            "label_meanings_from_schema": inspection["label_meanings"],
            "plume_mask_use": "for positives, source plume WKT is rasterized onto the image grid with all_touched=True, following the official loader; linked plume TIFF georeferencing is checked and used only as a fallback if the WKT covers no pixels; spectral features are computed over clear, valid pixels of the full image",
            "documentation_source": SOURCE_LOADERS_URL,
            "cloud_mask_use": "cloudmask==0 pixels retained as clear and values >=1 excluded as cloud/shadow per MARS-S2L semantics; source TIFFs may tag clear zero as nodata, so the documented pixel value meaning takes precedence; image-band nodata is excluded",
        },
        "band_mapping": image_inventory["band_mapping"],
        "download_inventory": download_inventory,
        "image_inventory": image_inventory,
        "feature_names": FEATURE_NAMES,
        "number_of_features": len(FEATURE_NAMES),
        "feature_preprocessing": {
            "source_values": "Sentinel-2 TOA reflectance stored as integer reflectance*10000 per official loader documentation",
            "sample_region": "all clear, valid pixels in the image; positive mask verifies/records plume pixels but does not select feature pixels",
            "band_statistics": ["mean", "population standard deviation", "minimum", "maximum", "median"],
            "ratio_calculation": "ratio of clear-pixel band means",
            "ndvi": "(mean(B08)-mean(B04))/(mean(B08)+mean(B04)); zero denominator maps to 0",
            "ndwi": "(mean(B03)-mean(B08))/(mean(B03)+mean(B08)); zero denominator maps to 0",
            "ndbi": "not included; the explicit requested feature list has 26 features. If added, standard NDBI is (B11-B08)/(B11+B08). The old project formula duplicates NDVI and was not copied.",
            "invalid_values": "invalid pixels excluded; feature infinities/NaNs replaced using training-split feature medians only",
            "training_medians_used_for_imputation": imputation_values,
            "features_with_invalid_values_before_imputation": invalid_feature_columns,
            "scaling": "none (Random Forest)",
        },
        "split": {
            **split_info,
            "sample_counts": split_stats,
            "groups_by_split": split_groups,
            "source_location_ids_by_split": split_location_ids,
            "scene_ids_by_split": split_scene_ids,
            "source_location_overlap_counts": source_group_overlaps,
            "scene_overlap_counts": scene_overlaps,
            "test_used_only_for_final_evaluation": True,
            "validation_used_for_tuning": False,
        },
        "model": {
            "model_type": "RandomForestClassifier",
            "parameters": {
                "n_estimators": 300,
                "random_state": 42,
                "class_weight": "balanced",
                "n_jobs": -1,
            },
            "features": FEATURE_NAMES,
        },
        "validation_metrics_diagnostic_only": val_metrics,
        "test_metrics": metrics,
        "old_model_comparison": {
            "metrics_supplied_by_user": OLD_BASELINE,
            "direct_same_test_set_evaluation": False,
            "reason": "The saved legacy model requires 27 inputs including NDBI computed by the old pipeline as a duplicate of NDVI. The new model uses the requested 26-feature schema and does not fabricate that feature. The supplied old metrics also come from a different, unspecified evaluation set, so the figures are contextual and improvement is not claimed.",
        },
        "known_limitations": [
            "This is methane-related anomaly classification, not direct methane concentration measurement or confirmed methane detection.",
            "The selected set is balanced by sampling; metrics do not represent real-world prevalence.",
            "Only 14 selected rows are tagged Coal and all are controls; none have a mine/facility identifier. Mining-specific deployment requires additional mining-area training/validation data.",
            "Sentinel-2 spectral summaries may learn scene, surface, or geographic differences; grouped splitting reduces location/scene leakage but does not establish causal methane sensitivity.",
            "The user-supplied old-model metrics are not a comparable shared-test evaluation.",
        ],
        "files": {
            "model": str(MODEL_PATH.relative_to(ROOT)),
            "features": str(FEATURES_PATH.relative_to(ROOT)),
            "summary": str(SUMMARY_PATH.relative_to(ROOT)),
            "plots": plots,
        },
    }

    bundle = {
        "model": model,
        "features": FEATURE_NAMES,
        "dataset": "MARS-S2L",
        "bands": MODEL_BANDS,
        "model_type": "RandomForestClassifier",
        "version": "mars_s2l_v1",
        "preprocessing": summary["feature_preprocessing"],
        "band_mapping": image_inventory["band_mapping"],
        "label_mapping": {"0": "control", "1": "positive"},
        "training_summary_path": str(SUMMARY_PATH.relative_to(ROOT)),
    }
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    model_temp = MODEL_PATH.with_name(MODEL_PATH.name + ".tmp")
    progress(f"Saving new model to {MODEL_PATH.relative_to(ROOT)}")
    joblib.dump(bundle, model_temp)
    os.replace(model_temp, MODEL_PATH)

    SUMMARY_PATH.write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print_training_report(summary)
    return 0


def print_training_report(summary: dict[str, Any]) -> None:
    split = summary["split"]["sample_counts"]
    metrics = summary["test_metrics"]

    def pct(value: float | None) -> str:
        return "N/A" if value is None else f"{value * 100:.2f}%"

    print("\n========================================")
    print("METHANEGUARD MARS-S2L TRAINING")
    print("========================================")
    print("Dataset: MARS-S2L Earth Sentinel-2")
    print(f"Total selected samples: {summary['total_selected_samples']}")
    print(f"Samples with valid features: {summary['samples_with_valid_features']}")
    print(f"Positive: {summary['positive_samples']}")
    print(f"Control: {summary['control_samples']}")
    print(f"Training: {split['train']['samples']} ({split['train']['groups']} groups)")
    print(f"Validation: {split['validation']['samples']} ({split['validation']['groups']} groups)")
    print(f"Testing: {split['test']['samples']} ({split['test']['groups']} groups)")
    print(f"Features: {summary['number_of_features']}")
    print("Model: Random Forest; trees: 300")
    print("Group overlaps (train/val, train/test, val/test): 0, 0, 0")
    print("\nTEST RESULTS")
    print(f"Accuracy: {pct(metrics['accuracy'])}")
    print(f"Precision: {pct(metrics['precision'])}")
    print(f"Recall: {pct(metrics['recall'])}")
    print(f"F1: {pct(metrics['f1'])}")
    print(f"ROC-AUC: {pct(metrics['roc_auc'])}")
    print(f"PR-AUC (average precision): {pct(metrics['pr_auc_average_precision'])}")
    print(f"Confusion matrix [control, positive]: {metrics['confusion_matrix']}")
    print("\nOLD MODEL (user-supplied approximate baseline; different/unspecified evaluation set)")
    print("Accuracy: 60.00%; Precision: 60.87%; Recall: 56.00%; F1: 58.33%")
    print("No improvement claim: evaluation sets/methods differ, and the old schema contains an invalid duplicate-NDVI NDBI.")
    print("\nFeatures:")
    print(", ".join(summary["feature_names"]))
    print("Label definition: 1 = source isplume=True (plume present); 0 = source isplume=False (no plume).")
    print("Mining limitation: 14 Coal-tagged rows, 0 positive; no mine ID; not mine-specific.")
    print(f"Model saved: {summary['files']['model']}")
    print(f"Features saved: {summary['files']['features']}")
    print(f"Training summary: {summary['files']['summary']}")
    print(f"Old model unchanged by training script: {OLD_MODEL_PATH.relative_to(ROOT)}")
    print("========================================")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr, flush=True)
        raise
