from src.agent import PhilipsAgent
import os

# Proje kök dizinindeki data klasörüne erişim
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RULES_FILE = os.path.join(BASE_DIR, "data", "rules.json")

def main():
    # Örnek Gelen Veri (Bu API'den veya bir Excel'den gelebilir)
    sample_ticket = {
        "operation_type": "PANEL_DEGISIMI",
        "customer_id": "12345678901",
        "serial_no": "SN2024PhilipsTV001",
        "fault_desc": "Ekranda çizgiler var"
    }

    # Ajanı başlat
    # headless=False diyerek tarayıcıyı görerek test edebilirsiniz (Sunucuda iseniz True yapın).
    agent = PhilipsAgent(rules_path=RULES_FILE, headless=True)
    
    agent.run(sample_ticket)

if __name__ == "__main__":
    main()
