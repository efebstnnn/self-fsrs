# Offline Flashcards MVP

Tek kullanıcılı, self-hosted ve offline-first bir flashcard uygulaması. iPhone Safari'de Ana Ekrana Ekle ile PWA olarak çalışır. Kartlar ve henüz sunucuya ulaşmamış değerlendirmeler cihazdaki IndexedDB'de saklanır; bağlantı geri geldiğinde güvenli biçimde eşitlenir.

> Bu ilk sürüm gerçek FSRS değildir. Anki'ye benzeyen, açık ve deterministik bir geçici aralıklı tekrar mantığı kullanır. Hem tarayıcıda hem API'de aynı kurallar çalıştığından offline değerlendirme tutarlıdır. Gerçek FSRS'ye geçmek için tek değişim noktası `backend/app/scheduler.py` ve `frontend/src/scheduler.ts` dosyalarıdır.

## Dil öğrenimi kartları ve tema

- Çince, Japonca, Korece ve diğer diller için kart türü seçimi
- Çince için Hanzi + Pinyin + Türkçe anlam akışı; diğer dillerde aynı alan okunuş/not olarak kullanılabilir
- İsteğe bağlı ters kart: örneğin `你好 → Merhaba` ile birlikte `Merhaba → 你好`
- CJK yazı sistemleri için daha büyük ve uygun yazı tipi yığını
- Başlıktaki güneş/ay düğmesiyle açık-koyu tema; tercih cihazda hatırlanır

Bu sürüm, mevcut SQLite veritabanlarını başlangıçta otomatik olarak günceller. Sunucuda güncel kodu aldıktan sonra `docker compose up --build -d` çalıştırmanız yeterlidir; kartlar korunur.

## İçindekiler

- `backend/` — FastAPI + SQLAlchemy + kalıcı SQLite veritabanı
- `frontend/` — React/Vite PWA, IndexedDB ve offline değişiklik kuyruğu
- `docker-compose.yml` — uygulamayı tek yerel portta çalıştırır

## Çalıştırma

Sunucuda Docker ve Docker Compose kurulu olmalı.

```bash
git clone <bu-deponun-adresi> flashcards-mvp
cd flashcards-mvp
cp .env.example .env
docker compose up --build -d
```

Windows PowerShell'de `cp` yerine aşağıdakini kullanın:

```powershell
Copy-Item .env.example .env
docker compose up --build -d
```

`.env` içindeki `APP_TOKEN` değerini uzun ve rastgele bir anahtarla değiştirin. Bu, bu ilk sürümdeki tek kullanıcı girişidir; PWA ilk açılışta sizden bu anahtarı bir kez ister. Uygulama varsayılan olarak yalnızca sunucunun kendi üzerinde `http://127.0.0.1:8080` adresini dinler. Bu kasıtlıdır: uygulamayı doğrudan internete veya yerel ağa açmaz. İlk deneme için sunucuda tarayıcıyla bu adresi açabilirsiniz.

Kapatmak veya günlükleri incelemek için:

```bash
docker compose logs -f
docker compose down
```

Veritabanı `flashcards-data` adlı Docker volume'ünde kalır; `docker compose down` verileri silmez. `docker compose down -v` ise volume'ü ve kartları siler, bu nedenle kullanmayın.

## Tailscale ile güvenli erişim

1. Sunucuya ve iPhone'a aynı tailnet hesabıyla Tailscale'i kurup giriş yapın.
2. Sunucuda uygulamayı yukarıdaki Docker komutuyla başlatın.
3. Sunucuda aşağıdaki komutu çalıştırın:

   ```bash
   tailscale serve 8080
   ```

   Komut gerekirse HTTPS'i etkinleştirmeniz için bir bağlantı gösterir. Tamamlayın. `tailscale serve status` komutu uygulamanın özel HTTPS adresini gösterir; biçimi genellikle `https://makine-adı.tailnet-adı.ts.net` olur.
4. iPhone'da Tailscale bağlantısı açıkken bu HTTPS adresini Safari'de açın.
5. Safari'de Paylaş → **Ana Ekrana Ekle** seçin. Uygulama bağımsız bir pencere gibi açılır.

`tailscale serve` servisi sadece tailnet içinden paylaşır ve HTTPS sertifikasını yönetir. **`tailscale funnel` kullanmayın** ve yönlendiricide port açmayın; bu proje tek kullanıcı için basit bir anahtar girişi içerir, asıl erişim katmanı yine Tailscale'dir. Tailscale Serve'ın tailnet-içi proxy ve otomatik HTTPS davranışı resmi dokümantasyonda açıklanır: [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve), [CLI başvurusu](https://tailscale.com/docs/reference/tailscale-cli/serve).

## Offline kullanım nasıl çalışır?

1. Uygulamayı iPhone'da **en az bir kez çevrimiçiyken** açın. Kartlar ve uygulama kabuğu cihaza iner.
2. Uçak modunda da kart çalışabilir, kart ekleyebilir ve Again / Hard / Good / Easy ile değerlendirme yapabilirsiniz.
3. Yeni kartlar ve review olayları IndexedDB kuyruğunda bekler.
4. Tailscale ve internet bağlantısı geldiğinde uygulama otomatik eşitler; ana sayfadaki **Şimdi eşitle** düğmesi manuel olarak da kullanılabilir.

Offline veri her tarayıcı/PWA kurulumu için ayrıdır. iOS cihazlar uzun süreli depolamayı düşük boş alan durumunda silebildiğinden, önemli bir çalışma döneminden sonra çevrimiçiyken eşitlemek iyi fikirdir.

## Geliştirme ortamı

İki ayrı terminalde:

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Windows PowerShell etkinleştirme satırı:

```powershell
.\.venv\Scripts\Activate.ps1
```

Ardından frontend için:

```bash
cd frontend
corepack enable
pnpm install
pnpm dev
```

Vite geliştirme sunucusu `/api` çağrılarını otomatik olarak FastAPI'ye yönlendirir. Tarayıcıda gösterilen yerel adresi açın.

## API ve senkronizasyon modeli

| Uç nokta | İşlev |
| --- | --- |
| `GET /health` | Çalışma kontrolü |
| `GET /api/bootstrap` | Tüm deste/kart görüntüsü |
| `GET /api/due` | Sunucudaki vadesi gelmiş kartlar |
| `POST /api/decks` | Tek deste ekleme |
| `POST /api/cards` | Tek kart ekleme |
| `POST /api/sync` | Offline kuyruğunu uygular, kanonik görüntüyü döndürür |

İstemci deste, kart ve review olaylarını UUID ile üretir. Sunucu aynı olay kimliğini ikinci kez gördüğünde tekrar uygulamaz; ağ kopması sırasında tekrar deneme bir review'ın iki kez sayılmasına yol açmaz. Review olayları zaman sırasıyla uygulanır. Bu MVP tek kullanıcı/tek hesap amaçlıdır; aynı kartı iki cihazda bağlantısız halde aynı anda çalışmak desteklenir, ancak gelişmiş çok-cihaz çakışma çözümü henüz yoktur.

## Sıradaki mantıklı geliştirmeler

1. Gerçek FSRS parametreleri ve kart başına FSRS durumu
2. Kart/deste düzenleme ve silme için tombstone tabanlı senkronizasyon
3. `.csv` ve `.apkg` içe aktarma
4. Görsel, ses, Markdown/LaTex kart desteği
5. Giriş/çoklu kullanıcı gerekiyorsa Tailscale kimlik başlıkları veya uygulama içi kimlik doğrulama
