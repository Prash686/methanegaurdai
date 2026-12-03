import rasterio
import os

# Sentinel-2 band files
bands = {
    "B02": "dataset/sentinel2/T31SBV_20260829T105041_B02_10m.jp2",
    "B03": "dataset/sentinel2/T31SBV_20260829T105041_B03_10m.jp2",
    "B04": "dataset/sentinel2/T31SBV_20260829T105041_B04_10m.jp2",
    "B08": "dataset/sentinel2/T31SBV_20260829T105041_B08_10m.jp2",
}

# Output folder
output_dir = "dataset/patches/control_001"
os.makedirs(output_dir, exist_ok=True)

# Existing plume pixel
plume_row = 3049
plume_col = 235

# Move far away from plume
# Same image, same acquisition, different location
control_row = plume_row + 1000
control_col = plume_col + 1000

patch_size = 64
half = patch_size // 2

print("===== CONTROL PATCH EXTRACTION =====")
print("Control center row:", control_row)
print("Control center column:", control_col)

for band_name, path in bands.items():

    with rasterio.open(path) as src:

        row_start = control_row - half
        row_end = control_row + half

        col_start = control_col - half
        col_end = control_col + half

        patch = src.read(
            1,
            window=rasterio.windows.Window(
                col_start,
                row_start,
                patch_size,
                patch_size
            )
        )

        profile = src.profile.copy()
        profile.update(
            height=patch.shape[0],
            width=patch.shape[1],
            transform=src.window_transform(
                rasterio.windows.Window(
                    col_start,
                    row_start,
                    patch_size,
                    patch_size
                )
            )
        )

        output_path = os.path.join(
            output_dir,
            f"{band_name}.tif"
        )

        with rasterio.open(
            output_path,
            "w",
            **profile
        ) as dst:
            dst.write(patch, 1)

        print(
            f"{band_name}: {patch.shape} "
            f"min={patch.min()} "
            f"max={patch.max()} "
            f"mean={patch.mean():.2f}"
        )

print()
print("✅ Control patch extraction completed.")
print("Saved to:", output_dir)