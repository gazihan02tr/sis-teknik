# Cline + Qwen3:14b Kurulum Kılavuzu

## Kurulum Durumu
✅ **Qwen3:14b** modeli başarıyla kuruldu ve çalışıyor
✅ **Ollama** servisi aktif (Port: 11434)
✅ **VS Code ayarları** yapılandırıldı

## Qwen3 Model Bilgileri
- **Model**: qwen3:14b
- **Boyut**: 9.3 GB (disk), ~10 GB (RAM)
- **Context**: 4096 token
- **Özellikler**: Kod yazma, reasoning, agentic görevler
- **Dil**: Türkçe + İngilizce destekli

## Cline Konfigürasyonu

### 1. VS Code Ayarları
Dosya: `.vscode/settings.json`

```json
{
  "cline.apiProvider": "ollama",
  "cline.ollamaModelId": "qwen3:14b",
  "cline.ollamaApiUrl": "http://localhost:11434"
}
```

### 2. Cline Extension Ayarları
VS Code'da Cline eklentisini açın ve:
1. **API Provider**: Ollama seçin
2. **Model**: qwen3:14b
3. **API URL**: http://localhost:11434

### 3. Manuel Test
Terminal'den test:
```bash
# Model çalışıyor mu kontrol et
ollama list

# Model test et
ollama run qwen3:14b

# API test et
curl -X POST http://localhost:11434/api/generate -d '{
  "model": "qwen3:14b",
  "prompt": "Merhaba, basit bir Python fonksiyonu yaz"
}'
```

## Kullanım Örnekleri

### Cline ile Kod Yazma
1. VS Code'da Cline panelini açın (Ctrl+Shift+P → "Cline: Open Chat")
2. Türkçe veya İngilizce komut verin:
   - "Flask route ekle"
   - "MongoDB sorgusu yaz"
   - "Bu kodu refactor et"

### API ile Direkt Kullanım
```python
import requests

def ollama_generate(prompt):
    response = requests.post(
        'http://localhost:11434/api/generate',
        json={
            'model': 'qwen3:14b',
            'prompt': prompt,
            'stream': False
        }
    )
    return response.json()['response']

# Kullanım
code = ollama_generate("Python'da dosya okuma fonksiyonu yaz")
print(code)
```

### Chat API
```python
import requests

def ollama_chat(messages):
    response = requests.post(
        'http://localhost:11434/api/chat',
        json={
            'model': 'qwen3:14b',
            'messages': messages,
            'stream': False
        }
    )
    return response.json()['message']['content']

# Kullanım
messages = [
    {'role': 'user', 'content': 'Flask Blueprint örneği ver'}
]
response = ollama_chat(messages)
print(response)
```

## Proje Özellikleri (sis-teknik.com.tr)
- **Backend**: Flask (Python)
- **Database**: MongoDB
- **Frontend**: Jinja2 Templates
- **Session**: Flask-Session (Redis)
- **Cache**: Flask-Caching

## Ollama Komutları

```bash
# Yüklü modelleri listele
ollama list

# Model çalıştır (interactive)
ollama run qwen3:14b

# Model bilgisi
ollama show qwen3:14b

# Modeli sil
ollama rm qwen3:14b

# Servisi yeniden başlat
sudo systemctl restart ollama
```

## Sorun Giderme

### Model yavaş çalışıyor
```bash
# RAM kullanımını kontrol et
free -h

# Ollama loglarını kontrol et
journalctl -u ollama -f
```

### Cline bağlanamıyor
1. Ollama servisinin çalıştığından emin olun:
   ```bash
   curl http://localhost:11434/api/tags
   ```

2. VS Code'u yeniden başlatın

3. Cline ayarlarından API URL'i kontrol edin

### Model değiştirme
```bash
# Başka bir model yükle
ollama pull qwen3:8b

# VS Code settings.json'da değiştir
"cline.ollamaModelId": "qwen3:8b"
```

## Kaynaklar
- [Ollama Dokümantasyonu](https://github.com/ollama/ollama)
- [Qwen3 Model](https://ollama.com/library/qwen3)
- [Cline Extension](https://marketplace.visualstudio.com/items?itemName=saoudrizwan.claude-dev)
- [Ollama API](https://github.com/ollama/ollama/blob/main/docs/api.md)

## API Endpoint'leri

| Endpoint | Method | Açıklama |
|----------|--------|----------|
| `/api/generate` | POST | Tek seferlik text generation |
| `/api/chat` | POST | Chat conversation |
| `/api/tags` | GET | Yüklü modelleri listele |
| `/api/show` | POST | Model detayları |
| `/api/pull` | POST | Model indir |
| `/api/delete` | DELETE | Model sil |

## Sistem Gereksinimleri
- ✅ RAM: 9-11 GB (qwen3:14b için)
- ✅ Disk: 10 GB boş alan
- ✅ CPU: Modern multi-core işlemci
- ⚠️ GPU: Opsiyonel (CPU ile çalışıyor)

---
**Son Güncelleme**: 2026-01-21
**Durum**: ✅ Aktif ve Çalışıyor
