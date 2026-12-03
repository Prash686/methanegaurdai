import pandas as pd

file_path = "dataset/raw/unep_methanedata_detected_plumes.csv"

df = pd.read_csv(file_path)

df["tile_date_parsed"] = pd.to_datetime(
    df["tile_date"],
    errors="coerce"
)

matches = df[
    (df["satellite"] == "Sentinel-2 - ESA") &
    (df["tile_date_parsed"].dt.date == pd.Timestamp("2026-08-29").date())
]

print("\n===== SENTINEL-2 RECORDS ON 2026-08-29 =====")
print("Matches:", len(matches))

if len(matches) > 0:

    print(
        matches[
            [
                "id_plume",
                "tile_date",
                "lat",
                "lon",
                "tile",
                "ch4_fluxrate",
                "country",
                "sector"
            ]
        ].to_string(index=False)
    )
else:
    print("No Sentinel-2 records found for this date.")