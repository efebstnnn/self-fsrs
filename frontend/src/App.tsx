import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { clearAuthToken, fetchAuthStatus, getAuthToken, pushChanges, saveAuthToken } from "./api";
import {
  loadLocal,
  queuedOperations,
  removeOperations,
  replaceSnapshot,
  saveCard,
  saveCardAndQueue,
  saveDeck,
  saveDeckAndQueue
} from "./db";
import { schedule } from "./scheduler";
import type { Card, CardLanguage, Deck, QueuedOperation, Rating, ReviewEvent } from "./types";

type Screen = "home" | "study" | "add";
type Theme = "light" | "dark";

const ratings: Array<{ value: Rating; label: string; className: string }> = [
  { value: 1, label: "Again", className: "again" },
  { value: 2, label: "Hard", className: "hard" },
  { value: 3, label: "Good", className: "good" },
  { value: 4, label: "Easy", className: "easy" }
];

const languageOptions: Array<{ value: CardLanguage; label: string; helper: string }> = [
  { value: "chinese", label: "Çince", helper: "Hanzi, Pinyin ve Türkçe anlam" },
  { value: "japanese", label: "Japonca", helper: "Kanji/Kana, okunuş ve anlam" },
  { value: "korean", label: "Korece", helper: "Hangul, okunuş ve anlam" },
  { value: "other", label: "Diğer", helper: "Her dil için serbest kart" }
];

function makeId(): string {
  return globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function now(): string {
  return new Date().toISOString();
}

function initialTheme(): Theme {
  const saved = localStorage.getItem("offline-flashcards-theme");
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function languageTag(language: CardLanguage): string {
  return language === "chinese" ? "zh-Hans" : language === "japanese" ? "ja" : language === "korean" ? "ko" : "tr";
}

function dateLabel(value: string): string {
  const date = new Date(value);
  return new Intl.DateTimeFormat("tr-TR", { dateStyle: "medium", timeStyle: "short" }).format(date);
}

export default function App() {
  const [decks, setDecks] = useState<Deck[]>([]);
  const [cards, setCards] = useState<Card[]>([]);
  const [screen, setScreen] = useState<Screen>("home");
  const [loaded, setLoaded] = useState(false);
  const [online, setOnline] = useState(navigator.onLine);
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [authenticationRequired, setAuthenticationRequired] = useState(false);
  const [tokenInput, setTokenInput] = useState("");
  const [syncMessage, setSyncMessage] = useState("Yerel veriler hazırlanıyor…");
  const [error, setError] = useState("");
  const [showAnswer, setShowAnswer] = useState(false);
  const [deckName, setDeckName] = useState("");
  const [cardDeckId, setCardDeckId] = useState("");
  const [front, setFront] = useState("");
  const [back, setBack] = useState("");
  const [language, setLanguage] = useState<CardLanguage>("chinese");
  const [pronunciation, setPronunciation] = useState("");
  const [createReverseCard, setCreateReverseCard] = useState(true);
  const syncInProgress = useRef(false);
  const syncRequested = useRef(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("offline-flashcards-theme", theme);
  }, [theme]);

  const refreshFromLocal = useCallback(async () => {
    const local = await loadLocal();
    setDecks(local.decks.sort((a, b) => a.created_at.localeCompare(b.created_at)));
    setCards(local.cards.sort((a, b) => a.created_at.localeCompare(b.created_at)));
  }, []);

  const synchronise = useCallback(async () => {
    if (!navigator.onLine) {
      setSyncMessage("Çevrimdışı — değişiklikler bu cihazda güvenle bekliyor.");
      return;
    }
    if (syncInProgress.current) {
      syncRequested.current = true;
      return;
    }
    syncInProgress.current = true;
    try {
      setSyncMessage("Eşitleniyor…");
      const operations = await queuedOperations();
      const response = await pushChanges({
        decks: operations.filter((item) => item.kind === "deck").map((item) => item.payload),
        cards: operations.filter((item) => item.kind === "card").map((item) => item.payload),
        reviews: operations.filter((item) => item.kind === "review").map((item) => item.payload)
      });
      // Preserve operations recorded while the request was in flight. This makes
      // a tap on a rating button or a new card safe during a slow connection.
      const [localBeforeReplace, allCurrentOperations] = await Promise.all([loadLocal(), queuedOperations()]);
      const sentIds = new Set(operations.map((item) => item.id));
      const pending = allCurrentOperations.filter((item) => !sentIds.has(item.id));
      await replaceSnapshot(response);
      for (const operation of pending) {
        if (operation.kind === "deck") await saveDeck(operation.payload);
        if (operation.kind === "card") await saveCard(operation.payload);
        if (operation.kind === "review") {
          const localCard = localBeforeReplace.cards.find((card) => card.id === operation.payload.card_id);
          if (localCard) await saveCard(localCard);
        }
      }
      await removeOperations([...sentIds]);
      await refreshFromLocal();
      setSyncMessage(pending.length ? "Yeni değişiklikler eşitleme için bekliyor." : "Eşitlendi");
      setError("");
    } catch (reason) {
      setSyncMessage("Sunucuya ulaşılamadı — yerel kullanım devam ediyor.");
      setError(reason instanceof Error ? reason.message : "Eşitleme başarısız oldu.");
    } finally {
      syncInProgress.current = false;
      if (syncRequested.current) {
        syncRequested.current = false;
        void synchronise();
      }
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function start() {
      try {
        const local = await loadLocal();
        if (cancelled) return;
        setDecks(local.decks);
        setCards(local.cards);
        setLoaded(true);
      } catch {
        setError("Bu tarayıcı yerel depolamayı açamadı.");
        setLoaded(true);
        return;
      }
      if (navigator.onLine) {
        try {
          const status = await fetchAuthStatus();
          if (cancelled) return;
          setAuthenticationRequired(status.authentication_enabled);
          if (!status.authentication_enabled || getAuthToken()) await synchronise();
          else setSyncMessage("Sunucu anahtarı gerekli; yerel kartlar yine kullanılabilir.");
        } catch {
          setSyncMessage("Sunucuya ulaşılamadı — yerel kullanım devam ediyor.");
        }
      } else {
        setSyncMessage("Çevrimdışı — yerel kartların hazır.");
      }
    }
    void start();
    return () => {
      cancelled = true;
    };
  }, [synchronise]);

  useEffect(() => {
    const goOnline = () => {
      setOnline(true);
      void synchronise();
    };
    const goOffline = () => {
      setOnline(false);
      setSyncMessage("Çevrimdışı — değişiklikler bu cihazda güvenle bekliyor.");
    };
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
    };
  }, [synchronise]);

  useEffect(() => {
    if (!cardDeckId && decks[0]) setCardDeckId(decks[0].id);
  }, [cardDeckId, decks]);

  const dueCards = useMemo(
    () => cards.filter((card) => new Date(card.due_at).getTime() <= Date.now()).sort((a, b) => a.due_at.localeCompare(b.due_at)),
    [cards]
  );
  const activeCard = dueCards[0];

  async function addDeck(event: FormEvent) {
    event.preventDefault();
    const name = deckName.trim();
    if (!name) return;
    const timestamp = now();
    const deck: Deck = { id: makeId(), name, created_at: timestamp, updated_at: timestamp };
    await saveDeckAndQueue(deck, { id: deck.id, kind: "deck", payload: deck, queued_at: timestamp });
    setDeckName("");
    await refreshFromLocal();
    void synchronise();
  }

  function saveToken(event: FormEvent) {
    event.preventDefault();
    if (!tokenInput.trim()) return;
    saveAuthToken(tokenInput);
    setTokenInput("");
    setError("");
    void synchronise();
  }

  async function addCard(event: FormEvent) {
    event.preventDefault();
    if (!cardDeckId || !front.trim() || !back.trim()) return;
    const timestamp = now();
    const card: Card = {
      id: makeId(),
      deck_id: cardDeckId,
      front: front.trim(),
      back: back.trim(),
      language,
      pronunciation: pronunciation.trim(),
      due_at: timestamp,
      state: "new",
      interval_days: 0,
      reps: 0,
      lapses: 0,
      created_at: timestamp,
      updated_at: timestamp
    };
    const cardsToCreate = [card];
    if (createReverseCard) {
      cardsToCreate.push({
        ...card,
        id: makeId(),
        front: card.back,
        back: card.front,
      });
    }
    await Promise.all(cardsToCreate.map((item) => saveCardAndQueue(item, { id: item.id, kind: "card", payload: item, queued_at: timestamp })));
    setFront("");
    setBack("");
    setPronunciation("");
    await refreshFromLocal();
    setScreen("home");
    void synchronise();
  }

  async function review(rating: Rating) {
    if (!activeCard) return;
    const reviewedAt = now();
    const updatedCard = schedule(activeCard, rating, new Date(reviewedAt));
    const event: ReviewEvent = { id: makeId(), card_id: activeCard.id, rating, reviewed_at: reviewedAt };
    await saveCardAndQueue(updatedCard, { id: event.id, kind: "review", payload: event, queued_at: reviewedAt });
    setCards((current) => current.map((card) => (card.id === updatedCard.id ? updatedCard : card)));
    setShowAnswer(false);
    void synchronise();
  }

  if (!loaded) {
    return <main className="app loading">Uygulama hazırlanıyor…</main>;
  }

  return (
    <main className="app">
      <header className="topbar">
        <button className="brand" onClick={() => setScreen("home")} aria-label="Ana sayfa">
          <span aria-hidden="true">▣</span> Flashcards
        </button>
        <div className="header-actions">
          <button className="theme-toggle" onClick={() => setTheme((current) => current === "light" ? "dark" : "light")} aria-label={theme === "light" ? "Koyu temaya geç" : "Açık temaya geç"} title={theme === "light" ? "Koyu tema" : "Açık tema"}>
            <span aria-hidden="true">{theme === "light" ? "☾" : "☀"}</span>
          </button>
          <div className={`connection ${online ? "online" : "offline"}`} title={syncMessage}>
            <span aria-hidden="true">●</span> {online ? "Bağlı" : "Offline"}
          </div>
        </div>
      </header>

      {error && <p className="notice">{error}</p>}

      {screen === "home" && (
        <section className="home-page">
          <div className="hero">
            <div>
              <p className="eyebrow">BUGÜN</p>
              <h1>{dueCards.length} kart hazır</h1>
              <p>{syncMessage}</p>
            </div>
            <button className="primary" onClick={() => { setShowAnswer(false); setScreen("study"); }} disabled={!dueCards.length}>
              Çalışmaya başla
            </button>
          </div>

          <div className="actions">
            <button className="secondary" onClick={() => setScreen("add")} disabled={!decks.length}>+ Kart ekle</button>
            <button className="text-button" onClick={() => void synchronise()}>Şimdi eşitle</button>
          </div>

          {authenticationRequired && (
            <form className="auth-form" onSubmit={saveToken}>
              <div><strong>Tek kullanıcı anahtarı</strong><p>Bu anahtar sadece bu cihazda saklanır.</p></div>
              <input type="password" value={tokenInput} onChange={(event) => setTokenInput(event.target.value)} placeholder={getAuthToken() ? "Anahtar kaydedildi" : "APP_TOKEN değeri"} aria-label="Uygulama anahtarı" />
              <button className="secondary" type="submit">Kaydet ve eşitle</button>
              {getAuthToken() && <button className="text-button" type="button" onClick={() => { clearAuthToken(); setSyncMessage("Anahtar bu cihazdan silindi."); }}>Anahtarı sil</button>}
            </form>
          )}

          <div className="dashboard-grid">
            <div className="dashboard-main panel">
              <div className="panel-heading"><h2>Desteler</h2><span>{decks.length}</span></div>
              {decks.length ? (
                <ul className="deck-list">
                  {decks.map((deck) => {
                    const count = cards.filter((card) => card.deck_id === deck.id).length;
                    const due = dueCards.filter((card) => card.deck_id === deck.id).length;
                    return <li key={deck.id}><span>{deck.name}</span><small>{count} kart · {due} hazır</small></li>;
                  })}
                </ul>
              ) : <p className="empty">İlk desteni oluştur; sonra kartlarını ekleyebilirsin.</p>}
            </div>

            <aside className="dashboard-aside">
              <form className="inline-form" onSubmit={addDeck}>
                <label htmlFor="deck-name">Yeni deste</label>
                <div><input id="deck-name" value={deckName} onChange={(event) => setDeckName(event.target.value)} placeholder="Örn. İngilizce" maxLength={120} /><button className="secondary" type="submit">Ekle</button></div>
              </form>
              <p className="offline-note"><span aria-hidden="true">⌁</span> Kartlar ve cevapların bu cihazda da saklanır.</p>
            </aside>
          </div>
        </section>
      )}

      {screen === "add" && (
        <section className="form-page page-card">
          <button className="back" onClick={() => setScreen("home")}>← Geri</button>
          <h1>Kart ekle</h1>
          <form className="card-form" onSubmit={addCard}>
            <div className="form-intro"><span aria-hidden="true">文</span><div><strong>Dil odaklı kart</strong><p>Okunuşu ayrı tutarak hedef dili daha temiz çalış.</p></div></div>
            <label>Deste<select value={cardDeckId} onChange={(event) => setCardDeckId(event.target.value)}>{decks.map((deck) => <option key={deck.id} value={deck.id}>{deck.name}</option>)}</select></label>
            <label>Çalışılan dil<select value={language} onChange={(event) => setLanguage(event.target.value as CardLanguage)}>{languageOptions.map((item) => <option key={item.value} value={item.value}>{item.label} — {item.helper}</option>)}</select></label>
            <label>Hedef dildeki ifade<textarea value={front} onChange={(event) => setFront(event.target.value)} placeholder={language === "chinese" ? "Örn. 你好" : "Kelime, cümle veya soru"} rows={4} required /></label>
            <label>Okunuş / Pinyin / not <span className="optional">(isteğe bağlı)</span><input value={pronunciation} onChange={(event) => setPronunciation(event.target.value)} placeholder={language === "chinese" ? "nǐ hǎo" : "Telaffuz, ipucu veya gramer notu"} /></label>
            <label>Türkçe anlam / çeviri<textarea value={back} onChange={(event) => setBack(event.target.value)} placeholder="Merhaba" rows={4} required /></label>
            <label className="reverse-option"><input type="checkbox" checked={createReverseCard} onChange={(event) => setCreateReverseCard(event.target.checked)} /><span><strong>Ters yönlü kartı da oluştur</strong><small>Türkçe anlam → hedef dil olarak ikinci kart eklenir.</small></span></label>
            <button className="primary" type="submit">{createReverseCard ? "2 kartı kaydet" : "Kartı kaydet"}</button>
          </form>
        </section>
      )}

      {screen === "study" && (
        <section className="study-page page-card">
          <button className="back" onClick={() => setScreen("home")}>← Bitir</button>
          <p className="eyebrow">{dueCards.length} KART KALDI</p>
          {activeCard ? (
            <>
              <article className={`study-card language-${activeCard.language}`} lang={languageTag(activeCard.language)}>
                <p className="card-side">ÖN</p>
                <div className="card-content">{activeCard.front}</div>
                {showAnswer && <><hr /><p className="card-side">CEVAP</p>{activeCard.pronunciation && <div className="pronunciation">{activeCard.pronunciation}</div>}<div className="card-content answer">{activeCard.back}</div></>}
              </article>
              {!showAnswer ? (
                <button className="primary reveal" onClick={() => setShowAnswer(true)}>Cevabı göster</button>
              ) : (
                <div className="ratings">
                  {ratings.map((item) => <button key={item.value} className={item.className} onClick={() => void review(item.value)}>{item.label}</button>)}
                </div>
              )}
            </>
          ) : (
            <div className="complete"><div>✓</div><h1>Bugünlük bitti.</h1><p>Yeni kart ekleyebilir veya daha sonra tekrar gelebilirsin.</p><button className="primary" onClick={() => setScreen("home")}>Ana sayfa</button></div>
          )}
        </section>
      )}

      <footer>Yerel veri bu cihazda saklanır. Son eşitleme: {syncMessage === "Eşitlendi" ? "tamamlandı" : "bekliyor"}.</footer>
    </main>
  );
}
