# Quiet Flashcards

Kendi sunucunda çalışan, Anki-esintili, offline-first bir öğrenme uygulaması. iPhone Safari’de **Ana Ekrana Ekle** ile PWA olarak kurulur; kartlar, bugünkü medya dosyaları ve çevrimdışı review kuyruğu cihazda saklanır.

Bu sürüm şunları içerir:

- Postgres tabanlı, davetli çoklu kullanıcı hesabı ve ilk yönetici hesabı
- FSRS 6 ile Again / Hard / Good / Easy zamanlaması; cihaz çevrimdışıyken de çalışır
- Sade açık/koyu tema, mobil alt gezinme, CJK yazı tipi desteği
- Sessiz Yol: son 28 gün, aktif gün, güncel/en uzun seri ve sakin kilometre taşları
- Kart/deste düzenleme ve tombstone tabanlı silme-eşitleme
- Güvenli Markdown, GFM, KaTeX, görsel ve ses kartları
- CSV ve temel Anki `.apkg` aktarımı; destekli medya dosyaları da taşınır
- PDF yükleme → metin çıkarma → gerekirse Türkçe/İngilizce/Çince/Japonca/Korece OCR → kart önerisi → kullanıcı onayı
- Kişisel FSRS optimizasyon işi (400 review + 50 karttan sonra)

## Hızlı kurulum (Linux sunucu)

1. Depoyu sunucuya alın ve ayar dosyasını oluşturun.

   ```bash
   git clone <repo-adresin> self-fsrs
   cd self-fsrs
   cp .env.example .env
   ```

2. `.env` içindeki aşağıdaki değerleri değiştirin. Parolaları gerçek, uzun değerler yapın.

   ```dotenv
   HOST_PORT=8081
   POSTGRES_PASSWORD=uzun-veritabani-parolasi
   AUTH_SECRET=uzun-rastgele-oturum-anahtari
   INITIAL_ADMIN_EMAIL=sen@example.com
   INITIAL_ADMIN_PASSWORD=ilk-giris-parolan
   DEFAULT_TIMEZONE=Europe/Istanbul
   ```

   Rastgele güvenli değer üretmek için:

   ```bash
   openssl rand -hex 32
   ```

3. Uygulamayı başlatın.

   ```bash
   docker compose up --build -d
   docker compose ps
   ```

4. Aynı sunucuda kontrol edin.

   ```bash
   curl http://127.0.0.1:8081/health
   ```

   `{"status":"ok"}` görülmelidir. Yerel ağdan doğrudan erişim yoktur; port bilerek yalnızca `127.0.0.1` adresine bağlanır.

İlk girişte `.env` içindeki `INITIAL_ADMIN_EMAIL` ve `INITIAL_ADMIN_PASSWORD` kullanılır. Açık kayıt yoktur.

## Tailscale ve iPhone

Sunucuda Tailscale oturumu açıkken:

```bash
tailscale serve 8081
tailscale serve status
```

`status` çıktısındaki `https://makine.tailnet.ts.net` adresini iPhone’da, Tailscale bağlantısı açıkken Safari’de açın. Safari Paylaş menüsünden **Ana Ekrana Ekle** seçin.

Tailscale HTTPS ile kullanırken `.env` içinde aşağıdaki ayarı yapıp uygulamayı yeniden başlatmanız önerilir:

```dotenv
SESSION_COOKIE_SECURE=true
```

```bash
docker compose up -d
```

Bu ayar etkinse yalnızca HTTPS adresinden giriş yapılır. Yerel `http://127.0.0.1` denemesi yapmanız gerekirse geçici olarak `false` bırakın. `tailscale funnel` ve router port yönlendirmesi gerekmez.

## Çevrimdışı kullanım

Tailscale ilk eşitleme için internet ister; ancak bu, uygulamanın uçak modunda kullanılamayacağı anlamına gelmez:

1. Uygulamayı en az bir kez çevrimiçiyken açın ve eşitleyin.
2. Bugünün kartları ile onlarda kullanılan görsel/ses dosyaları PWA’nın IndexedDB alanında tutulur.
3. İnternet/Tailscale kapalıyken kart çalışabilir, kart ekleyebilir, düzenleyebilir ve değerlendirme yapabilirsiniz.
4. Bağlantı geri gelince değişmez review olayları ve diğer yerel değişiklikler otomatik eşitlenir. Ana sayfadaki “şimdi eşitle” de kullanılabilir.

Bir PDF’nin kaynak sayfaları topluca telefona indirilmez. Uçak modunda onaylanmış kartlar çalışır; “Kaynağı gör” bağlantısı için tekrar bağlantı gerekir.

## Eski SQLite sürümünden PostgreSQL’e geçiş

Bu sürüm PostgreSQL kullanır. Eski `flashcards-data` Docker volume’ü yeni compose dosyasında **salt-okunur** `/legacy` olarak bağlanır; silinmez.

Önce isteğe bağlı yedek alın. Aşağıdaki komutta `self-fsrs_flashcards-data` yerine `docker volume ls` çıktısındaki eski volume adını yazın.

```bash
docker run --rm \
  -v self-fsrs_flashcards-data:/source:ro \
  -v "$PWD":/backup \
  alpine cp /source/flashcards.db /backup/flashcards-pre-postgres-backup.db
```

Yeni uygulama çalıştıktan sonra geçişi yalnızca bir kez çalıştırın:

```bash
docker compose exec api python -m app.migrate_sqlite /legacy/flashcards.db
```

Araç eski kart/deste/review verisini ilk yönetici hesabına kopyalar; kaynak SQLite dosyasını değiştirmez. İşlemden sonra web sayfasından giriş yapıp veri sayısını kontrol edin. `docker compose down -v` kullanmayın: bu Postgres ve medya volume’lerini siler.

## Kullanıcı daveti

İlk hesap yöneticidir. Yönetici, sunucu API’si üzerinden davet oluşturabilir; davetli yalnızca kendi verisini görür.

```bash
curl -X POST https://makine.tailnet.ts.net/api/admin/invitations \
  -H 'Content-Type: application/json' \
  -b 'flashcards_session=<tarayicidaki-oturum-cerezi>' \
  -d '{"email":"arkadas@example.com"}'
```

Yanıttaki davet belirtecini yalnızca ilgili kişiye güvenli yoldan gönderin. Yönetici aynı işlemi Profil ekranındaki **Davetiye oluştur** alanından yapabilir; davetli de giriş ekranındaki **Davetin mi var? Hesap oluştur** ile hesabını açar.

## Kart, medya ve içe aktarma

- Kartlarda Markdown, tablolar ve `$LaTeX$` kullanılabilir. Ham HTML ve JavaScript çalıştırılmaz.
- Kart eklerken görsel veya ses dosyası iliştirilebilir. Kabul edilen türler JPEG, PNG, WebP, GIF, MP3, M4A, OGG ve WAV; tek medya dosyası en çok 20 MB’dır.
- CSV aktarma UTF-8 metni ve ayırıcıları önizler.
- `.apkg` temel/ters temel kartları, deste adlarını ve destekli medyayı aktarır. Cloze/özel şablonlar güvenli olarak atlanır ve aynı paket ikinci kez işlenmez.
- ZIP yol geçişi, ZIP bomb, boyut ve desteklenmeyen medya kontrolleri uygulanır.

## PDF’den deste oluşturma

İçe aktar ekranından yalnızca kendi dosyanızı yükleyin. Sunucu URL indirerek internette gezinmez.

1. PDF; boyut (100 MB), sayfa sayısı (400), bütünlük ve şifreleme bakımından denetlenir.
2. Metinli sayfalardan metin alınır. Metni az sayfalar Poppler ile görsele dönüştürülür ve Tesseract OCR ile işlenir.
3. OCR dil paketi Türkçe, İngilizce, basitleştirilmiş Çince, Japonca ve Koreceyi kapsar.
4. Worker kaynak metninden tek kavramlı kart önerileri üretir. Öneriler ön yüz, arka yüz, kaynak sayfa ve kısa kanıt metni taşır.
5. Kullanıcı kartları düzenler/siler, hedef desteyi seçer ve **Kartları desteye ekle** ile açıkça onaylar.

Varsayılan üretici OpenAI’dır. Anahtar yalnızca sunucudaki `.env` içinde kalır:

```dotenv
LLM_PROVIDER=openai
OPENAI_API_KEY=...
OPENAI_MODEL=gpt-4.1-mini
```

Anahtar yoksa güvenli, kaynak metne dayalı temel öneriler üretilir. Yerel alternatif için:

```dotenv
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://ollama:11434
OLLAMA_MODEL=qwen2.5:7b
```

Ollama kullanacaksanız worker’ın erişebildiği ayrı bir Ollama hizmeti gerekir. PDF’deki hassas içeriği OpenAI ile işlemek istemiyorsanız OpenAI anahtarını vermeyin veya yerel Ollama sağlayıcısını kullanın.

## Arka plan işleri ve günlükler

PDF ve FSRS optimizasyonu `worker` servisi tarafından yürütülür. Durumu görmek için:

```bash
docker compose logs -f worker
docker compose logs -f api
docker compose logs -f web
```

Yeniden derlemek için:

```bash
git pull
docker compose up --build -d
```

## Geliştirme ve doğrulama

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Başka terminalde:

```bash
cd frontend
corepack enable
pnpm install
pnpm run build
```

Önemli API grupları: oturum/davet, profil/aktivite, deste/kart/senkronizasyon, medya, CSV/APKG aktarma, PDF işleri, istatistikler ve FSRS optimizasyonudur. Review olayları değiştirilemez ve aynı olay kimliği tekrar geldiğinde ikinci kez uygulanmaz. Kart içeriği son-yazan-kazanır; silmeler tombstone ile eşitlenir.
