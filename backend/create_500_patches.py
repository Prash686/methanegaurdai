import os
import pandas as pd
import rasterio
from rasterio.windows import Window
from pyproj import Transformer

# ============================================================
# CONFIG
# ============================================================

SAMPLES_CSV = "dataset/samples/mars_sentinel2_50_samples.csv"
PRODUCTS_CSV = "dataset/samples/mars_sentinel2_50_products.csv"

RASTER_ROOT = "dataset/sentinel2_50"
OUTPUT_ROOT = "dataset/patches_500"

PATCH_SIZE = 64
HALF = PATCH_SIZE // 2

BANDS = ["B02", "B03", "B04", "B08"]

# Preferred positive locations around MARS coordinate
POSITIVE_OFFSETS = [
    (0, 0),
    (-100, 0),
    (100, 0),
    (0, -100),
    (0, 100),
    (-200, 0),
    (200, 0),
    (0, -200),
    (0, 200),
    (-300, 0),
    (300, 0),
    (0, -300),
    (0, 300),
]

# Preferred control locations
CONTROL_OFFSETS = [
    (-1000, -1000),
    (-1000, 1000),
    (1000, -1000),
    (1000, 1000),
    (1500, 0),
    (-1500, 0),
    (0, -1500),
    (0, 1500),
    (2000, 0),
    (-2000, 0),
    (0, 2000),
    (0, -2000),
    (2000, 2000),
    (-2000, 2000),
    (2000, -2000),
    (-2000, -2000),
]


# ============================================================
# FIND PRODUCT FOLDER
# ============================================================

def find_product_folder(sample_id, product_name):

    product_base = str(product_name).replace(".SAFE", "")

    # Search product name first
    for root, dirs, files in os.walk(RASTER_ROOT):

        for directory in dirs:

            if product_base in directory:

                return os.path.join(
                    root,
                    directory
                )

    # Search sample ID
    for root, dirs, files in os.walk(RASTER_ROOT):

        for directory in dirs:

            if sample_id in directory:

                return os.path.join(
                    root,
                    directory
                )

    # Search all JP2 files and identify matching product
    for root, dirs, files in os.walk(RASTER_ROOT):

        for filename in files:

            if filename.endswith("_B04_10m.jp2"):

                if product_base in filename:

                    return root

    return None


# ============================================================
# FIND BANDS
# ============================================================

def find_band_files(product_folder):

    bands = {}

    for root, dirs, files in os.walk(product_folder):

        for filename in files:

            if not filename.endswith(".jp2"):
                continue

            for band in BANDS:

                if f"_{band}_10m.jp2" in filename:

                    bands[band] = os.path.join(
                        root,
                        filename
                    )

    return bands


# ============================================================
# CHECK VALID PATCH LOCATION
# ============================================================

def valid_location(src, row, col):

    row_start = row - HALF
    col_start = col - HALF

    if row_start < 0:
        return False

    if col_start < 0:
        return False

    if row_start + PATCH_SIZE > src.height:
        return False

    if col_start + PATCH_SIZE > src.width:
        return False

    return True


# ============================================================
# EXTRACT PATCH
# ============================================================

def extract_patch(src, row, col, output_path):

    if not valid_location(
        src,
        row,
        col
    ):
        return False

    row_start = row - HALF
    col_start = col - HALF

    window = Window(
        col_start,
        row_start,
        PATCH_SIZE,
        PATCH_SIZE
    )

    data = src.read(
        1,
        window=window
    )

    if data.shape != (
        PATCH_SIZE,
        PATCH_SIZE
    ):
        return False

    profile = src.profile.copy()

    profile.update(
        width=PATCH_SIZE,
        height=PATCH_SIZE,
        count=1,
        transform=rasterio.windows.transform(
            window,
            src.transform
        ),
        dtype=data.dtype
    )

    with rasterio.open(
        output_path,
        "w",
        **profile
    ) as dst:

        dst.write(
            data,
            1
        )

    return True


# ============================================================
# GENERATE PATCHES
# ============================================================

def generate_patches(
    src,
    center_row,
    center_col,
    offsets,
    output_dir,
    sample_id,
    label,
    required_count
):

    os.makedirs(
        output_dir,
        exist_ok=True
    )

    created = 0

    # First use preferred offsets
    for dr, dc in offsets:

        if created >= required_count:
            break

        row = center_row + dr
        col = center_col + dc

        filename = (
            f"{sample_id}_"
            f"{label}_"
            f"{created + 1:02d}.tif"
        )

        output_path = os.path.join(
            output_dir,
            filename
        )

        if os.path.exists(output_path):

            created += 1
            continue

        if extract_patch(
            src,
            row,
            col,
            output_path
        ):

            created += 1

    # --------------------------------------------------------
    # Fallback search if boundary rejected some offsets
    # --------------------------------------------------------

    if created < required_count:

        step = 100

        for radius in range(
            100,
            3001,
            step
        ):

            if created >= required_count:
                break

            fallback_offsets = [
                (-radius, 0),
                (radius, 0),
                (0, -radius),
                (0, radius),
                (-radius, -radius),
                (-radius, radius),
                (radius, -radius),
                (radius, radius),
            ]

            for dr, dc in fallback_offsets:

                if created >= required_count:
                    break

                row = center_row + dr
                col = center_col + dc

                if not valid_location(
                    src,
                    row,
                    col
                ):
                    continue

                filename = (
                    f"{sample_id}_"
                    f"{label}_"
                    f"{created + 1:02d}.tif"
                )

                output_path = os.path.join(
                    output_dir,
                    filename
                )

                if os.path.exists(output_path):

                    created += 1
                    continue

                if extract_patch(
                    src,
                    row,
                    col,
                    output_path
                ):

                    created += 1

    return created


# ============================================================
# MAIN
# ============================================================

print("=" * 70)
print("METHANEGUARD AI")
print("500 PATCH DATASET GENERATOR")
print("=" * 70)

samples = pd.read_csv(
    SAMPLES_CSV
)

products = pd.read_csv(
    PRODUCTS_CSV
)

print(
    f"\nMARS samples loaded: {len(samples)}"
)

print(
    f"Products loaded: {len(products)}"
)


# ============================================================
# MERGE
# ============================================================

df = samples.merge(
    products[
        [
            "sample_id",
            "product_id",
            "product_name",
            "product_date"
        ]
    ],
    on="sample_id",
    how="inner"
)

print(
    f"Merged observations: {len(df)}"
)

if len(df) != 50:

    raise RuntimeError(
        f"Expected 50 observations, "
        f"but found {len(df)}"
    )


# ============================================================
# OUTPUT
# ============================================================

positive_root = os.path.join(
    OUTPUT_ROOT,
    "positive"
)

control_root = os.path.join(
    OUTPUT_ROOT,
    "control"
)

os.makedirs(
    positive_root,
    exist_ok=True
)

os.makedirs(
    control_root,
    exist_ok=True
)


# ============================================================
# PROCESS
# ============================================================

total_positive = 0
total_control = 0
failed = []

for index, record in df.iterrows():

    sample_id = str(
        record["sample_id"]
    )

    latitude = float(
        record["lat"]
    )

    longitude = float(
        record["lon"]
    )

    product_name = str(
        record["product_name"]
    )

    print("\n" + "-" * 70)

    print(
        f"[{index + 1}/50] {sample_id}"
    )

    print(
        f"Location: {latitude}, {longitude}"
    )

    print(
        f"Product: {product_name}"
    )


    # --------------------------------------------------------
    # PRODUCT
    # --------------------------------------------------------

    product_folder = find_product_folder(
        sample_id,
        product_name
    )

    if product_folder is None:

        print(
            "❌ Product folder not found"
        )

        failed.append(
            sample_id
        )

        continue


    # --------------------------------------------------------
    # BANDS
    # --------------------------------------------------------

    bands = find_band_files(
        product_folder
    )

    missing = [
        band
        for band in BANDS
        if band not in bands
    ]

    if missing:

        print(
            "❌ Missing:",
            missing
        )

        failed.append(
            sample_id
        )

        continue

    print(
        "✓ Found B02 B03 B04 B08"
    )


    # --------------------------------------------------------
    # OPEN B04
    # --------------------------------------------------------

    try:

        with rasterio.open(
            bands["B04"]
        ) as src:

            transformer = Transformer.from_crs(
                "EPSG:4326",
                src.crs,
                always_xy=True
            )

            x, y = transformer.transform(
                longitude,
                latitude
            )

            center_row, center_col = src.index(
                x,
                y
            )

            print(
                f"✓ Pixel: "
                f"row={center_row}, "
                f"col={center_col}"
            )


            # =================================================
            # POSITIVE
            # =================================================

            positive_dir = os.path.join(
                positive_root,
                sample_id
            )

            positive_created = generate_patches(
                src,
                center_row,
                center_col,
                POSITIVE_OFFSETS,
                positive_dir,
                sample_id,
                "positive",
                5
            )

            print(
                f"✓ Positive patches: "
                f"{positive_created}/5"
            )


            # =================================================
            # CONTROL
            # =================================================

            control_dir = os.path.join(
                control_root,
                sample_id
            )

            control_created = generate_patches(
                src,
                center_row,
                center_col,
                CONTROL_OFFSETS,
                control_dir,
                sample_id,
                "control",
                5
            )

            print(
                f"✓ Control patches: "
                f"{control_created}/5"
            )

            total_positive += positive_created
            total_control += control_created


    except Exception as e:

        print(
            "❌ Error:",
            e
        )

        failed.append(
            sample_id
        )


# ============================================================
# FINAL COUNT FROM DISK
# ============================================================

positive_files = 0
control_files = 0

for root, dirs, files in os.walk(
    positive_root
):

    positive_files += sum(
        1
        for f in files
        if f.endswith(".tif")
    )


for root, dirs, files in os.walk(
    control_root
):

    control_files += sum(
        1
        for f in files
        if f.endswith(".tif")
    )


# ============================================================
# SUMMARY
# ============================================================

print("\n")
print("=" * 70)
print("PATCH GENERATION SUMMARY")
print("=" * 70)

print(
    f"Positive patches : {positive_files}"
)

print(
    f"Control patches  : {control_files}"
)

print(
    f"Total patches    : "
    f"{positive_files + control_files}"
)

print(
    f"Failed samples   : {len(failed)}"
)

if failed:

    print("\nFailed samples:")

    for sample_id in failed:

        print(
            " -",
            sample_id
        )

print(
    f"\nOutput: {OUTPUT_ROOT}"
)

if (
    positive_files == 250
    and control_files == 250
):

    print(
        "\n✅ DATASET COMPLETE: 500 PATCHES"
    )

else:

    print(
        "\n⚠️ Dataset is not yet 500."
    )

print("=" * 70)