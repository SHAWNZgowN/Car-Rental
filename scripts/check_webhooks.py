import os
import json
import base64
import ssl
import sys
import traceback
from urllib import request, error
from pathlib import Path

# Project root
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Manual .env parser
def get_secret_key():
    env_path = PROJECT_ROOT / '.env'
    if not env_path.exists():
        print("Error: .env file not found")
        return None
    
    with open(env_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'): continue
            if '=' in line:
                key, val = line.split('=', 1)
                key = key.strip().replace('export ', '')
                if key == 'PAYMONGO_SECRET_KEY':
                    return val.strip().strip("'").strip('"')
    return None

def get_auth_headers(secret_key):
    auth_str = f"{secret_key}:"
    b64_auth = base64.b64encode(auth_str.encode()).decode()
    return {
        "Authorization": f"Basic {b64_auth}",
        "Content-Type": "application/json",
        "User-Agent": "DebuggingScript/1.0"
    }

def get_ssl_context():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx

def list_webhooks():
    print("\n--- Listing Webhooks ---")
    secret_key = get_secret_key()
    if not secret_key: return

    url = "https://api.paymongo.com/v1/webhooks"
    req = request.Request(url, headers=get_auth_headers(secret_key))
    
    try:
        with request.urlopen(req, context=get_ssl_context(), timeout=30) as response:
            if response.getcode() == 200:
                data = json.loads(response.read().decode('utf-8'))
                webhooks = data.get('data', [])
                print(f"Found {len(webhooks)} webhooks.")
                for hook in webhooks:
                    print(f"- ID: {hook['id']}, URL: {hook['attributes']['url']}, Events: {hook['attributes']['events']}")
            else:
                print(f"Error: {response.getcode()}")
    except Exception as e:
        print(f"List Error: {e}")

def create_webhook():
    print("\n--- Creating Webhook ---")
    secret_key = get_secret_key()
    if not secret_key: return

    url = "https://api.paymongo.com/v1/webhooks"
    webhook_url = "https://exostotic-unreprievable-clyde.ngrok-free.dev/bookings/webhooks/paymongo/"
    events = ["payment.paid", "payment.failed"]
    
    payload = {
        "data": {
            "attributes": {
                "events": events,
                "url": webhook_url
            }
        }
    }
    
    print(f" registering: {webhook_url}")
    print(f" events: {events}")
    
    req = request.Request(url, data=json.dumps(payload).encode('utf-8'), headers=get_auth_headers(secret_key), method='POST')
    
    try:
        with request.urlopen(req, context=get_ssl_context(), timeout=30) as response:
            if response.getcode() == 200:
                data = json.loads(response.read().decode('utf-8'))
                hook = data.get('data')
                print("\n[OK] SUCCESS! Webhook Created.")
                print(f"ID: {hook['id']}")
                print(f"Secret Key: {hook['attributes']['secret_key']}")
                print("\nIMPORTANT: Update your .env with this new secret key!")
            else:
                print(f"Error: {response.getcode()}")
                print(response.read().decode('utf-8'))
    except error.HTTPError as e:
        print(f"HTTP Error: {e.code}")
        print(e.read().decode('utf-8'))
    except Exception as e:
        print(f"Create Error: {e}")

if __name__ == "__main__":
    list_webhooks()
    if "--create" in sys.argv:
        create_webhook()
    else:
        print("\nNote: Pass '--create' to register the ngrok webhook endpoint.")
