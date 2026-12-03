import os
import csv
import time
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv


# ============================================================
# CONFIG
# ============================================================

load_dotenv()

USERNAME = os.getenv("CDSE_USERNAME")
PASSWORD = os.getenv("CDSE_PASSWORD")

if not USERNAME or not PASSWORD:
    raise RuntimeError(
        "CDSE_USERNAME / CDSE_PASSWORD .env मध्ये missing आहेत."
    )


TOKEN_URL = (
    "https://identity.dataspace.copernicus.eu/"
    "auth/realms/CDSE/protocol/openid-connect/token"
)

CATALOGUE_URL = (
    "https://catalogue.dataspace.copernicus.eu/odata/v1"
)

DOWNLOAD_URL = (
    "https://download.dataspace.copernicus.eu/odata/v1"
)


INPUT_CSV = Path(
    "dataset/samples/mars_sentinel2_50_products.csv"
)

OUTPUT_DIR = Path(
    "dataset/sentinel2_50"
)

OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True
)


# ONLY 10m bands
REQUIRED_BANDS = [
    "B02",
    "B03",
    "B04",
    "B08"
]


# ============================================================
# SESSION
# ============================================================

session = requests.Session()

session.headers.update({
    "User-Agent": "MethaneGuard-AI/1.0"
})


# ============================================================
# AUTHENTICATION
# ============================================================

def get_token():

    print(
        "🔐 Requesting Copernicus user-login token..."
    )

    response = session.post(
        TOKEN_URL,
        data={
            "client_id": "cdse-public",
            "username": USERNAME,
            "password": PASSWORD,
            "grant_type": "password"
        },
        timeout=30
    )

    if response.status_code != 200:

        print(
            "❌ Authentication failed:",
            response.status_code
        )

        print(
            response.text[:1000]
        )

        raise RuntimeError(
            "Copernicus authentication failed."
        )

    token = response.json().get(
        "access_token"
    )

    if not token:

        raise RuntimeError(
            "Access token not received."
        )

    session.headers.update({
        "Authorization": f"Bearer {token}"
    })

    print(
        "✅ Copernicus authentication successful!"
    )


# ============================================================
# GET REQUEST
# ============================================================

def get_request(
    url,
    stream=False
):

    for attempt in range(2):

        try:

            response = session.get(
                url,
                stream=stream,
                timeout=(20, 120)
            )

        except requests.exceptions.Timeout:

            print(
                "   ⏱️ Request timeout"
            )

            if attempt == 0:

                print(
                    "   🔄 Retrying..."
                )

                continue

            return None

        except Exception as error:

            print(
                "   ❌ Request error:",
                error
            )

            return None

        # ----------------------------------------------------
        # Refresh token
        # ----------------------------------------------------

        if response.status_code == 401:

            print(
                "   🔄 HTTP 401 → refreshing token..."
            )

            get_token()

            continue

        return response

    return None


# ============================================================
# LOAD CSV
# ============================================================

def load_products():

    if not INPUT_CSV.exists():

        raise FileNotFoundError(
            f"CSV not found:\n{INPUT_CSV}"
        )

    products = []

    with open(
        INPUT_CSV,
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.DictReader(file)

        print(
            "CSV columns:",
            reader.fieldnames
        )

        for row in reader:

            products.append({
                "sample_id": row["sample_id"],
                "product_id": row["product_id"],
                "product_name": row["product_name"]
            })

    return products


# ============================================================
# GET CHILD NODES
#
# This intentionally uses:
#
# /Nodes(NAME)/Nodes
#
# because this exact tree traversal worked with the
# Copernicus products already matched for the 50 samples.
# ============================================================

def get_children(
    product_id,
    path
):

    url = (
        f"{CATALOGUE_URL}/Products"
        f"({product_id})"
    )

    for node_name in path:

        url += (
            f"/Nodes({node_name})"
        )

    url += "/Nodes"

    response = get_request(
        url
    )

    if response is None:
        return []

    if response.status_code != 200:

        return []

    try:

        data = response.json()

    except Exception:

        return []

    return data.get(
        "result",
        []
    )


# ============================================================
# RECURSIVE PRODUCT TREE SEARCH
# ============================================================

def find_band_paths(
    product_id,
    product_name
):

    found = {}

    visited = set()

    # --------------------------------------------------------
    # Start at product root
    # --------------------------------------------------------

    queue = [
        []
    ]

    while queue:

        current_path = queue.pop(0)

        path_key = "/".join(
            current_path
        )

        if path_key in visited:

            continue

        visited.add(
            path_key
        )

        # ----------------------------------------------------
        # Read children
        # ----------------------------------------------------

        children = get_children(
            product_id,
            current_path
        )

        for node in children:

            name = node.get(
                "Name",
                ""
            )

            node_type = node.get(
                "Type",
                ""
            )

            new_path = (
                current_path
                + [name]
            )

            # ------------------------------------------------
            # JP2 file
            # ------------------------------------------------

            if name.lower().endswith(
                ".jp2"
            ):

                # MUST be R10m
                if "_10m.jp2" not in name:

                    continue

                for band in REQUIRED_BANDS:

                    target = (
                        f"_{band}_10m.jp2"
                    )

                    if target in name:

                        if band not in found:

                            found[band] = {
                                "name": name,
                                "path": new_path
                            }

                            print(
                                f"   ✓ Found {band}: "
                                f"{name}"
                            )

                continue

            # ------------------------------------------------
            # Folder
            # ------------------------------------------------

            # Only traverse useful folders.
            #
            # We don't need metadata / HTML branches.
            # But keeping the full tree safe is okay.
            # ------------------------------------------------

            queue.append(
                new_path
            )

        # ----------------------------------------------------
        # Stop after all four bands
        # ----------------------------------------------------

        if all(
            band in found
            for band in REQUIRED_BANDS
        ):

            break

    return found


# ============================================================
# BUILD DOWNLOAD URL
# ============================================================

def build_download_url(
    product_id,
    node_path
):

    url = (
        f"{DOWNLOAD_URL}/Products"
        f"({product_id})"
    )

    for node_name in node_path:

        url += (
            f"/Nodes({node_name})"
        )

    url += "/$value"

    return url


# ============================================================
# DOWNLOAD BAND
# ============================================================

def download_band(
    product_id,
    band_info,
    output_file
):

    # --------------------------------------------------------
    # Existing file
    # --------------------------------------------------------

    if (
        output_file.exists()
        and output_file.stat().st_size > 1024
    ):

        size_mb = (
            output_file.stat().st_size
            / 1024
            / 1024
        )

        print(
            f"   ✓ Already exists: "
            f"{output_file.name} "
            f"({size_mb:.1f} MB)"
        )

        return True

    # --------------------------------------------------------
    # Exact Copernicus node path
    # --------------------------------------------------------

    url = build_download_url(
        product_id,
        band_info["path"]
    )

    print(
        f"   ⬇️ Downloading "
        f"{band_info['name']}"
    )

    response = get_request(
        url,
        stream=True
    )

    if response is None:

        print(
            "   ❌ No response"
        )

        return False

    # --------------------------------------------------------
    # Handle redirect manually
    # --------------------------------------------------------

    redirect_count = 0

    while response.status_code in (
        301,
        302,
        303,
        307,
        308
    ):

        redirect_count += 1

        if redirect_count > 10:

            print(
                "   ❌ Too many redirects"
            )

            return False

        location = response.headers.get(
            "Location"
        )

        if not location:

            print(
                "   ❌ Redirect location missing"
            )

            return False

        response = get_request(
            location,
            stream=True
        )

        if response is None:

            return False

    # --------------------------------------------------------
    # HTTP check
    # --------------------------------------------------------

    if response.status_code != 200:

        print(
            f"   ❌ Download failed: "
            f"HTTP {response.status_code}"
        )

        try:

            print(
                response.text[:500]
            )

        except Exception:
            pass

        return False

    # --------------------------------------------------------
    # Save temporary file
    # --------------------------------------------------------

    temp_file = Path(
        str(output_file)
        + ".part"
    )

    total_bytes = 0

    try:

        with open(
            temp_file,
            "wb"
        ) as file:

            for chunk in response.iter_content(
                chunk_size=1024 * 1024
            ):

                if chunk:

                    file.write(
                        chunk
                    )

                    total_bytes += len(
                        chunk
                    )

        # ----------------------------------------------------
        # Validate
        # ----------------------------------------------------

        if total_bytes < 1024:

            print(
                "   ❌ Downloaded file too small"
            )

            temp_file.unlink(
                missing_ok=True
            )

            return False

        # ----------------------------------------------------
        # Final file
        # ----------------------------------------------------

        temp_file.replace(
            output_file
        )

        size_mb = (
            total_bytes
            / 1024
            / 1024
        )

        print(
            f"   ✅ Downloaded "
            f"{output_file.name} "
            f"({size_mb:.1f} MB)"
        )

        return True

    except Exception as error:

        print(
            "   ❌ File save error:",
            error
        )

        temp_file.unlink(
            missing_ok=True
        )

        return False


# ============================================================
# PROCESS ONE PRODUCT
# ============================================================

def process_product(
    product,
    index,
    total
):

    sample_id = product[
        "sample_id"
    ]

    product_id = product[
        "product_id"
    ]

    product_name = product[
        "product_name"
    ]

    print()
    print("=" * 75)

    print(
        f"[{index}/{total}] "
        f"{sample_id}"
    )

    print(
        f"Product: "
        f"{product_name}"
    )

    print(
        f"ID: "
        f"{product_id}"
    )

    print("=" * 75)

    output_dir = (
        OUTPUT_DIR
        / sample_id
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    # --------------------------------------------------------
    # Search
    # --------------------------------------------------------

    print(
        "🔎 Searching Sentinel-2 R10m bands..."
    )

    bands = find_band_paths(
        product_id,
        product_name
    )

    print()

    print(
        f"Found: "
        f"{len(bands)}/4 bands"
    )

    # --------------------------------------------------------
    # Missing
    # --------------------------------------------------------

    missing = [
        band
        for band in REQUIRED_BANDS
        if band not in bands
    ]

    if missing:

        print(
            "⚠️ Missing:",
            ", ".join(missing)
        )

        return False

    # --------------------------------------------------------
    # Download
    # --------------------------------------------------------

    success = True

    for band in REQUIRED_BANDS:

        info = bands[band]

        output_file = (
            output_dir
            / info["name"]
        )

        ok = download_band(
            product_id,
            info,
            output_file
        )

        if not ok:

            success = False

        time.sleep(
            0.5
        )

    return success


# ============================================================
# MAIN
# ============================================================

def main():

    print()
    print("=" * 75)

    print(
        "        METHANEGUARD AI"
    )

    print(
        "        SENTINEL-2 R10m DOWNLOADER"
    )

    print(
        "        50 MARS-LINKED PRODUCTS"
    )

    print("=" * 75)

    # --------------------------------------------------------
    # Authentication
    # --------------------------------------------------------

    get_token()

    # --------------------------------------------------------
    # Load products
    # --------------------------------------------------------

    products = load_products()

    print()

    print(
        f"📦 Products loaded: "
        f"{len(products)}"
    )

    # --------------------------------------------------------
    # Counters
    # --------------------------------------------------------

    completed = 0
    incomplete = 0

    # --------------------------------------------------------
    # Download all
    # --------------------------------------------------------

    for index, product in enumerate(
        products,
        start=1
    ):

        try:

            result = process_product(
                product,
                index,
                len(products)
            )

            if result:

                completed += 1

            else:

                incomplete += 1

        except KeyboardInterrupt:

            print()
            print(
                "⛔ Stopped by user."
            )

            break

        except Exception as error:

            print()
            print(
                "❌ Product error:",
                error
            )

            incomplete += 1

    # --------------------------------------------------------
    # Summary
    # --------------------------------------------------------

    print()
    print("=" * 75)
    print(
        "DOWNLOAD SUMMARY"
    )
    print("=" * 75)

    print(
        f"Completed : "
        f"{completed}/{len(products)}"
    )

    print(
        f"Incomplete: "
        f"{incomplete}/{len(products)}"
    )

    print()

    print(
        f"Output: "
        f"{OUTPUT_DIR}"
    )

    print("=" * 75)


# ============================================================
# RUN
# ============================================================

if __name__ == "__main__":

    main()