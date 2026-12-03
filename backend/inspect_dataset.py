import pandas as pd

file_path = "dataset/raw/unep_methanedata_detected_plumes.csv"

df = pd.read_csv(file_path)

print("\n===== DATASET INFO =====")
print("Rows:", len(df))
print("Columns:", len(df.columns))

print("\n===== COLUMN NAMES =====")
for column in df.columns:
    print(column)

print("\n===== FIRST 5 ROWS =====")
print(df.head())

print("\n===== MISSING VALUES =====")
print(df.isnull().sum())
print("\n===== SATELLITE COUNTS =====")
print(df["satellite"].value_counts())

print("\n===== COUNTRY COUNTS =====")
print(df["country"].value_counts().head(20))

print("\n===== SECTOR COUNTS =====")
print(df["sector"].value_counts())

print("\n===== CH4 FLUXRATE STATISTICS =====")
print(df["ch4_fluxrate"].describe())

print("\n===== SATELLITE + TILE SAMPLE =====")

print(
    df[
        [
            "id_plume",
            "satellite",
            "tile_date",
            "lat",
            "lon",
            "tile",
            "ch4_fluxrate"
        ]
    ].head(20).to_string(index=False)
)
print("\n===== SENTINEL-2 USABLE RECORDS =====")

sentinel2 = df[
    (df["satellite"] == "Sentinel-2 - ESA") &
    (df["tile"].notna()) &
    (df["ch4_fluxrate"].notna())
]

print("Usable Sentinel-2 records:", len(sentinel2))

print("\nSample:")
print(
    sentinel2[
        [
            "id_plume",
            "tile_date",
            "lat",
            "lon",
            "tile",
            "ch4_fluxrate"
        ]
    ].head(10).to_string(index=False)
)
print("\n===== SENTINEL-2 DATE RANGE =====")

sentinel2_dates = pd.to_datetime(
    sentinel2["tile_date"],
    errors="coerce"
)

print("Earliest:", sentinel2_dates.min())
print("Latest:", sentinel2_dates.max())

print("\n===== SENTINEL-2 YEAR COUNTS =====")

print(
    sentinel2_dates
    .dt.year
    .value_counts()
    .sort_index()
)
print("\n===== RECENT SENTINEL-2 SAMPLE =====")

recent_s2 = sentinel2.sort_values("tile_date", ascending=False)

print(
    recent_s2[
        [
            "id_plume",
            "tile_date",
            "lat",
            "lon",
            "tile",
            "ch4_fluxrate"
        ]
    ].head(5).to_string(index=False)
)
