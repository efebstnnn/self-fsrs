export type CardState = "new" | "learning" | "review";
export type Rating = 1 | 2 | 3 | 4;
export type CardLanguage = "chinese" | "japanese" | "korean" | "other";

export interface UserProfile {
  id: string;
  email: string;
  is_admin: boolean;
  anki_started_on: string | null;
  timezone: string;
  created_at: string;
}

export interface Deck {
  id: string;
  name: string;
  new_cards_per_day: number;
  max_reviews_per_day: number;
  desired_retention: number;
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
  source_pdf_id: string | null;
  source_page: number | null;
  source_excerpt: string;
  fsrs_state: 1 | 2 | 3;
  fsrs_step: number | null;
  stability: number | null;
  difficulty: number | null;
  last_review: string | null;
  introduced_at: string | null;
  due_at: string;
  state: CardState;
  interval_days: number;
  reps: number;
  lapses: number;
  created_at: string;
  updated_at: string;
}

export interface ReviewEvent { id: string; card_id: string; rating: Rating; reviewed_at: string; }
export interface DeleteEvent { id: string; resource_type: "card" | "deck"; resource_id: string; deleted_at: string; }
export interface ActivityEvent { id: string; local_day: string; timezone: string; opened_at: string; review_count: number; completed: boolean; }

export interface Tombstone { resource_type: "card" | "deck"; resource_id: string; deleted_at: string; }
export interface Snapshot { decks: Deck[]; cards: Card[]; tombstones: Tombstone[]; profile: UserProfile | null; server_time: string; }
export interface QueueCounts { learning: number; review: number; new: number; new_available: number; }
export interface DailyActivity { local_day: string; review_count: number; completed: boolean; opened_at: string; }
export interface Stats { days: DailyActivity[]; reviews_by_rating: Record<string, number>; total_reviews: number; current_streak: number; longest_streak: number; active_days: number; can_optimize: boolean; }
export interface ImportPreview { id: string; kind: string; status: string; filename: string; cards: Array<Record<string, unknown>>; skipped: number; error: string; }

export type QueuedOperation =
  | { id: string; kind: "deck"; payload: Deck; queued_at: string }
  | { id: string; kind: "card"; payload: Card; queued_at: string }
  | { id: string; kind: "review"; payload: ReviewEvent; queued_at: string }
  | { id: string; kind: "delete"; payload: DeleteEvent; queued_at: string }
  | { id: string; kind: "activity"; payload: ActivityEvent; queued_at: string };
