from playwright.sync_api import sync_playwright, Page, TimeoutError as PlaywrightTimeout
from typing import Dict, Any, List
import time

class ExecutionEngine:
    def __init__(self, headless: bool = False):
        self.headless = headless
        self.browser = None
        self.page = None
        self.playwright = None

    def start(self):
        """Tarayıcıyı başlatır."""
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=self.headless)
        self.context = self.browser.new_context()
        self.page = self.context.new_page()

    def stop(self):
        """Tarayıcıyı kapatır."""
        if self.browser:
            self.browser.close()
        if self.playwright:
            self.playwright.stop()

    def login(self, url: str, credentials: Dict[str, str]):
        """Giriş yapma simülasyonu."""
        print(f"🌍 {url} adresine gidiliyor...")
        try:
            self.page.goto(url)
            # Selector'lar projeye göre değişir, örnek olarak:
            # self.page.fill("#username", credentials.get("username"))
            # self.page.fill("#password", credentials.get("password"))
            # self.page.click("#login-btn")
            # self.page.wait_for_load_state("networkidle")
            print("🔓 Giriş işlemi simüle edildi (Kodları düzenleyiniz).")
        except Exception as e:
            print(f"❌ Giriş hatası: {e}")

    def execute_steps(self, steps: List[Dict[str, Any]], data: Dict[str, Any]):
        """Verilen adım listesini çalıştırır."""
        for step in steps:
            action = step.get("action")
            selector = step.get("selector")
            
            try:
                # Dinamik Input Yönetimi: 'value_key' varsa data'dan al, yoksa 'value' kullan
                value_to_fill = None
                if "value_key" in step:
                    value_to_fill = data.get(step["value_key"])
                elif "value" in step:
                    value_to_fill = step["value"]

                if action == "fill":
                    print(f"✍️  Dolduruluyor: {selector} -> {value_to_fill}")
                    self.page.wait_for_selector(selector, state="visible", timeout=5000)
                    self.page.fill(selector, str(value_to_fill))

                elif action == "click":
                    print(f"🖱️  Tıklanıyor: {selector}")
                    self.page.wait_for_selector(selector, state="visible", timeout=5000)
                    self.page.click(selector)

                elif action == "select_option":
                    print(f"🔽 Seçiliyor: {selector} -> {value_to_fill}")
                    self.page.select_option(selector, str(value_to_fill))

                elif action == "wait":
                    sleep_time = int(step.get("duration", 1000))
                    self.page.wait_for_timeout(sleep_time)

                # Hata Yönetimi: Eleman bulunamazsa
            except PlaywrightTimeout:
                print(f"⚠️  HATA: '{selector}' elementi bulunamadı veya süre aşımı oldu.")
                # Burada retry (yeniden deneme) mekanizması veya ekran görüntüsü alma eklenebilir
                self.page.screenshot(path=f"error_{int(time.time())}.png")
                raise
            except Exception as e:
                print(f"❌ Beklenmeyen Hata: {e}")
                raise
