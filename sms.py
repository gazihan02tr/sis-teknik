#!/usr/bin/env python3
"""Cron-friendly SMS dispatcher for aging status updates."""
import os
from datetime import datetime, timedelta, timezone

import requests

from app import (
    entries_collection,
    decrypt_entry,
    normalize_phone,
    SMS_API_URL,
    SMS_USERNAME,
    SMS_PASSWORD,
    SMS_SENDER,
    get_site_settings,
)

STATUS_SMS_MESSAGES = {
    "teknisyene_verildi": {
        "template": "Sayın {name}, {brand} cihazınız teknisyenimize teslim edildi.{track_sentence} - {site} {phone}",
        "track_sentence": " Süreci buradan takip edebilirsiniz: {track}",
    },
    "islem_bekliyor": {
        "template": "Sayın {name}, {brand} cihazınız işlem sırası bekliyor.{track_sentence} - {site}",
        "track_sentence": " Güncel durum: {track}",
    },
    "parca_bekliyor": {
        "template": "Sayın {name}, cihazınız için gerekli parça bekleniyor.{track_sentence}",
        "track_sentence": " Hazır olduğunda bilgilendirileceksiniz. Durum: {track}",
    },
    "merkez_sevk": {
        "template": "Sayın {name}, cihazınız kontrol için merkeze sevk edilmiştir.{track_sentence}",
        "track_sentence": " Süreci takip edin: {track}",
    },
    "degisim": {
        "template": "Sayın {name}, {brand} cihazınız için değişim süreci başlatıldı.{track_sentence}",
        "track_sentence": " Detaylar: {track}",
    },
    "fiyat-verilecek": {
        "template": "Sayın {name}, {brand} cihazınız için fiyat çalışması yapılıyor.{track_sentence}",
        "track_sentence": " Güncel durum: {track}",
    },
    "onay-alindi": {
        "template": "Sayın {name}, cihazınız için onay alındı ve işlemler devam ediyor.{track_sentence}",
        "track_sentence": " Süreci izleyin: {track}",
    },
    "tamir-tamamlandi": {
        "template": "Sayın {name}, {brand} cihazınızın tamiri tamamlandı. Teslimat için bize ulaşabilirsiniz.{track_sentence}",
        "track_sentence": " Detay: {track}",
    },
    "teslim-edildi": {
        "template": "Sayın {name}, {brand} cihazınız teslim edilmiştir. Bizi tercih ettiğiniz için teşekkürler - {site} {phone}",
        "track_sentence": "",
    },
    "iade": {
        "template": "Sayın {name}, cihazınız iade sürecine alınmıştır.{track_sentence}",
        "track_sentence": " Detaylı bilgi için: {track}",
    },
}

STATUS_SET = set(STATUS_SMS_MESSAGES.keys())
THRESHOLD_MINUTES = int(os.environ.get("STATUS_SMS_THRESHOLD_MINUTES", "60"))
SITE_SETTINGS = get_site_settings()
SITE_NAME = SITE_SETTINGS.get("site_name", "SIS Teknik")
SITE_PHONE = SITE_SETTINGS.get("site_phone", "0 (416) 216 12 62")
BASE_URL = (SITE_SETTINGS.get("public_url") or "").rstrip("/")


def _to_utc_datetime(value):
    """Return timezone-aware datetime in UTC or None when not convertible."""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is not None:
        try:
            return value.astimezone(timezone.utc)
        except Exception:
            return value
    return value.replace(tzinfo=timezone.utc)


def build_sms_content(entry, status):
    status_config = STATUS_SMS_MESSAGES.get(status)
    if not status_config:
        return None
    track_link = f"{BASE_URL}/takip/{entry['_id']}" if BASE_URL else ""
    customer_name = entry.get("full_name") or "Müşterimiz"
    brand = entry.get("brand_model") or "cihazınız"
    track_sentence = ""
    track_phrase = status_config.get("track_sentence")
    if track_phrase and track_link:
        track_sentence = track_phrase.format(track=track_link)
    return status_config["template"].format(
        name=customer_name,
        brand=brand,
        track_sentence=track_sentence,
        track=track_link,
        site=SITE_NAME,
        phone=SITE_PHONE,
    )


def send_sms(number, content):
    payload = {
        "type": 1,
        "sendingType": 0,
        "title": "Durum Güncelleme",
        "content": content,
        "number": number,
        "encoding": 0,
        "sender": SMS_SENDER,
        "sendingDate": "",
        "validity": 60,
        "commercial": False,
        "skipAhsQuery": True,
        "recipientType": 0,
        "customID": f"status_{datetime.now(timezone.utc).timestamp()}",
    }
    response = requests.post(
        SMS_API_URL,
        headers={"Content-Type": "application/json"},
        json=payload,
        auth=(SMS_USERNAME, SMS_PASSWORD),
        timeout=15,
    )
    response.raise_for_status()
    return response.json() if response.content else {}


def find_pending_entries():
    if not SMS_USERNAME or not SMS_PASSWORD or not SMS_SENDER:
        print("SMS credentials missing; aborting.")
        return []
    query = {
        "status": {"$in": list(STATUS_SET)},
        "$or": [
            {"last_status_change_at": {"$exists": True}},
            {"last_status_change_at": {"$exists": False}, "created_at": {"$exists": True}},
        ],
    }
    return list(entries_collection.find(query))


def process_entries():
    pending = find_pending_entries()
    if not pending:
        print(f"No entries pending SMS notifications. {datetime.now(timezone.utc).isoformat()}")
        return
    sent_count = 0
    sent_pairs = set()  # (phone, status) per run to avoid duplicate SMS to same person/status
    now_utc = datetime.now(timezone.utc)
    for raw_entry in pending:
        status = raw_entry.get("status")
        notified = set(raw_entry.get("notified_statuses", []))
        if status in notified:
            continue
        last_sms_at = _to_utc_datetime(raw_entry.get("last_status_sms_at"))
        last_change_at = _to_utc_datetime(raw_entry.get("last_status_change_at") or raw_entry.get("created_at"))
        if last_change_at and last_change_at > now_utc:
            last_change_at = now_utc
        if not last_change_at:
            last_change_at = now_utc
        if last_sms_at and last_change_at and last_sms_at >= last_change_at:
            continue
        entry = decrypt_entry(raw_entry)
        phone = normalize_phone(entry.get("phone"))
        if not phone:
            continue
        pair_key = (phone, status)
        if pair_key in sent_pairs:
            continue
        content = build_sms_content(raw_entry, status)
        if not content:
            continue
        try:
            send_sms(phone, content)
            entries_collection.update_one(
                {"_id": raw_entry["_id"]},
                {
                    "$addToSet": {"notified_statuses": status},
                    "$set": {"last_status_sms_at": datetime.now(timezone.utc)},
                },
            )
            sent_count += 1
            sent_pairs.add(pair_key)
            print(f"SMS gönderildi: {entry.get('full_name')} - {status}")
        except requests.RequestException as exc:
            print(f"SMS gönderilemedi ({entry.get('full_name')} - {status}): {exc}")
    print(f"Toplam {sent_count} SMS gönderildi.")


if __name__ == "__main__":
    process_entries()
