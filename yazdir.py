import os
import subprocess
import tempfile
from weasyprint import HTML
from datetime import datetime

# --- YAZICI AYARLARI ---
PRINTER_NAME = "ARGOX_OS-214_plus_PPLA_203dpi" 
LP_COMMAND = "/usr/bin/lp"

def barkod_bas(veri):
    """
    Argox OS-214 Plus için optimize edilmiş baskı fonksiyonu.
    - İsim boyutu: 6pt (1 punta küçültüldü)
    - Çift kağıt sorunu için sayfa boyutu 37mm olarak sabitlendi.
    """
    
    html_content = f"""
    <!DOCTYPE html>
    <html lang="tr">
    <head>
        <meta charset="UTF-8">
        <style>
            /* TAŞMAYI ÖNLEMEK İÇİN SAYFAYI KISA TUTUYORUZ */
            @page {{
                size: 58mm 37mm; 
                margin: 0;
            }}
            * {{
                margin: 0;
                padding: 0;
                box-sizing: border-box;
                -webkit-print-color-adjust: exact;
            }}
            html, body {{
                width: 58mm;
                height: 37mm;
                background: white;
                overflow: hidden;
                display: flex;
                justify-content: center;
                align-items: center;
            }}
            /* İÇERİK KUTUSU (GÜVENLİ ALAN) */
            .container {{
                border: 0.5mm solid #000;
                border-radius: 3mm; 
                width: 54mm; 
                height: 34mm; 
                display: flex;
                flex-direction: column;
                padding: 1.5mm;
                page-break-inside: avoid;
            }}
            .header {{
                display: flex;
                align-items: center;
                justify-content: space-between;
                border-bottom: 0.3mm solid #000;
                padding-bottom: 0.5mm;
                margin-bottom: 0.5mm;
            }}
            .logo {{ width: 6.5mm; height: 6.5mm; }}
            .header-date {{ font-size: 7pt; font-weight: bold; }}

            /* İSİM 1 PUNTA KÜÇÜLTÜLDÜ (7pt -> 6pt) */
            .musteri-adi {{
                font-size: 6pt;
                font-weight: bold;
                text-align: center;
                margin-bottom: 0.5mm;
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }}
            .detay-satir {{
                font-size: 7.5pt;
                font-weight: bold;
                text-align: center;
                margin-bottom: 0.5mm;
            }}
            .cihaz-bandi {{
                background: #000;
                color: #fff;
                font-size: 7.5pt;
                padding: 0.4mm 1mm;
                font-weight: bold;
                margin-bottom: 0.5mm;
                border-radius: 1mm;
                text-align: center;
                white-space: nowrap;
                overflow: hidden;
            }}
            .ariza-kutusu {{
                border: 0.2mm solid #000;
                border-radius: 1mm;
                flex-grow: 1;
                padding: 0.5mm;
                font-size: 6.5pt;
                line-height: 1.1;
                overflow: hidden;
            }}
            .etiket {{ font-weight: bold; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <img src="https://i.hizliresim.com/mmbx8ym.png" class="logo" loading="lazy">
                <div class="header-date">{veri['tarih']}</div>
            </div>
            <div class="musteri-adi">{veri['ad'].upper()}</div>
            <div class="detay-satir">Tel: {veri['tel']}</div>
            <div class="cihaz-bandi">{veri['cihaz'].upper()}</div>
            <div class="ariza-kutusu">
                <span class="etiket">ARIZA:</span> {veri['ariza']}
            </div>
        </div>
    </body>
    </html>
    """

    def _print_task():
        try:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp_path = tmp.name

            # PDF oluşturma
            HTML(string=html_content).write_pdf(tmp_path)

            # ARGOX İÇİN TEK SAYFAYA ZORLAYAN KOMUTLAR
            subprocess.run([
                LP_COMMAND, 
                "-d", PRINTER_NAME, 
                "-o", "media=Custom.58x40mm", 
                "-o", "page-ranges=1",     # Sadece ilk sayfayı bas (Boş fişi engeller)
                "-o", "page-bottom=0",
                "-o", "page-top=0",
                "-o", "fit-to-page",        # İçeriği kağıda uydur
                tmp_path
            ], check=True)
            
            print(f"Tek fiş (6pt İsim) basıldı: {veri['ad']}")
            
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
                
        except Exception as e:
            print(f"Hata oluştu: {e}")

    # Arka planda çalıştır (Non-blocking)
    import threading
    threading.Thread(target=_print_task).start()

# --- TEST ---
if __name__ == "__main__":
    test_data = {
        "ad": "Mahmut Gazihan Arslan",
        "tel": "0532 123 45 67",
        "tarih": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "cihaz": "Philips GC9682 Ütü",
        "ariza": "Cihaz su akıtıyor, buhar basıncı düşük. Bakım yapılacak."
    }
    barkod_bas(test_data)