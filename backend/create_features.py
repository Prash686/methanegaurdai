import os
import glob
import re
import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import from_bounds


# ============================================================
# CONFIG
# ============================================================

PATCH_ROOT = "dataset/patches_500"
PRODUCT_ROOT = "dataset/sentinel2_50"

SAMPLES_CSV = "dataset/samples/mars_sentinel2_50_samples.csv"
PRODUCTS_CSV = "dataset/samples/mars_sentinel2_50_products.csv"

OUTPUT_CSV = "dataset/features_500_multiband.csv"

BANDS = ["B02", "B03", "B04", "B08"]


# ============================================================
# HELPERS
# ============================================================

def safe_ratio(a, b):

    if b == 0 or not np.isfinite(b):
        return 0.0

    return float(a / b)


def band_statistics(data, prefix):

    data = data.astype(np.float32)

    valid = data[np.isfinite(data)]
    valid = valid[valid >= 0]

    if len(valid) == 0:

        return {
            f"{prefix}_mean": 0.0,
            f"{prefix}_std": 0.0,
            f"{prefix}_min": 0.0,
            f"{prefix}_max": 0.0,
            f"{prefix}_median": 0.0
        }

    return {
        f"{prefix}_mean": float(np.mean(valid)),
        f"{prefix}_std": float(np.std(valid)),
        f"{prefix}_min": float(np.min(valid)),
        f"{prefix}_max": float(np.max(valid)),
        f"{prefix}_median": float(np.median(valid))
    }


# ============================================================
# PRODUCT NAME -> KEY
# ============================================================

def product_key(product_name):

    """
    Example:

    S2B_MSIL2A_20260829T103619_N0512_R008_T31SBV_20260829T143417.SAFE

    becomes:

    T31SBV_20260829T103619
    """

    name = str(product_name)

    match = re.search(
        r"_(\d{8}T\d{6})_N\d+_R\d+_(T\d{2}[A-Z]{3})",
        name
    )

    if not match:
        return None

    acquisition_time = match.group(1)
    tile = match.group(2)

    return f"{tile}_{acquisition_time}"


# ============================================================
# BUILD JP2 INDEX
# ============================================================

print("=" * 70)
print("METHANEGUARD AI")
print("500 PATCH MULTI-BAND FEATURE EXTRACTION")
print("=" * 70)

print("\nScanning downloaded Sentinel-2 JP2 files...")


jp2_files = glob.glob(
    os.path.join(
        PRODUCT_ROOT,
        "**",
        "*.jp2"
    ),
    recursive=True
)

print(
    f"JP2 files found: {len(jp2_files)}"
)


# key -> band -> filepath
jp2_index = {}


for path in jp2_files:

    filename = os.path.basename(path)

    match = re.search(
        r"^(T\d{2}[A-Z]{3})_(\d{8}T\d{6})_(B02|B03|B04|B08)_10m\.jp2$",
        filename
    )

    if not match:
        continue

    tile = match.group(1)
    timestamp = match.group(2)
    band = match.group(3)

    key = f"{tile}_{timestamp}"

    if key not in jp2_index:
        jp2_index[key] = {}

    jp2_index[key][band] = path


print(
    f"Products indexed: {len(jp2_index)}"
)


# ============================================================
# LOAD CSVs
# ============================================================

samples = pd.read_csv(
    SAMPLES_CSV
)

products = pd.read_csv(
    PRODUCTS_CSV
)

metadata = samples.merge(
    products[
        [
            "sample_id",
            "product_name"
        ]
    ],
    on="sample_id",
    how="inner"
)

print(
    f"Merged observations: {len(metadata)}"
)


# ============================================================
# BUILD SAMPLE -> BANDS MAP
# ============================================================

sample_bands = {}

print("\nMatching 50 products to downloaded JP2 files...")

for _, row in metadata.iterrows():

    sample_id = str(
        row["sample_id"]
    )

    product_name = str(
        row["product_name"]
    )

    key = product_key(
        product_name
    )

    if key is None:

        print(
            f"⚠️ Could not parse product: {sample_id}"
        )

        continue

    bands = jp2_index.get(
        key,
        {}
    )

    missing = [
        band
        for band in BANDS
        if band not in bands
    ]

    if missing:

        print(
            f"⚠️ {sample_id}: "
            f"missing {missing}"
        )

        continue

    sample_bands[sample_id] = bands

    print(
        f"✓ {sample_id} -> {key}"
    )


print(
    f"\nProducts ready: "
    f"{len(sample_bands)}/50"
)


if len(sample_bands) == 0:

    raise RuntimeError(
        "No Sentinel-2 products matched. "
        "Check dataset/sentinel2_50."
    )


# ============================================================
# PROCESS ONE PATCH
# ============================================================

def process_patch(patch_path):

    filename = os.path.basename(
        patch_path
    )

    # --------------------------------------------------------
    # Example:
    # mars_s2_001_positive_01.tif
    # --------------------------------------------------------

    parts = filename.replace(
        ".tif",
        ""
    ).split("_")

    sample_id = "_".join(
        parts[:3]
    )

    if "positive" in filename:

        label = 1
        class_name = "positive"

    elif "control" in filename:

        label = 0
        class_name = "control"

    else:

        return None


    if sample_id not in sample_bands:

        return None


    band_paths = sample_bands[
        sample_id
    ]


    # --------------------------------------------------------
    # Get exact geographic bounds of B04 patch
    # --------------------------------------------------------

    with rasterio.open(
        patch_path
    ) as patch_src:

        bounds = patch_src.bounds
        patch_crs = patch_src.crs


    band_data = {}


    # ========================================================
    # READ B02/B03/B04/B08
    # ========================================================

    for band in BANDS:

        with rasterio.open(
            band_paths[band]
        ) as src:

            if src.crs != patch_crs:

                raise RuntimeError(
                    f"CRS mismatch: "
                    f"{sample_id} {band}"
                )

            window = from_bounds(
                bounds.left,
                bounds.bottom,
                bounds.right,
                bounds.top,
                transform=src.transform
            )

            window = (
                window
                .round_offsets()
                .round_lengths()
            )

            data = src.read(
                1,
                window=window
            )

            band_data[band] = (
                data.astype(
                    np.float32
                )
            )


    # ========================================================
    # MEAN VALUES
    # ========================================================

    means = {}

    for band in BANDS:

        stats = band_statistics(
            band_data[band],
            band
        )

        means[band] = stats[
            f"{band}_mean"
        ]


    # ========================================================
    # FEATURES
    # ========================================================

    result = {

        "patch_file": patch_path,

        "sample_id": sample_id,

        "label": label,

        "class": class_name,

        # ----------------------------------------------------
        # B02
        # ----------------------------------------------------

        **band_statistics(
            band_data["B02"],
            "B02"
        ),

        # ----------------------------------------------------
        # B03
        # ----------------------------------------------------

        **band_statistics(
            band_data["B03"],
            "B03"
        ),

        # ----------------------------------------------------
        # B04
        # ----------------------------------------------------

        **band_statistics(
            band_data["B04"],
            "B04"
        ),

        # ----------------------------------------------------
        # B08
        # ----------------------------------------------------

        **band_statistics(
            band_data["B08"],
            "B08"
        ),

        # ----------------------------------------------------
        # Spectral ratios
        # ----------------------------------------------------

        "B08_B04_ratio": safe_ratio(
            means["B08"],
            means["B04"]
        ),

        "B08_B03_ratio": safe_ratio(
            means["B08"],
            means["B03"]
        ),

        "B04_B03_ratio": safe_ratio(
            means["B04"],
            means["B03"]
        ),

        "B03_B02_ratio": safe_ratio(
            means["B03"],
            means["B02"]
        ),

        # ----------------------------------------------------
        # Normalized indices
        # ----------------------------------------------------

        "NDVI": safe_ratio(
            means["B08"] - means["B04"],
            means["B08"] + means["B04"]
        ),

        "NDWI": safe_ratio(
            means["B03"] - means["B08"],
            means["B03"] + means["B08"]
        ),

        "NDBI": safe_ratio(
            means["B08"] - means["B04"],
            means["B08"] + means["B04"]
        )
    }

    return result


# ============================================================
# FIND 500 PATCHES
# ============================================================

patches = glob.glob(
    os.path.join(
        PATCH_ROOT,
        "**",
        "*.tif"
    ),
    recursive=True
)

print(
    f"\nPatches found: {len(patches)}"
)


# ============================================================
# EXTRACT
# ============================================================

rows = []
failed = []


for i, patch in enumerate(
    patches,
    start=1
):

    try:

        result = process_patch(
            patch
        )

        if result is not None:

            rows.append(
                result
            )

        else:

            failed.append(
                patch
            )

    except Exception as e:

        print(
            f"\n❌ Error:"
            f"\n{patch}"
            f"\n{e}"
        )

        failed.append(
            patch
        )

    if i % 50 == 0:

        print(
            f"Processed: "
            f"{i}/{len(patches)}"
        )


# ============================================================
# SAVE
# ============================================================

df = pd.DataFrame(
    rows
)

os.makedirs(
    "dataset",
    exist_ok=True
)

df.to_csv(
    OUTPUT_CSV,
    index=False
)


# ============================================================
# SUMMARY
# ============================================================

print("\n")
print("=" * 70)
print("MULTI-BAND FEATURE EXTRACTION SUMMARY")
print("=" * 70)

print(
    f"Feature rows : {len(df)}"
)

if len(df) > 0:

    print(
        f"Positive     : "
        f"{(df['label'] == 1).sum()}"
    )

    print(
        f"Control      : "
        f"{(df['label'] == 0).sum()}"
    )

print(
    f"Failed       : {len(failed)}"
)

print(
    f"Columns      : {len(df.columns)}"
)

print(
    f"Output       : {OUTPUT_CSV}"
)

print("=" * 70)


if (
    len(df) == 500
    and
    (df["label"] == 1).sum() == 250
    and
    (df["label"] == 0).sum() == 250
):

    print(
        "\n✅ 500 MULTI-BAND FEATURES READY"
    )

else:

    print(
        "\n⚠️ Feature dataset needs checking."
    )