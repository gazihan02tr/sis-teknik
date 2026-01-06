from pymongo import MongoClient
import os
from datetime import datetime

mongo_client = MongoClient("mongodb://localhost:27017")
db = mongo_client["sis_teknik"]
aski_collection = db["aski_aparat"]

print(f"Total documents: {aski_collection.count_documents({})}")

print("\nLast 5 documents:")
for doc in aski_collection.find().sort("created_at", -1).limit(5):
    print(doc)

print("\nDate types check:")
for doc in aski_collection.find().limit(5):
    if "created_at" in doc:
        print(f"ID: {doc['_id']}, created_at type: {type(doc['created_at'])}, value: {doc['created_at']}")
