
import os
import requests
from dotenv import load_dotenv
import re

load_dotenv()

SMS_API_URL = os.environ.get("SMS_API_URL", "https://smsvt.voicetelekom.com:9588/sms/create")
SMS_USERNAME = os.environ.get("SMS_USERNAME")
SMS_PASSWORD = os.environ.get("SMS_PASSWORD")
SMS_SENDER = os.environ.get("SMS_SENDER")

print(f"URL: {SMS_API_URL}")
print(f"User: {SMS_USERNAME}")
print(f"Sender: {SMS_SENDER}")

def normalize_phone(raw_phone: str) -> str:
    digits = re.sub(r"\D", "", raw_phone or "")
    if not digits:
        return ""
    if digits.startswith("90"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = digits[1:]
    digits = digits[-10:]
    if len(digits) == 10:
        return f"+90{digits}"
    return f"+9{digits}"

def test_send():
    phone = "05300735686" # From the debug output (mga)
    clean_phone = normalize_phone(phone)
    print(f"Sending to: {clean_phone}")
    
    payload = {
        "type": 1,
        "sendingType": 0,
        "title": "Test SMS",
        "content": "Test mesajidir.",
        "number": clean_phone,
        "encoding": 0,
        "sender": SMS_SENDER,
        "sendingDate": "",
        "validity": 60,
        "commercial": False,
        "skipAhsQuery": True,
        "recipientType": 0,
        "customID": "test_123"
    }
    
    try:
        resp = requests.post(
            SMS_API_URL,
            headers={"Content-Type": "application/json"},
            json=payload,
            auth=(SMS_USERNAME, SMS_PASSWORD),
            timeout=10,
        )
        print(f"Status: {resp.status_code}")
        print(f"Response: {resp.text}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    test_send()
