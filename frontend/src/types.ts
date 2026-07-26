export type CardState = "new" | "learning" | "review";
export type Rating = 1 | 2 | 3 | 4;
export type CardLanguage = "chinese" | "japanese" | "korean" | "other";

export interface Deck {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
}

export interface Card {
  id: string;
  deck_id: string;
  front: string;
  back: string;
  language: CardLanguage;
  pronunciation: string;
  due_at: string;
  state: CardState;
  interval_days: number;
  reps: number;
  lapses: number;
  created_at: string;
  updated_at: string;
}

export interface ReviewEvent {
  id: string;
  card_id: string;
  rating: Rating;
  reviewed_at: string;
}

export interface Snapshot {
  decks: Deck[];
  cards: Card[];
  server_time: string;
}

export type QueuedOperation =
  | { id: string; kind: "deck"; payload: Deck; queued_at: string }
  | { id: string; kind: "card"; payload: Card; queued_at: string }
  | { id: string; kind: "review"; payload: ReviewEvent; queued_at: string };
