import requests

product_id = "8e2630be-f9f2-4bd3-9c3e-ca20489dcc65"

url = (
    "https://catalogue.dataspace.copernicus.eu/odata/v1/Products/"
    + product_id
)

response = requests.get(url, timeout=30)

print("HTTP Status:", response.status_code)

if response.status_code == 200:
    data = response.json()

    print("Product:", data.get("Name"))
    print("Online:", data.get("Online"))
    print("Size:", data.get("ContentLength"), "bytes")
    print("S3 Path:", data.get("S3Path"))

else:
    print(response.text)
    