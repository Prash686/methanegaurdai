import numpy as np
import matplotlib.pyplot as plt
import rasterio
import os


# =====================================================
# PATH
# =====================================================

base = "dataset/patches/plume_001"


# =====================================================
# READ BAND
# =====================================================

def read_band(name):

    path = f"{base}/{name}.tif"

    with rasterio.open(path) as src:
        return src.read(1).astype(np.float32)


# Load Sentinel-2 bands
b02 = read_band("B02")   # Blue
b03 = read_band("B03")   # Green
b04 = read_band("B04")   # Red
b08 = read_band("B08")   # NIR


# =====================================================
# NORMALIZATION
# =====================================================

def normalize(img):

    low = np.percentile(img, 2)
    high = np.percentile(img, 98)

    if high <= low:
        return np.zeros_like(img)

    result = (img - low) / (high - low)

    return np.clip(result, 0, 1)


blue = normalize(b02)
green = normalize(b03)
red = normalize(b04)
nir = normalize(b08)


# =====================================================
# RGB COMPOSITE
# =====================================================

rgb = np.stack(
    [red, green, blue],
    axis=-1
)

# Slight contrast enhancement
rgb = np.clip(rgb ** 0.75, 0, 1)


# =====================================================
# RGB IMAGE
# =====================================================

plt.figure(figsize=(10, 10))

plt.imshow(
    rgb,
    interpolation="nearest"
)

plt.title(
    "Sentinel-2 RGB — MARS Reference Patch\n"
    "64 × 64 pixels | 10 m resolution"
)

plt.axis("off")

plt.tight_layout()

plt.savefig(
    f"{base}/rgb_sharp.png",
    dpi=300,
    bbox_inches="tight"
)

print("Opening RGB image...")

plt.show()


# =====================================================
# B04 RED BAND
# =====================================================

plt.figure(figsize=(10, 10))

plt.imshow(
    red,
    cmap="gray",
    interpolation="nearest"
)

plt.title(
    "Sentinel-2 B04 — Red Band\n"
    "64 × 64 pixels | 10 m resolution"
)

plt.colorbar(
    label="Normalized reflectance"
)

plt.axis("off")

plt.tight_layout()

plt.savefig(
    f"{base}/B04_sharp.png",
    dpi=300,
    bbox_inches="tight"
)

print("Opening B04 image...")

plt.show()


# =====================================================
# B08 NIR BAND
# =====================================================

plt.figure(figsize=(10, 10))

plt.imshow(
    nir,
    cmap="gray",
    interpolation="nearest"
)

plt.title(
    "Sentinel-2 B08 — NIR Band\n"
    "64 × 64 pixels | 10 m resolution"
)

plt.colorbar(
    label="Normalized reflectance"
)

plt.axis("off")

plt.tight_layout()

plt.savefig(
    f"{base}/B08_sharp.png",
    dpi=300,
    bbox_inches="tight"
)

print("Opening B08 image...")

plt.show()


# =====================================================
# B08 / B04 RATIO
# =====================================================

ratio = b08 / (b04 + 1e-6)


plt.figure(figsize=(10, 10))

plt.imshow(
    ratio,
    interpolation="nearest"
)

plt.title(
    "B08 / B04 Spectral Ratio\n"
    "64 × 64 pixels"
)

plt.colorbar(
    label="NIR / Red"
)

plt.axis("off")

plt.tight_layout()

plt.savefig(
    f"{base}/ratio_sharp.png",
    dpi=300,
    bbox_inches="tight"
)

print("Opening spectral ratio image...")

plt.show()


# =====================================================
# FINISHED
# =====================================================

print("\n========================================")
print("✅ Visualization completed successfully")
print("========================================")

print("\nGenerated files:")

print(
    os.path.abspath(
        f"{base}/rgb_sharp.png"
    )
)

print(
    os.path.abspath(
        f"{base}/B04_sharp.png"
    )
)

print(
    os.path.abspath(
        f"{base}/B08_sharp.png"
    )
)

print(
    os.path.abspath(
        f"{base}/ratio_sharp.png"
    )
)