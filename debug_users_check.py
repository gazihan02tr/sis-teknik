
from app import kurulum_ekip_collection
from bson import ObjectId

print("--- Kurulum Ekip Users ---")
users = list(kurulum_ekip_collection.find())
for u in users:
    print(f"User: {u.get('username')} | Phone: '{u.get('phone_number')}' | ID: {u.get('_id')}")
