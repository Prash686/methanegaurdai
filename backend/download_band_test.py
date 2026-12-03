import requests

product_id = "8e2630be-f9f2-4bd3-9c3e-ca20489dcc65"

product_name = (
    "S2A_MSIL2A_20260829T105041_N0512_R051_T31SBV_20260829T201810.SAFE"
)

granule_name = "L2A_T31SBV_A058421_20260829T110104"

url = (
    "https://download.dataspace.copernicus.eu/odata/v1/Products("
    + product_id
    + ")/Nodes("
    + product_name
    + ")/Nodes(GRANULE)/Nodes("
    + granule_name
    + ")/Nodes(IMG_DATA)/Nodes(R10m)/Nodes"
)

print("Testing R10m endpoint...")
print("URL:", url)

response = requests.get(
    url,
    timeout=30
)

print("HTTP Status:", response.status_code)

print("\nR10m files:")

if response.status_code == 200:
    data = response.json()

    for item in data.get("result", []):
        print(
            "Name:",
            item.get("Name"),
            "| Size:",
            item.get("ContentLength")
        )
else:
    print(response.text)