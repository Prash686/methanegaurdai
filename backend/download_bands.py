import os
import requests
from dotenv import load_dotenv

load_dotenv()

CLIENT_ID = os.getenv("CDSE_CLIENT_ID")
CLIENT_SECRET = os.getenv("CDSE_CLIENT_SECRET")

PRODUCT_ID = "8e2630be-f9f2-4bd3-9c3e-ca20489dcc65"

PRODUCT_NAME = (
    "S2A_MSIL2A_20260829T105041_N0512_R051_T31SBV_20260829T201810.SAFE"
)

GRANULE_NAME = "L2A_T31SBV_A058421_20260829T110104"

BASE_URL = (
    "https://download.dataspace.copernicus.eu/odata/v1/Products("
    + PRODUCT_ID
    + ")/Nodes("
    + PRODUCT_NAME
    + ")/Nodes(GRANULE)/Nodes("
    + GRANULE_NAME
    + ")/Nodes(IMG_DATA)/Nodes(R10m)/Nodes"
)

OUTPUT_DIR = "dataset/sentinel2"

os.makedirs(OUTPUT_DIR, exist_ok=True)

bands = [
    "T31SBV_20260829T105041_B02_10m.jp2",
    "T31SBV_20260829T105041_B03_10m.jp2",
    "T31SBV_20260829T105041_B04_10m.jp2",
    "T31SBV_20260829T105041_B08_10m.jp2",
]


def get_access_token():
    token_url = (
        "https://identity.dataspace.copernicus.eu/"
        "auth/realms/CDSE/protocol/openid-connect/token"
    )

    response = requests.post(
        token_url,
        data={
            "grant_type": "client_credentials",
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
        timeout=30,
    )

    response.raise_for_status()

    return response.json()["access_token"]


def get_file_id(filename):
    response = requests.get(
        BASE_URL,
        timeout=30,
    )

    response.raise_for_status()

    data = response.json()

    for item in data.get("result", []):
        if item.get("Name") == filename:
            return item["Id"]

    return None


def download_file(filename, token):

    print("\nChecking:", filename)

    file_id = get_file_id(filename)

    if not file_id:
        print("❌ File not found:", filename)
        return

    download_url = (
        BASE_URL
        + "("
        + file_id
        + ")/$value"
    )

    output_path = os.path.join(
        OUTPUT_DIR,
        filename
    )

    print("Downloading...")
    print("Output:", output_path)

    headers = {
        "Authorization": f"Bearer {token}"
    }

    with requests.get(
        download_url,
        headers=headers,
        stream=True,
        timeout=300,
    ) as response:

        response.raise_for_status()

        total = 0

        with open(output_path, "wb") as file:

            for chunk in response.iter_content(
                chunk_size=1024 * 1024
            ):

                if chunk:
                    file.write(chunk)
                    total += len(chunk)

        print(
            f"✅ Downloaded: {total / (1024 * 1024):.2f} MB"
        )


print("Getting Copernicus access token...")

token = get_access_token()

print("✅ Authentication successful")

print("\n===== DOWNLOADING SENTINEL-2 BANDS =====")

for band in bands:
    download_file(band, token)

print("\n===== COMPLETE =====")