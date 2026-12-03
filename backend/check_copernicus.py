import requests


lat = 35.82474
lon = -0.29486

start_date = "2026-08-29T10:40:00.000Z"
end_date = "2026-08-29T11:00:00.000Z"


url = (
    "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
    "?$filter="
    "Collection/Name eq 'SENTINEL-2'"
    " and "
    f"OData.CSC.Intersects(area=geography'SRID=4326;POINT({lon} {lat})')"
    " and "
    f"ContentDate/Start gt {start_date}"
    " and "
    f"ContentDate/Start lt {end_date}"
    "&$top=20"
)


print("===== COPERNICUS SEARCH =====")
print("Latitude:", lat)
print("Longitude:", lon)
print("Date:", start_date)
print("to:", end_date)

try:

    response = requests.get(
        url,
        timeout=30
    )

    print("\nHTTP Status:", response.status_code)

    response.raise_for_status()

    data = response.json()

    products = data.get("value", [])

    print("\n===== RESULTS =====")
    print("Products found:", len(products))

    for product in products:

        print("\n------------------------------")

        print("ID:", product.get("Id"))
        print("Name:", product.get("Name"))
        print("ContentDate:", product.get("ContentDate"))
        print("S3Path:", product.get("S3Path"))
        print("Online:", product.get("Online"))

except requests.exceptions.Timeout:

    print("\nERROR: Copernicus request timed out.")

except requests.exceptions.RequestException as e:

    print("\nERROR:", e)

except Exception as e:

    print("\nERROR:", e)
    print("\n===== L2A PRODUCT DETAILS =====")

product_id = "8e2630be-f9f2-4bd3-9c3e-ca20489dcc65"

details_url = (
    "https://catalogue.dataspace.copernicus.eu/odata/v1/Products/"
    + product_id
)

print("URL:")
print(details_url)

details_response = requests.get(
    details_url,
    timeout=30
)

print("\nHTTP Status:", details_response.status_code)

print("\nRaw response:")
print(details_response.text[:3000])
print("\n===== PRODUCT CONTENTS =====")

contents_url = (
    "https://catalogue.dataspace.copernicus.eu/odata/v1/Products/"
    + product_id
    + "/Nodes?$filter=Name eq 'GRANULE'"
)

contents_response = requests.get(
    contents_url,
    timeout=30
)

print("HTTP Status:", contents_response.status_code)
print(contents_response.text[:5000])