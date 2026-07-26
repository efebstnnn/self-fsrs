import {
  FormEvent,
  KeyboardEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";
import {
  acceptInvite,
  commitImport,
  commitPdfImport,
  createInvitation,
  createPdfImport,
  fetchAsset,
  fetchBootstrap,
  fetchStats,
  getPdfImport,
  login,
  logout,
  previewApkg,
  previewCsv,
  pushChanges,
  sourcePdfUrl,
  updateProfile,
  uploadAsset,
} from "./api";
import {
  loadAsset,
  loadLocal,
  queue as enqueue,
  queuedOperations,
  removeCardLocal,
  removeDeckLocal,
  removeOperations,
  replaceSnapshot,
  saveAsset,
  saveCard,
  saveCardAndQueue,
  saveDeckAndQueue,
} from "./db";
import { buildStudyQueue, previewIntervals, schedule } from "./scheduler";
import type {
  ActivityEvent,
  Card,
  CardLanguage,
  Deck,
  ImportPreview,
  QueuedOperation,
  Rating,
  ReviewEvent,
  Snapshot,
  Stats,
  UserProfile,
} from "./types";

type Screen = "home" | "study" | "add" | "import" | "stats" | "profile";
type Theme = "light" | "dark";

const ratings: Array<{ value: Rating; label: string; className: string }> = [
  { value: 1, label: "Again", className: "again" },
  { value: 2, label: "Hard", className: "hard" },
  { value: 3, label: "Good", className: "good" },
  { value: 4, label: "Easy", className: "easy" },
];
const languageOptions: Array<{ value: CardLanguage; label: string }> = [
  { value: "chinese", label: "Çince" },
  { value: "japanese", label: "Japonca" },
  { value: "korean", label: "Korece" },
  { value: "other", label: "Diğer" },
];

const makeId = () =>
  globalThis.crypto?.randomUUID?.() ??
  `${Date.now()}-${Math.random().toString(16).slice(2)}`;
const now = () => new Date().toISOString();
const localDay = () => new Intl.DateTimeFormat("en-CA").format(new Date());
const timezone = () =>
  Intl.DateTimeFormat().resolvedOptions().timeZone || "Europe/Istanbul";

function initialTheme(): Theme {
  const saved = localStorage.getItem("quiet-flashcards-theme");
  return saved === "dark" || saved === "light"
    ? saved
    : window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
}

function elapsed(start: string | null | undefined): string {
  if (!start) return "Bugün başladın";
  const days = Math.max(
    0,
    Math.floor((Date.now() - new Date(start).getTime()) / 86_400_000),
  );
  return days < 45
    ? `${days || 1} gündür Anki kullanıyorsun`
    : `${Math.floor(days / 30)} aydır Anki kullanıyorsun`;
}

function AssetImage({ src, alt }: { src?: string; alt?: string }) {
  const assetId = src?.replace("media://", "") ?? "";
  const [url, setUrl] = useState("");
  useEffect(() => {
    let alive = true;
    let objectUrl = "";
    async function load() {
      try {
        let item = await loadAsset(assetId);
        if (!item) {
          const asset = await fetchAsset(assetId);
          item = {
            id: assetId,
            blob: asset.blob,
            mime_type: asset.mime_type,
            cached_at: now(),
          };
          await saveAsset(item);
        }
        objectUrl = URL.createObjectURL(item.blob);
        if (alive) setUrl(objectUrl);
      } catch {
        if (alive) setUrl("");
      }
    }
    if (assetId) void load();
    return () => {
      alive = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [assetId]);
  return url ? (
    <img className="card-media" src={url} alt={alt || "Kart görseli"} />
  ) : (
    <span className="media-missing">Görsel çevrimdışıyken hazır değil</span>
  );
}

function AssetAudio({ assetId }: { assetId: string }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    let alive = true;
    let objectUrl = "";
    async function load() {
      try {
        let item = await loadAsset(assetId);
        if (!item) {
          const asset = await fetchAsset(assetId);
          item = {
            id: assetId,
            blob: asset.blob,
            mime_type: asset.mime_type,
            cached_at: now(),
          };
          await saveAsset(item);
        }
        objectUrl = URL.createObjectURL(item.blob);
        if (alive) setUrl(objectUrl);
      } catch {
        if (alive) setUrl("");
      }
    }
    void load();
    return () => {
      alive = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [assetId]);
  return url ? (
    <audio className="card-audio" controls preload="metadata" src={url} />
  ) : (
    <span className="media-missing">Ses çevrimdışıyken hazır değil</span>
  );
}

function RichText({ value }: { value: string }) {
  const pieces = value.split(/(\[sound:media:\/\/[^\]]+\])/g);
  return (
    <div className="rich-text">
      {pieces.map((piece, index) => {
        const match = piece.match(/^\[sound:media:\/\/([^\]]+)\]$/);
        if (match) return <AssetAudio key={index} assetId={match[1]} />;
        return (
          <ReactMarkdown
            key={index}
            remarkPlugins={[remarkGfm, remarkMath]}
            rehypePlugins={[rehypeKatex]}
            components={{
              img: ({ src, alt }) =>
                src?.startsWith("media://") ? (
                  <AssetImage src={src} alt={alt} />
                ) : (
                  <span className="media-missing">
                    Harici görsel engellendi
                  </span>
                ),
            }}
          >
            {piece}
          </ReactMarkdown>
        );
      })}
    </div>
  );
}

function QuietPath({ days }: { days: Stats["days"] }) {
  const map = new Map(days.map((day) => [day.local_day, day]));
  const route = Array.from({ length: 28 }, (_, index) => {
    const date = new Date();
    date.setDate(date.getDate() - (27 - index));
    const key = new Intl.DateTimeFormat("en-CA").format(date);
    return { key, activity: map.get(key) };
  });
  return (
    <div className="quiet-path" aria-label="Son 28 günlük Sessiz Yol">
      {route.map(({ key, activity }) => (
        <div
          key={key}
          className={`path-day ${activity?.completed ? "complete" : activity?.review_count ? "reviewed" : activity ? "opened" : ""}`}
          title={`${key}${activity ? ` · ${activity.review_count} tekrar` : ""}`}
        >
          <span>{new Date(`${key}T12:00:00`).getDate()}</span>
          {activity?.completed && <b>✓</b>}
        </div>
      ))}
    </div>
  );
}

function normaliseCandidate(item: Record<string, unknown>, index: number) {
  if (Array.isArray(item))
    return {
      front: String(item[0] ?? ""),
      back: String(item[1] ?? ""),
      state: "new",
      due_at: now(),
      source_page: null,
      source_excerpt: "",
      key: index,
    };
  return {
    front: String(item.front ?? ""),
    back: String(item.back ?? ""),
    deck: item.deck ? String(item.deck) : undefined,
    language: ["chinese", "japanese", "korean", "other"].includes(
      String(item.language),
    )
      ? String(item.language)
      : "other",
    pronunciation: String(item.pronunciation ?? ""),
    state: ["new", "learning", "review"].includes(String(item.state))
      ? String(item.state)
      : "new",
    due_at: String(item.due_at ?? now()),
    interval_days: Number(item.interval_days ?? 0),
    reps: Number(item.reps ?? 0),
    lapses: Number(item.lapses ?? 0),
    source_page: item.source_page ? Number(item.source_page) : null,
    source_excerpt: String(item.source_excerpt ?? ""),
    key: index,
  };
}

export default function App() {
  const [decks, setDecks] = useState<Deck[]>([]);
  const [cards, setCards] = useState<Card[]>([]);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [screen, setScreen] = useState<Screen>("home");
  const [loaded, setLoaded] = useState(false);
  const [needsLogin, setNeedsLogin] = useState(false);
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [online, setOnline] = useState(navigator.onLine);
  const [message, setMessage] = useState("Yerel veriler hazırlanıyor");
  const [error, setError] = useState("");
  const [showAnswer, setShowAnswer] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [inviteMode, setInviteMode] = useState(false);
  const [inviteCode, setInviteCode] = useState("");
  const [deckName, setDeckName] = useState("");
  const [cardDeckId, setCardDeckId] = useState("");
  const [front, setFront] = useState("");
  const [back, setBack] = useState("");
  const [editingCard, setEditingCard] = useState<Card | null>(null);
  const [language, setLanguage] = useState<CardLanguage>("chinese");
  const [pronunciation, setPronunciation] = useState("");
  const [importPreview, setImportPreview] = useState<ImportPreview | null>(
    null,
  );
  const [importCards, setImportCards] = useState<
    ReturnType<typeof normaliseCandidate>[]
  >([]);
  const [importDeck, setImportDeck] = useState("");
  const [importing, setImporting] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteToken, setInviteToken] = useState("");
  const syncInProgress = useRef(false);
  const syncRequested = useRef(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("quiet-flashcards-theme", theme);
  }, [theme]);
  const refreshLocal = useCallback(async () => {
    const local = await loadLocal();
    setDecks(
      local.decks.sort((a, b) => a.created_at.localeCompare(b.created_at)),
    );
    setCards(
      local.cards.sort((a, b) => a.created_at.localeCompare(b.created_at)),
    );
  }, []);

  const synchronise = useCallback(async () => {
    if (!navigator.onLine || !profile) {
      setMessage("Çevrimdışı · değişiklikler bu cihazda bekliyor");
      return;
    }
    if (syncInProgress.current) {
      syncRequested.current = true;
      return;
    }
    syncInProgress.current = true;
    try {
      const operations = await queuedOperations();
      setMessage("Eşitleniyor");
      const response = await pushChanges({
        decks: operations
          .filter((item) => item.kind === "deck")
          .map((item) => item.payload),
        cards: operations
          .filter((item) => item.kind === "card")
          .map((item) => item.payload),
        reviews: operations
          .filter((item) => item.kind === "review")
          .map((item) => item.payload),
        deletions: operations
          .filter((item) => item.kind === "delete")
          .map((item) => item.payload),
        activities: operations
          .filter((item) => item.kind === "activity")
          .map((item) => item.payload),
      });
      const pending = (await queuedOperations()).filter(
        (item) =>
          !new Set(operations.map((operation) => operation.id)).has(item.id),
      );
      await replaceSnapshot(response);
      for (const operation of pending) {
        if (operation.kind === "deck")
          await saveDeckAndQueue(operation.payload, operation);
        if (operation.kind === "card" || operation.kind === "review") {
          if (operation.kind === "card") await saveCard(operation.payload);
        }
        if (operation.kind === "delete") {
          if (operation.payload.resource_type === "card")
            await removeCardLocal(operation.payload.resource_id);
          else await removeDeckLocal(operation.payload.resource_id);
        }
      }
      await removeOperations(operations.map((operation) => operation.id));
      await refreshLocal();
      setProfile(response.profile);
      setMessage("Eşitlendi");
      setError("");
      void fetchStats()
        .then(setStats)
        .catch(() => undefined);
    } catch (reason) {
      setMessage("Sunucuya ulaşılamadı · yerel kullanım devam ediyor");
      setError(reason instanceof Error ? reason.message : "Eşitleme başarısız");
    } finally {
      syncInProgress.current = false;
      if (syncRequested.current) {
        syncRequested.current = false;
        void synchronise();
      }
    }
  }, [profile, refreshLocal]);

  const queueActivity = useCallback(
    async (reviewCount: number, completed: boolean) => {
      const event: ActivityEvent = {
        id: `activity-${localDay()}`,
        local_day: localDay(),
        timezone: timezone(),
        opened_at: now(),
        review_count: reviewCount,
        completed,
      };
      const operation: QueuedOperation = {
        id: event.id,
        kind: "activity",
        payload: event,
        queued_at: now(),
      };
      await enqueue(operation);
    },
    [],
  );

  useEffect(() => {
    let disposed = false;
    async function start() {
      await refreshLocal();
      try {
        const snapshot = await fetchBootstrap();
        if (disposed) return;
        await replaceSnapshot(snapshot);
        await refreshLocal();
        setProfile(snapshot.profile);
        setNeedsLogin(false);
        setLoaded(true);
        void fetchStats()
          .then(setStats)
          .catch(() => undefined);
        await queueActivity(0, false);
        void synchronise();
      } catch (reason) {
        if (disposed) return;
        setLoaded(true);
        setNeedsLogin(true);
        setMessage("Oturum açarak devam et");
      }
    }
    void start();
    return () => {
      disposed = true;
    };
  }, [queueActivity, refreshLocal, synchronise]);

  useEffect(() => {
    const up = () => {
      setOnline(true);
      void synchronise();
    };
    const down = () => {
      setOnline(false);
      setMessage("Çevrimdışı · kartların bu cihazda hazır");
    };
    addEventListener("online", up);
    addEventListener("offline", down);
    return () => {
      removeEventListener("online", up);
      removeEventListener("offline", down);
    };
  }, [synchronise]);
  useEffect(() => {
    if (!cardDeckId && decks[0]) setCardDeckId(decks[0].id);
  }, [cardDeckId, decks]);
  useEffect(() => {
    if (
      !importPreview ||
      importPreview.kind !== "pdf" ||
      !["queued", "working", "extracting", "generating"].includes(
        importPreview.status,
      )
    )
      return;
    const timer = setInterval(
      () =>
        void getPdfImport(importPreview.id)
          .then((next) => {
            setImportPreview(next);
            if (next.status === "preview")
              setImportCards(next.cards.map(normaliseCandidate));
          })
          .catch((reason) => setError(reason.message)),
      2200,
    );
    return () => clearInterval(timer);
  }, [importPreview]);
  useEffect(() => {
    // Warm today's images and audio while a connection is available. Cards then
    // remain usable in airplane mode without downloading an entire library.
    const ids = new Set<string>();
    for (const card of buildStudyQueue(cards, decks).cards) {
      for (const match of `${card.front}\n${card.back}`.matchAll(
        /media:\/\/([^\]\s)]+)/g,
      ))
        ids.add(match[1]);
    }
    for (const id of ids)
      void loadAsset(id)
        .then(async (cached) => {
          if (!cached && navigator.onLine) {
            const asset = await fetchAsset(id);
            await saveAsset({
              id,
              blob: asset.blob,
              mime_type: asset.mime_type,
              cached_at: now(),
            });
          }
        })
        .catch(() => undefined);
  }, [cards, decks]);

  const queue = useMemo(() => buildStudyQueue(cards, decks), [cards, decks]);
  const activeCard = queue.cards[0];
  const intervals = useMemo(
    () => (activeCard ? previewIntervals(activeCard) : null),
    [activeCard],
  );
  const todayActivity = stats?.days.find(
    (item) => item.local_day === localDay(),
  );

  async function submitLogin(event: FormEvent) {
    event.preventDefault();
    try {
      const user = inviteMode
        ? await acceptInvite(inviteCode, email, password)
        : await login(email, password);
      setProfile(user);
      setNeedsLogin(false);
      setLoaded(false);
      const snapshot = await fetchBootstrap();
      await replaceSnapshot(snapshot);
      await refreshLocal();
      setProfile(snapshot.profile);
      setLoaded(true);
      void fetchStats().then(setStats);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Giriş yapılamadı");
    }
  }
  async function addDeck(event: FormEvent) {
    event.preventDefault();
    if (!deckName.trim()) return;
    const timestamp = now();
    const deck: Deck = {
      id: makeId(),
      name: deckName.trim(),
      new_cards_per_day: 10,
      max_reviews_per_day: 9999,
      desired_retention: 0.9,
      created_at: timestamp,
      updated_at: timestamp,
    };
    await saveDeckAndQueue(deck, {
      id: makeId(),
      kind: "deck",
      payload: deck,
      queued_at: timestamp,
    });
    setDeckName("");
    await refreshLocal();
    void synchronise();
  }
  async function addCard(event: FormEvent) {
    event.preventDefault();
    if (!cardDeckId || !front.trim() || !back.trim()) return;
    const timestamp = now();
    const card: Card = {
      ...(editingCard ?? {}),
      id: editingCard?.id ?? makeId(),
      deck_id: cardDeckId,
      front: front.trim(),
      back: back.trim(),
      language,
      pronunciation: pronunciation.trim(),
      source_pdf_id: editingCard?.source_pdf_id ?? null,
      source_page: editingCard?.source_page ?? null,
      source_excerpt: editingCard?.source_excerpt ?? "",
      due_at: editingCard?.due_at ?? timestamp,
      state: editingCard?.state ?? "new",
      fsrs_state: editingCard?.fsrs_state ?? 1,
      fsrs_step: editingCard?.fsrs_step ?? 0,
      stability: editingCard?.stability ?? null,
      difficulty: editingCard?.difficulty ?? null,
      last_review: editingCard?.last_review ?? null,
      introduced_at: editingCard?.introduced_at ?? null,
      interval_days: editingCard?.interval_days ?? 0,
      reps: editingCard?.reps ?? 0,
      lapses: editingCard?.lapses ?? 0,
      created_at: editingCard?.created_at ?? timestamp,
      updated_at: timestamp,
    };
    await saveCardAndQueue(card, {
      id: makeId(),
      kind: "card",
      payload: card,
      queued_at: timestamp,
    });
    setFront("");
    setBack("");
    setPronunciation("");
    setEditingCard(null);
    await refreshLocal();
    setScreen("home");
    void synchronise();
  }
  async function attachMedia(file: File) {
    try {
      const asset = await uploadAsset(file);
      const marker = asset.mime_type.startsWith("image/")
        ? `\n![${asset.filename}](media://${asset.id})`
        : `\n[sound:media://${asset.id}]`;
      setBack((value) => `${value}${marker}`);
      setMessage("Medya karta eklendi; bugunun kuyruğunda cihazda saklanacak");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Medya eklenemedi");
    }
  }
  async function review(rating: Rating) {
    if (!activeCard) return;
    const reviewedAt = now();
    const updated = schedule(activeCard, rating, new Date(reviewedAt));
    const event: ReviewEvent = {
      id: makeId(),
      card_id: activeCard.id,
      rating,
      reviewed_at: reviewedAt,
    };
    await saveCardAndQueue(updated, {
      id: event.id,
      kind: "review",
      payload: event,
      queued_at: reviewedAt,
    });
    setCards((current) =>
      current.map((card) => (card.id === updated.id ? updated : card)),
    );
    setShowAnswer(false);
    const remaining = queue.cards.length - 1;
    await queueActivity(
      (todayActivity?.review_count ?? 0) + 1,
      remaining === 0,
    );
    void synchronise();
  }
  async function removeDeck(deck: Deck) {
    if (!confirm(`“${deck.name}” ve kartları silinsin mi?`)) return;
    const timestamp = now();
    const payload = {
      id: makeId(),
      resource_type: "deck" as const,
      resource_id: deck.id,
      deleted_at: timestamp,
    };
    await removeDeckLocal(deck.id);
    await enqueue({
      id: payload.id,
      kind: "delete",
      payload,
      queued_at: timestamp,
    });
    await refreshLocal();
    void synchronise();
  }
  async function removeCard(card: Card) {
    if (!confirm("Bu kart silinsin mi?")) return;
    const timestamp = now();
    const payload = {
      id: makeId(),
      resource_type: "card" as const,
      resource_id: card.id,
      deleted_at: timestamp,
    };
    await removeCardLocal(card.id);
    await enqueue({
      id: payload.id,
      kind: "delete",
      payload,
      queued_at: timestamp,
    });
    await refreshLocal();
    void synchronise();
  }
  function editCard(card: Card) {
    setEditingCard(card);
    setCardDeckId(card.deck_id);
    setFront(card.front);
    setBack(card.back);
    setLanguage(card.language);
    setPronunciation(card.pronunciation);
    setScreen("add");
  }
  async function chooseImport(file: File) {
    setImporting(true);
    setImportPreview(null);
    setImportCards([]);
    setError("");
    try {
      const name = file.name.toLowerCase();
      const preview = name.endsWith(".pdf")
        ? await createPdfImport(file)
        : name.endsWith(".apkg")
          ? await previewApkg(file)
          : await previewCsv(file);
      setImportPreview(preview);
      if (preview.status === "preview")
        setImportCards(preview.cards.map(normaliseCandidate));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Dosya işlenemedi");
    } finally {
      setImporting(false);
    }
  }
  async function finishImport() {
    if (!importPreview) return;
    const cardsToCommit = importCards.filter((item) => item.front && item.back);
    if (!cardsToCommit.length) {
      setError("İçe aktarılacak kart bulunamadı");
      return;
    }
    try {
      const payload = {
        deck_name: importDeck || undefined,
        cards: cardsToCommit,
      };
      const result =
        importPreview.kind === "pdf"
          ? await commitPdfImport(importPreview.id, payload)
          : await commitImport(importPreview.id, payload);
      setMessage(`${result.created} kart desteye eklendi`);
      setImportPreview(null);
      await synchronise();
      setScreen("home");
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "İçe aktarma tamamlanamadı",
      );
    }
  }
  async function saveProfile(event: FormEvent) {
    event.preventDefault();
    if (!profile) return;
    try {
      const updated = await updateProfile({
        anki_started_on: profile.anki_started_on ?? localDay(),
        timezone: profile.timezone,
      });
      setProfile(updated);
      setMessage("Profil kaydedildi");
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Profil kaydedilemedi",
      );
    }
  }
  async function inviteUser(event: FormEvent) {
    event.preventDefault();
    if (!inviteEmail.trim()) return;
    try {
      const invitation = await createInvitation(inviteEmail.trim());
      setInviteToken(invitation.token);
      setMessage("Davet oluşturuldu; belirteci davetliye güvenli yoldan ilet");
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "Davet oluşturulamadı",
      );
    }
  }
  function keyboard(event: KeyboardEvent) {
    if (!activeCard || screen !== "study") return;
    if (event.code === "Space") {
      event.preventDefault();
      setShowAnswer(true);
    }
    const rating = Number(event.key);
    if (showAnswer && rating >= 1 && rating <= 4) void review(rating as Rating);
  }

  if (!loaded) return <main className="app loading">Hazırlanıyor…</main>;
  if (needsLogin)
    return (
      <main className="auth-page">
        <form className="login-card" onSubmit={submitLogin}>
          <p className="wordmark">Quiet Flashcards</p>
          <h1>Sakin bir çalışma alanı</h1>
          <p>
            {inviteMode
              ? "Davet belirtecinle hesabını oluştur."
              : "Sunucunda oluşturduğun hesapla giriş yap."}
          </p>
          {error && <p className="notice">{error}</p>}
          <label>
            E-posta
            <input
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              type="email"
              required
            />
          </label>
          <label>
            Şifre
            <input
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              type="password"
              required
            />
          </label>
          {inviteMode && (
            <label>
              Davet belirteci
              <input
                value={inviteCode}
                onChange={(event) => setInviteCode(event.target.value)}
                required
              />
            </label>
          )}
          <button className="primary" type="submit">
            {inviteMode ? "Hesabı oluştur" : "Giriş yap"}
          </button>
          <button
            className="text-button"
            type="button"
            onClick={() => setInviteMode((value) => !value)}
          >
            {inviteMode
              ? "Giriş ekranına dön"
              : "Davetin mi var? Hesap oluştur"}
          </button>
        </form>
      </main>
    );

  return (
    <main className="app" onKeyDown={keyboard} tabIndex={-1}>
      <header className="topbar">
        <button className="wordmark" onClick={() => setScreen("home")}>
          Quiet Flashcards
        </button>
        <nav className="desktop-nav">
          {(["home", "study", "add", "import", "stats"] as Screen[]).map(
            (item) => (
              <button
                key={item}
                className={screen === item ? "active" : ""}
                onClick={() => setScreen(item)}
              >
                {
                  (
                    {
                      home: "Çalış",
                      study: "Tekrar",
                      add: "Kart ekle",
                      import: "İçe aktar",
                      stats: "İstatistikler",
                    } as Record<string, string>
                  )[item]
                }
              </button>
            ),
          )}
        </nav>
        <div className="header-actions">
          <span className={`connection ${online ? "online" : "offline"}`}>
            {online ? "Bağlı" : "Offline"}
          </span>
          <button
            className="quiet-icon"
            onClick={() => setTheme(theme === "light" ? "dark" : "light")}
          >
            {theme === "light" ? "◐" : "◑"}
          </button>
          <button className="quiet-icon" onClick={() => setScreen("profile")}>
            ◎
          </button>
        </div>
      </header>
      {error && <p className="notice">{error}</p>}
      {screen === "home" && (
        <section className="home-page">
          <div className="today-panel">
            <div>
              <p className="section-label">BUGÜN</p>
              <h1>
                {queue.cards.length
                  ? `${queue.cards.length} kart bekliyor`
                  : "Bugünün kuyruğu tamam"}
              </h1>
              <p>
                {queue.counts.learning} öğrenme · {queue.counts.review} tekrar ·{" "}
                {queue.counts.new} yeni
              </p>
            </div>
            <button
              className="primary"
              disabled={!queue.cards.length}
              onClick={() => {
                setShowAnswer(false);
                setScreen("study");
              }}
            >
              Çalışmaya başla
            </button>
          </div>
          <div className="queue-row">
            <div>
              <b>{queue.counts.learning}</b>
              <span>Öğrenme</span>
            </div>
            <div>
              <b>{queue.counts.review}</b>
              <span>Tekrar</span>
            </div>
            <div>
              <b>{queue.counts.new}</b>
              <span>Yeni</span>
            </div>
          </div>
          <div className="home-grid">
            <section className="plain-panel journey">
              <div>
                <p className="section-label">ÖĞRENME YOLCULUĞU</p>
                <h2>{elapsed(profile?.anki_started_on)}</h2>
                <p>
                  Bu uygulamada {stats?.active_days ?? 0} aktif gün · Güncel
                  seri {stats?.current_streak ?? 0}
                </p>
              </div>
              <QuietPath days={stats?.days ?? []} />
              <p className="quiet-note">
                Sessiz Yol: boş damga uygulamayı açtığın, dolu damga çalıştığın,
                ✓ günlük kuyruğu bitirdiğin günü gösterir.
              </p>
            </section>
            <section className="plain-panel">
              <div className="panel-heading">
                <h2>Desteler</h2>
                <button
                  className="text-button"
                  onClick={() => setScreen("add")}
                >
                  + Kart ekle
                </button>
              </div>
              {decks.length ? (
                <ul className="deck-list">
                  {decks.map((deck) => {
                    const count = cards.filter(
                      (card) => card.deck_id === deck.id,
                    ).length;
                    const due = queue.cards.filter(
                      (card) => card.deck_id === deck.id,
                    ).length;
                    return (
                      <li key={deck.id}>
                        <div>
                          <strong>{deck.name}</strong>
                          <small>
                            {count} kart · {due} hazır ·{" "}
                            {deck.new_cards_per_day}/gün
                          </small>
                        </div>
                        <button
                          className="delete-button"
                          onClick={() => void removeDeck(deck)}
                        >
                          Sil
                        </button>
                        <details className="deck-cards">
                          <summary>Kartları yönet</summary>
                          {cards
                            .filter((card) => card.deck_id === deck.id)
                            .map((card) => (
                              <div key={card.id} className="deck-card-row">
                                <span>
                                  {card.front
                                    .replace(/\n/g, " ")
                                    .slice(0, 54) || "Adsız kart"}
                                </span>
                                <div>
                                  <button
                                    className="text-button"
                                    onClick={() => editCard(card)}
                                  >
                                    Düzenle
                                  </button>
                                  <button
                                    className="delete-button"
                                    onClick={() => void removeCard(card)}
                                  >
                                    Sil
                                  </button>
                                </div>
                              </div>
                            ))}
                        </details>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="empty">
                  İlk desteni oluştur; sonra kartlarını ekleyebilirsin.
                </p>
              )}
              <form className="new-deck" onSubmit={addDeck}>
                <input
                  value={deckName}
                  onChange={(event) => setDeckName(event.target.value)}
                  placeholder="Yeni deste adı"
                />
                <button className="secondary">Ekle</button>
              </form>
            </section>
          </div>
          <button className="sync-line" onClick={() => void synchronise()}>
            {message} · şimdi eşitle
          </button>
        </section>
      )}
      {screen === "study" && (
        <section className="study-page">
          {activeCard ? (
            <>
              <header className="study-header">
                <button
                  className="text-button"
                  onClick={() => setScreen("home")}
                >
                  ← Bitir
                </button>
                <span>{queue.cards.length} kart kaldı</span>
              </header>
              <article className={`study-card language-${activeCard.language}`}>
                <p className="card-side">ÖN</p>
                <RichText value={activeCard.front} />
                {showAnswer && (
                  <>
                    <hr />
                    <p className="card-side">CEVAP</p>
                    {activeCard.pronunciation && (
                      <p className="pronunciation">
                        {activeCard.pronunciation}
                      </p>
                    )}
                    <RichText value={activeCard.back} />
                    {activeCard.source_pdf_id && activeCard.source_page && (
                      <a
                        className="source-link"
                        href={sourcePdfUrl(
                          activeCard.source_pdf_id,
                          activeCard.source_page,
                        )}
                        target="_blank"
                      >
                        Kaynak: PDF s. {activeCard.source_page}
                      </a>
                    )}
                  </>
                )}
              </article>
              {!showAnswer ? (
                <button
                  className="primary reveal"
                  onClick={() => setShowAnswer(true)}
                >
                  Cevabı göster <kbd>Space</kbd>
                </button>
              ) : (
                <div className="ratings">
                  {ratings.map((item) => (
                    <button
                      key={item.value}
                      className={item.className}
                      onClick={() => void review(item.value)}
                    >
                      <span>{item.label}</span>
                      <small>
                        {intervals?.[item.value]} · {item.value}
                      </small>
                    </button>
                  ))}
                </div>
              )}
            </>
          ) : (
            <div className="complete">
              <h1>Bugünlük bitti.</h1>
              <p>Sessiz Yoluna bir işaret bıraktın.</p>
              <button className="primary" onClick={() => setScreen("home")}>
                Ana sayfa
              </button>
            </div>
          )}
        </section>
      )}
      {screen === "add" && (
        <section className="page narrow">
          <button className="text-button" onClick={() => setScreen("home")}>
            ← Geri
          </button>
          <h1>Kart ekle</h1>
          <form className="editor" onSubmit={addCard}>
            <label>
              Deste
              <select
                value={cardDeckId}
                onChange={(event) => setCardDeckId(event.target.value)}
              >
                {decks.map((deck) => (
                  <option key={deck.id} value={deck.id}>
                    {deck.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Dil
              <select
                value={language}
                onChange={(event) =>
                  setLanguage(event.target.value as CardLanguage)
                }
              >
                {languageOptions.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Ön yüz <small>Markdown ve $LaTeX$ kullanılabilir</small>
              <textarea
                value={front}
                onChange={(event) => setFront(event.target.value)}
                required
              />
            </label>
            <label>
              Okunuş / not
              <input
                value={pronunciation}
                onChange={(event) => setPronunciation(event.target.value)}
              />
            </label>
            <label>
              Arka yüz
              <textarea
                value={back}
                onChange={(event) => setBack(event.target.value)}
                required
              />
            </label>
            <label className="attachment-input">
              Görsel veya ses ekle
              <small>
                JPEG, PNG, WebP, GIF, MP3, M4A, OGG, WAV · en fazla 20 MB
              </small>
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp,image/gif,audio/mpeg,audio/mp4,audio/ogg,audio/wav"
                onChange={(event) =>
                  event.target.files?.[0] &&
                  void attachMedia(event.target.files[0])
                }
              />
            </label>
            <button className="primary">Kartı kaydet</button>
          </form>
        </section>
      )}
      {screen === "import" && (
        <section className="page narrow">
          <button className="text-button" onClick={() => setScreen("home")}>
            ← Geri
          </button>
          <h1>İçe aktar</h1>
          <p className="muted">
            CSV, Anki paketi veya herhangi bir PDF yükle. PDF kartları onayından
            önce destene eklenmez.
          </p>
          <label className="upload-box">
            <input
              type="file"
              accept=".csv,.apkg,application/pdf"
              onChange={(event) =>
                event.target.files?.[0] &&
                void chooseImport(event.target.files[0])
              }
            />
            {importing ? "Dosya hazırlanıyor…" : "Dosya seç"}
          </label>
          {importPreview && (
            <section className="plain-panel import-preview">
              <p className="section-label">
                {importPreview.kind.toUpperCase()} · {importPreview.status}
              </p>
              <h2>{importPreview.filename}</h2>
              {["queued", "working", "extracting", "generating"].includes(
                importPreview.status,
              ) ? (
                <p>
                  PDF taranıyor ve kart önerileri hazırlanıyor. Bu sayfayı açık
                  tutabilirsin.
                </p>
              ) : (
                <>
                  <p>
                    {importPreview.cards.length} öneri · {importPreview.skipped}{" "}
                    atlandı
                  </p>
                  <label>
                    Hedef deste (boş bırakırsan kaynak deste adı kullanılır)
                    <input
                      value={importDeck}
                      onChange={(event) => setImportDeck(event.target.value)}
                      placeholder="Örn. Çince PDF notları"
                    />
                  </label>
                  <div className="candidate-list">
                    {importCards.map((candidate, index) => {
                      return (
                        <article key={candidate.key}>
                          <label>
                            Ön yüz
                            <textarea
                              value={candidate.front}
                              onChange={(event) =>
                                setImportCards((current) =>
                                  current.map((item, itemIndex) =>
                                    itemIndex === index
                                      ? { ...item, front: event.target.value }
                                      : item,
                                  ),
                                )
                              }
                            />
                          </label>
                          <label>
                            Arka yüz
                            <textarea
                              value={candidate.back}
                              onChange={(event) =>
                                setImportCards((current) =>
                                  current.map((item, itemIndex) =>
                                    itemIndex === index
                                      ? { ...item, back: event.target.value }
                                      : item,
                                  ),
                                )
                              }
                            />
                          </label>
                          {candidate.source_page && (
                            <small>Kaynak s. {candidate.source_page}</small>
                          )}
                          <button
                            className="delete-button"
                            onClick={() =>
                              setImportCards((current) =>
                                current.filter(
                                  (_, itemIndex) => itemIndex !== index,
                                ),
                              )
                            }
                          >
                            Öneriyi çıkar
                          </button>
                        </article>
                      );
                    })}
                  </div>
                  <p className="muted">
                    Kartları düzenleyebilir veya çıkarabilirsin. Onaydan önce
                    destene hiçbir kart eklenmez.
                  </p>
                  <button
                    className="primary"
                    onClick={() => void finishImport()}
                  >
                    Kartları desteye ekle
                  </button>
                </>
              )}
            </section>
          )}
        </section>
      )}
      {screen === "stats" && (
        <section className="page">
          <h1>İstatistikler</h1>
          <div className="stats-grid">
            <section className="plain-panel">
              <p className="section-label">AKTİF GÜNLER</p>
              <strong className="big-number">{stats?.active_days ?? 0}</strong>
              <p>
                Güncel seri: {stats?.current_streak ?? 0} · En uzun:{" "}
                {stats?.longest_streak ?? 0}
              </p>
            </section>
            <section className="plain-panel">
              <p className="section-label">TOPLAM TEKRAR</p>
              <strong className="big-number">
                {stats?.total_reviews ?? 0}
              </strong>
              <p>
                Again {stats?.reviews_by_rating["1"] ?? 0} · Good{" "}
                {stats?.reviews_by_rating["3"] ?? 0}
              </p>
            </section>
          </div>
          <section className="plain-panel">
            <h2>Son 28 gün</h2>
            <QuietPath days={stats?.days ?? []} />
            {stats?.can_optimize ? (
              <p>
                FSRS optimizasyonu için yeterli geçmişin var. Yönetim ekranından
                analizi başlatabilirsin.
              </p>
            ) : (
              <p className="muted">
                Kişisel FSRS analizi için 400 review ve 50 kartlık geçmiş
                gerekir.
              </p>
            )}
          </section>
        </section>
      )}
      {screen === "profile" && profile && (
        <section className="page narrow">
          <button className="text-button" onClick={() => setScreen("home")}>
            ← Geri
          </button>
          <h1>Profil</h1>
          <form className="editor" onSubmit={saveProfile}>
            <label>
              E-posta
              <input value={profile.email} disabled />
            </label>
            <label>
              Anki’ye başlangıç tarihi
              <input
                type="date"
                value={profile.anki_started_on ?? ""}
                onChange={(event) =>
                  setProfile({
                    ...profile,
                    anki_started_on: event.target.value,
                  })
                }
              />
            </label>
            <label>
              Zaman dilimi
              <input
                value={profile.timezone}
                onChange={(event) =>
                  setProfile({ ...profile, timezone: event.target.value })
                }
              />
            </label>
            <button className="primary">Kaydet</button>
            <button
              className="text-button"
              type="button"
              onClick={() =>
                void logout().then(() => {
                  setProfile(null);
                  setNeedsLogin(true);
                })
              }
            >
              Çıkış yap
            </button>
          </form>
          {profile.is_admin && (
            <form className="editor invite-form" onSubmit={inviteUser}>
              <h2>Davetiye oluştur</h2>
              <p className="muted">
                Kayıt kapalıdır. Davet belirtecini yalnızca ilgili kişiyle
                paylaş.
              </p>
              <label>
                E-posta
                <input
                  type="email"
                  value={inviteEmail}
                  onChange={(event) => setInviteEmail(event.target.value)}
                  required
                />
              </label>
              <button className="secondary">Davet oluştur</button>
              {inviteToken && (
                <label>
                  Davet belirteci
                  <input
                    value={inviteToken}
                    readOnly
                    onFocus={(event) => event.currentTarget.select()}
                  />
                </label>
              )}
            </form>
          )}
        </section>
      )}
      <nav className="mobile-nav">
        {(
          [
            ["study", "Çalış"],
            ["home", "Desteler"],
            ["import", "İçe aktar"],
            ["stats", "İstatistik"],
            ["profile", "Profil"],
          ] as Array<[Screen, string]>
        ).map(([item, label]) => (
          <button
            key={item}
            className={screen === item ? "active" : ""}
            onClick={() => setScreen(item)}
          >
            {label}
          </button>
        ))}
      </nav>
    </main>
  );
}
