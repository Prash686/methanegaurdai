import os
import pandas as pd


# ==========================================
# PATHS
# ==========================================

INPUT_PATH = "dataset/raw/unep_methanedata_detected_plumes.csv"
OUTPUT_DIR = "dataset/samples"

os.makedirs(OUTPUT_DIR, exist_ok=True)

OUTPUT_PATH = os.path.join(
    OUTPUT_DIR,
    "mars_sentinel2_50_samples.csv"
)


# ==========================================
# SETTINGS
# ==========================================

TARGET_SAMPLES = 50


# ==========================================
# LOAD MARS DATASET
# ==========================================

print()
print("==========================================")
print("   METHANEGUARD AI - MARS SAMPLE SELECTOR")
print("==========================================")
print()

print("Loading MARS dataset...")

df = pd.read_csv(INPUT_PATH)

print("Total MARS records:", len(df))


# ==========================================
# SELECT SENTINEL-2
# ==========================================

sentinel2 = df[
    df["satellite"].astype(str).str.strip()
    == "Sentinel-2 - ESA"
].copy()


print(
    "Sentinel-2 records:",
    len(sentinel2)
)


# ==========================================
# REQUIRED DATA CHECK
# ==========================================

required_columns = [
    "id_plume",
    "tile_date",
    "lat",
    "lon",
    "tile",
    "ch4_fluxrate",
    "country",
    "sector"
]

missing_columns = [
    col
    for col in required_columns
    if col not in sentinel2.columns
]

if missing_columns:

    print()
    print("❌ Missing columns:")
    print(missing_columns)
    raise SystemExit


# ==========================================
# REMOVE INVALID RECORDS
# ==========================================

sentinel2 = sentinel2[
    sentinel2["lat"].notna()
    & sentinel2["lon"].notna()
    & sentinel2["tile_date"].notna()
    & sentinel2["tile"].notna()
    & sentinel2["ch4_fluxrate"].notna()
].copy()


print(
    "After required-data filtering:",
    len(sentinel2)
)


# ==========================================
# CONVERT DATE
# ==========================================

sentinel2["tile_date"] = pd.to_datetime(
    sentinel2["tile_date"],
    errors="coerce"
)


sentinel2 = sentinel2[
    sentinel2["tile_date"].notna()
].copy()


# ==========================================
# REMOVE DUPLICATE OBSERVATIONS
# ==========================================

sentinel2 = sentinel2.drop_duplicates(
    subset=[
        "lat",
        "lon",
        "tile_date",
        "tile"
    ]
).copy()


print(
    "After duplicate removal:",
    len(sentinel2)
)


# ==========================================
# SORT BY DATE
# ==========================================

sentinel2 = sentinel2.sort_values(
    "tile_date",
    ascending=False
).copy()


# ==========================================
# DIVERSITY SELECTION
# ==========================================
#
# We don't want 50 observations from
# the same country/location.
#
# First select at most 2 records from
# each country.
#
# Then fill remaining slots from
# the complete dataset.
#

selected_parts = []

country_counts = {}

for _, row in sentinel2.iterrows():

    country = str(row["country"]).strip()

    current_count = country_counts.get(
        country,
        0
    )

    if current_count < 2:

        selected_parts.append(row)

        country_counts[country] = (
            current_count + 1
        )

    if len(selected_parts) >= TARGET_SAMPLES:
        break


selected = pd.DataFrame(
    selected_parts
)


# ==========================================
# FILL REMAINING SLOTS
# ==========================================

if len(selected) < TARGET_SAMPLES:

    selected_ids = set(
        selected["id_plume"]
        .astype(str)
    )

    remaining = sentinel2[
        ~sentinel2["id_plume"]
        .astype(str)
        .isin(selected_ids)
    ]

    remaining_needed = (
        TARGET_SAMPLES
        - len(selected)
    )

    additional = remaining.head(
        remaining_needed
    )

    selected = pd.concat(
        [
            selected,
            additional
        ],
        ignore_index=True
    )


# ==========================================
# FINAL SAFETY DEDUPLICATION
# ==========================================

selected = selected.drop_duplicates(
    subset=[
        "lat",
        "lon",
        "tile_date",
        "tile"
    ]
).copy()


selected = selected.head(
    TARGET_SAMPLES
)


# ==========================================
# ADD SAMPLE ID
# ==========================================

selected.insert(
    0,
    "sample_id",
    [
        f"mars_s2_{i:03d}"
        for i in range(
            1,
            len(selected) + 1
        )
    ]
)


# ==========================================
# SELECT IMPORTANT COLUMNS
# ==========================================

output_columns = [
    "sample_id",
    "id_plume",
    "tile_date",
    "lat",
    "lon",
    "tile",
    "ch4_fluxrate",
    "country",
    "sector",
    "actionable",
    "notified"
]


selected = selected[
    [
        col
        for col in output_columns
        if col in selected.columns
    ]
]


# ==========================================
# SAVE
# ==========================================

selected.to_csv(
    OUTPUT_PATH,
    index=False
)


# ==========================================
# SUMMARY
# ==========================================

print()
print("==========================================")
print("          SELECTION COMPLETED")
print("==========================================")
print()

print(
    "Selected samples:",
    len(selected)
)

print()

print("Countries represented:")

print(
    selected["country"]
    .value_counts()
    .to_string()
)

print()

print("Sector distribution:")

print(
    selected["sector"]
    .value_counts()
    .to_string()
)

print()

print("Selected samples:")
print()

print(
    selected[
        [
            "sample_id",
            "tile_date",
            "lat",
            "lon",
            "tile",
            "country",
            "ch4_fluxrate"
        ]
    ].to_string(index=False)
)

print()
print("==========================================")
print("✅ 50-sample MARS Sentinel-2 list created")
print("==========================================")
print()

print("Saved to:")
print(OUTPUT_PATH)