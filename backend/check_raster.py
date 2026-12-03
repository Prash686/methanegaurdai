import os
import rasterio

folder = "dataset/sentinel2"

files = [
    "T31SBV_20260829T105041_B02_10m.jp2",
    "T31SBV_20260829T105041_B03_10m.jp2",
    "T31SBV_20260829T105041_B04_10m.jp2",
    "T31SBV_20260829T105041_B08_10m.jp2",
]

for filename in files:

    path = os.path.join(folder, filename)

    print("\n==============================")
    print("FILE:", filename)
    print("==============================")

    with rasterio.open(path) as src:

        print("Width:", src.width)
        print("Height:", src.height)
        print("Bands:", src.count)
        print("CRS:", src.crs)
        print("Resolution:", src.res)
        print("Bounds:", src.bounds)
        print("Data type:", src.dtypes[0])
        print("NoData:", src.nodata)

        data = src.read(1)

        print("Minimum:", data.min())
        print("Maximum:", data.max())
        print("Mean:", data.mean())