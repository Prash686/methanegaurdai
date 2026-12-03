import os
import requests
import pandas as pd
from dotenv import load_dotenv
from datetime import timedelta

load_dotenv()

CLIENT_ID = os.getenv("CDSE_CLIENT_ID")
CLIENT_SECRET = os.getenv("CDSE_CLIENT_SECRET")

INPUT_PATH = "dataset/samples/mars_sentinel2_50_samples.csv"
OUTPUT_PATH = "dataset/samples/mars_sentinel2_50_products.csv"

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
CATALOG_URL = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"


# ==========================================
# GET ACCESS TOKEN
# ==========================================

print()
print("==========================================")
print(" COPERNICUS PRODUCT MATCHING")
print("==========================================")
print()

print("Requesting Copernicus access token...")

response = requests.post(
    TOKEN_URL,
    data={
        "grant_type": "client_credentials",
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
    },
    timeout=60
)

response.raise_for_status()

token = response.json()["access_token"]

headers = {
    "Authorization": f"Bearer {token}"
}

print("✅ Authentication successful")


# ==========================================
# LOAD MARS SAMPLES
# ==========================================

df = pd.read_csv(INPUT_PATH)

print()
print("MARS samples:", len(df))
print()


# ==========================================
# MATCH PRODUCTS
# ==========================================

results = []

for index, row in df.iterrows():

    sample_id = row["sample_id"]
    lat = float(row["lat"])
    lon = float(row["lon"])
    tile_date = pd.to_datetime(row["tile_date"])

    start_time = (
        tile_date - timedelta(minutes=15)
    ).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    end_time = (
        tile_date + timedelta(minutes=15)
    ).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    print(
        f"[{index + 1:02d}/50] "
        f"{sample_id} | "
        f"{lat:.5f}, {lon:.5f}"
    )

    # --------------------------------------
    # OData query
    # --------------------------------------

    params = {
        "$filter": (
            "Collection/Name eq 'SENTINEL-2' "
            f"and ContentDate/Start ge {start_time} "
            f"and ContentDate/Start le {end_time} "
            f"and OData.CSC.Intersects("
            f"area=geography'SRID=4326;"
            f"POINT({lon} {lat})'"
            f")"
        ),
        "$orderby": "ContentDate/Start asc",
        "$top": 10
    }

    try:

        r = requests.get(
            CATALOG_URL,
            headers=headers,
            params=params,
            timeout=60
        )

        r.raise_for_status()

        products = r.json().get("value", [])

        # ----------------------------------
        # Prefer L2A
        # ----------------------------------

        l2a = [
            p for p in products
            if "MSIL2A" in p.get("Name", "")
        ]

        if l2a:
            product = l2a[0]

        elif products:
            product = products[0]

        else:
            print("   ❌ No product found")

            results.append({
                "sample_id": sample_id,
                "product_id": "",
                "product_name": "",
                "product_date": "",
                "online": False
            })

            continue


        print(
            "   ✅",
            product.get("Name", "")
        )

        results.append({
            "sample_id": sample_id,
            "product_id": product.get("Id", ""),
            "product_name": product.get("Name", ""),
            "product_date": product.get(
                "ContentDate", {}
            ).get("Start", ""),
            "online": product.get(
                "Online",
                False
            )
        })

    except Exception as e:

        print(
            "   ⚠️ Error:",
            str(e)
        )

        results.append({
            "sample_id": sample_id,
            "product_id": "",
            "product_name": "",
            "product_date": "",
            "online": False
        })


# ==========================================
# SAVE RESULTS
# ==========================================

results_df = pd.DataFrame(results)

results_df.to_csv(
    OUTPUT_PATH,
    index=False
)


# ==========================================
# SUMMARY
# ==========================================

matched = (
    results_df["product_id"]
    .astype(str)
    .str.len()
    > 0
).sum()


print()
print("==========================================")
print(" MATCHING COMPLETED")
print("==========================================")
print()

print(
    "Total samples:",
    len(results_df)
)

print(
    "Products matched:",
    matched
)

print(
    "Products missing:",
    len(results_df) - matched
)

print()
print("Saved to:")
print(OUTPUT_PATH)