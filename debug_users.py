
from app import users_collection, kurulum_ekip_collection
print("--- Users (Standard) ---")
for u in users_collection.find({}, {"username": 1, "full_name": 1}):
    print(u)
    
print("\n--- Kurulum Ekip (Montaj) ---")
for u in kurulum_ekip_collection.find({}, {"username": 1, "phone_number": 1, "full_name": 1}):
    print(u)
