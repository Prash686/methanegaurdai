import os
import requests
import pandas as pd
from dotenv import load_dotenv

load_dotenv()

CLIENT_ID = os.getenv("CDSE_CLIENT_ID")
CLIENT_SECRET = os.getenv("CDSE_CLIENT_SECRET")

TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)

PRODUCTS_URL = (
    "https://catalogue.dataspace.copernicus.eu/"
    "odata/v1/Products"
)

INPUT_CSV = "dataset/samples/mars_sentinel2_50_products.csv"


def get_token():

    response = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
        },
        timeout=60,
    )

    response.raise_for_status()

    return response.json()["access_token"]


def main():

    print("\nGetting Copernicus token...")

    token = get_token()

    headers = {
        "Authorization": f"Bearer {token}"
    }

    print("✅ Token OK")

    df = pd.read_csv(INPUT_CSV)

    row = df.iloc[0]

    product_id = row["product_id"]
    product_name = row["product_name"]

    print("\n==========================================")
    print("FIRST PRODUCT")
    print("==========================================")

    print("Product ID:")
    print(product_id)

    print("\nProduct:")
    print(product_name)

    url = (
        f"{PRODUCTS_URL}"
        f"({product_id})/Nodes"
    )

    print("\nRequest:")
    print(url)

    print("\nRequesting root nodes...")

    response = requests.get(
        url,
        headers=headers,
        timeout=30,
    )

    print(
        "\nHTTP status:",
        response.status_code
    )

    print(
        "Response size:",
        len(response.text)
    )

    response.raise_for_status()

    data = response.json()

    nodes = data.get("result", [])

    print(
        "\nRoot nodes:",
        len(nodes)
    )

    if not nodes:

        print("❌ No root node returned")
        return

    root = nodes[0]

    print("\n==========================================")
    print("ROOT NODE JSON")
    print("==========================================")

    print(root)

    print("\n==========================================")
    print("IMPORTANT FIELDS")
    print("==========================================")

    print("Id:")
    print(root.get("Id"))

    print("\nName:")
    print(root.get("Name"))

    print("\nPath:")
    print(root.get("Path"))

    print("\nType:")
    print(root.get("Type"))

    print("\nNodes:")
    print(root.get("Nodes"))

    print("\n==========================================")
    print("DONE")
    print("==========================================")


if __name__ == "__main__":
    main()