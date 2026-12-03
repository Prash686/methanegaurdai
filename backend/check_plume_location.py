import rasterio
from rasterio.warp import transform

image_path = (
    "dataset/sentinel2/"
    "T31SBV_20260829T105041_B04_10m.jp2"
)

lat = 35.82474
lon = -0.29486

with rasterio.open(image_path) as src:

    print("===== RASTER =====")
    print("CRS:", src.crs)
    print("Bounds:", src.bounds)
    print("Resolution:", src.res)

    x, y = transform(
        "EPSG:4326",
        src.crs,
        [lon],
        [lat]
    )

    x = x[0]
    y = y[0]

    print("\n===== MARS POINT =====")
    print("Latitude:", lat)
    print("Longitude:", lon)

    print("\n===== PROJECTED POINT =====")
    print("X:", x)
    print("Y:", y)

    row, col = src.index(x, y)

    print("\n===== PIXEL LOCATION =====")
    print("Row:", row)
    print("Column:", col)

    inside = (
        0 <= row < src.height
        and
        0 <= col < src.width
    )

    print("\nInside raster:", inside)

    if inside:
        value = src.read(1)[row, col]
        print("B04 pixel value:", value)