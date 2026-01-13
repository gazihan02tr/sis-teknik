import os
import subprocess
import tempfile
from datetime import datetime

# --- YAZICI AYARLARI ---
def get_printer_name():
    try:
        # Öncelik environment variable
        env_printer = os.environ.get("RECEIPT_PRINTER_NAME")
        if env_printer:
            return env_printer

        # Sistemdeki yazıcıları listele
        result = subprocess.run(['lpstat', '-e'], capture_output=True, text=True)
        printers = result.stdout.splitlines()
        
        # Argox adını içeren ilk yazıcıyı bul
        for printer in printers:
            if "argox" in printer.lower() or "os-214" in printer.lower():
                print(f"Malzeme eskisi için yazıcı bulundu: {printer}")
                return printer
        
        # Eğer bulunamazsa listedeki ilk yazıcıyı al (Fallback)
        if printers:
             return printers[0]

        return "ARGOX_OS-214_plus_PPLA_203dpi"
    except Exception as e:
        print(f"Yazıcı tespiti hatası: {e}")
        return "ARGOX_OS-214_plus_PPLA_203dpi"

PRINTER_NAME = get_printer_name()
LP_COMMAND = "/usr/bin/lp"

def etiket_bas(veri):
    """
    Malzeme eskisi için düz metin (Raw Text) etiket basma fonksiyonu.
    WeasyPrint yerine direkt LP komutu ile metin gönderir.
    """
    
    text_content = f"""
PHILIPS SERVIS
Tarih: {veri.get('date', '')}
------------------------------
Musteri: {veri.get('name', '')}
Fis No: {veri.get('ticket_no', '')}
------------------------------
"""

    try:
        with tempfile.NamedTemporaryFile(suffix=".txt", mode='w', delete=False, encoding='utf-8') as tmp:
            tmp.write(text_content)
            tmp_path = tmp.name

        subprocess.run([LP_COMMAND, "-d", PRINTER_NAME, tmp_path], check=True)
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return True, "Yazdırma başarılı."
    except Exception as e:
        return False, f"Yazdırma hatası: {str(e)}"
