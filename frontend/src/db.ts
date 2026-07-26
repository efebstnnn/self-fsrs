import type { Card, Deck, QueuedOperation, Snapshot } from "./types";

const DB_NAME = "offline-flashcards";
const DB_VERSION = 2;
const DECKS = "decks";
const CARDS = "cards";
const OPERATIONS = "operations";
const ASSETS = "assets";

export interface CachedAsset { id: string; blob: Blob; mime_type: string; cached_at: string; }

function request<T>(value: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    value.onsuccess = () => resolve(value.result);
    value.onerror = () => reject(value.error);
  });
}

function transactionDone(transaction: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    transaction.oncomplete = () => resolve();
    transaction.onerror = () => reject(transaction.error);
    transaction.onabort = () => reject(transaction.error);
  });
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open(DB_NAME, DB_VERSION);
    open.onupgradeneeded = () => {
      const db = open.result;
      if (!db.objectStoreNames.contains(DECKS)) db.createObjectStore(DECKS, { keyPath: "id" });
      if (!db.objectStoreNames.contains(CARDS)) db.createObjectStore(CARDS, { keyPath: "id" });
      if (!db.objectStoreNames.contains(OPERATIONS)) db.createObjectStore(OPERATIONS, { keyPath: "id" });
      if (!db.objectStoreNames.contains(ASSETS)) db.createObjectStore(ASSETS, { keyPath: "id" });
    };
    open.onsuccess = () => resolve(open.result);
    open.onerror = () => reject(open.error);
  });
}

export async function loadLocal(): Promise<{ decks: Deck[]; cards: Card[] }> {
  const db = await openDatabase();
  const tx = db.transaction([DECKS, CARDS], "readonly");
  const [decks, cards] = await Promise.all([
    request(tx.objectStore(DECKS).getAll()) as Promise<Deck[]>,
    request(tx.objectStore(CARDS).getAll()) as Promise<Card[]>
  ]);
  await transactionDone(tx);
  return { decks, cards };
}

export async function replaceSnapshot(snapshot: Snapshot): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction([DECKS, CARDS], "readwrite");
  const deckStore = tx.objectStore(DECKS);
  const cardStore = tx.objectStore(CARDS);
  deckStore.clear();
  cardStore.clear();
  snapshot.decks.forEach((deck) => deckStore.put(deck));
  snapshot.cards.forEach((card) => cardStore.put(card));
  await transactionDone(tx);
}

export async function saveDeck(deck: Deck): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction(DECKS, "readwrite");
  tx.objectStore(DECKS).put(deck);
  await transactionDone(tx);
}

export async function saveCard(card: Card): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction(CARDS, "readwrite");
  tx.objectStore(CARDS).put(card);
  await transactionDone(tx);
}

export async function removeCardLocal(id: string): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction(CARDS, "readwrite");
  tx.objectStore(CARDS).delete(id);
  await transactionDone(tx);
}

export async function removeDeckLocal(id: string): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction([DECKS, CARDS], "readwrite");
  tx.objectStore(DECKS).delete(id);
  const cardStore = tx.objectStore(CARDS);
  const cards = await request(cardStore.getAll()) as Card[];
  cards.filter((card) => card.deck_id === id).forEach((card) => cardStore.delete(card.id));
  await transactionDone(tx);
}

export async function queue(operation: QueuedOperation): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction(OPERATIONS, "readwrite");
  tx.objectStore(OPERATIONS).put(operation);
  await transactionDone(tx);
}

export async function saveDeckAndQueue(deck: Deck, operation: QueuedOperation): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction([DECKS, OPERATIONS], "readwrite");
  tx.objectStore(DECKS).put(deck);
  tx.objectStore(OPERATIONS).put(operation);
  await transactionDone(tx);
}

export async function saveCardAndQueue(card: Card, operation: QueuedOperation): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction([CARDS, OPERATIONS], "readwrite");
  tx.objectStore(CARDS).put(card);
  tx.objectStore(OPERATIONS).put(operation);
  await transactionDone(tx);
}

export async function queuedOperations(): Promise<QueuedOperation[]> {
  const db = await openDatabase();
  const tx = db.transaction(OPERATIONS, "readonly");
  const operations = (await request(tx.objectStore(OPERATIONS).getAll())) as QueuedOperation[];
  await transactionDone(tx);
  return operations.sort((left, right) => left.queued_at.localeCompare(right.queued_at));
}

export async function removeOperations(ids: string[]): Promise<void> {
  if (!ids.length) return;
  const db = await openDatabase();
  const tx = db.transaction(OPERATIONS, "readwrite");
  const store = tx.objectStore(OPERATIONS);
  ids.forEach((id) => store.delete(id));
  await transactionDone(tx);
}

export async function loadAsset(id: string): Promise<CachedAsset | undefined> {
  const db = await openDatabase();
  const tx = db.transaction(ASSETS, "readonly");
  const asset = await request(tx.objectStore(ASSETS).get(id)) as CachedAsset | undefined;
  await transactionDone(tx);
  return asset;
}

export async function saveAsset(asset: CachedAsset): Promise<void> {
  const db = await openDatabase();
  const tx = db.transaction(ASSETS, "readwrite");
  tx.objectStore(ASSETS).put(asset);
  await transactionDone(tx);
}
