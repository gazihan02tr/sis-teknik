import io
import os
import random
import re
from urllib.parse import quote_plus
import json
import shutil
import subprocess
import tempfile
import textwrap
from datetime import datetime, timedelta
import unicodedata
from collections import Counter

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

import requests
from dotenv import load_dotenv
from bson import ObjectId
from cryptography.fernet import Fernet, InvalidToken
from flask import Flask, current_app, redirect, render_template, request, url_for, session, jsonify, flash, abort, Response, send_file
from flask_caching import Cache
from flask_session import Session
from flask_minify import Minify
import redis
from functools import wraps
from PIL import Image, ImageOps, ImageFile
from pymongo import MongoClient
from pymongo.collation import Collation
from werkzeug.exceptions import RequestEntityTooLarge
try:
    from yazdir import barkod_bas
except Exception:
    barkod_bas = None

try:
    from malzeme_eskisi import etiket_bas as malzeme_etiket_bas
except Exception:
    malzeme_etiket_bas = None

try:
    from pillow_heif import register_heif

    register_heif()
except ImportError:
    pass

ImageFile.LOAD_TRUNCATED_IMAGES = True

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me")

# Redis Configuration
redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379")

# Cache Config
app.config["CACHE_TYPE"] = "RedisCache"
app.config["CACHE_REDIS_URL"] = f"{redis_url}/0"
app.config["CACHE_DEFAULT_TIMEOUT"] = int(os.environ.get("CACHE_DEFAULT_TIMEOUT", "300"))

# Session Config
app.config["SESSION_TYPE"] = "redis"
app.config["SESSION_PERMANENT"] = True
app.config["SESSION_USE_SIGNER"] = True
app.config["SESSION_KEY_PREFIX"] = "sisteknik:"
app.config["SESSION_REDIS"] = redis.from_url(f"{redis_url}/1")
app.permanent_session_lifetime = timedelta(hours=2)

Session(app)
Minify(app=app, html=True, js=True, cssless=True)
cache = Cache(app)
max_len_env = os.environ.get('MAX_CONTENT_LENGTH')
if max_len_env is not None:
    app.config['MAX_CONTENT_LENGTH'] = int(max_len_env)
else:
    app.config['MAX_CONTENT_LENGTH'] = 3 * 1024 * 1024 * 1024  # 3 GB default

mongo_client = MongoClient(os.environ.get("MONGODB_URI", "mongodb://localhost:27017"))
db = mongo_client[os.environ.get("MONGODB_DB", "sis_teknik")]
entries_collection = db["entries"]
users_collection = db["users"]
kurulum_ekip_collection = db["kurulum_ekip"]
montaj_entries = db["montaj_entries"]
kurulum_location_collection = db["kurulum_locations"]
settings_collection = db["settings"]
audit_collection = db["audit_logs"]
irsaliye_collection = db["irsaliyeler"]
montaj_reports_collection = db["montaj_reports"]
aski_aparat_collection = db["aski_aparat"]

# --- INDEX CREATION ---
try:
    # Entries indexes
    entries_collection.create_index([("status", 1)])
    entries_collection.create_index([("created_at", -1)])
    entries_collection.create_index([("last_status_change_at", -1)])
    entries_collection.create_index([("phone", 1)])
    entries_collection.create_index([("full_name", "text"), ("brand_model", "text"), ("customer_issue", "text")], default_language="turkish")
    
    # Irsaliye indexes
    irsaliye_collection.create_index([("created_at", -1)])
    
    # Audit indexes
    audit_collection.create_index([("entry_id", 1)])
    audit_collection.create_index([("created_at", -1)])
    
    # Montaj indexes
    montaj_entries.create_index([("created_at", -1)])
    montaj_reports_collection.create_index([("entry_id", 1)], unique=True)
except Exception as e:
    print(f"Index creation warning: {e}")
# ----------------------

IMAGE_SUBDIR = ""
IMPORT_SUBDIR = ""
IMAGE_DIR = Path(app.static_folder)
IMPORT_DIR = Path(app.static_folder)
TARGET_IMAGE_SIZE_KB = int(os.environ.get("TARGET_IMAGE_SIZE_KB", "300"))
TARGET_IMAGE_SIZE_BYTES = TARGET_IMAGE_SIZE_KB * 1024
MIN_IMAGE_DIMENSION = 320
QUALITY_STEP = 5
RESIZE_FACTOR = 0.85
MAX_OPTIMIZE_ATTEMPTS = 60
PRINTER_NAME = os.environ.get("RECEIPT_PRINTER_NAME", "ARGOX_OS-214_plus_PPLA_203dpi")
PRINTER_CHAR_WIDTH = int(os.environ.get("RECEIPT_PRINTER_CHAR_WIDTH", "32"))
PRINTER_HEADER = os.environ.get("RECEIPT_HEADER", "SIS TEKNIK SERVIS")
LP_COMMAND = shutil.which("lp") or "/usr/bin/lp"

STATUS_DEFINITIONS = [
    {"code": "teknisyene_verildi", "title": "Müşteri Kabul", "link": "/liste/1"},
    {"code": "islem_bekliyor", "title": "Teknisyene Verildi", "link": "/liste/2"},
    {"code": "parca_bekliyor", "title": "Parça Bekliyor", "link": "/liste/3"},
    {"code": "merkez_sevk", "title": "Merkeze Sevk", "link": "/liste/4"},
    {"code": "degisim", "title": "Değişim", "link": "/liste/5"},
    {"code": "fiyat-verilecek", "title": "Fiyat Verilecek", "link": "/liste/6"},
    {"code": "onay-alindi", "title": "Onay Alındı", "link": "/liste/7"},
    {"code": "tamir-tamamlandi", "title": "Tamir Tamamlandı", "link": "/liste/8"},
    {"code": "teslim-edildi", "title": "Teslim Edildi", "link": "/liste/9"},
    {"code": "iade", "title": "İade", "link": "/liste/10"},
]
STATUS_TITLE_MAP = {status["code"]: status["title"] for status in STATUS_DEFINITIONS}
RESTRICTED_TECHNICIAN_STATUSES = {"merkez_sevk", "degisim", "teslim-edildi"}
LEVEL_3_ALLOWED_STATUSES = {
    "teknisyene_verildi",
    "islem_bekliyor",
    "parca_bekliyor",
    "fiyat-verilecek",
    "onay-alindi",
    "tamir-tamamlandi",
    "iade",
}
LEVEL_3_BRAND_KEYWORDS = ("PHILIPS HI", "PHILIPS GC", "PHILIPS DST", "PHILIPS PSG", "PHILIPS TUBE")
LEVEL_3_BRAND_PATTERN = "(" + "|".join(LEVEL_3_BRAND_KEYWORDS).replace(" ", "\\s+") + ")"

IRON_TECH_KEYWORDS = ("DST", "GC", "HI")
IRON_TECH_PATTERN = "(" + "|".join(IRON_TECH_KEYWORDS) + ")"

MONTAJ_SERVICE_TYPES = [
    "TV Kurulum",
    "TV Arıza",
    "Robot Kurulum",
    "Robot Arıza",
]
BAYI_SERVICE_TYPES = [typ for typ in MONTAJ_SERVICE_TYPES if typ not in {"TV Arıza", "Robot Arıza"}]

DEVICE_BRANDS = [
    "PHILIPS",
    "LG",
    "TCL",
    "PROFİLO",
    "THOMSON",
    "XİAOMİ",
]
IRSALIYE_ADDRESS_FIELDS = ("company_name", "company_address", "tax_office", "tax_no")

USER_LEVEL_LABELS = {
    1: "Admin",
    2: "Teknisyen",
    3: "Ütü Teknisyeni",
}



THEME_CHOICES = [
    {"code": "theme-blue", "label": "Mavi", "description": "Canlı mavi tonları", "preview": "#0288D1"},
    {"code": "theme-navy", "label": "Lacivert", "description": "Kurumsal lacivert", "preview": "#1565C0"},
    {"code": "theme-darkblue", "label": "Koyu Mavi", "description": "Derin mavi", "preview": "#1976D2"},
    {"code": "theme-cyan", "label": "Camgöbeği", "description": "Ferahlık veren cyan", "preview": "#00ACC1"},
    {"code": "theme-teal", "label": "Turkuaz", "description": "Dengeli turkuaz", "preview": "#009688"},
    {"code": "theme-green", "label": "Yeşil", "description": "Doğal yeşil", "preview": "#558B2F"},
    {"code": "theme-sage", "label": "Adaçayı", "description": "Pastel yeşiller", "preview": "#7E8F7C"},
    {"code": "theme-yellow", "label": "Sarı", "description": "Enerjik sarı", "preview": "#F9A825"},
    {"code": "theme-orange", "label": "Turuncu", "description": "Sıcak turuncu", "preview": "#E64A19"},
    {"code": "theme-brown", "label": "Kahverengi", "description": "Toprak tonları", "preview": "#6D4C41"},
    {"code": "theme-pink", "label": "Pembe", "description": "Dinamik pembe", "preview": "#C2185B"},
    {"code": "theme-magenta", "label": "Macenta", "description": "Vurucu magenta", "preview": "#AD1457"},
    {"code": "theme-purple", "label": "Mor", "description": "Klasik mor", "preview": "#6A1B9A"},
    {"code": "theme-violet", "label": "Menekşe", "description": "Yumuşak menekşe", "preview": "#5E35B1"},
    {"code": "theme-indigo", "label": "İndigo", "description": "Profesyonel indigo", "preview": "#3949AB"},
]
THEME_CODES = {choice["code"] for choice in THEME_CHOICES}
THEME_PREVIEW_MAP = {choice["code"]: choice["preview"] for choice in THEME_CHOICES}

STATUS_CODE_MAP = {
    1: "teknisyene_verildi",
    2: "islem_bekliyor",
    3: "parca_bekliyor",
    4: "merkez_sevk",
    5: "teslim-edildi",
    6: "iade",
    7: "onay-alindi",
    8: "tamir-tamamlandi",
    9: "degisim",
    10: "fiyat-verilecek",
}

DEFAULT_TIME_OFFSET_HOURS = 3
DEFAULT_TIMEZONE = "Europe/Istanbul"

TURKISH_COLLATION = Collation(locale="tr", strength=1)


def _resolve_time_offset(value: Optional[str]) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return DEFAULT_TIME_OFFSET_HOURS


LOCAL_TIME_OFFSET_HOURS = _resolve_time_offset(os.environ.get("LOCAL_TIME_OFFSET_HOURS"))
LOCAL_TIMEZONE = os.environ.get("LOCAL_TIMEZONE", DEFAULT_TIMEZONE)


def get_local_now() -> datetime:
    """Return naive datetime in Türkiye local time."""
    if ZoneInfo is not None:
        try:
            local_now = datetime.now(ZoneInfo(LOCAL_TIMEZONE))
            return local_now.replace(tzinfo=None)
        except Exception:
            pass
    return datetime.utcnow() + timedelta(hours=LOCAL_TIME_OFFSET_HOURS)


def _sanitize_text(value: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (value or "-").strip())


def _ascii_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value or "")
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_text = re.sub(r"[^ -~]", "", ascii_text)
    return ascii_text.replace('"', "'").strip()


def _wrap_label_value(label: str, value: str, max_chars: int) -> List[str]:
    text = f"{label} {value}".strip()
    wrapped = textwrap.wrap(text, width=max_chars)
    return wrapped or [label.strip()]


def get_irsaliye_addresses() -> List[Dict[str, Any]]:
    """Return configured delivery note addresses."""
    settings_doc = settings_collection.find_one() or {}
    raw_items = settings_doc.get("irsaliye_addresses") or []
    addresses: List[Dict[str, Any]] = []
    for item in raw_items:
        addr_id = str(item.get("id") or item.get("_id") or item.get("uuid") or "")
        if not addr_id:
            addr_id = str(ObjectId())
        addresses.append(
            {
                "id": addr_id,
                "company_name": item.get("company_name", "").strip(),
                "company_address": item.get("company_address", "").strip(),
                "tax_office": item.get("tax_office", "").strip(),
                "tax_no": item.get("tax_no", "").strip(),
                "created_at": item.get("created_at"),
            }
        )
    addresses.sort(key=lambda x: x.get("created_at") or datetime.min, reverse=True)
    return addresses


def add_irsaliye_address(company_name: str, company_address: str, tax_office: str, tax_no: str):
    payload = {
        "id": str(ObjectId()),
        "company_name": company_name.strip(),
        "company_address": company_address.strip(),
        "tax_office": tax_office.strip(),
        "tax_no": tax_no.strip(),
        "created_at": get_local_now(),
    }
    settings_collection.update_one(
        {},
        {"$push": {"irsaliye_addresses": payload}},
        upsert=True,
    )


def delete_irsaliye_address(address_id: str):
    if not address_id:
        return
    settings_collection.update_one(
        {},
        {"$pull": {"irsaliye_addresses": {"id": address_id}}},
    )


def format_receipt_payload(entry: Dict[str, Any]) -> str:
    """
    Generate compact plain-text receipt for 58x40mm roll.
    """
    width = max(12, min(PRINTER_CHAR_WIDTH, 24))
    created = entry.get("created_at") or get_local_now()
    lines = []
    lines.append(_ascii_text(f"Ad   : {(entry.get('full_name') or '-')}")[:width])
    lines.append(_ascii_text(f"Tel  : {(entry.get('phone') or '-')}")[:width])
    lines.append(_ascii_text(f"Marka: {(entry.get('brand_model') or '-')}")[:width])
    lines.append(created.strftime("Tarih: %d.%m.%Y %H:%M")[:width])
    issue = _sanitize_text(entry.get("customer_issue") or "Belirtilmemis.")
    for line in textwrap.wrap(f"ARIZA: {issue}", width=width):
        lines.append(_ascii_text(line)[:width])
    return "\n".join(lines) + "\n"


def _build_label_payload(entry: Dict[str, Any]) -> Dict[str, str]:
    created = entry.get("created_at") or get_local_now()
    try:
        created_text = created.strftime("%d.%m.%Y %H:%M")
    except Exception:
        created_text = get_local_now().strftime("%d.%m.%Y %H:%M")
    return {
        "ad": entry.get("full_name") or "-",
        "tel": entry.get("phone") or "-",
        "tarih": created_text,
        "cihaz": entry.get("brand_model") or "-",
        "ariza": _sanitize_text(entry.get("customer_issue") or entry.get("extra_notes") or "-"),
    }








def send_to_printer(payload: str) -> Tuple[bool, str]:
    if not PRINTER_NAME:
        return False, "RECEIPT_PRINTER_NAME tanımlanmamış."
    if not LP_COMMAND or not Path(LP_COMMAND).exists():
        return False, "lp komutu bulunamadı."
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as tmp_file:
            tmp_file.write(payload)
            temp_path = tmp_file.name
        cmd = [LP_COMMAND, "-d", PRINTER_NAME, temp_path]
        result = subprocess.run(cmd, capture_output=True, text=True)
        success = result.returncode == 0
        message = result.stdout.strip() or result.stderr.strip()
        return success, message or ("gönderildi" if success else "bilinmeyen hata")
    except FileNotFoundError:
        return False, "lp komutu bulunamadı."
    except Exception as exc:
        return False, str(exc)
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def get_current_user_info() -> Dict[str, Any]:
    return {
        "user_id": session.get("user_id"),
        "user_name": session.get("user_name") or ("Administrator" if session.get("user_level") == 1 else "Sistem"),
        "user_level": session.get("user_level"),
    }


def log_audit(entry_id: str, action: str, details: str = ""):
    info = get_current_user_info()
    payload = {
        "entry_id": str(entry_id),
        "action": action,
        "details": details,
        "created_at": get_local_now(),
        "user_id": info.get("user_id"),
        "user_name": info.get("user_name"),
        "user_level": info.get("user_level"),
    }
    try:
        audit_collection.insert_one(payload)
    except Exception:
        pass


def _classify_montaj_type(raw: Optional[str]) -> str:
    """Return normalized montaj type label."""
    text = (raw or "").lower()
    if "duvar" in text and "apt" in text and "sat" in text:
        return "Kuruldu - Duvar - Apt Satıldı"
    if "duvar" in text and "kendi" in text:
        return "Kuruldu - Duvar (Kendi Apt)"
    if "duvar" in text:
        return "Kuruldu - Duvar"
    if "sehpa" in text:
        return "Kuruldu - Sehpa"
    return raw or ""


def _build_montaj_report_doc(entry_view: Dict[str, Any], montaj_type: str, closed_at: datetime) -> Dict[str, Any]:
    """Create a durable snapshot for monthly reports so deletions do not erase history."""
    entry_id = str(entry_view.get("_id") or entry_view.get("id") or "")
    phone = entry_view.get("phone") or ""
    # Phones stored on entries are already decrypted via decrypt_entry.
    assigned_raw = entry_view.get("assigned_technicians") or []
    assigned_ids: List[str] = []
    for val in assigned_raw:
        try:
            if isinstance(val, ObjectId):
                assigned_ids.append(str(val))
            else:
                assigned_ids.append(str(val))
        except Exception:
            continue
    assigned_names = entry_view.get("assigned_technician_names") or _names_from_object_ids(assigned_raw)
    closed_by = entry_view.get("closed_by") or {}
    closed_by_id = closed_by.get("id")
    closed_by_name = closed_by.get("name") or closed_by.get("username") or ""
    tasima = bool(entry_view.get("tasima_yapildi"))
    doc = {
        "entry_id": entry_id,
        "full_name": entry_view.get("full_name") or "",
        "phone": phone,
        "service_type": entry_view.get("service_type") or "",
        "brand_model": entry_view.get("brand_model") or "",
        "montaj_type": _classify_montaj_type(montaj_type),
        "closed_at": closed_at,
        "month_key": closed_at.strftime("%Y-%m"),
        "created_at": closed_at,
        "updated_at": closed_at,
        "assigned_technicians": assigned_ids,
        "assigned_names": assigned_names,
        "closed_by_id": closed_by_id,
        "closed_by_name": closed_by_name,
        "tasima_yapildi": tasima,
    }
    return doc


def _persist_montaj_report(entry_view: Dict[str, Any], montaj_type: str, closed_at: datetime) -> None:
    """Store/refresh monthly report snapshot for a montaj closure."""
    if not entry_view:
        return
    doc = _build_montaj_report_doc(entry_view, montaj_type, closed_at)
    if not doc.get("entry_id"):
        return
    try:
        montaj_reports_collection.update_one(
            {"entry_id": doc["entry_id"]},
            {"$set": doc},
            upsert=True,
        )
    except Exception:
        # Reporting should not block the close flow.
        current_app.logger.exception("Montaj rapor arşivi yazılamadı.")


def humanize_status_text(text: Optional[str]) -> str:
    if not text:
        return ""
    result = str(text)
    for code, title in STATUS_TITLE_MAP.items():
        result = result.replace(code, title)
    
    if is_level_3_user():
        result = result.replace("Müşteri Kabul", "İşlem Bekliyor")
        
    return result


app.jinja_env.filters["humanize_status"] = humanize_status_text


def is_level_3_user() -> bool:
    return session.get("user_level") == 3


def is_iron_technician() -> bool:
    return False


def is_kurulum_member() -> bool:
    return session.get("user_level") == 4


def brand_matches_iron_scope(value: Optional[str]) -> bool:
    brand = (value or "").upper()
    return any(keyword in brand for keyword in IRON_TECH_KEYWORDS)


def encrypt_value(value: Optional[str]):
    if value in (None, ""):
        return value
    return fernet.encrypt(value.encode()).decode()


def decrypt_value(value: Optional[str]):
    if value in (None, ""):
        return value
    if not isinstance(value, str):
        return str(value)
    try:
        return fernet.decrypt(value.encode()).decode()
    except InvalidToken:
        return value


ENCRYPTION_KEY = os.environ.get("ENCRYPTION_KEY")
if not ENCRYPTION_KEY:
    ENCRYPTION_KEY = Fernet.generate_key()
elif isinstance(ENCRYPTION_KEY, str):
    ENCRYPTION_KEY = ENCRYPTION_KEY.encode()
fernet = Fernet(ENCRYPTION_KEY)

ADMIN_USERNAME = decrypt_value(os.environ.get("ADMIN_USERNAME", "admin"))
ADMIN_PASSWORD = decrypt_value(os.environ.get("ADMIN_PASSWORD", "password123"))

TURKISH_UPPER_MAP = str.maketrans({"i": "İ", "ı": "I"})
TURKISH_SEARCH_MAP = str.maketrans({
    "ç": "c",
    "Ç": "c",
    "ğ": "g",
    "Ğ": "g",
    "ı": "i",
    "İ": "i",
    "i": "i",
    "ö": "o",
    "Ö": "o",
    "ş": "s",
    "Ş": "s",
    "ü": "u",
    "Ü": "u",
})


def to_turkish_upper(value: Optional[str]) -> Optional[str]:
    if not value:
        return value
    return value.translate(TURKISH_UPPER_MAP).upper()


def normalize_search_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return value.translate(TURKISH_SEARCH_MAP).lower()


def _prepare_image_for_upload(image: Image.Image) -> Image.Image:
    result = ImageOps.exif_transpose(image)
    if result.mode not in ("RGB", "L"):
        result = result.convert("RGB")
    elif result.mode == "L":
        result = result.convert("RGB")
    return result


def _encode_jpeg_payload(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def _ensure_under_limit(image: Image.Image, target_bytes: int = TARGET_IMAGE_SIZE_BYTES) -> bytes:
    working = _prepare_image_for_upload(image)
    
    # 1. Hızlı deneme: Kalite 85
    payload = _encode_jpeg_payload(working, 85)
    if len(payload) <= target_bytes:
        return payload

    # 2. Hızlı deneme: Kalite 65
    payload = _encode_jpeg_payload(working, 65)
    if len(payload) <= target_bytes:
        return payload

    # 3. Boyutlandırma (Eğer çok büyükse)
    width, height = working.size
    if width > 1600 or height > 1600:
        working.thumbnail((1600, 1600), Image.LANCZOS)
        payload = _encode_jpeg_payload(working, 75)
        if len(payload) <= target_bytes:
            return payload

    # 4. Daha agresif boyutlandırma
    if width > 1200 or height > 1200:
        working.thumbnail((1200, 1200), Image.LANCZOS)
        payload = _encode_jpeg_payload(working, 65)
        if len(payload) <= target_bytes:
            return payload

    # 5. Son çare döngüsü (Daha hızlı adımlarla)
    quality = 60
    while len(payload) > target_bytes and quality >= 30:
        quality -= 10
        payload = _encode_jpeg_payload(working, quality)
    
    # Hala büyükse son bir küçültme
    if len(payload) > target_bytes:
        working.thumbnail((800, 800), Image.LANCZOS)
        payload = _encode_jpeg_payload(working, 50)

    return payload


def slugify(value: Optional[str], default: str = "musteri") -> str:
    if not value:
        return default
    slug = re.sub(r'[^a-z0-9]+', '-', value.lower()).strip('-')
    return slug or default


def save_invoice_file(file_storage, identifier: str):
    filename = (file_storage.filename or "").lower()
    mimetype = (file_storage.mimetype or "").lower()
    slug = slugify(identifier)
    random_suffix = random.randint(1000, 9999)

    image_exts = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp"}
    ext = Path(filename).suffix
    is_image = mimetype.startswith("image/") or ext in image_exts
    is_pdf = mimetype == "application/pdf" or ext == ".pdf"

    if is_pdf:
        output_name = f"{slug}_{random_suffix}.pdf"
        output_path = IMAGE_DIR / output_name
        output_path.parent.mkdir(parents=True, exist_ok=True)
        file_storage.stream.seek(0)
        file_storage.save(output_path)
        return output_name, "application/pdf"

    if is_image:
        try:
            file_storage.stream.seek(0)
            with Image.open(file_storage.stream) as opened:
                payload = _ensure_under_limit(opened)
        except Exception as exc:
            raise ValueError("Geçersiz görüntü dosyası") from exc
        output_name = f"{slug}_{random_suffix}.jpg"
        output_path = IMAGE_DIR / output_name
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "wb") as handler:
            handler.write(payload)
        if len(payload) > TARGET_IMAGE_SIZE_BYTES:
            app.logger.warning(
                "Yüklenen görüntü %s için 300 KB sınırının altına düşürülemedi (%.2f KB).",
                output_name,
                len(payload) / 1024,
            )
        return output_name, "image/jpeg"

    raise ValueError("Desteklenmeyen dosya türü")


def import_copy_asset(filename: str) -> Optional[str]:
    if not filename:
        return None
    source_path = IMPORT_DIR / filename
    if not source_path.exists():
        return None
    dest_path = IMAGE_DIR / filename
    try:
        shutil.copy2(source_path, dest_path)
        return filename
    except Exception:
        return None


def calculate_business_days(start_date: Optional[datetime], end_date: Optional[datetime] = None) -> Optional[int]:
    if not start_date:
        return None
    
    if hasattr(start_date, "date"):
        start = start_date.date()
    # Handle string cases just in case
    elif isinstance(start_date, str):
        try:
            # Attempt to parse common formats
            try:
                dt = datetime.fromisoformat(start_date)
            except ValueError:
                dt = datetime.strptime(start_date, "%Y-%m-%d %H:%M:%S")
            start = dt.date()
        except (ValueError, TypeError):
            return None
    else:
        return None

    if end_date is None:
        end_date = get_local_now()
    end = end_date.date()
    if start > end:
        start, end = end, start
    day_count = 0
    current = start
    while current <= end:
        if current.weekday() < 5:
            day_count += 1
        current += timedelta(days=1)
    return day_count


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


def decrypt_entry(entry):
    if not entry:
        return None
    entry = entry.copy()
    entry["phone"] = decrypt_value(entry.get("phone"))
    entry["business_days"] = calculate_business_days(entry.get("created_at"))
    return entry


def _entry_assigned_to_kurulum(entry: Dict[str, Any], kurulum_id: Optional[str]) -> bool:
    if not entry or not kurulum_id:
        return False
    assigned = entry.get("assigned_technicians", [])
    normalized = set()
    for value in assigned or []:
        if isinstance(value, ObjectId):
            normalized.add(str(value))
        elif isinstance(value, str):
            normalized.add(value)
    return str(kurulum_id) in normalized


def _is_lg_brand(entry_view: Dict[str, Any]) -> bool:
    if not entry_view:
        return False
    brand = (entry_view.get("device_brand") or entry_view.get("brand_model") or "").strip().upper()
    return brand == "LG" or brand.startswith("LG ")


def is_technician() -> bool:
    return session.get("user_level") == 2


def get_visible_statuses():
    statuses = STATUS_DEFINITIONS
    if is_technician():
        statuses = [s for s in STATUS_DEFINITIONS if s["code"] not in RESTRICTED_TECHNICIAN_STATUSES]
    elif is_level_3_user():
        statuses = []
        for s in STATUS_DEFINITIONS:
            if s["code"] in LEVEL_3_ALLOWED_STATUSES:
                item = s.copy()
                if item["code"] == "teknisyene_verildi":
                    item["title"] = "İşlem Bekliyor"
                statuses.append(item)
    return statuses


def get_montaj_technicians():
    cursor = kurulum_ekip_collection.find().sort("full_name", 1)
    technicians = []
    for user in cursor:
        label = user.get("full_name") or user.get("username") or "Teknisyen"
        technicians.append(
            {
                "id": str(user.get("_id")),
                "label": label,
                "role": user.get("role") or "Teknisyen",
            }
        )
    return technicians


def _format_initials(name: str) -> str:
    if not name:
        return ""
    parts = [part for part in re.split(r"\s+", name.strip()) if part]
    initials = "".join(part[0].upper() for part in parts[:2])
    return initials or name[:2].upper()


def _process_user_management():
    message = None
    error = None
    if request.method == "POST" and request.form.get("form_type") == "users":
        action = request.form.get("action", "create")
        if action == "delete":
            user_id = request.form.get("user_id", "").strip()
            if not user_id:
                error = "Silinecek kullanıcı bulunamadı."
            else:
                try:
                    obj_id = ObjectId(user_id)
                except Exception:
                    error = "Geçersiz kullanıcı seçimi."
                else:
                    result = kurulum_ekip_collection.delete_one({"_id": obj_id})
                    if result.deleted_count:
                        message = "Kullanıcı silindi."
                    else:
                        error = "Kullanıcı bulunamadı."
        elif action == "update":
            user_id = request.form.get("user_id", "").strip()
            full_name = request.form.get("full_name", "").strip()
            password = request.form.get("password", "").strip()
            phone_number = request.form.get("phone_number", "").strip()

            if not user_id:
                error = "Güncellenecek kullanıcı bulunamadı."
            else:
                try:
                    obj_id = _parse_object_id(user_id)
                    if not obj_id:
                        raise ValueError("Invalid ObjectId for user")
                        
                    update_data = {"full_name": to_turkish_upper(full_name)}
                    # Ensure phone_number is saved even if it's new for this doc
                    if phone_number:
                        update_data["phone_number"] = phone_number
                    else:
                        update_data["phone_number"] = "" 
                        
                    if password:
                        update_data["password"] = encrypt_value(password)
                        
                    result = kurulum_ekip_collection.update_one(
                        {"_id": obj_id},
                        {"$set": update_data},
                        upsert=False 
                    )
                    # Debug print
                    print(f"DEBUG: Update user {user_id}: matched={result.matched_count}, modified={result.modified_count}, raw_data={update_data}")
                    
                    if result.matched_count == 0:
                         error = "Kullanıcı veritabanında bulunamadı."
                    else:
                         message = "Kullanıcı bilgileri güncellendi."

                except Exception as e:
                    print(f"DEBUG: User Update Error: {e}")
                    error = f"Güncelleme hatası: {e}"
        else:
            full_name = request.form.get("full_name", "").strip()
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "").strip()
            phone_number = request.form.get("phone_number", "").strip()

            if not full_name or not username or not password:
                error = "Lütfen tüm alanları doldurun."
            else:
                username_lower = username.lower()
                existing = kurulum_ekip_collection.find_one({"username_lower": username_lower})
                if existing:
                    error = "Bu kullanıcı adı zaten kayıtlı."
                else:
                    kurulum_ekip_collection.insert_one(
                        {
                            "full_name": to_turkish_upper(full_name),
                            "username": username,
                            "username_lower": username_lower,
                            "phone_number": phone_number,
                            "password": encrypt_value(password),
                            "role": "Teknisyen",
                            "created_at": get_local_now(),
                        }
                    )
                    message = "Kullanıcı başarıyla eklendi."

    users = list(kurulum_ekip_collection.find().sort("created_at", -1))
    for user in users:
        user["role_label"] = user.get("role") or "Teknisyen"
    return {"message": message, "error": error, "users": users}


def _process_settings_users():
    message = None
    error = None
    if request.method == "POST" and request.form.get("form_type") == "settings_users":
        action = request.form.get("action", "create")
        if action == "delete":
            user_id = request.form.get("user_id", "").strip()
            if not user_id:
                error = "Silinecek kullanıcı seçilmedi."
            else:
                try:
                    obj_id = ObjectId(user_id)
                except Exception:
                    error = "Geçersiz kullanıcı seçimi."
                else:
                    if str(obj_id) == session.get("user_id"):
                        error = "Kendi hesabınızı silemezsiniz."
                    else:
                        result = users_collection.delete_one({"_id": obj_id})
                        if result.deleted_count:
                            message = "Kullanıcı silindi."
                        else:
                            error = "Kullanıcı bulunamadı."
        elif action == "update":
            user_id = request.form.get("user_id", "").strip()
            full_name = request.form.get("full_name", "").strip()
            password = request.form.get("password", "").strip()
            phone_number = request.form.get("phone_number", "").strip()

            if not user_id:
                error = "Güncellenecek kullanıcı belirtilmedi."
            else:
                try:
                    obj_id = ObjectId(user_id)
                    update_data = {}
                    if full_name:
                         update_data["full_name"] = to_turkish_upper(full_name)
                    
                    if phone_number:
                        update_data["phone_number"] = phone_number
                    else:
                        update_data["phone_number"] = "" 
                        
                    if password:
                        if len(password) < 6:
                             error = "Şifre en az 6 karakter olmalıdır."
                        else:
                             update_data["password"] = encrypt_value(password)
                    
                    if not error and update_data:
                        users_collection.update_one({"_id": obj_id}, {"$set": update_data})
                        message = "Kullanıcı güncellendi."
                    elif not error:
                        message = "Değişiklik yapılmadı."

                except Exception as e:
                    error = f"Güncelleme yapılamadı: {e}"
        else:
            full_name = request.form.get("full_name", "").strip()
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "").strip()
            phone_number = request.form.get("phone_number", "").strip()
            level_raw = request.form.get("level", "2").strip()
            
            if not full_name or not username or not password:
                error = "Lütfen tüm alanları doldurun."
            elif len(password) < 6:
                error = "Şifre en az 6 karakter olmalıdır."
            else:
                try:
                    level = int(level_raw)
                except ValueError:
                    level = 2
                if level not in USER_LEVEL_LABELS:
                    level = 2
                username_lower = username.lower()
                existing = users_collection.find_one({"username_lower": username_lower})
                if existing:
                    error = "Bu kullanıcı adı zaten kayıtlı."
                else:
                    users_collection.insert_one(
                        {
                            "full_name": to_turkish_upper(full_name),
                            "username": username,
                            "username_lower": username_lower,
                            "phone_number": phone_number,
                            "password": encrypt_value(password),
                            "level": level,
                            "theme": "theme-blue",
                            "created_at": get_local_now(),
                        }
                    )
                    message = "Kullanıcı başarıyla eklendi."
    users_cursor = users_collection.find().sort("created_at", -1)
    users = []
    for user in users_cursor:
        users.append(
            {
                "_id": str(user.get("_id")),
                "full_name": user.get("full_name") or user.get("username") or "Kullanıcı",
                "username": user.get("username") or "-",
                "phone_number": user.get("phone_number"), 
                "level": user.get("level", 2),
                "level_label": USER_LEVEL_LABELS.get(user.get("level", 2), "Teknisyen"),
                "created_at": user.get("created_at"),
            }
        )
    return {"users": users, "message": message, "error": error}


def get_time_based_greeting(now: Optional[datetime] = None) -> str:
    now = now or get_local_now()
    hour = now.hour
    if 5 <= hour < 12:
        return "Günaydın"
    if 12 <= hour < 17:
        return "Tünaydın"
    if 17 <= hour < 22:
        return "İyi akşamlar"
    return "İyi geceler"


def get_greeting_icon(now: Optional[datetime] = None) -> str:
    now = now or get_local_now()
    hour = now.hour
    if 5 <= hour < 12:
        return "wb_sunny"
    if 12 <= hour < 17:
        return "partly_cloudy_day"
    if 17 <= hour < 22:
        return "bedtime"
    return "nights_stay"


@app.context_processor
def inject_user_context():
    current_theme = session.get("theme", "theme-blue")
    if session.get("logged_in"):
        return {
            "current_user_name": session.get("user_name", ""),
            "greeting_text": get_time_based_greeting(),
            "greeting_icon": get_greeting_icon(),
            "current_theme_class": current_theme,
            "theme_choices": THEME_CHOICES,
            "current_user_level": session.get("user_level", 2),
        }
    return {
        "current_user_name": "",
        "greeting_text": "",
        "greeting_icon": "",
        "current_theme_class": current_theme,
        "theme_choices": THEME_CHOICES,
        "current_user_level": session.get("user_level", 2),
    }


def get_user_scope_key() -> str:
    if is_iron_technician():
        return "iron"
    return f"lvl{session.get('user_level', 'anon')}"


def _sms_threshold_minutes() -> int:
    try:
        return int(os.environ.get("STATUS_SMS_THRESHOLD_MINUTES", "60"))
    except Exception:
        return 60


def _get_pending_sms_entries():
    """Return entries whose durum SMS'i henüz gitmemiş."""
    allowed_statuses = [s["code"] for s in STATUS_DEFINITIONS]
    candidates = list(entries_collection.find({"status": {"$in": allowed_statuses}}))
    pending = []
    for entry in candidates:
        status = entry.get("status")
        notified = set(entry.get("notified_statuses", []))
        if status in notified:
            continue
        pending.append(entry)
    return pending


def _get_recent_returns(hours: int = 48, limit: int = 10):
    """Son X saatte 'iade' durumuna gelen kayıtlar."""
    now = get_local_now()
    window_start = now - timedelta(hours=hours)
    query = {
        "status": "iade",
        "$or": [
            {"last_status_change_at": {"$gte": window_start}},
            {"last_status_change_at": {"$exists": False}, "created_at": {"$gte": window_start}},
        ],
    }
    cursor = entries_collection.find(query).sort("last_status_change_at", -1)
    recent = []
    for raw in cursor:
        entry = decrypt_entry(raw)
        ts = raw.get("last_status_change_at") or raw.get("created_at") or now
        if ts.tzinfo is not None:
            ts = ts.replace(tzinfo=None)
        entry["_id"] = str(raw.get("_id"))
        entry["display_time"] = ts.strftime("%d.%m.%Y %H:%M")
        recent.append(entry)
        if len(recent) >= limit:
            break
    return recent


def _get_overdue_entries(days_threshold: int = 4, limit: int = 12):
    """Bu ay içinde 4+ iş günü geçmiş (teslim/iade hariç) kayıtları getir."""
    now = get_local_now()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    excluded_statuses = {"teslim-edildi", "iade", "tamir-tamamlandi"}
    query = {
        "status": {"$nin": list(excluded_statuses)},
        "created_at": {"$gte": month_start},
    }
    cursor = entries_collection.find(query).sort("created_at", 1)
    overdue = []
    for raw in cursor:
        created_at = raw.get("created_at")
        business_days = calculate_business_days(created_at, now)
        if business_days is None or business_days <= days_threshold:
            continue
        entry = decrypt_entry(raw)
        entry["_id"] = str(raw.get("_id"))
        entry["business_days"] = business_days
        entry["created_at_display"] = created_at.strftime("%d.%m.%Y") if isinstance(created_at, datetime) else "-"
        entry["status_title"] = STATUS_TITLE_MAP.get(entry.get("status"), entry.get("status"))
        overdue.append(entry)
        if len(overdue) >= limit:
            break
    return overdue


def _get_today_status_entries():
    """Bugün durum değişen veya oluşturulan kayıtları getir."""
    allowed_statuses = [s["code"] for s in STATUS_DEFINITIONS]
    now = get_local_now()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)
    query = {
        "status": {"$in": allowed_statuses},
        "$or": [
            {"last_status_change_at": {"$gte": day_start, "$lt": day_end}},
            {
                "last_status_change_at": {"$exists": False},
                "created_at": {"$gte": day_start, "$lt": day_end},
            },
        ],
    }
    return list(entries_collection.find(query))


@cache.memoize(timeout=60)
def fetch_status_cards_cached(scope_key: str, iron_scope: bool = False):
    cards = []
    base_filter = {}
    if iron_scope:
        base_filter["brand_model"] = {"$regex": IRON_TECH_PATTERN, "$options": "i"}

    definitions = STATUS_DEFINITIONS
    if scope_key == "lvl3":
        definitions = []
        for s in STATUS_DEFINITIONS:
            if s["code"] in LEVEL_3_ALLOWED_STATUSES:
                item = s.copy()
                if item["code"] == "teknisyene_verildi":
                    item["title"] = "İşlem Bekliyor"
                definitions.append(item)
        base_filter["brand_model"] = {"$regex": LEVEL_3_BRAND_PATTERN, "$options": "i"}

    for status in definitions:
        query = {**base_filter, "status": status["code"]}
        count = entries_collection.count_documents(query)
        cards.append(
            {"title": status["title"], "value": count, "link": status["link"]}
        )
    return cards


def fetch_status_cards():
    scope_key = get_user_scope_key()
    return fetch_status_cards_cached(scope_key, is_iron_technician())


def login_required(view):
    allowed_for_kurulum = {
        "montaj_kapama",
        "close_montaj_entry",
        "save_kurulum_note",
        "kurulum_monthly_report",
        "aski_aparat_list",
        "aski_aparat_create",
        "aski_aparat_clear",
        "static",
        "static_file",  # if used
    }

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("logged_in"):
            return redirect(url_for("login", next=request.url))
        if is_kurulum_member():
            endpoint = request.endpoint or ""
            if endpoint not in allowed_for_kurulum:
                return redirect(url_for("montaj_kapama"))
        return view(*args, **kwargs)

    return wrapper


def kurulum_login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_kurulum_member():
            return redirect(url_for("login", next=request.url))
        return view(*args, **kwargs)

    return wrapper


def kurulum_login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_kurulum_member():
            return redirect(url_for("login", next=request.url))
        return view(*args, **kwargs)

    return wrapper


@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    next_url = request.args.get("next") or url_for("home")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        username_lower = username.lower()
        
        # Check standard users first (Admins, Technicians)
        user = users_collection.find_one({
             "$or": [
                {"username_lower": username_lower},
                {"phone_number": username}
            ]
        })
        
        target_user = None
        user_type = None # 'standard' or 'kurulum'
        
        if user:
            stored_password = decrypt_value(user.get("password"))
            if stored_password == password:
                target_user = user
                user_type = 'standard'
        
        # If not found, check hardcoded admin
        if not target_user and username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
             # Hardcoded admin bypasses OTP for now unless we want to lock them out
             # But let's keep it simple: Hardcoded admin is a fallback and logs in directly
            session["logged_in"] = True
            session["user_level"] = 1
            session["user_name"] = "Administrator"
            session["theme"] = "theme-blue"
            session.permanent = True
            return redirect(next_url)
            
        # If still not found, check Montaj Ekip
        if not target_user:
            kurulum_user = kurulum_ekip_collection.find_one({
                "$or": [
                    {"username_lower": username_lower},
                    {"phone_number": username}
                ]
            })
            if kurulum_user:
                stored_password = decrypt_value(kurulum_user.get("password"))
                if stored_password == password:
                    target_user = kurulum_user
                    user_type = 'kurulum'

        # Process Login with OTP if user found
        if target_user:
            phone = target_user.get("phone_number")
            
            # Allow fallback for standard users without phone? 
            # User said "bu sisteme giren herkes için montaj ekipleri dışındada olsun"
            # So we enforce it. But if they don't have a phone, they are stuck.
            # We should probably allow login if NO phone is set for legacy standard users,
            # BUT the request implies we want security. 
            # However, blocking access immediately might be bad.
            # Let's enforce it: If you want to login, you need a phone.
            # But wait, existing users (admins) don't have phones. They will be locked out.
            # Exception: If I am level 1 (Admin) and no phone, maybe allow?
            # Or better: "Hesabınızda tanımlı telefon numarası bulunamadı. Yönetici ile görüşün." 
            # This forces them to ask another admin (or hardcoded admin) to add a phone.
            
            if not phone:
                 # If it is a standard user (level 1 or 2) and has NO phone,
                 # we might temporarily allow them to login to ADD a phone?
                 # No, better stick to the requested strictness. 
                 # The Hardcoded ADMIN is the backup key.
                 error = "Hesabınızda tanımlı telefon numarası bulunamadı. Yönetici ile görüşün."
            else:
                 otp_code = "".join([str(random.randint(0, 9)) for _ in range(6)])
                 if _send_otp_sms(phone, otp_code):
                    session["pre_auth_user_id"] = str(target_user.get("_id"))
                    session["pre_auth_type"] = user_type
                    session["pre_auth_next"] = next_url
                    session["pre_auth_remember"] = bool(request.form.get("remember_me"))
                    session["otp_code"] = otp_code
                    # CHANGE: 2 minutes (120 seconds) expiry
                    session["otp_expiry"] = (datetime.now() + timedelta(seconds=120)).timestamp()
                    
                    masked = phone
                    if len(phone) > 4:
                        masked = phone[:3] + "*" * (len(phone)-5) + phone[-2:]
                    session["otp_masked_phone"] = masked
                    
                    return redirect(url_for("verify_otp"))
                 else:
                    error = "Doğrulama kodu gönderilemedi (SMS Hatası)."
        
        if not error:
            error = "Kullanıcı adı veya şifre hatalı."
    return render_template("login.html", error=error, next_url=next_url)


@app.route('/verify-otp', methods=['GET', 'POST'])
def verify_otp():
    if "pre_auth_user_id" not in session or "otp_code" not in session:
        return redirect(url_for("login"))
        
    error = None
    # Calculate remaining time for initial load
    expiry = session.get("otp_expiry", 0)
    remaining = int(expiry - datetime.now().timestamp())
    
    if remaining < 0 and request.method == "GET":
         # If already expired on GET, maybe we shouldn't redirect immediately but let them see "Expired"
         # But the loop below handles POST expiry. 
         pass

    if request.method == "POST":
        code = request.form.get("otp_code", "").strip()
        stored_code = session.get("otp_code")
        
        if datetime.now().timestamp() > expiry:
            error = "Kodun süresi dolmuş. Lütfen tekrar giriş yapın."
            session.clear()
        elif code == stored_code:
            # Login Success
            user_id = session["pre_auth_user_id"]
            auth_type = session.get("pre_auth_type", "kurulum") # standard or kurulum
            
            target_user = None
            if auth_type == "standard":
                target_user = users_collection.find_one({"_id": ObjectId(user_id)})
            else:
                target_user = kurulum_ekip_collection.find_one({"_id": ObjectId(user_id)})
            
            if target_user:
                next_url = session.get("pre_auth_next")
                remember = session.get("pre_auth_remember")
                
                # Clear OTP session vars
                session.pop("pre_auth_user_id", None)
                session.pop("pre_auth_type", None)
                session.pop("pre_auth_next", None)
                session.pop("pre_auth_remember", None)
                session.pop("otp_code", None)
                session.pop("otp_expiry", None)
                session.pop("otp_masked_phone", None)
                
                # Set Login Session
                session["logged_in"] = True
                session["user_id"] = str(target_user.get("_id"))
                if auth_type == "standard":
                     session["user_level"] = target_user.get("level", 2)
                     session["user_name"] = target_user.get("full_name", target_user.get("username"))
                else:
                     session["user_level"] = 4
                     session["user_name"] = target_user.get("full_name") or target_user.get("username")
                     session["kurulum_id"] = str(target_user.get("_id"))
                
                session["theme"] = target_user.get("theme", "theme-blue") if auth_type == "standard" else "theme-blue"
                session.permanent = True
                
                if auth_type == "kurulum":
                     return redirect(next_url if next_url not in (None, url_for("login")) else url_for("montaj_kapama"))
                else:
                     return redirect(next_url)
            else:
                error = "Kullanıcı bulunamadı."
        else:
            error = "Hatalı kod."

    return render_template("verify_otp.html", error=error, masked_phone=session.get("otp_masked_phone", ""), remaining_seconds=remaining)


def _send_otp_sms(phone, code):
    try:
        clean_phone = normalize_phone(phone)
        if not clean_phone: 
            return False
            
        content = f"Giris Kodu: {code}. Guvenliginiz icin kimseyle paylasmayin."
        
        payload = {
            "type": 1,
            "sendingType": 0,
            "title": "Giris Kodu",
            "content": content,
            "number": clean_phone,
            "encoding": 0,
            "sender": SMS_SENDER,
            "sendingDate": "",
            "validity": 60,
            "commercial": False,
            "skipAhsQuery": True,
            "recipientType": 0,
            "customID": f"otp_{int(datetime.now().timestamp())}",
        }
        
        # Use a timeout to prevent hanging
        resp = requests.post(
            SMS_API_URL,
            headers={"Content-Type": "application/json"},
            json=payload,
            auth=(SMS_USERNAME, SMS_PASSWORD),
            timeout=10,
        )
        return resp.status_code == 200
    except Exception as e:
        print(f"SMS Send Error: {e}")
        return False


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route('/')
@login_required
def home():
    cards = fetch_status_cards()
    recent_returns = _get_recent_returns()
    overdue_entries = _get_overdue_entries()
    hidden_statuses = {"tamir-tamamlandi", "teslim-edildi", "iade"}
    ticker_recent = [e for e in recent_returns if e.get("status") not in hidden_statuses]
    ticker_overdue = [e for e in overdue_entries if e.get("status") not in hidden_statuses]

    if is_level_3_user():
        overdue_entries = []
        ticker_overdue = []

    return render_template(
        "index.html",
        cards=cards,
        recent_returns=recent_returns,
        overdue_entries=overdue_entries,
        ticker_recent=ticker_recent,
        ticker_overdue=ticker_overdue,
    )


def _status_from_link_segment(segment: str):
    if not segment:
        return None
    cleaned = segment.strip("/").split("/")[-1]
    for status in get_visible_statuses():
        if status["link"].strip("/").split("/")[-1] == cleaned:
            return status
    return None


def _parse_object_id(value):
    """Try to parse a Mongo ObjectId, accepting raw 24-hex inside strings like ObjectId('...')."""
    try:
        return ObjectId(value)
    except Exception:
        pass
    try:
        import re as _re

        m = _re.search(r"([0-9a-fA-F]{24})", str(value) or "")
        if m:
            return ObjectId(m.group(1))
    except Exception:
        pass
    return None


@app.route('/liste')
@app.route('/liste/<path:status_segment>')
@login_required
def liste(status_segment=None):
    query = {}
    active_status = None
    invalid_status = False
    search_term = request.args.get("q", "").strip()
    if status_segment:
        active_status = _status_from_link_segment(status_segment)
        if active_status:
            query["status"] = active_status["code"]
        else:
            invalid_status = True
    # Exclude montaj records (which have `service_type`) from the main list view
    # for the 'teknisyene_verildi' status (liste/1). Montaj entries are handled
    # in their own montaj/kurulum views.
    if active_status and active_status.get("code") == "teknisyene_verildi":
        # only include entries where service_type is missing or empty
        mongo_filter = {"$and": [query, {"$or": [{"service_type": {"$exists": False}}, {"service_type": ""}, {"service_type": None}]}]} if query else {"$or": [{"service_type": {"$exists": False}}, {"service_type": ""}, {"service_type": None}]}
        entries = list(entries_collection.find(mongo_filter).sort("created_at", -1))
    else:
        entries = list(entries_collection.find(query).sort("created_at", -1))
    entries_view = [decrypt_entry(entry) for entry in entries]
    if is_iron_technician():
        entries_view = [entry for entry in entries_view if brand_matches_iron_scope(entry.get("brand_model"))]
    if is_technician():
        entries_view = [entry for entry in entries_view if entry.get("status") not in RESTRICTED_TECHNICIAN_STATUSES]
    if is_level_3_user():
        entries_view = [
            entry for entry in entries_view 
            if entry.get("status") in LEVEL_3_ALLOWED_STATUSES and 
            re.search(LEVEL_3_BRAND_PATTERN, entry.get("brand_model") or "", re.IGNORECASE)
        ]
    if search_term:
        normalized_term = normalize_search_text(search_term)
        filtered = []
        for entry in entries_view:
            haystack = normalize_search_text(
                " ".join(
                    str(entry.get(field, "") or "")
                    for field in ("full_name", "phone", "brand_model", "repair_ticket_no")
                )
            )
            if normalized_term in haystack:
                filtered.append(entry)
        entries_view = filtered
    return render_template(
        "liste.html",
        entries=entries_view,
        statuses=get_visible_statuses(),
        active_status=active_status,
        invalid_status=invalid_status,
        search_term=search_term,
    )


@app.route('/liste/bulk_move', methods=['POST'])
@login_required
def bulk_move_entries():
    target_status = (request.form.get("target_status") or "").strip()
    selected_ids = request.form.getlist("entry_ids")
    allowed_statuses = {status["code"] for status in get_visible_statuses()}
    if target_status not in allowed_statuses:
        flash("Geçersiz hedef liste seçimi.", "error")
        return redirect(request.referrer or url_for("liste"))
    object_ids = []
    for raw_id in selected_ids:
        try:
            object_ids.append(ObjectId(raw_id))
        except Exception:
            continue
    if not object_ids:
        flash("Taşımak için en az bir kayıt seçin.", "error")
        return redirect(request.referrer or url_for("liste"))

    now = get_local_now()
    updated = 0
    skipped = 0
    target_title = STATUS_TITLE_MAP.get(target_status, target_status)
    cursor = entries_collection.find({"_id": {"$in": object_ids}})
    for entry in cursor:
        if is_technician() and entry.get("status") in RESTRICTED_TECHNICIAN_STATUSES:
            skipped += 1
            continue
        if is_level_3_user():
            if entry.get("status") not in LEVEL_3_ALLOWED_STATUSES:
                skipped += 1
                continue
            if not re.search(LEVEL_3_BRAND_PATTERN, entry.get("brand_model") or "", re.IGNORECASE):
                skipped += 1
                continue
        old_status = entry.get("status")
        old_title = STATUS_TITLE_MAP.get(old_status, old_status)
        history = entry.get("status_history", [])
        history.append({"status": target_status, "changed_at": now})
        result = entries_collection.update_one(
            {"_id": entry.get("_id")},
            {
                "$set": {
                    "status": target_status,
                    "updated_at": now,
                    "last_status_change_at": now,
                    "status_history": history[-50:],
                }
            },
        )
        if result.modified_count:
            updated += 1
            log_audit(str(entry.get("_id")), "entry_status_bulk_moved", f"Durum: {old_title or '-'} → {target_title} (toplu)")
        else:
            skipped += 1

    if updated:
        flash(f"{updated} kayıt {target_title} listesine taşındı.", "success")
    if skipped:
        flash(f"{skipped} kayıt güncellenemedi.", "error")
    return redirect(request.referrer or url_for("liste"))


@app.route('/sms-sira')
@login_required
def sms_queue():
    if session.get("user_level") != 1:
        return redirect(url_for("liste"))
    pending_raw = _get_pending_sms_entries()
    pending = []
    for entry in pending_raw:
        entry_view = decrypt_entry(entry)
        entry_view["_id"] = entry.get("_id")
        entry_view["status_code"] = entry.get("status")
        entry_view["status_title"] = STATUS_TITLE_MAP.get(entry.get("status"), entry.get("status"))
        entry_view["last_status_change_at"] = entry.get("last_status_change_at") or entry.get("created_at")
        entry_view["last_status_sms_at"] = entry.get("last_status_sms_at")
        pending.append(entry_view)
    pending.sort(key=lambda e: e.get("last_status_change_at") or e.get("created_at") or datetime.min)
    return render_template(
        "sms_queue.html",
        pending_entries=pending,
        threshold_minutes=_sms_threshold_minutes(),
    )


@app.route('/sms-sira/sil', methods=['POST'])
@login_required
def sms_queue_skip():
    if session.get("user_level") != 1:
        return redirect(url_for("liste"))
    entry_ids = request.form.getlist("entry_ids")
    single_id = request.form.get("entry_id")
    if single_id:
        entry_ids.append(single_id)
    object_ids = []
    for raw_id in entry_ids:
        try:
            object_ids.append(ObjectId(raw_id))
        except Exception:
            continue
    if not object_ids:
        flash("SMS kuyruğundan kaldırmak için seçim yapın.", "error")
        return redirect(url_for("sms_queue"))

    now = get_local_now()
    updated = 0
    cursor = entries_collection.find({"_id": {"$in": object_ids}})
    for entry in cursor:
        status = entry.get("status")
        result = entries_collection.update_one(
            {"_id": entry.get("_id")},
            {
                "$addToSet": {"notified_statuses": status},
                "$set": {"last_status_sms_at": now},
            },
        )
        if result.modified_count:
            log_audit(str(entry.get("_id")), "sms_queue_skipped", f"Durum SMS kuyruğundan çıkarıldı: {status}")
            updated += 1

    if updated:
        flash(f"{updated} kayıt SMS kuyruğundan çıkarıldı.", "success")
    else:
        flash("Kayıtlar güncellenemedi.", "error")
    return redirect(url_for("sms_queue"))


@app.route('/settings/users', methods=['GET', 'POST'])
@login_required
def manage_users():
    if session.get("user_level") != 1:
        return redirect(url_for("admin_panel"))
    return render_template("settings_users.html", **_process_settings_users())


@app.route('/api/search')
@login_required
def api_search():
    term = request.args.get("q", "").strip()
    if not term:
        return jsonify({"results": []})
    normalized_term = normalize_search_text(term)
    contains_letters = bool(re.search(r"[A-Za-zÇÖŞİĞÜİığşöç]", term, re.IGNORECASE))
    query_filter: Dict[str, Any] = {}
    scope_filter: Optional[Dict[str, Any]] = None
    if contains_letters:
        regex = {"$regex": re.escape(term), "$options": "i"}
        query_filter = {
            "$or": [
                {"full_name": regex},
                {"brand_model": regex},
                {"repair_ticket_no": regex},
            ]
        }
    if is_level_3_user():
        status_filter = {"status": {"$in": list(LEVEL_3_ALLOWED_STATUSES)}}
        brand_filter = {"brand_model": {"$regex": LEVEL_3_BRAND_PATTERN, "$options": "i"}}
        combined_l3 = {"$and": [status_filter, brand_filter]}
        if query_filter:
            query_filter = {"$and": [query_filter, combined_l3]}
        else:
            query_filter = combined_l3
    if is_iron_technician():
        scope_filter = {"brand_model": {"$regex": IRON_TECH_PATTERN, "$options": "i"}}
        if query_filter:
            query_filter = {"$and": [query_filter, scope_filter]}
        else:
            query_filter = scope_filter
    results = []
    seen_ids = set()

    def extend_results(cursor):
        for raw_entry in cursor:
            entry = decrypt_entry(raw_entry)
            if is_iron_technician() and not brand_matches_iron_scope(entry.get("brand_model")):
                continue
            haystack = normalize_search_text(
                " ".join(
                    str(entry.get(field, "") or "")
                    for field in ("full_name", "phone", "brand_model", "repair_ticket_no")
                )
            )
            if normalized_term in haystack:
                if is_technician() and entry.get("status") in RESTRICTED_TECHNICIAN_STATUSES:
                    continue
                if is_level_3_user():
                    if entry.get("status") not in LEVEL_3_ALLOWED_STATUSES:
                        continue
                    if not re.search(LEVEL_3_BRAND_PATTERN, entry.get("brand_model") or "", re.IGNORECASE):
                        continue

                entry_id = raw_entry.get("_id")
                if entry_id in seen_ids:
                    continue
                seen_ids.add(entry_id)
                status_title = STATUS_TITLE_MAP.get(entry.get("status"), "Durum Bilinmiyor")
                if is_level_3_user() and entry.get("status") == "teknisyene_verildi":
                    status_title = "İşlem Bekliyor"

                results.append(
                    {
                        "id": str(entry_id),
                        "full_name": entry.get("full_name", ""),
                        "phone": entry.get("phone", ""),
                        "brand_model": entry.get("brand_model", ""),
                        "repair_ticket_no": entry.get("repair_ticket_no", ""),
                        "status": entry.get("status"),
                        "status_title": status_title,
                    }
                )
                if len(results) >= 30:
                    return True
        return False

    cursor = entries_collection.find(query_filter or {}, collation=TURKISH_COLLATION).sort("created_at", -1)
    extend_results(cursor)
    if contains_letters and not results:
        fallback_filter = scope_filter or {}
        fallback_cursor = entries_collection.find(fallback_filter, collation=TURKISH_COLLATION).sort("created_at", -1)
        extend_results(fallback_cursor)
    return jsonify({"results": results})


@app.route('/settings/theme', methods=['POST'])
@login_required
def update_theme():
    data = request.get_json(silent=True) or request.form
    theme_code = (data.get("theme") or "").strip()
    if theme_code not in THEME_CODES:
        return jsonify({"success": False, "message": "Geçersiz tema"}), 400
    session["theme"] = theme_code
    user_id = session.get("user_id")
    if user_id:
        try:
            users_collection.update_one({"_id": ObjectId(user_id)}, {"$set": {"theme": theme_code}})
        except Exception:
            pass
    return jsonify({"success": True, "theme": theme_code})


@app.route('/admin')
@login_required
def admin_panel():
    if session.get("user_level") != 1:
        return redirect(url_for("home"))
    return render_template("admin.html")


def _process_montaj_form():
    form_fields = [
        "rnu_job_no",
        "full_name",
        "brand_model",
        "device_brand",
        "phone",
        "phone_secondary",
        "address",
        "service_type",
        "technician_ids",
        "installation_status",
    ]
    form_values = {field: "" for field in form_fields}
    form_values["technician_ids"] = []
    form_values["installation_status"] = ""
    submitted = False
    montaj_sms_result = {"status": "skipped", "message": ""}
    montaj_message = None
    montaj_error = None

    def build_response():
        return {
            "form_values": form_values,
            "submitted": submitted,
            "montaj_sms_status": montaj_sms_result["status"],
            "montaj_sms_message": montaj_message,
            "montaj_error": montaj_error,
            "device_brands": DEVICE_BRANDS,
        }
    if request.method == "POST" and request.form.get("form_type") == "montaj":
        submitted = True
        for field in form_fields:
            if field == "technician_ids":
                form_values[field] = request.form.getlist(field)
            else:
                form_values[field] = request.form.get(field, "").strip()
        installation_status = form_values.get("installation_status") or INSTALLATION_STATUSES[-1]
        service_type = form_values.get("service_type")
        if not service_type:
            montaj_error = "Servis tipi seçmelisiniz."
            return build_response()
        device_brand = form_values.get("device_brand")
        if not device_brand:
            montaj_error = "Cihaz markası seçmelisiniz."
            return build_response()
        now = get_local_now()
        assigned_techs = form_values.get("technician_ids") or []
        payload = {
            "full_name": to_turkish_upper(form_values.get("full_name")),
            "phone": encrypt_value(form_values.get("phone") or form_values.get("phone_secondary", "")),
            "brand_model": to_turkish_upper(form_values.get("brand_model")),
            "address": form_values.get("address"),
            "service_type": form_values.get("service_type"),
            "rnu_job_no": form_values.get("rnu_job_no"),
            # Also store a simple `rnu` field when provided so templates can display it.
            **({"rnu": form_values.get("rnu_job_no")} if form_values.get("rnu_job_no") else {}),
            "assigned_technicians": assigned_techs,
            "installation_status": installation_status,
            "status": "teknisyene_verildi",
            "created_at": now,
            "status_history": [{"status": "teknisyene_verildi", "changed_at": now}],
            "last_status_change_at": now,
            "notified_statuses": [],
        }
        device_brand_value = to_turkish_upper(form_values.get("device_brand"))
        if device_brand_value:
            payload["device_brand"] = device_brand_value
        result = montaj_entries.insert_one(payload)
        log_audit(result.inserted_id, "montaj_entry_created", f"Montaj kaydı oluşturuldu: {form_values.get('full_name') or 'İsimsiz'}")
        montaj_sms_result = send_invoice_request_sms(
            result.inserted_id,
            form_values.get("full_name"),
            form_values.get("brand_model"),
            form_values.get("phone") or form_values.get("phone_secondary"),
            base_url=request.url_root.rstrip("/"),
        )
        if montaj_sms_result["status"] == "success":
            montaj_message = "SMS gönderildi."
        elif montaj_sms_result["status"] == "error":
            montaj_message = "SMS gönderilemedi: " + montaj_sms_result["message"]
    return build_response()


@app.route('/admin/montaj-ekip', methods=['GET', 'POST'])
@login_required
def admin_montaj_ekip():
    if session.get("user_level") != 1:
        return redirect(url_for("admin_panel"))
    technicians = get_montaj_technicians()
    service_types = MONTAJ_SERVICE_TYPES
    montaj_context = _process_montaj_form()
    montaj_context["installation_statuses"] = INSTALLATION_STATUSES
    user_context = _process_user_management()
    return render_template(
        "admin_montaj_ekip.html",
        technicians=technicians,
        service_types=service_types,
        users=user_context["users"],
        user_message=user_context["message"],
        user_error=user_context["error"],
        **montaj_context,
    )


@app.route('/admin/irsaliye-adresleri', methods=['GET', 'POST'])
@login_required
def admin_irsaliye_adresleri():
    if session.get("user_level") != 1:
        return redirect(url_for("home"))
    form_values = {field: "" for field in IRSALIYE_ADDRESS_FIELDS}
    error = None
    message = None
    if request.method == "POST":
        action = request.form.get("action", "add")
        if action == "delete":
            delete_id = request.form.get("delete_id", "").strip()
            if delete_id:
                delete_irsaliye_address(delete_id)
                flash("Adres silindi.", "success")
                return redirect(url_for("admin_irsaliye_adresleri"))
            error = "Silinecek adres bulunamadı."
        else:
            for field in IRSALIYE_ADDRESS_FIELDS:
                form_values[field] = request.form.get(field, "").strip()
            if not form_values["company_name"] or not form_values["company_address"]:
                error = "Şirket adı ve adres zorunludur."
            else:
                add_irsaliye_address(
                    form_values["company_name"],
                    form_values["company_address"],
                    form_values["tax_office"],
                    form_values["tax_no"],
                )
                message = "Adres eklendi."
                flash(message, "success")
                return redirect(url_for("admin_irsaliye_adresleri"))
    addresses = get_irsaliye_addresses()
    return render_template(
        "admin_irsaliye_adresleri.html",
        addresses=addresses,
        form_values=form_values,
        error=error,
        message=message,
    )


@app.route('/irsaliye-olustur', methods=['GET', 'POST'])
@login_required
def irsaliye_olustur():
    if session.get("user_level") != 1:
        return redirect(url_for("home"))
    form_values = {
        "irsaliye_no": "",
        "adet": "",
        "malzeme_bilgisi": "",
        "aciklama": "",
        "seri_no": "",
        "adres": "",
    }
    submitted = False
    selected_address = None
    inserted_id = None
    if request.method == "POST":
        for key in form_values.keys():
            form_values[key] = request.form.get(key, "").strip()
        submitted = True
        submitted_at = get_local_now()
        form_values["created_at"] = submitted_at.strftime("%d.%m.%Y %H:%M")
        address_options = get_irsaliye_addresses()
        if form_values.get("adres"):
            selected_address = next((a for a in address_options if str(a.get("id")) == form_values.get("adres")), None)
        address_snapshot = selected_address or {}
        try:
            irsaliye_doc = {
                "irsaliye_no": form_values.get("irsaliye_no"),
                "adet": form_values.get("adet"),
                "malzeme_bilgisi": form_values.get("malzeme_bilgisi"),
                "aciklama": form_values.get("aciklama"),
                "seri_no": form_values.get("seri_no"),
                "adres_id": form_values.get("adres"),
                "adres": address_snapshot,
                "created_at": submitted_at,
            }
            result = irsaliye_collection.insert_one(irsaliye_doc)
            inserted_id = str(result.inserted_id)
        except Exception as exc:
            print("Irsaliye kaydedilemedi:", exc)
        flash({"title": "İrsaliye formu alındı", "text": "Bilgileri kaydetmek için hazır."}, "success")
        return redirect(url_for("irsaliye_list"))
    address_options = get_irsaliye_addresses()
    if form_values.get("adres") and not selected_address:
        selected_address = next((a for a in address_options if str(a.get("id")) == form_values.get("adres")), None)
    return render_template(
        "irsaliye_olustur.html",
        form_values=form_values,
        submitted=submitted,
        address_options=address_options,
        selected_address=selected_address,
        inserted_id=inserted_id,
    )


@app.route('/irsaliye-list')
@login_required
def irsaliye_list():
    if session.get("user_level") != 1:
        return redirect(url_for("home"))
    entries = []
    try:
        cursor = irsaliye_collection.find().sort("created_at", -1)
        for item in cursor:
            created_at = item.get("created_at")
            created_display = ""
            if created_at:
                if getattr(created_at, "strftime", None):
                    created_display = created_at.strftime("%d.%m.%Y %H:%M")
                else:
                    try:
                        created_display = str(created_at)
                    except Exception:
                        created_display = ""
            entries.append(
                {
                    "_id": str(item.get("_id")),
                    "irsaliye_no": item.get("irsaliye_no", ""),
                    "adet": item.get("adet", ""),
                    "malzeme_bilgisi": item.get("malzeme_bilgisi", ""),
                    "aciklama": item.get("aciklama", ""),
                    "seri_no": item.get("seri_no", ""),
                    "created_at": created_display,
                    "adres": item.get("adres") or {},
                }
            )
    except Exception as exc:
        print("Irsaliye listeleme hatası:", exc)
    return render_template("irsaliye_list.html", entries=entries)


@app.route('/irsaliye/<irsaliye_id>/bas')
@login_required
def irsaliye_bas(irsaliye_id):
    if session.get("user_level") != 1:
        return redirect(url_for("home"))
    try:
        doc = irsaliye_collection.find_one({"_id": ObjectId(irsaliye_id)})
    except Exception:
        doc = None
    if not doc:
        flash("İrsaliye bulunamadı.", "error")
        return redirect(url_for("irsaliye_list"))
    created_at = doc.get("created_at")
    created_display = ""
    if created_at:
        try:
            created_display = created_at.strftime("%d.%m.%Y %H:%M")
        except Exception:
            created_display = str(created_at)
    irsaliye_view = {
        "id": str(doc.get("_id")),
        "irsaliye_no": doc.get("irsaliye_no", ""),
        "adet": doc.get("adet", ""),
        "malzeme_bilgisi": doc.get("malzeme_bilgisi", ""),
        "aciklama": doc.get("aciklama", ""),
        "seri_no": doc.get("seri_no", ""),
        "adres": doc.get("adres") or {},
        "created_at": created_display,
    }
    return render_template("irsaliye_bas.html", irsaliye=irsaliye_view)


@app.route('/irsaliye/<irsaliye_id>/delete', methods=['POST'])
@login_required
def delete_irsaliye(irsaliye_id):
    if session.get("user_level") != 1:
        flash("Bu işlem için yetkiniz yok.", "error")
        return redirect(url_for("irsaliye_list"))
    try:
        result = irsaliye_collection.delete_one({"_id": ObjectId(irsaliye_id)})
        if result.deleted_count:
            flash("İrsaliye silindi.", "success")
        else:
            flash("İrsaliye bulunamadı.", "error")
    except Exception as exc:
        print("Irsaliye silinemedi:", exc)
        flash("İrsaliye silinirken hata oluştu.", "error")
    return redirect(url_for("irsaliye_list"))


@app.route('/montaj', methods=['GET', 'POST'])
@login_required
def montaj_kabul():
    technicians = get_montaj_technicians()
    service_types = MONTAJ_SERVICE_TYPES
    montaj_context = _process_montaj_form()
    montaj_context["installation_statuses"] = INSTALLATION_STATUSES
    return render_template(
        "montaj.html",
        technicians=technicians,
        service_types=service_types,
        **montaj_context,
    )


@app.route('/bayi', methods=['GET', 'POST'])
def bayi():
    """Public dealer page to submit montaj records. Protected only by client-side JS password (30202tr).
    This endpoint intentionally does not require login as requested; submissions are inserted into montaj_entries.
    """
    message = None
    error = None
    service_types = BAYI_SERVICE_TYPES
    if request.method == 'POST':
        full_name = to_turkish_upper(request.form.get('full_name', '').strip())
        phone_raw = request.form.get('phone', '').strip()
        brand_model = to_turkish_upper(request.form.get('brand_model', '').strip())
        address = request.form.get('address', '').strip()
        service_type = request.form.get('service_type', '').strip()
        bayi_name = request.form.get('bayi_name', '').strip()
        # RNU removed from bayi form per request (do not require/store)
        if not service_type:
            error = 'Servis tipi seçmelisiniz.'
        elif not bayi_name:
            error = 'Bayi adı zorunludur.'
        else:
            # Varsayılan olarak tüm teknisyenlere ata
            assigned_techs = [tech["_id"] for tech in kurulum_ekip_collection.find({}, {"_id": 1})]
            now = get_local_now()
            payload = {
                'full_name': full_name,
                'phone': encrypt_value(phone_raw),
                'brand_model': brand_model,
                'bayi_name': bayi_name,
                'address': address,
                'service_type': service_type,
                'assigned_technicians': assigned_techs,
                'installation_status': INSTALLATION_STATUSES[-1] if INSTALLATION_STATUSES else '',
                'status': 'teknisyene_verildi',
                'created_at': now,
                'status_history': [{'status': 'teknisyene_verildi', 'changed_at': now}],
                'last_status_change_at': now,
                'notified_statuses': [],
            }
            result = montaj_entries.insert_one(payload)
            log_audit(result.inserted_id, 'bayi_montaj_created', f'Bayi montaj kaydı oluşturuldu: {full_name or "İsimsiz"}')

            # Handle optional invoice upload (image/pdf)
            invoice_uploaded = False
            invoice_file = request.files.get('invoice_file')
            if invoice_file and getattr(invoice_file, 'filename', '').strip():
                identifier = full_name or f"bayi_{result.inserted_id}"
                try:
                    saved_name, saved_mime = save_invoice_file(invoice_file, identifier)
                    try:
                        src = IMAGE_DIR / saved_name
                        dest_dir = IMAGE_DIR / "invoices" / str(result.inserted_id)
                        dest_dir.mkdir(parents=True, exist_ok=True)
                        dest = dest_dir / saved_name
                        try:
                            shutil.move(str(src), str(dest))
                        except Exception:
                            try:
                                shutil.copy2(str(src), str(dest))
                                src.unlink(missing_ok=True)
                            except Exception:
                                pass
                        stored_path = f"invoices/{result.inserted_id}/{saved_name}"
                    except Exception:
                        stored_path = saved_name

                    update_doc = {"invoice_image_path": stored_path}
                    if saved_mime:
                        update_doc["invoice_image_mime"] = saved_mime
                        montaj_entries.update_one({"_id": result.inserted_id}, {"$set": update_doc})
                        log_audit(result.inserted_id, 'bayi_invoice_uploaded', f'Bayi fatura yüklendi: {stored_path}')
                        invoice_uploaded = True
                except ValueError as err:
                    # keep record but report file save error to user
                    error = f"Fatura kaydedilemedi: {err}"

            message = 'Kaydınız alınmıştır. Teşekkürler.'
            # Render page with success message
            return render_template('bayi.html', service_types=service_types, message=message, error=error, invoice_uploaded=invoice_uploaded)

    # GET (or no POST processing) - render bayi page
    return render_template('bayi.html', service_types=service_types, message=message, error=error, invoice_uploaded=False)


@app.route('/kurulum')
@login_required
def kurulum_listesi():
    # montaj records are stored separately in `montaj_entries`
    selected_tech_id = (request.args.get("tech") or "").strip()
    query: Dict[str, Any] = {"service_type": {"$exists": True, "$ne": ""}}
    if selected_tech_id:
        try:
            selected_obj = ObjectId(selected_tech_id)
        except Exception:
            selected_obj = None
        query["assigned_technicians"] = {"$in": [selected_obj, selected_tech_id]} if selected_obj else selected_tech_id

    cursor = montaj_entries.find(query).sort("created_at", -1)
    entries = [decrypt_entry(entry) for entry in cursor]
    tech_cursor = list(kurulum_ekip_collection.find({}, {"full_name": 1, "username": 1}))
    tech_map = {}
    techs = []
    for tech in tech_cursor:
        tech_name = tech.get("full_name") or tech.get("username") or "Teknisyen"
        tech_map[str(tech.get("_id"))] = tech_name
        techs.append({"id": str(tech.get("_id")), "name": tech_name})
    for entry in entries:
        assigned_ids = entry.get("assigned_technicians") or []
        normalized_ids = [str(_id) for _id in assigned_ids if _id is not None]
        entry["assigned_technicians"] = normalized_ids
        entry["assigned_technician_names"] = [tech_map.get(_id, _id) for _id in normalized_ids]
        entry["assigned_technician_initials"] = [_format_initials(name) for name in entry["assigned_technician_names"]]
        closed_by = entry.get("closed_by") or {}
        entry["closed_by_name"] = closed_by.get("name")
        entry["closed_by_username"] = closed_by.get("username")

    today_counts = Counter()
    now = datetime.now()
    window_start = now.replace(hour=8, minute=0, second=0, microsecond=0)
    window_end = now.replace(hour=23, minute=0, second=0, microsecond=0)
    if window_end <= window_start:
        window_end = window_start + timedelta(days=1)
    for entry in entries:
        entry_time = entry.get("updated_at")
        if not isinstance(entry_time, datetime):
            entry_time = entry.get("created_at")
        if not isinstance(entry_time, datetime):
            continue
        if entry_time.tzinfo is not None:
            entry_time = entry_time.astimezone()
        entry_time = entry_time.replace(tzinfo=None)
        if not (window_start <= entry_time <= window_end):
            continue
        installed_flag = entry.get("montaj_status") or (
            entry.get("installation_status") and "Kuruldu" in entry.get("installation_status")
        )
        if not installed_flag:
            continue
        closed_by = entry.get("closed_by") or {}
        closed_name = (closed_by.get("name") or "").strip()
        closed_username = (closed_by.get("username") or "").strip()
        if not (closed_name or closed_username):
            continue
        label_name = closed_name or closed_username or "Teknisyen"
        label_username = closed_username or closed_name or "Teknisyen"
        today_counts[(label_name, label_username)] += 1

    today_tech_counts = [
        {"name": name, "username": username, "count": count}
        for (name, username), count in sorted(
            today_counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1])
        )
    ]

    return render_template(
        "kurulum_listesi.html",
        entries=entries,
        service_types=MONTAJ_SERVICE_TYPES,
        techs=techs,
        today_tech_counts=today_tech_counts,
        status_titles=STATUS_TITLE_MAP,
        selected_tech_id=selected_tech_id,
    )


@app.route("/kurulum/analiz")
@login_required
def kurulum_analiz():
    techs = get_montaj_technicians()
    today = get_local_now().date()
    default_start = today.replace(day=1)
    return render_template(
        "kurulum_analiz.html",
        techs=techs,
        default_start=default_start.strftime("%Y-%m-%d"),
        default_end=today.strftime("%Y-%m-%d"),
    )


@app.route("/kurulum/latest.json")
def kurulum_latest_json():
    limit_param = request.args.get("limit", default=15, type=int)
    try:
        limit = int(limit_param or 15)
    except (TypeError, ValueError):
        limit = 15
    limit = max(1, min(limit, 50))

    base_filter = {"service_type": {"$exists": True, "$ne": ""}}
    total = montaj_entries.count_documents(base_filter)
    cursor = montaj_entries.find(base_filter).sort("created_at", -1).limit(limit)

    def _serialize_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
        entry = decrypt_entry(entry) or {}
        created_at = entry.get("created_at") or entry.get("updated_at")
        created_at_iso = created_at.isoformat() if isinstance(created_at, datetime) else None
        created_at_display = created_at.strftime("%d.%m.%Y %H:%M") if isinstance(created_at, datetime) else None
        return {
            "id": str(entry.get("_id")),
            "full_name": entry.get("full_name") or "",
            "phone": entry.get("phone") or "",
            "service_type": entry.get("service_type") or "",
            "created_at": created_at_iso,
            "created_at_display": created_at_display,
        }

    items = [_serialize_entry(entry) for entry in cursor]
    return jsonify({"total": total, "count": len(items), "limit": limit, "items": items})


@app.route("/kurulum/aylik-rapor")
@login_required
def kurulum_monthly_report():
    """Return ayın 1'inden seçilen güne kadar kurulum özeti (Duvar/Sehpa + liste)."""
    date_param = (request.args.get("tarih") or "").strip()
    start_param = (request.args.get("baslangic") or "").strip()
    tech_filter = (request.args.get("tech") or "").strip()
    tech_obj = None
    tech_name_fallback = None
    def _norm(val: str) -> str:
        return (val or "").strip().lower()
    if tech_filter:
        try:
            tech_obj = ObjectId(tech_filter)
        except Exception:
            tech_obj = None
        tech_name_fallback = _get_technician_display_name(tech_filter)
    try:
        target_date = datetime.strptime(date_param, "%Y-%m-%d").date()
    except Exception:
        target_date = get_local_now().date()
    try:
        start_date = datetime.strptime(start_param, "%Y-%m-%d").date()
    except Exception:
        start_date = target_date.replace(day=1)
    if start_date > target_date:
        start_date, target_date = target_date, start_date
    start_dt = datetime.combine(start_date, datetime.min.time())
    end_dt = datetime.combine(target_date, datetime.max.time()).replace(microsecond=0)

    # Fetch archived closures first (persists even if montaj kayıtları silindi)
    archive_query: Dict[str, Any] = {"closed_at": {"$gte": start_dt, "$lte": end_dt}}
    if tech_filter:
        ors = [{"assigned_technicians": {"$in": [tech_filter]}}, {"closed_by_id": tech_filter}, {"closed_by.id": tech_filter}]
        if tech_obj:
            ors.append({"assigned_technicians": {"$in": [tech_obj]}})
            ors.append({"closed_by_id": str(tech_obj)})
            ors.append({"closed_by.id": str(tech_obj)})
        if tech_name_fallback:
            ors.append({"assigned_names": {"$in": [tech_name_fallback]}})
            ors.append({"closed_by_name": tech_name_fallback})
            ors.append({"closed_by.name": tech_name_fallback})
        archive_query["$or"] = ors
    archive_cursor = montaj_reports_collection.find(archive_query)
    archive_docs = list(archive_cursor)
    existing_ids = {doc.get("entry_id") for doc in archive_docs if doc.get("entry_id")}

    # Backfill from live montaj entries if needed (also writes to archive for gelecekte kullanım)
    live_query = {
        "status": "teslim-edildi",
        "montaj_type": {"$exists": True, "$ne": ""},
        "updated_at": {"$gte": start_dt, "$lte": end_dt},
    }
    if tech_filter:
        live_query["assigned_technicians"] = {"$in": [tech_obj, tech_filter]} if tech_obj else tech_filter
    for entry in montaj_entries.find(live_query):
        entry_id = str(entry.get("_id"))
        if entry_id in existing_ids:
            continue
        entry_view = decrypt_entry(entry) or {}
        entry_view["_id"] = entry.get("_id")
        assigned_raw = entry.get("assigned_technicians") or []
        entry_view["assigned_technicians"] = assigned_raw
        entry_view["assigned_technician_names"] = _names_from_object_ids(assigned_raw)
        entry_view["closed_by"] = entry.get("closed_by") or {}
        entry_view["tasima_yapildi"] = entry.get("tasima_yapildi")
        entry_view["_id"] = entry.get("_id")
        closed_at = entry.get("updated_at") or entry.get("last_status_change_at") or entry.get("created_at") or get_local_now()
        doc = _build_montaj_report_doc(entry_view, entry.get("montaj_type") or "", closed_at)
        _persist_montaj_report(entry_view, entry.get("montaj_type") or "", closed_at)
        archive_docs.append(doc)
        existing_ids.add(entry_id)

    def _type_key(text: str) -> str:
        lowered = (text or "").lower()
        if "duvar" in lowered and "apt" in lowered and "sat" in lowered:
            return "duvar_apt_satildi"
        if "duvar" in lowered and "kendi" in lowered:
            return "duvar_kendi"
        if "duvar" in lowered:
            return "duvar"
        if "sehpa" in lowered:
            return "sehpa"
        return "other"

    counts = {"duvar": 0, "duvar_kendi": 0, "duvar_apt_satildi": 0, "sehpa": 0, "other": 0}
    transfer_counts = {"duvar": 0, "duvar_kendi": 0, "duvar_apt_satildi": 0, "sehpa": 0, "other": 0}
    items = []
    for doc in archive_docs:
        if tech_filter:
            # Extra guard for eski arşiv kayıtları
            assigned_ids = doc.get("assigned_technicians") or []
            assigned_names = doc.get("assigned_names") or []
            closed_by_doc = doc.get("closed_by") or {}
            closed_by_id = str(doc.get("closed_by_id") or closed_by_doc.get("id") or "")
            closed_by_name_doc = (
                doc.get("closed_by_name")
                or closed_by_doc.get("name")
                or closed_by_doc.get("username")
                or ""
            )
            matches_closer_id = bool(tech_filter and closed_by_id and (closed_by_id == tech_filter or (tech_obj and closed_by_id == str(tech_obj))))
            matches_closer_name = bool(tech_name_fallback and _norm(closed_by_name_doc) == _norm(tech_name_fallback))
            matches_assigned = tech_filter in {str(v) for v in assigned_ids} or (tech_obj and tech_obj in assigned_ids)
            matches_assigned_name = bool(tech_name_fallback and tech_name_fallback in assigned_names)

            if closed_by_id or closed_by_name_doc:
                if not (matches_closer_id or matches_closer_name):
                    continue
            else:
                if not (matches_assigned or matches_assigned_name):
                    continue

        closed_at = doc.get("closed_at")
        if isinstance(closed_at, datetime):
            closed_iso = closed_at.isoformat()
            closed_display = closed_at.strftime("%d.%m.%Y %H:%M")
        else:
            closed_iso = closed_at
            closed_display = closed_at
        mtype = _classify_montaj_type(doc.get("montaj_type"))
        key = _type_key(mtype)
        tasima = bool(doc.get("tasima_yapildi"))
        if key == "duvar_kendi":
            counts["duvar"] += 1
            counts["duvar_kendi"] += 1
            if tasima:
                transfer_counts["duvar"] += 1
                transfer_counts["duvar_kendi"] += 1
        elif key == "duvar_apt_satildi":
            counts["duvar"] += 1
            counts["duvar_apt_satildi"] += 1
            if tasima:
                transfer_counts["duvar"] += 1
                transfer_counts["duvar_apt_satildi"] += 1
        elif key in counts:
            counts[key] += 1
            if tasima and key in transfer_counts:
                transfer_counts[key] += 1
        else:
            counts["other"] += 1
            if tasima:
                transfer_counts["other"] += 1
        assigned_names = doc.get("assigned_names") or []
        closed_by_doc = doc.get("closed_by") or {}
        closed_by_name = (
            doc.get("closed_by_name")
            or closed_by_doc.get("name")
            or closed_by_doc.get("username")
            or (assigned_names[0] if assigned_names else None)
            or "-"
        )
        if tech_filter:
            # Sadece seçilen kapatanı göster
            if tech_name_fallback and _norm(closed_by_name) == _norm(tech_name_fallback):
                assigned_names = [tech_name_fallback]
                closed_by_name = tech_name_fallback
            elif tech_name_fallback:
                assigned_names = [tech_name_fallback]
        item = {
            "entry_id": doc.get("entry_id"),
            "full_name": doc.get("full_name") or "",
            "phone": doc.get("phone") or "",
            "montaj_type": mtype,
            "service_type": doc.get("service_type") or "",
            "brand_model": doc.get("brand_model") or "",
            "closed_at": closed_iso,
            "closed_at_display": closed_display,
            "assigned_names": assigned_names,
            "closed_by": closed_by_name,
            "tasima_yapildi": tasima,
        }
        items.append(item)

    items.sort(key=lambda i: i.get("closed_at") or "", reverse=True)
    total = len(items)
    return jsonify(
        {
            "success": True,
            "range": {
                "start": start_dt.isoformat(),
                "end": end_dt.isoformat(),
                "label": f"{start_date.strftime('%d.%m.%Y')} - {target_date.strftime('%d.%m.%Y')}",
            },
            "counts": counts,
            "transfer_counts": transfer_counts,
            "total": total,
            "items": items,
        }
    )


def _parse_date_param(raw: str) -> Optional[datetime.date]:
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except Exception:
        return None


@app.route("/api/aski", methods=["GET"])
@login_required
def aski_aparat_list():
    start_param = (request.args.get("start") or request.args.get("baslangic") or "").strip()
    end_param = (request.args.get("end") or request.args.get("bitis") or request.args.get("tarih") or "").strip()
    
    query = {}
    range_info = {"label": "Tüm Zamanlar", "start": None, "end": None}

    if start_param or end_param:
        today = get_local_now().date()
        start_date = _parse_date_param(start_param) or today.replace(day=1)
        end_date = _parse_date_param(end_param) or today
        if start_date > end_date:
            start_date, end_date = end_date, start_date
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time()).replace(microsecond=0)

        query["created_at"] = {"$gte": start_dt, "$lte": end_dt}
        range_info = {
            "start": start_dt.isoformat(),
            "end": end_dt.isoformat(),
            "label": f"{start_date.strftime('%d.%m.%Y')} - {end_date.strftime('%d.%m.%Y')}",
        }

    cursor = aski_aparat_collection.find(query).sort("created_at", -1)

    counts = {"buyuk": 0, "kucuk": 0}
    items = []
    for doc in cursor:
        size = (doc.get("size") or "kucuk").lower()
        qty = 0
        try:
            qty = int(doc.get("quantity") or 0)
        except Exception:
            qty = 0
        if size in counts:
            counts[size] += qty
        created_at = doc.get("created_at")
        if isinstance(created_at, datetime):
            created_iso = created_at.isoformat()
            created_display = created_at.strftime("%d.%m.%Y %H:%M")
        else:
            created_iso = created_at
            created_display = created_at
        size_label = "Büyük Aparat" if size == "buyuk" else "Küçük Aparat"
        items.append(
            {
                "id": str(doc.get("_id")),
                "size": size,
                "size_label": size_label,
                "quantity": qty,
                "created_at": created_iso,
                "created_display": created_display,
                "text": f"{qty} adet {size_label.lower()} alındı",
            }
        )

    return jsonify(
        {
            "success": True,
            "counts": counts,
            "total": len(items),
            "items": items,
            "range": range_info,
        }
    )


@app.route("/api/aski", methods=["POST"])
@login_required
def aski_aparat_create():
    size_raw = (request.form.get("size") or "kucuk").strip().lower()
    size = "buyuk" if "buy" in size_raw else "kucuk"
    try:
        quantity = int(request.form.get("quantity") or 0)
    except Exception:
        quantity = 0
    if quantity <= 0:
        return jsonify({"success": False, "message": "Adet 1 veya daha büyük olmalı."}), 400
    now = get_local_now()
    doc = {
        "size": size,
        "quantity": quantity,
        "created_at": now,
    }
    result = aski_aparat_collection.insert_one(doc)
    size_label = "Büyük Aparat" if size == "buyuk" else "Küçük Aparat"
    payload = {
        "id": str(result.inserted_id),
        "size": size,
        "size_label": size_label,
        "quantity": quantity,
        "created_at": now.isoformat(),
        "created_display": now.strftime("%d.%m.%Y %H:%M"),
        "text": f"{quantity} adet {size_label.lower()} alındı",
    }
    return jsonify({"success": True, "item": payload})


@app.route("/api/aski", methods=["DELETE"])
@login_required
def aski_aparat_clear():
    start_param = (request.args.get("start") or request.args.get("baslangic") or "").strip()
    end_param = (request.args.get("end") or request.args.get("bitis") or request.args.get("tarih") or "").strip()
    query: Dict[str, Any] = {}
    if start_param or end_param:
        today = get_local_now().date()
        start_date = _parse_date_param(start_param) or today.replace(day=1)
        end_date = _parse_date_param(end_param) or today
        if start_date > end_date:
            start_date, end_date = end_date, start_date
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time()).replace(microsecond=0)
        query["created_at"] = {"$gte": start_dt, "$lte": end_dt}
    result = aski_aparat_collection.delete_many(query)
    return jsonify({"success": True, "deleted": result.deleted_count})


@app.route('/kurulum/<entry_id>/note', methods=['GET', 'POST'])
@login_required
def save_kurulum_note(entry_id):
    obj_id = _parse_object_id(entry_id)
    if not obj_id:
        return jsonify({"success": False, "message": "Geçersiz kayıt."}), 404
    entry = montaj_entries.find_one({"_id": obj_id})
    if not entry:
        return jsonify({"success": False, "message": "Kayıt bulunamadı."}), 404
    
    # GET isteği: notları listele
    if request.method == 'GET':
        def _format_note_payload(note):
            ts = note.get("created_at")
            if isinstance(ts, datetime):
                ts_iso = ts.isoformat()
                ts_display = ts.strftime("%d.%m.%Y %H:%M")
            else:
                ts_iso = ts
                ts_display = ts
            return {
                "text": note.get("text", ""),
                "author": note.get("author") or "",
                "created_at": ts_iso,
                "created_display": ts_display,
            }
        
        notes_list = entry.get("kurulum_notes") or []
        notes_sorted = sorted(
            notes_list,
            key=lambda n: n.get("created_at") if isinstance(n.get("created_at"), datetime) else datetime.min,
            reverse=True,
        )
        return jsonify({"success": True, "notes": [_format_note_payload(n) for n in notes_sorted]})
    
    # POST isteği: not ekle
    note_text = request.form.get("kurulum_note", "").strip()
    try:
        now = get_local_now()
        author_name = session.get("user_name") or session.get("username") or "Teknisyen"
        author_id = session.get("kurulum_id") or session.get("user_id")
        note_entry = {
            "text": note_text,
            "author": author_name,
            "author_id": author_id,
            "created_at": now,
        }
        montaj_entries.update_one(
            {"_id": obj_id},
            {
                "$set": {"kurulum_note": note_text, "updated_at": now},
                "$push": {"kurulum_notes": note_entry},
            },
        )
        updated_entry = montaj_entries.find_one({"_id": obj_id}, {"kurulum_notes": 1})

        def _format_note_payload(note):
            ts = note.get("created_at")
            if isinstance(ts, datetime):
                ts_iso = ts.isoformat()
                ts_display = ts.strftime("%d.%m.%Y %H:%M")
            else:
                ts_iso = ts
                ts_display = ts
            return {
                "text": note.get("text", ""),
                "author": note.get("author") or "",
                "created_at": ts_iso,
                "created_display": ts_display,
            }

        notes_list = updated_entry.get("kurulum_notes") if updated_entry else []
        notes_sorted = sorted(
            notes_list or [],
            key=lambda n: n.get("created_at") if isinstance(n.get("created_at"), datetime) else datetime.min,
            reverse=True,
        )
        latest_note = notes_sorted[0] if notes_sorted else note_entry
        log_audit(entry_id, "kurulum_note_saved", f"Kurulum notu güncellendi: {note_text or '-'}")
        return jsonify(
            {
                "success": True,
                "note": note_text,
                "latest_note": _format_note_payload(latest_note),
                "notes": [_format_note_payload(n) for n in notes_sorted],
            }
        )
    except Exception as exc:
        app.logger.exception("Kurulum notu kaydedilemedi: %s", exc)
        return jsonify({"success": False, "message": "Not kaydedilemedi."}), 500


@app.route('/kurulum/<entry_id>/download_assets', methods=['GET'])
@login_required
def download_assets(entry_id):
    # Create a zip of invoice + montaj images and stream it to the user, removing the temp file afterwards.
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        return redirect(request.referrer or url_for('kurulum_listesi'))

    entry = montaj_entries.find_one({'_id': obj_id})
    if not entry:
        # fallback to main entries
        entry = entries_collection.find_one({'_id': obj_id})
    if not entry:
        flash('Kayıt bulunamadı.', 'error')
        return redirect(request.referrer or url_for('kurulum_listesi'))

    entry_view = decrypt_entry(entry)

    # Collect candidate files (relative to static folder)
    files = []
    # any *_image_path fields
    for k, v in (entry.items() if isinstance(entry, dict) else []):
        try:
            if k.endswith('_image_path') and v:
                files.append(v)
        except Exception:
            continue

    # montaj_images list (contains paths like montaj_uploads/<id>/<file>)
    montaj_imgs = entry.get('montaj_images') or []
    if isinstance(montaj_imgs, (list, tuple)):
        files.extend(montaj_imgs)

    # invoice_image_path top-level fallback
    if entry.get('invoice_image_path'):
        files.append(entry.get('invoice_image_path'))

    # Normalize and dedupe
    normalized = []
    for p in files:
        if not p:
            continue
        p = str(p)
        if p in normalized:
            continue
        normalized.append(p)

    if not normalized:
        flash('Bu kayıt için indirilecek dosya bulunamadı.', 'error')
        return redirect(request.referrer or url_for('kurulum_listesi'))

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    base_name = slugify(entry_view.get('full_name') or str(entry_view.get('_id') or entry_id))
    zip_name = f"{base_name}_{timestamp}.zip"
    tmp_path = Path('/tmp') / zip_name

    import zipfile

    try:
        with zipfile.ZipFile(tmp_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for rel in normalized:
                # Determine actual on-disk path
                relp = Path(rel)
                if relp.is_absolute():
                    fpath = relp
                else:
                    fpath = IMAGE_DIR / relp
                if fpath.exists():
                    zf.write(str(fpath), arcname=fpath.name)
    except Exception as exc:
        current_app.logger.exception('Zip creation failed: %s', exc)
        flash('Arşiv oluşturulurken hata oluştu.', 'error')
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        return redirect(request.referrer or url_for('kurulum_listesi'))

    # Stream the file and remove after sending
    def generate():
        try:
            with open(tmp_path, 'rb') as fh:
                while True:
                    chunk = fh.read(8192)
                    if not chunk:
                        break
                    yield chunk
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass

    response = Response(generate(), mimetype='application/zip')
    response.headers.set('Content-Disposition', 'attachment', filename=zip_name)
    return response

@app.route('/api/kurulum-konum', methods=['POST'])
@kurulum_login_required
def kurulum_location_update():
    """Store the kurulum member's last known location when their browser opens montaj-kapama."""
    data = request.get_json(silent=True) or {}
    latitude = data.get("latitude")
    longitude = data.get("longitude")
    latitude = _to_float(latitude)
    longitude = _to_float(longitude)

    location_record = {
        "kurulum_id": session.get("kurulum_id"),
        "kurulum_name": session.get("user_name"),
        "latitude": latitude,
        "longitude": longitude,
        "accuracy": _to_float(data.get("accuracy")),
        "heading": _to_float(data.get("heading")),
        "speed": _to_float(data.get("speed")),
        "source": "montaj_kapama",
        "user_agent": request.headers.get("User-Agent", ""),
        "created_at": get_local_now(),
    }
    kurulum_location_collection.insert_one({k: v for k, v in location_record.items() if v is not None})
    return jsonify(success=True, message="Konum kaydedildi.")


def _to_float(value):
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _format_datetime(value):
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _latest_location_map():
    pipeline = [
        {"$match": {"latitude": {"$exists": True}, "longitude": {"$exists": True}, "kurulum_id": {"$exists": True}}},
        {"$sort": {"kurulum_id": 1, "created_at": -1}},
        {"$group": {"_id": "$kurulum_id", "record": {"$first": "$$ROOT"}}},
        {"$replaceRoot": {"newRoot": "$record"}},
    ]
    cursor = kurulum_location_collection.aggregate(pipeline)
    result = {}
    for doc in cursor:
        doc["kurulum_id"] = str(doc.get("kurulum_id"))
        result[doc["kurulum_id"]] = doc
    return result


@app.route('/api/kurulum-konumlar')
@login_required
def kurulum_locations_feed():
    latest_map = _latest_location_map()
    technicians = list(kurulum_ekip_collection.find().sort("full_name", 1))
    items = []
    for tech in technicians:
        tech_id = str(tech.get("_id"))
        record = latest_map.get(tech_id, {})
        items.append(
            {
                "kurulum_id": tech_id,
                "kurulum_name": tech.get("full_name") or tech.get("username") or "Kurulum",
                "latitude": record.get("latitude"),
                "longitude": record.get("longitude"),
                "accuracy": record.get("accuracy"),
                "heading": record.get("heading"),
                "speed": record.get("speed"),
                "source": record.get("source", "Tarayıcı") if record else None,
                "user_agent": record.get("user_agent"),
                "created_at": _format_datetime(record.get("created_at")),
            }
        )
    return jsonify(success=True, items=items)


@app.route('/kurulum-konum')
@login_required
def kurulum_konum_izle():
    return render_template(
        "kurulum_konum_izle.html",
        maps_api_key=os.environ.get("GOOGLE_MAPS_API_KEY", ""),
    )


@app.route('/montaj-kapama')
@kurulum_login_required
def montaj_kapama():
    kurulum_id = session.get("kurulum_id")
    # session stores kurulum_id as string; entries may store ObjectId. Query for both forms.
    query_val = kurulum_id
    try:
        query_obj = ObjectId(kurulum_id)
    except Exception:
        query_obj = None
    # Exclude already closed records (status == 'teslim-edildi') so closed ones are hidden
    status_filter = {"$ne": "teslim-edildi"}
    assigned_target = {"$in": [query_obj, kurulum_id]} if query_obj else kurulum_id
    assigned_entries = list(
        montaj_entries.find(
            {"assigned_technicians": assigned_target, "status": status_filter}
        ).sort("created_at", -1)
    )
    entries = []
    for entry in assigned_entries:
        entry_view = decrypt_entry(entry)
        entry_view["_id"] = str(entry.get("_id"))
        notes = entry_view.get("kurulum_notes") or []
        if not notes and entry_view.get("kurulum_note"):
            notes = [
                {
                    "text": entry_view.get("kurulum_note"),
                    "author": (entry_view.get("closed_by") or {}).get("name")
                    or (entry_view.get("closed_by") or {}).get("username"),
                    "created_at": entry_view.get("updated_at") or entry_view.get("created_at"),
                }
            ]

        def _note_sort_key(note):
            ts = note.get("created_at")
            if isinstance(ts, datetime):
                return ts
            return datetime.min

        sorted_notes = sorted(notes, key=_note_sort_key, reverse=True)
        entry_view["kurulum_notes_sorted"] = sorted_notes
        entry_view["kurulum_last_note"] = sorted_notes[0] if sorted_notes else None
        entries.append(entry_view)

    return render_template(
        "montaj_kapama.html",
        entries=entries,
        maps_origin=os.environ.get("MAPS_ORIGIN", ""),
        statuses=INSTALLATION_STATUSES,
    )


@app.route('/montaj-kapama/<entry_id>/close', methods=['POST'])
@kurulum_login_required
def close_montaj_entry(entry_id):
    kurulum_id = session.get("kurulum_id")
    obj_id = _parse_object_id(entry_id)
    if not obj_id:
        abort(404)
    # montaj entries are stored in `montaj_entries` collection
    entry = montaj_entries.find_one({"_id": obj_id})
    if not entry or not _entry_assigned_to_kurulum(entry, kurulum_id):
        abort(403)

    entry_view = decrypt_entry(entry)
    assigned_raw_close = entry.get("assigned_technicians") or []
    entry_view["assigned_technicians"] = assigned_raw_close
    entry_view["assigned_technician_names"] = _names_from_object_ids(assigned_raw_close)
    entry_view["tasima_yapildi"] = entry.get("tasima_yapildi")
    slug_name = slugify(entry_view.get("full_name")) if entry_view else "musteri"

    montaj_type = request.form.get("montaj_type", "")
    montaj_note = request.form.get("montaj_note", "").strip()
    is_broken = bool(request.form.get("is_broken"))
    is_transfer = bool(request.form.get("tasima_yapildi"))
    if is_broken and "Cihaz kırık" not in montaj_note:
        montaj_note = f"{montaj_note} | Cihaz kırık" if montaj_note else "Cihaz kırık"
    now = get_local_now()

    gallery_fields = [
        ("images", "Montaj Resimleri"),
        ("lg_damage_images", "Kırık Cihaz Resimleri"),
    ]
    document_fields = [
        ("fatura", "Fatura"),
    ]
    suffix_map = {
        "images": "montaj_resmi",
        "lg_damage_images": "kirik_cihaz",
        "fatura": "fatura",
    }

    saved_images = []
    saved_docs = []

    def _process_field(field_name: str, label: str, keep_gallery: bool = False):
        try:
            files = request.files.getlist(field_name)
        except Exception:
            return
        for f in files:
            if not f or not getattr(f, "filename", ""):
                continue
            try:
                suffix = suffix_map.get(field_name, field_name)
                identifier = f"{slug_name}_{suffix}"
                fname, mime = save_invoice_file(f, identifier)
                src = IMAGE_DIR / fname
                dest_dir = IMAGE_DIR / "montaj_uploads" / str(entry_id)
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / fname
                try:
                    shutil.move(str(src), str(dest))
                except Exception:
                    try:
                        shutil.copy2(str(src), str(dest))
                        src.unlink(missing_ok=True)
                    except Exception:
                        pass
                saved_path = f"montaj_uploads/{entry_id}/{fname}"
                if keep_gallery:
                    saved_images.append(saved_path)
                saved_docs.append({"field": field_name, "label": label, "path": saved_path})
            except Exception as exc:
                app.logger.exception("Montaj image save failed: %s", exc)

    for field_name, label in gallery_fields:
        _process_field(field_name, label, keep_gallery=True)
    for field_name, label in document_fields:
        _process_field(field_name, label)

    update_doc = {
        "montaj_status": "Kurulum yapıldı",
        "status": "teslim-edildi",
        "updated_at": now,
        "last_status_change_at": now,
        "tasima_yapildi": bool(is_transfer),
    }
    if montaj_type:
        # store a normalized value
        update_doc["montaj_type"] = montaj_type
    if montaj_note:
        update_doc["montaj_note"] = montaj_note
    previous_images = entry.get("montaj_images") or []
    if saved_images:
        update_doc["montaj_images"] = previous_images + saved_images
    previous_docs = entry.get("montaj_documents") or []
    if saved_docs:
        update_doc["montaj_documents"] = previous_docs + saved_docs
    if is_broken:
        update_doc["is_broken"] = True
    if montaj_note:
        notes = entry.get("kurulum_notes") or []
        notes.append(
            {
                "text": montaj_note,
                "author": session.get("user_name"),
                "created_at": now,
            }
        )
        update_doc["kurulum_notes"] = notes

    history = entry.get("status_history", [])
    history.append({"status": "teslim-edildi", "changed_at": now})
    update_doc["status_history"] = history[-50:]

    closed_by_name = None
    closed_by_username = None
    if kurulum_id:
        try:
            kurulum_obj_id = ObjectId(kurulum_id)
        except Exception:
            kurulum_obj_id = None
        if kurulum_obj_id:
            kurulum_user_doc = kurulum_ekip_collection.find_one({"_id": kurulum_obj_id})
        else:
            kurulum_user_doc = kurulum_ekip_collection.find_one({"_id": kurulum_id})
        if kurulum_user_doc:
            closed_by_name = kurulum_user_doc.get("full_name") or kurulum_user_doc.get("username")
            closed_by_username = kurulum_user_doc.get("username")
    if not closed_by_name:
        closed_by_name = session.get("user_name")
    if not closed_by_username:
        closed_by_username = session.get("user_name")
    if closed_by_name or closed_by_username:
        update_doc["closed_by"] = {
            "id": kurulum_id,
            "name": closed_by_name,
            "username": closed_by_username,
        }

    montaj_entries.update_one({"_id": obj_id}, {"$set": update_doc})
    try:
        entry_view["_id"] = entry.get("_id")
        entry_view["closed_by"] = update_doc.get("closed_by") or {}
        entry_view["tasima_yapildi"] = bool(is_transfer)
        _persist_montaj_report(entry_view, montaj_type, now)
    except Exception:
        current_app.logger.exception("Montaj rapor kaydı oluşturulamadı.")
    log_audit(entry_id, "entry_updated", f"Montaj kapandı: {montaj_type or '-'}")

    # If request is AJAX (from client-side uploader), return JSON so frontend can update DOM without redirect
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"success": True, "message": "Kaydı kapandı.", "removed_id": entry_id})

    flash("Kurulum kaydı başarıyla kapatıldı.", "success")
    return redirect(url_for("montaj_kapama"))


def transform_import_record(record: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    full_name = to_turkish_upper(str(record.get("isim", "")).strip())
    if not full_name:
        return None
    phone_raw = str(record.get("telefon", "")).strip()
    brand_model = to_turkish_upper(str(record.get("marka", "")).strip())
    accessories = to_turkish_upper(str(record.get("aksesuar", "")).strip())
    customer_issue = to_turkish_upper(str(record.get("ariza", "")).strip())
    extra_notes = to_turkish_upper(str(record.get("teknisyen", "")).strip())
    repair_ticket_no = str(record.get("fis_no", "")).strip()
    status_value = STATUS_CODE_MAP.get(int(record.get("status", 1)), "teknisyene_verildi")
    try:
        created_at = datetime.strptime(str(record.get("tarih", "")), "%Y-%m-%d %H:%M:%S")
    except Exception:
        created_at = get_local_now()
    history = [{"status": status_value, "changed_at": created_at}]
    payload = {
        "full_name": full_name,
        "phone": encrypt_value(phone_raw),
        "brand_model": brand_model,
        "accessories": accessories,
        "customer_issue": customer_issue,
        "extra_notes": extra_notes,
        "repair_ticket_no": repair_ticket_no,
        "warranty_status": "garanti-disi",
        "status": status_value,
        "created_at": created_at,
        "updated_at": created_at,
        "status_history": history,
        "last_status_change_at": created_at,
        "notified_statuses": [],
    }
    images = record.get("resimler") or {}
    image_field_map = {
        "fatura": "invoice_image_path",
        "garanti_belgesi": "warranty_image_path",
        "uretim_seri": "production_image_path",
        "ariza_foto": "fault_image_path",
        "fault": "fault_image_path",
    }
    for source_key, target_key in image_field_map.items():
        value = images.get(source_key)
        if value:
            copied_path = import_copy_asset(value)
            if copied_path:
                payload[target_key] = copied_path
    # If an external record provides an RNU (job number), persist it as `rnu`.
    # Accept either `rnu` or `rnu_job_no` from the incoming record.
    rnu_val = (record.get("rnu") or record.get("rnu_job_no"))
    if rnu_val:
        rnu_str = str(rnu_val).strip()
        if rnu_str:
            payload["rnu"] = rnu_str
    return payload


@app.route('/admin/purge', methods=['POST'])
@login_required
def purge_status_entries():
    if session.get("user_level") != 1:
        return jsonify({"success": False, "message": "Yetkisiz işlem"}), 403
    entries_collection.delete_many({"status": {"$in": ["merkez_sevk", "degisim", "fiyat-verilecek"]}})
    return jsonify({"success": True})


@app.route('/admin/purge_all', methods=['POST'])
@login_required
def purge_all_entries():
    if session.get("user_level") != 1:
        return jsonify({"success": False, "message": "Yetkisiz işlem"}), 403
    entries_collection.delete_many({})
    return jsonify({"success": True})


@app.errorhandler(RequestEntityTooLarge)
def handle_large_request(error):
    return "Yüklediğiniz veri boyutu çok büyük.", 413


def _get_technician_display_name(value: str) -> str:
    if not value:
        return "-"
    try:
        obj_id = ObjectId(value)
    except Exception:
        return value
    tech = kurulum_ekip_collection.find_one({"_id": obj_id}, {"full_name": 1, "username": 1})
    if not tech:
        return value
    return tech.get("full_name") or tech.get("username") or value


def _normalize_assigned_technicians(values):
    normalized = []
    names = []
    seen = set()
    for raw in values:
        raw = str(raw).strip()
        if not raw or raw in seen:
            continue
        seen.add(raw)
        try:
            obj_id = ObjectId(raw)
        except Exception:
            continue
        normalized.append(obj_id)
        names.append(_get_technician_display_name(raw))
    return normalized, names


def _names_from_object_ids(id_list):
    return [_get_technician_display_name(str(_id)) for _id in id_list if _id]


@app.route('/liste/<entry_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_entry(entry_id):
    try:
        try:
            obj_id = ObjectId(entry_id)
        except Exception:
            return render_template("edit_entry.html", entry=None, statuses=get_visible_statuses(), audit_logs=[], error="Kayıt bulunamadı."), 404

        entry = entries_collection.find_one({"_id": obj_id})
        if not entry:
            return render_template("edit_entry.html", entry=None, statuses=get_visible_statuses(), audit_logs=[], error="Kayıt bulunamadı."), 404

        entry_view = decrypt_entry(entry)
        if is_technician() and entry_view.get("status") in RESTRICTED_TECHNICIAN_STATUSES:
            return redirect(url_for("liste"))
        if is_level_3_user():
            if entry_view.get("status") not in LEVEL_3_ALLOWED_STATUSES:
                return redirect(url_for("liste"))
            if not re.search(LEVEL_3_BRAND_PATTERN, entry_view.get("brand_model") or "", re.IGNORECASE):
                return redirect(url_for("liste"))
        if is_iron_technician() and not brand_matches_iron_scope(entry_view.get("brand_model")):
            return redirect(url_for("liste"))
        message = None
        error = None
        audit_logs = list(audit_collection.find({"entry_id": str(obj_id)}).sort("created_at", -1))

        previous_repairs = []
        try:
            if entry_view.get("full_name") and entry_view.get("brand_model"):
                # Regex ile büyük/küçük harf duyarsız arama yap
                name_pattern = re.escape(entry_view["full_name"])
                brand_pattern = re.escape(entry_view["brand_model"])
                
                potential_matches = entries_collection.find({
                    "full_name": {"$regex": f"^{name_pattern}$", "$options": "i"},
                    "brand_model": {"$regex": f"^{brand_pattern}$", "$options": "i"},
                    "_id": {"$ne": obj_id}
                }).sort("created_at", -1)

                # Telefonu normalize et (sadece rakamları al)
                current_phone = re.sub(r'\D', '', entry_view.get("phone", "") or "")
                
                for match in potential_matches:
                    decrypted_match = decrypt_entry(match)
                    match_phone = re.sub(r'\D', '', decrypted_match.get("phone", "") or "")
                    
                    # Telefonlar eşleşiyorsa (ve boş değilse) listeye ekle
                    if current_phone and match_phone and current_phone == match_phone:
                        previous_repairs.append(decrypted_match)
        except Exception:
            # Eski kayıtları getirme sırasında hata oluşursa sessizce geç
            previous_repairs = []

        if request.method == "POST":
            try:
                full_name = to_turkish_upper(request.form.get("full_name", entry_view.get("full_name", "")).strip())
                phone = request.form.get("phone", entry_view.get("phone", "")).strip()
                brand_model = to_turkish_upper(request.form.get("brand_model", entry_view.get("brand_model", "")).strip())
                accessories = to_turkish_upper(request.form.get("accessories", entry_view.get("accessories", "")).strip())
                customer_issue = to_turkish_upper(request.form.get("customer_issue", entry_view.get("customer_issue", "")).strip())
                extra_notes = to_turkish_upper(request.form.get("extra_notes", entry_view.get("extra_notes", "")).strip())
                repair_ticket_no = request.form.get("repair_ticket_no", entry_view.get("repair_ticket_no", "")).strip()
                status = request.form.get("status", entry_view.get("status", "teknisyene_verildi"))
                installation_status = request.form.get("installation_status", entry_view.get("installation_status", INSTALLATION_STATUSES[-1]))
                assigned_technicians_values = request.form.getlist("assigned_technicians")

                now = get_local_now()
                update_doc = {
                    "full_name": full_name,
                    "phone": encrypt_value(phone),
                    "brand_model": brand_model,
                    "accessories": accessories,
                    "customer_issue": customer_issue,
                    "extra_notes": extra_notes,
                    "repair_ticket_no": repair_ticket_no,
                    "status": status,
                    "installation_status": installation_status,
                    "updated_at": now,
                }
                # Persist `rnu` only when it's provided (do not create empty rnu fields).
                rnu_value = request.form.get("rnu", "").strip()
                if rnu_value:
                    update_doc["rnu"] = rnu_value
                status_changed = status != entry_view.get("status")
                if status_changed:
                    history = entry.get("status_history", [])
                    history.append({"status": status, "changed_at": now})
                    update_doc["status_history"] = history[-50:]
                    update_doc["last_status_change_at"] = now

                file_fields = {
                    "invoice_image": ("invoice_image_path", "invoice_image_mime"),
                    "warranty_image": ("warranty_image_path", None),
                    "production_image": ("production_image_path", None),
                    "fault_image": ("fault_image_path", None),
                }
                identifier = full_name or entry_view.get("full_name") or "musteri"
                change_notes = []
                field_labels = [
                    ("full_name", "Ad Soyad", full_name),
                    ("phone", "Telefon", phone),
                    ("brand_model", "Marka/Model", brand_model),
                    ("accessories", "Aksesuar", accessories),
                    ("customer_issue", "Müşteri Şikayeti", customer_issue),
                    ("extra_notes", "Teknisyen Notu", extra_notes),
                    ("repair_ticket_no", "Tamir Fişi", repair_ticket_no),
                ]
                for field, label, new_value in field_labels:
                    old_value = entry_view.get(field) or ""
                    if (new_value or "") != (old_value or ""):
                        change_notes.append(f"{label}: {old_value or '-'} → {new_value or '-'}")

                old_assigned = entry_view.get("assigned_technicians") or []
                old_ids = [str(_id) for _id in old_assigned if _id]
                old_names = _names_from_object_ids(old_assigned)
                new_assigned_objs, new_names = _normalize_assigned_technicians(assigned_technicians_values)
                new_ids = [str(_id) for _id in new_assigned_objs]
                if new_ids != old_ids:
                    update_doc["assigned_technicians"] = new_assigned_objs
                    old_label = ", ".join(old_names) if old_names else "-"
                    new_label = ", ".join(new_names) if new_names else "-"
                    change_notes.append(f"Teknisyen: {old_label} → {new_label}")
                file_field_labels = {
                    "invoice_image": "Fatura",
                    "warranty_image": "Garanti Belgesi",
                    "production_image": "Üretim Etiketi",
                    "fault_image": "Arıza Fotoğrafı",
                }
                for form_field, (path_key, mime_key) in file_fields.items():
                    file_obj = request.files.get(form_field)
                    if file_obj and file_obj.filename:
                        saved_path, saved_mime = save_invoice_file(file_obj, identifier)
                        update_doc[path_key] = saved_path
                        if mime_key:
                            update_doc[mime_key] = saved_mime
                        label = file_field_labels.get(form_field, form_field.replace("_", " ").title())
                        change_notes.append(f"{label} güncellendi")

                entries_collection.update_one({"_id": obj_id}, {"$set": update_doc})
                if status_changed:
                    old_status_title = STATUS_TITLE_MAP.get(entry_view.get("status"), entry_view.get("status"))
                    new_status_title = STATUS_TITLE_MAP.get(status, status)
                    change_notes.append(f"Durum: {old_status_title or '-'} → {new_status_title or '-'}")
                if change_notes:
                    log_audit(entry_id, "entry_updated", "; ".join(change_notes))
                target = request.form.get("return_target")
                endpoint_map = {"kurulum": "kurulum_listesi", "admin": "admin_montaj_ekip"}
                return redirect(url_for(endpoint_map.get(target, "home"), updated="true"))
            except Exception as exc:
                error = f"Güncelleme sırasında bir hata oluştu: {exc}"

                return render_template("edit_entry.html", entry=entry_view, statuses=get_visible_statuses(), audit_logs=audit_logs, error=error, message=message, previous_repairs=previous_repairs)

        audit_logs = list(audit_collection.find({"entry_id": str(obj_id)}).sort("created_at", -1))
        return render_template("edit_entry.html", entry=entry_view, statuses=get_visible_statuses(), audit_logs=audit_logs, error=error, message=message, previous_repairs=previous_repairs)
    except Exception as e:
        import traceback
        return f"<h1>Sistem Hatası</h1><p>{e}</p><pre>{traceback.format_exc()}</pre>", 500


@app.route('/kurulum/<entry_id>/edit', methods=['POST'])
@login_required
def edit_montaj_entry(entry_id):
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        flash("Kayıt bulunamadı.", "error")
        return redirect(url_for("kurulum_listesi"))

    entry = montaj_entries.find_one({"_id": obj_id})
    if not entry:
        flash("Kayıt bulunamadı.", "error")
        return redirect(url_for("kurulum_listesi"))

    # Only accept the fields the kurulum modal sends
    assigned_technicians_values = request.form.getlist("assigned_technicians")
    full_name = to_turkish_upper(request.form.get("full_name", entry.get("full_name", "")).strip())
    phone = request.form.get("phone", entry.get("phone", "")).strip()
    brand_model = to_turkish_upper(request.form.get("brand_model", entry.get("brand_model", "")).strip())
    service_type = request.form.get("service_type", entry.get("service_type", "")).strip()
    address = request.form.get("address", entry.get("address", "")).strip()

    now = get_local_now()
    update_doc = {
        "full_name": full_name,
        "phone": encrypt_value(phone),
        "brand_model": brand_model,
        "service_type": service_type,
        "address": address,
        "updated_at": now,
    }

    change_notes = []
    old_assigned = entry.get("assigned_technicians") or []
    old_ids = [str(_id) for _id in old_assigned if _id]
    old_names = _names_from_object_ids(old_assigned)
    new_assigned_objs, new_names = _normalize_assigned_technicians(assigned_technicians_values)
    new_ids = [str(_id) for _id in new_assigned_objs]
    if new_ids != old_ids:
        update_doc["assigned_technicians"] = new_assigned_objs
        old_label = ", ".join(old_names) if old_names else "-"
        new_label = ", ".join(new_names) if new_names else "-"
        change_notes.append(f"Teknisyen: {old_label} → {new_label}")

    montaj_entries.update_one({"_id": obj_id}, {"$set": update_doc})
    # SMS sending for fault-type changes is disabled by request — do not call SMS API.
    if change_notes:
        log_audit(entry_id, "montaj_entry_updated", "; ".join(change_notes))
    return redirect(url_for("kurulum_listesi", updated="true"))


@app.route('/liste/<entry_id>/delete', methods=['POST'])
@login_required
def delete_entry(entry_id):
    if session.get("user_level") != 1 and not is_level_3_user():
        flash("Yalnızca yöneticiler kayıt silebilir.", "error")
        return redirect(request.referrer or url_for("liste"))
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        flash("Kayıt bulunamadı.", "error")
        return redirect(url_for("liste"))
    # Try delete from main entries first, then fall back to montaj_entries
    entry = entries_collection.find_one({"_id": obj_id})
    if entry:
        entries_collection.delete_one({"_id": obj_id})
        log_audit(entry_id, "entry_deleted", f"{entry.get('full_name') or 'Kayıt'} silindi.")
    else:
        # try montaj entries
        montaj_entry = montaj_entries.find_one({"_id": obj_id})
        if not montaj_entry:
            flash("Kayıt bulunamadı.", "error")
            return redirect(url_for("liste"))
        montaj_entries.delete_one({"_id": obj_id})
        log_audit(entry_id, "montaj_entry_deleted", f"{montaj_entry.get('full_name') or 'Montaj kaydı'} silindi.")
    flash("Kayıt silindi.", "success")
    target = request.form.get("return_target")
    endpoint_map = {"kurulum": "kurulum_listesi"}
    return redirect(url_for(endpoint_map.get(target, "liste")))


@app.route('/kurulum/<entry_id>/delete', methods=['POST'])
@login_required
def delete_montaj_entry(entry_id):
    if session.get("user_level") != 1 and not is_level_3_user():
        flash("Yalnızca yöneticiler kayıt silebilir.", "error")
        return redirect(request.referrer or url_for("kurulum_listesi"))
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        flash("Kayıt bulunamadı.", "error")
        return redirect(url_for("kurulum_listesi"))
    entry = montaj_entries.find_one({"_id": obj_id})
    if not entry:
        flash("Kayıt bulunamadı.", "error")
        return redirect(url_for("kurulum_listesi"))
    montaj_entries.delete_one({"_id": obj_id})
    log_audit(entry_id, "montaj_entry_deleted", f"{entry.get('full_name') or 'Montaj kaydı'} silindi.")
    flash("Kayıt silindi.", "success")
    target = request.form.get("return_target")
    endpoint_map = {"kurulum": "kurulum_listesi"}
    return redirect(url_for(endpoint_map.get(target, "kurulum_listesi")))


@app.route('/liste/<entry_id>/print', methods=['POST'])
@login_required
def print_entry(entry_id):
    if not PRINTER_NAME:
        flash("Yazıcı adı tanımlanmadı.", "error")
        return redirect(url_for("liste"))
    if not barkod_bas:
        flash("Yazdırma modülü yüklenemedi.", "error")
        return redirect(url_for("liste"))
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        flash("Kayıt bulunamadı.", "error")
        return redirect(url_for("liste"))
    entry = entries_collection.find_one({"_id": obj_id})
    if not entry:
        flash("Kayıt bulunamadı.", "error")
        return redirect(url_for("liste"))
    entry_view = decrypt_entry(entry)
    if is_iron_technician() and not brand_matches_iron_scope(entry_view.get("brand_model")):
        flash("Bu kayıt için yetkiniz yok.", "error")
        return redirect(url_for("liste"))
    try:
        barkod_bas(_build_label_payload(entry_view))
        flash("Etiket yazıcıya gönderildi.", "success")
    except Exception as exc:
        flash(f"Yazdırma başarısız: {exc}", "error")
    return redirect(request.referrer or url_for("liste"))


@app.route('/liste/<entry_id>/upload_invoice', methods=['POST'])
@login_required
def upload_invoice_entry(entry_id):
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        flash("Kayıt bulunamadı.", "error")
        return redirect(request.referrer or url_for("liste"))
    entry = entries_collection.find_one({"_id": obj_id})
    if not entry:
        flash("Kayıt bulunamadı.", "error")
        return redirect(request.referrer or url_for("liste"))

    invoice_file = request.files.get("invoice_file")
    if not invoice_file or not getattr(invoice_file, 'filename', ''):
        flash("Lütfen bir dosya seçin.", "error")
        return redirect(request.referrer or url_for("liste"))

    identifier = entry.get("full_name") or f"entry_{entry_id}"
    try:
        saved_name, saved_mime = save_invoice_file(invoice_file, identifier)
    except ValueError as err:
        flash(f"Dosya kaydedilemedi: {err}", "error")
        return redirect(request.referrer or url_for("liste"))

    # move into invoices/<entry_id>/
    try:
        src = IMAGE_DIR / saved_name
        dest_dir = IMAGE_DIR / "invoices" / str(entry_id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / saved_name
        try:
            shutil.move(str(src), str(dest))
        except Exception:
            try:
                shutil.copy2(str(src), str(dest))
                src.unlink(missing_ok=True)
            except Exception:
                pass
        stored_path = f"invoices/{entry_id}/{saved_name}"
    except Exception:
        # fallback to root filename
        stored_path = saved_name

    update_doc = {"invoice_image_path": stored_path}
    if saved_mime:
        update_doc["invoice_image_mime"] = saved_mime

    entries_collection.update_one({"_id": obj_id}, {"$set": update_doc})
    log_audit(entry_id, "invoice_uploaded", f"Fatura yüklendi: {stored_path}")
    flash("Fatura yüklendi.", "success")
    return redirect(request.referrer or url_for("liste"))


@app.route('/kurulum/<entry_id>/upload_invoice', methods=['GET', 'POST'])
@login_required
def upload_montaj_invoice(entry_id):
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        flash("Kayıt bulunamadı.", "error")
        return redirect(request.referrer or url_for("kurulum_listesi"))
    entry = montaj_entries.find_one({"_id": obj_id})
    if not entry:
        flash("Kayıt bulunamadı.", "error")
        return redirect(request.referrer or url_for("kurulum_listesi"))

    entry_view = decrypt_entry(entry)
    invoice_path = entry.get("invoice_image_path")
    if invoice_path:
        return redirect(
            url_for("kurulum_invoice_uploaded", entry_id=entry_id, status="already")
        )

    error = None
    if request.method == "POST":
        invoice_file = request.files.get("invoice_file")
        if not invoice_file or not getattr(invoice_file, "filename", ""):
            error = "Lütfen bir dosya seçin."
            return render_template("upload_invoice.html", entry=entry_view, error=error)
        identifier = entry.get("full_name") or f"montaj_{entry_id}"
        try:
            saved_name, saved_mime = save_invoice_file(invoice_file, identifier)
        except ValueError as err:
            error = f"Dosya kaydedilemedi: {err}"
            return render_template("upload_invoice.html", entry=entry_view, error=error)
        try:
            src = IMAGE_DIR / saved_name
            dest_dir = IMAGE_DIR / "invoices" / str(entry_id)
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / saved_name
            try:
                shutil.move(str(src), str(dest))
            except Exception:
                try:
                    shutil.copy2(str(src), str(dest))
                    src.unlink(missing_ok=True)
                except Exception:
                    pass
            stored_path = f"invoices/{entry_id}/{saved_name}"
        except Exception:
            stored_path = saved_name
        update_doc = {"invoice_image_path": stored_path}
        if saved_mime:
            update_doc["invoice_image_mime"] = saved_mime
        montaj_entries.update_one({"_id": obj_id}, {"$set": update_doc})
        log_audit(entry_id, "montaj_invoice_uploaded", f"Montaj fatura yüklendi: {stored_path}")
        return redirect(
            url_for("kurulum_invoice_uploaded", entry_id=entry_id, status="success")
        )

    return render_template("upload_invoice.html", entry=entry_view, error=error)


@app.route('/kurulum/<entry_id>/invoice_uploaded')
def kurulum_invoice_uploaded(entry_id):
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        return render_template("kurulum_invoice_uploaded.html", entry=None, status="missing"), 404
    entry = montaj_entries.find_one({"_id": obj_id})
    if not entry:
        return render_template("kurulum_invoice_uploaded.html", entry=None, status="missing"), 404
    entry_view = decrypt_entry(entry)
    status = request.args.get("status", "already" if entry.get("invoice_image_path") else "success")
    return render_template("kurulum_invoice_uploaded.html", entry=entry_view, status=status)


@app.route('/kurulum/<entry_id>/upload_images', methods=['POST'])
@login_required
def upload_montaj_images(entry_id):
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        flash('Kayıt bulunamadı.', 'error')
        return redirect(request.referrer or url_for('kurulum_listesi'))
    entry = montaj_entries.find_one({'_id': obj_id})
    if not entry:
        flash('Kayıt bulunamadı.', 'error')
        return redirect(request.referrer or url_for('kurulum_listesi'))

    saved_images = []
    try:
        files = request.files.getlist('images')
    except Exception:
        files = []
    for f in files:
        if f and getattr(f, 'filename', ''):
            try:
                fname, mime = save_invoice_file(f, f"montaj_{entry_id}")
                # move into montaj_uploads/<entry_id>/
                src = IMAGE_DIR / fname
                dest_dir = IMAGE_DIR / 'montaj_uploads' / str(entry_id)
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / fname
                try:
                    shutil.move(str(src), str(dest))
                except Exception:
                    try:
                        shutil.copy2(str(src), str(dest))
                        src.unlink(missing_ok=True)
                    except Exception:
                        pass
                saved_images.append(f"montaj_uploads/{entry_id}/{fname}")
            except Exception as exc:
                current_app.logger.exception('Montaj image save failed: %s', exc)

    if saved_images:
        montaj_entries.update_one({'_id': obj_id}, {'$addToSet': {'montaj_images': {'$each': saved_images}}})
        log_audit(entry_id, 'montaj_images_uploaded', f'Resim yüklendi: {len(saved_images)}')
        flash('Resimler yüklendi.', 'success')
    else:
        flash('Resim yüklenemedi veya seçilmedi.', 'error')

    return redirect(request.referrer or url_for('kurulum_listesi'))


@app.route('/musterikabul', methods=['GET', 'POST'])
@login_required
def musteri_kabul():
    if request.method == "POST":
        full_name = to_turkish_upper(request.form.get("full_name", "").strip())
        phone = request.form.get("phone", "").strip()
        brand_model = to_turkish_upper(request.form.get("brand_model", "").strip())
        accessories = to_turkish_upper(request.form.get("accessories", "").strip())
        customer_issue = to_turkish_upper(request.form.get("customer_issue", "").strip())
        extra_notes = to_turkish_upper(request.form.get("extra_notes", "").strip())
        repair_ticket_no = request.form.get("repair_ticket_no", "").strip()
        warranty_status = request.form.get("warranty_status", "garanti-disi")
        invoice_file = request.files.get("invoice_image")
        image_path = None
        image_mime = None

        if invoice_file and invoice_file.filename:
            try:
                image_path, image_mime = save_invoice_file(invoice_file, full_name or "musteri")
            except ValueError as err:
                print("Dosya kaydedilemedi:", err)

        plain_data = {
            "full_name": full_name,
            "phone": phone,
            "brand_model": brand_model,
            "accessories": accessories,
            "customer_issue": customer_issue,
            "extra_notes": extra_notes,
            "repair_ticket_no": repair_ticket_no,
            "warranty_status": warranty_status,
        }

        now = get_local_now()
        payload = {
            "full_name": full_name,
            "phone": encrypt_value(phone),
            "brand_model": brand_model,
            "accessories": accessories,
            "customer_issue": customer_issue,
            "extra_notes": extra_notes,
            "repair_ticket_no": repair_ticket_no,
            "warranty_status": warranty_status,
            "status": "teknisyene_verildi",
            "created_at": now,
            "invoice_image_path": image_path,
            "invoice_image_mime": image_mime,
            "status_history": [
                {"status": "teknisyene_verildi", "changed_at": now}
            ],
            "last_status_change_at": now,
            "notified_statuses": [],
        }
        result = entries_collection.insert_one(payload)
        log_audit(result.inserted_id, "entry_created", f"Yeni kayıt oluşturuldu: {full_name or 'İsimsiz'}")
        receipt_data = plain_data.copy()
        receipt_data["created_at"] = now
        if barkod_bas:
            try:
                barkod_bas(_build_label_payload(receipt_data))
            except Exception:
                pass
        base_url = request.url_root.rstrip('/')
        sms_result = send_sms_notification(result.inserted_id, plain_data, base_url)
        if sms_result.get("status") == "success":
            entries_collection.update_one(
                {"_id": result.inserted_id},
                {"$addToSet": {"notified_statuses": "teknisyene_verildi"}},
            )
        return redirect(
            url_for(
                "musteri_kabul",
                submitted="true",
                sms_status=sms_result.get("status"),
                sms_message=sms_result.get("message"),
            )
        )

    submitted = request.args.get("submitted") == "true"
    sms_status = request.args.get("sms_status")
    sms_message = request.args.get("sms_message")
    prefill = {
        "full_name": request.args.get("full_name", "").strip(),
        "phone": request.args.get("phone", "").strip(),
        "extra_notes": request.args.get("extra_notes", "").strip(),
    }
    return render_template(
        "musterikabul.html",
        submitted=submitted,
        sms_status=sms_status,
        sms_message=sms_message,
        prefill=prefill,
    )


@app.route('/upload-invoice/<entry_id>', methods=['GET', 'POST'])
def upload_invoice(entry_id):
    # Try to parse a valid ObjectId from the path. SMS links sometimes embed
    # the representation like "ObjectId('...')" so try a fallback to extract
    # a 24-char hex string if direct conversion fails.
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        import re as _re

        m = _re.search(r"([0-9a-fA-F]{24})", entry_id or "")
        if m:
            try:
                obj_id = ObjectId(m.group(1))
            except Exception:
                return render_template("upload_invoice.html", entry=None, message=None, error="Kayıt bulunamadı."), 404
        else:
            return render_template("upload_invoice.html", entry=None, message=None, error="Kayıt bulunamadı."), 404

    # Try to find the entry in the main `entries` collection first,
    # then fall back to `montaj_entries` so SMS links sent for montaj records work.
    found_collection = None
    entry = entries_collection.find_one({"_id": obj_id})
    if entry:
        found_collection = entries_collection
    else:
        entry = montaj_entries.find_one({"_id": obj_id})
        if entry:
            found_collection = montaj_entries

    if not entry:
        return render_template("upload_invoice.html", entry=None, message=None, error="Kayıt bulunamadı."), 404

    entry_view = decrypt_entry(entry)
    if is_iron_technician() and not brand_matches_iron_scope(entry_view.get("brand_model")):
        return redirect(url_for("liste"))

    message = None
    error = None
    if request.method == "POST":
        upload_file = request.files.get("invoice_file")
        if not upload_file or not upload_file.filename:
            error = "Lütfen bir dosya seçin."
        else:
            try:
                saved_path, saved_mime = save_invoice_file(upload_file, entry_view.get("full_name") or "musteri")
                # Update the correct collection where the entry was found
                found_collection.update_one(
                    {"_id": obj_id},
                    {
                        "$set": {
                            "invoice_image_path": saved_path,
                            "invoice_image_mime": saved_mime,
                            "invoice_uploaded_at": get_local_now(),
                        }
                    },
                )
                log_audit(entry_id, "invoice_uploaded", f"Yeni dosya yüklendi: {saved_path}")
                message = "Teşekkürler, dosyanız yüklendi."
            except ValueError:
                error = "Sadece görüntü veya PDF dosyaları yükleyebilirsiniz."
            except Exception as exc:
                error = f"Yükleme sırasında bir sorun oluştu: {exc}"

    return render_template("upload_invoice.html", entry=entry_view, message=message, error=error)


@app.route('/takip/<entry_id>')
def track_status(entry_id):
    try:
        obj_id = ObjectId(entry_id)
    except Exception:
        return render_template("track_status.html", entry=None, error="Kayıt bulunamadı.", statuses=STATUS_DEFINITIONS), 404

    entry = entries_collection.find_one({"_id": obj_id})
    if not entry:
        return render_template("track_status.html", entry=None, error="Kayıt bulunamadı.", statuses=STATUS_DEFINITIONS), 404

    entry_view = decrypt_entry(entry)
    if is_iron_technician() and not brand_matches_iron_scope(entry_view.get("brand_model")):
        return render_template("track_status.html", entry=None, error="Bu kayıt için yetkiniz yok.", statuses=STATUS_DEFINITIONS), 403
    codes = [s["code"] for s in STATUS_DEFINITIONS]
    if entry_view.get("status") in codes:
        idx = codes.index(entry_view["status"])
        visible_statuses = STATUS_DEFINITIONS[: idx + 1]
    else:
        visible_statuses = STATUS_DEFINITIONS[:1]

    return render_template("track_status.html", entry=entry_view, error=None, statuses=visible_statuses)


def send_sms_notification(entry_id, entry_data, base_url=None):
    default_result = {"status": "skipped", "message": ""}
    try:
        if not (SMS_USERNAME and SMS_PASSWORD and SMS_SENDER):
            return default_result

        customer_name = entry_data.get("full_name", "")
        brand = entry_data.get("brand_model", "")
        phone = normalize_phone(entry_data.get("phone", ""))
        if not phone:
            return default_result

        site_settings = get_site_settings()
        resolved_base_url = base_url or site_settings.get("public_url") or ""
        resolved_base_url = resolved_base_url.rstrip("/")
        date_str = get_local_now().strftime("%d.%m.%Y")
        track_link = f"{resolved_base_url}/takip/{entry_id}" if resolved_base_url else ""
        sms_content = (
            f"Sn. {customer_name}, {brand} cihazınız {date_str} tarihinde atölyemizde incelenmek üzere teslim alınmıştır. "
            f"{('Durumunuzu buradan takip edebilirsiniz: ' + track_link + ' ') if track_link else ''}"
            f"{site_settings['site_name']} - Yetkili Servis {site_settings['site_phone']}"
        )
        if entry_data.get("warranty_status") == "garantili":
            invoice_link = (
                f"{resolved_base_url}/upload-invoice/{entry_id}"
                if resolved_base_url
                else ""
            )
            if invoice_link:
                sms_content += f" Faturanızı yüklemek için: {invoice_link}"

        sms_payload = {
            "type": 1,
            "sendingType": 0,
            "title": "Kayıt Bildirimi",
            "content": sms_content,
            "number": phone,
            "encoding": 0,
            "sender": SMS_SENDER,
            "sendingDate": "",
            "validity": 60,
            "commercial": False,
            "skipAhsQuery": True,
            "recipientType": 0,
            "customID": f"kabul_{entry_id}",
        }
        sms_response = requests.post(
            SMS_API_URL,
            headers={"Content-Type": "application/json"},
            json=sms_payload,
            auth=(SMS_USERNAME, SMS_PASSWORD),
            timeout=10,
        )
        print("SMS Gönderim Yanıtı:", sms_response.text)
        try:
            response_json = sms_response.json()
        except ValueError:
            response_json = None
        if sms_response.ok:
            if response_json and isinstance(response_json, dict):
                pkg_id = response_json.get("data", {}).get("pkgID")
                if pkg_id:
                    return {"status": "success", "message": f"pkgID: {pkg_id}"}
            return {"status": "success", "message": sms_response.text.strip() or "SMS gönderildi"}
        return {"status": "error", "message": sms_response.text.strip()}
    except Exception as exc:
        print("SMS gönderimi başarısız:", exc)
        return {"status": "error", "message": str(exc)}


def send_invoice_request_sms(entry_id, customer_name, brand, raw_phone, base_url=None):
    default_result = {"status": "skipped", "message": ""}
    if not (SMS_USERNAME and SMS_PASSWORD and SMS_SENDER):
        return default_result
    phone = normalize_phone(raw_phone)
    if not phone:
        return default_result

    settings = get_site_settings()
    resolved_base_url = base_url or settings.get("public_url") or ""
    resolved_base_url = resolved_base_url.rstrip("/")
    invoice_link = f"{resolved_base_url}/upload-invoice/{entry_id}" if resolved_base_url else ""
    invoice_hint = f" Faturanızı yükleyin: {invoice_link}" if invoice_link else ""

    content = (
        f"Sayın {customer_name or 'Müşterimiz'}, {brand or 'cihazınız'} montaj kaydına alındı. "
        f"Fatura olmadan hizmet verilemez.{invoice_hint} "
        f"{settings['site_name']} - {settings['site_phone']}"
    )

    payload = {
        "type": 1,
        "sendingType": 0,
        "title": "Montaj Kaydı",
        "content": content,
        "number": phone,
        "encoding": 0,
        "sender": SMS_SENDER,
        "sendingDate": "",
        "validity": 60,
        "commercial": False,
        "skipAhsQuery": True,
        "recipientType": 0,
        "customID": f"montaj_{entry_id}",
    }
    try:
        sms_response = requests.post(
            SMS_API_URL,
            headers={"Content-Type": "application/json"},
            json=payload,
            auth=(SMS_USERNAME, SMS_PASSWORD),
            timeout=15,
        )
        sms_response.raise_for_status()
        return {"status": "success", "message": sms_response.text.strip() or "SMS gönderildi"}
    except Exception as exc:
        print("SMS gönderimi başarısız:", exc)
        return {"status": "error", "message": str(exc)}


SITE_NAME = os.environ.get("SITE_NAME", "SIS Teknik")
SITE_PHONE = os.environ.get("SITE_PHONE", "0 (416) 216 12 62")
SMS_USERNAME = decrypt_value(os.environ.get("SMS_USERNAME", ""))
SMS_PASSWORD = decrypt_value(os.environ.get("SMS_PASSWORD", ""))
SMS_SENDER = os.environ.get("SMS_SENDER", SITE_NAME[:11])
SMS_API_URL = os.environ.get("SMS_API_URL", "https://smsvt.voicetelekom.com:9588/sms/create")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "")
MAPS_ORIGIN = quote_plus(os.environ.get("MAPS_ORIGIN", "SIS Teknik Servis"))


@cache.cached(timeout=300, key_prefix="site_settings")
def get_cached_site_settings():
    settings_doc = settings_collection.find_one() or {}
    return {
        "site_name": settings_doc.get("site_name", SITE_NAME),
        "site_phone": settings_doc.get("site_phone", SITE_PHONE),
        "public_url": settings_doc.get("public_url", PUBLIC_BASE_URL),
    }


def get_site_settings():
    return get_cached_site_settings()


@app.route("/malzeme-eskisi")
@login_required
def malzeme_eskisi():
    start_date_str = request.args.get("start_date")
    end_date_str = request.args.get("end_date")
    search_query = request.args.get("q", "").strip()
    entries = []

    if start_date_str and end_date_str:
        try:
            start_date = datetime.strptime(start_date_str, "%Y-%m-%d")
            end_date = datetime.strptime(end_date_str, "%Y-%m-%d")
            # Set end_date to end of day
            end_date = end_date.replace(hour=23, minute=59, second=59)

            query = {
                "created_at": {
                    "$gte": start_date,
                    "$lte": end_date
                },
                "repair_ticket_no": {"$nin": [None, ""]}
            }
            # Sort by date descending
            raw_entries = list(entries_collection.find(query).sort("created_at", -1))
            
            # Decrypt and enrich entries
            normalized_query = normalize_search_text(search_query) if search_query else ""
            
            for raw_entry in raw_entries:
                entry = decrypt_entry(raw_entry)
                if entry:
                    # Filter if search query exists
                    if normalized_query:
                        searchable_text = " ".join([
                            entry.get("full_name") or "",
                            entry.get("phone") or "",
                            entry.get("brand_model") or "",
                            entry.get("repair_ticket_no") or ""
                        ])
                        if normalized_query not in normalize_search_text(searchable_text):
                            continue

                    entry["status_title"] = STATUS_TITLE_MAP.get(entry.get("status_code"), "-")
                    entries.append(entry)

        except ValueError:
            flash("Geçersiz tarih formatı.", "error")

    return render_template(
        "malzeme_eskisi.html",
        entries=entries,
        start_date=start_date_str,
        end_date=end_date_str
    )


@app.route("/malzeme-eskisi-yazdir/<entry_id>")
@login_required
def malzeme_eskisi_yazdir(entry_id):
    if not malzeme_etiket_bas:
        flash("Yazdırma modülü yüklenemedi.", "error")
        return redirect(request.referrer or url_for("malzeme_eskisi"))

    entry = entries_collection.find_one({"_id": ObjectId(entry_id)})
    if not entry:
        flash("Kayıt bulunamadı.", "error")
        return redirect(request.referrer or url_for("malzeme_eskisi"))

    entry = decrypt_entry(entry)
    
    created_at = entry.get("created_at")
    date_str = created_at.strftime("%d.%m.%Y") if created_at else datetime.now().strftime("%d.%m.%Y")
    
    veri = {
        "date": date_str,
        "name": entry.get("full_name", ""),
        "ticket_no": entry.get("repair_ticket_no", "")
    }
    
    success, message = malzeme_etiket_bas(veri)
    if success:
        flash(message, "success")
    else:
        flash(message, "error")
        
    return redirect(request.referrer or url_for("malzeme_eskisi"))


@app.route("/api/system-status")
def system_status_api():
    # CPU Load (1 min avg)
    try:
        load1, load5, load15 = os.getloadavg()
        # Normalize by CPU count (approximate)
        cpu_count = os.cpu_count() or 1
        # Load avg can be higher than 1 per core, but for percentage we cap at 100
        # A load of 1.0 on 1 core means 100% utilization.
        cpu_percent = min(100, (load1 / cpu_count) * 100)
    except:
        cpu_percent = 0

    # Memory
    try:
        with open('/proc/meminfo', 'r') as f:
            meminfo = f.read()
        
        mem_total = 0
        mem_available = 0
        
        for line in meminfo.splitlines():
            if 'MemTotal' in line:
                mem_total = int(line.split()[1])
            elif 'MemAvailable' in line:
                mem_available = int(line.split()[1])
        
        if mem_total > 0:
            mem_percent = ((mem_total - mem_available) / mem_total) * 100
        else:
            mem_percent = 0
    except:
        mem_percent = 0

    # Temperature
    try:
        with open('/sys/class/thermal/thermal_zone0/temp', 'r') as f:
            temp_str = f.read().strip()
        temp_c = int(temp_str) / 1000.0
    except:
        temp_c = 0

    return jsonify({
        "cpu": round(cpu_percent, 1),
        "memory": round(mem_percent, 1),
        "load_avg": round(load1, 2),
        "temp": round(temp_c, 1)
    })


if __name__ == '__main__':
    app.run(debug=True)
INSTALLATION_STATUSES = [
    "Kuruldu - Sehpa",
    "Kuruldu - Duvar",
    "Kuruldu - Duvar (Kendi Apt)",
    "Kurulmadı",
]

# Philips Montaj Servisi için hedef resim boyutu
PHILIPS_IMAGE_TARGET_BYTES = 512000
