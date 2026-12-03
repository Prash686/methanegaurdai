import os
import rasterio
from rasterio.windows import Window

bands = {
    "B02": "dataset/sentinel2/T31SBV_20260829T105041_B02_10m.jp2",
    "B03": "dataset/sentinel2/T31SBV_20260829T105041_B03_10m.jp2",
    "B04": "dataset/sentinel2/T31SBV_20260829T105041_B04_10m.jp2",
    "B08": "dataset/sentinel2/T31SBV_20260829T105041_B08_10m.jp2",
}

patch_size = 64
half = patch_size // 2

# Existing known plume center
plume_center = (3049, 235)

# Existing control center
control_center = (4049, 1235)


def extract_patches(center, prefix, rows_offsets, cols_offsets):

    center_row, center_col = center

    for i, (row_offset, col_offset) in enumerate(
        zip(rows_offsets, cols_offsets), start=1
    ):

        row = center_row + row_offset
        col = center_col + col_offset

        patch_name = f"{prefix}_{i:02d}"
        output_dir = os.path.join(
            "dataset",
            "patches",
            patch_name
        )

        os.makedirs(output_dir, exist_ok=True)

        for band, path in bands.items():

            with rasterio.open(path) as src:

                window = Window(
                    col - half,
                    row - half,
                    patch_size,
                    patch_size
                )

                data = src.read(1, window=window)

                profile = src.profile.copy()

                profile.update(
                    height=data.shape[0],
                    width=data.shape[1],
                    transform=src.window_transform(window)
                )

                output_path = os.path.join(
                    output_dir,
                    f"{band}.tif"
                )

                with rasterio.open(
                    output_path,
                    "w",
                    **profile
                ) as dst:
                    dst.write(data, 1)

        print(f"Created: {patch_name}")


# Positive patches around plume
positive_offsets = [
    (0, 0),
    (-100, 0),
    (100, 0),
    (0, -100),
    (0, 100),
]

# Control patches
control_offsets = [
    (0, 0),
    (-100, 0),
    (100, 0),
    (0, -100),
    (0, 100),
]

print("===== POSITIVE PATCHES =====")

extract_patches(
    plume_center,
    "plume",
    [x[0] for x in positive_offsets],
    [x[1] for x in positive_offsets]
)

print()
print("===== CONTROL PATCHES =====")

extract_patches(
    control_center,
    "control",
    [x[0] for x in control_offsets],
    [x[1] for x in control_offsets]
)

print()
print("✅ Multiple patch extraction completed.")