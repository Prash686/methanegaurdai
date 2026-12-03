import os
import rasterio
from rasterio.windows import Window

bands = {
    "B02": "dataset/sentinel2/T31SBV_20260829T105041_B02_10m.jp2",
    "B03": "dataset/sentinel2/T31SBV_20260829T105041_B03_10m.jp2",
    "B04": "dataset/sentinel2/T31SBV_20260829T105041_B04_10m.jp2",
    "B08": "dataset/sentinel2/T31SBV_20260829T105041_B08_10m.jp2",
}

row = 3049
col = 235

patch_size = 64
half = patch_size // 2

row_start = row - half
col_start = col - half

output_dir = "dataset/patches/plume_001"
os.makedirs(output_dir, exist_ok=True)

print("===== PATCH EXTRACTION =====")
print("Center row:", row)
print("Center column:", col)
print("Patch size:", patch_size)
print("Row range:", row_start, "to", row_start + patch_size)
print("Column range:", col_start, "to", col_start + patch_size)

for band_name, path in bands.items():

    with rasterio.open(path) as src:

        window = Window(
            col_start,
            row_start,
            patch_size,
            patch_size
        )

        data = src.read(1, window=window)

        output_path = os.path.join(
            output_dir,
            f"{band_name}.tif"
        )

        profile = src.profile.copy()
        profile.update({
            "height": patch_size,
            "width": patch_size,
            "transform": src.window_transform(window),
            "count": 1
        })

        with rasterio.open(
            output_path,
            "w",
            **profile
        ) as dst:
            dst.write(data, 1)

        print(
            f"{band_name}:",
            data.shape,
            "min=", data.min(),
            "max=", data.max(),
            "mean=", data.mean()
        )

print("\n✅ Patch extraction completed.")
print("Saved to:", output_dir)