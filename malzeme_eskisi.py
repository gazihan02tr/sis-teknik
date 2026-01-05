import os
import subprocess
import tempfile
from weasyprint import HTML
from datetime import datetime

# --- YAZICI AYARLARI ---
PRINTER_NAME = os.environ.get("RECEIPT_PRINTER_NAME", "ARGOX_OS-214_plus_PPLA_203dpi")
LP_COMMAND = "/usr/bin/lp"

def etiket_bas(veri):
    """
    Malzeme eskisi için etiket basma fonksiyonu.
    """
    
    html_content = f"""
<!DOCTYPE html>
<html lang="tr">
<head>
    <meta charset="UTF-8">
    <title>Barkod Etiket Önizleme</title>
    <style>
        /* Argox OS-214 Plus Termal Yazıcı İçin Özel Sayfa Ayarı */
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
        body {{
            width: 58mm;
            height: 37mm;
            background: #f0f0f0; 
            display: flex;
            justify-content: center;
            align-items: center;
            font-family: Arial, sans-serif;
        }}
        /* Etiket Kağıdı */
        .etiket-kagit {{
            width: 58mm;
            height: 37mm;
            background: white;
            display: flex;
            justify-content: center;
            align-items: center;
            overflow: hidden;
        }}
        /* İÇERİK KUTUSU */
        .container {{
            border: 0.6mm solid #000;
            border-radius: 4mm; 
            width: 54mm; 
            height: 34mm; 
            display: flex;
            flex-direction: column;
            padding: 2.5mm;
            justify-content: space-around;
        }}
        .header {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            border-bottom: 0.4mm solid #000;
            padding-bottom: 1mm;
        }}
        .logo {{
            height: 6mm;
            width: auto;
            max-width: 25mm;
            object-fit: contain;
        }}
        .header-date {{ font-size: 8pt; font-weight: bold; }}

        /* MÜŞTERİ İSMİ */
        .musteri-adi {{
            font-size: 9pt;
            font-weight: bold;
            text-align: center;
            text-transform: uppercase;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }}

        /* TAMİR FİŞ NO BİLGİSİ */
        .fis-no-bandi {{
            background: #000;
            color: #fff;
            padding: 2.5mm 1mm;
            border-radius: 2mm;
            text-align: center;
            display: flex;
            flex-direction: column;
            gap: 2px;
        }}
        .fis-label {{
            font-size: 7pt;
            font-weight: normal;
            text-transform: uppercase;
            letter-spacing: 1px;
        }}
        .fis-deger {{
            /* 16 haneli numara için font 11pt olarak optimize edildi */
            font-size: 11pt; 
            font-weight: bold;
            letter-spacing: 0.5px;
        }}
    </style>
</head>
<body>
    <div class="etiket-kagit">
        <div class="container">
            <div class="header">
                <img src="https://1000logos.net/wp-content/uploads/2017/05/Phillips-Logo.jpg" class="logo" loading="lazy">
                <div class="header-date">{veri.get('date', '')}</div>
            </div>
            
            <div class="musteri-adi">{veri.get('name', '')}</div>
            
            <div class="fis-no-bandi">
                <span class="fis-label">TAMİR FİŞ NO</span>
                <span class="fis-deger">{veri.get('ticket_no', '')}</span>
            </div>
        </div>
    </div>
</body>
</html>
    """

    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as temp_pdf:
            HTML(string=html_content).write_pdf(temp_pdf.name)
            temp_pdf_path = temp_pdf.name

        subprocess.run([LP_COMMAND, "-d", PRINTER_NAME, temp_pdf_path], check=True)
        os.remove(temp_pdf_path)
        return True, "Yazdırma başarılı."
    except Exception as e:
        return False, f"Yazdırma hatası: {str(e)}"
