import os
import requests
from dotenv import load_dotenv

load_dotenv()

client_id = os.getenv("CDSE_CLIENT_ID")
client_secret = os.getenv("CDSE_CLIENT_SECRET")

url = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"

data = {
    "grant_type": "client_credentials",
    "client_id": client_id,
    "client_secret": client_secret
}

print("Requesting Copernicus access token...")

response = requests.post(
    url,
    data=data,
    timeout=30
)

print("HTTP Status:", response.status_code)

if response.status_code == 200:
    result = response.json()

    print("✅ Copernicus authentication successful!")
    print("Token received:", "YES")

else:
    print("❌ Authentication failed")
    print(response.text)