import time
from typing import Dict, Any, List

# Modüllerimizi içe aktarıyoruz
from .rule_manager import RuleManager
from .engine import ExecutionEngine

class PhilipsAgent:
    def __init__(self, rules_path: str, headless: bool = False):
        self.rule_manager = RuleManager(rules_path)
        self.engine = ExecutionEngine(headless=headless)

    def run(self, input_data: Dict[str, Any]):
        """
        Ana akış:
        1. İşlem tipini belirle.
        2. Kural var mı kontrol et.
        3. Yoksa insana sor (Human-in-the-loop).
        4. Varsa çalıştır.
        """
        operation_type = input_data.get("operation_type")
        if not operation_type:
            print("❌ Hata: 'operation_type' belirtilmemiş.")
            return

        print(f"🤖 Ajan Başlatıldı. Talep Edilen İşlem: {operation_type}")

        # 1. Hafızayı Kontrol Et
        steps = self.rule_manager.get_recipe(operation_type)

        # 2. Karar Mekanizması
        if not steps:
            print(f"❓ Bilinmeyen işlem tipi: '{operation_type}'")
            steps = self._ask_human_for_instructions(operation_type)
            if steps:
                # Yeni bilgiyi kaydet
                self.rule_manager.learn_new_rule(operation_type, steps, description=f"Öğretilen: {operation_type}")
            else:
                print("⛔ İşlem iptal edildi, talimat alınamadı.")
                return

        # 3. Yürütme (Execution)
        try:
            self.engine.start()
            # Örnek login (Bunu configure edilebilir yapabilirsiniz)
            # self.engine.login("https://philips-portal-url.com", {"user": "admin", "pass": "123"})
            
            self.engine.execute_steps(steps, input_data)
            print("✅ İşlem başarıyla tamamlandı.")
        except Exception as e:
            print(f"🔥 Kritik Hata: {e}")
        finally:
            self.engine.stop()

    def _ask_human_for_instructions(self, operation_type: str) -> List[Dict[str, Any]]:
        """
        Simüle edilmiş 'Human-in-the-loop'.
        Gerçek hayatta burası bir CLI input, Slack, Web arayüzü
        veya bekleme moduna geçip veritabanını dinleyen bir döngü olabilir.
        """
        print("\n--- 🧠 İNSAN DESTEĞİ GEREKİYOR ---")
        print(f"Ajan '{operation_type}' işlemini nasıl yapacağını bilmiyor.")
        print("Lütfen adımları tanımlayın (Örnek JSON formatında giriş bekleniyor...)")
        
        # Basitlik için burada örnek bir input simülasyonu veya CLI input alabiliriz.
        # Kullanıcıdan CLI üzerinden JSON string almayı deneyelim.
        
        try:
            print(">> Adımları JSON formatında girin (veya iptal için boş geçin):")
            # Örnek: [{"action": "fill", "selector": "#tckn", "value_key": "customer_id"}, ...]
            user_input = input("JSON Steps: ")
            
            if not user_input.strip():
                return []
            
            import json
            steps = json.loads(user_input)
            return steps
        except Exception as e:
            print(f"Giriş hatası: {e}")
            return []
