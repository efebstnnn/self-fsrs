import { fsrs, Rating as FsrsRating, State } from "ts-fsrs";
import type { Card, Deck, QueueCounts, Rating } from "./types";

const scheduler = fsrs({
  request_retention: 0.9,
  maximum_interval: 36500,
  enable_fuzz: false,
  enable_short_term: true,
  learning_steps: ["1m", "10m"],
  relearning_steps: ["10m"]
});

const stateFromCard = (card: Card): State => {
  // ts-fsrs keeps an explicit New state. The Python FSRS library represents
  // the same pre-first-review card as Learning step 0, so the persisted app
  // value remains compatible with the API while the offline scheduler gets
  // the state it needs to calculate a valid first interval.
  if (card.state === "new") return State.New;
  if (card.fsrs_state === 2 || (!card.fsrs_state && card.state === "review")) return State.Review;
  if (card.fsrs_state === 3) return State.Relearning;
  return State.Learning;
};

function fsrsCard(card: Card) {
  return {
    due: new Date(card.due_at),
    stability: card.stability ?? 0,
    difficulty: card.difficulty ?? 0,
    elapsed_days: 0,
    scheduled_days: card.interval_days,
    learning_steps: card.fsrs_step ?? 0,
    reps: card.reps,
    lapses: card.lapses,
    state: stateFromCard(card),
    last_review: card.last_review ? new Date(card.last_review) : undefined
  };
}

function cardState(state: State): "learning" | "review" {
  return state === State.Review ? "review" : "learning";
}

function relativeDuration(milliseconds: number): string {
  const minutes = Math.max(1, Math.round(milliseconds / 60_000));
  if (minutes < 60) return `${minutes} dk`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} sa`;
  const days = Math.round(hours / 24);
  return `${days} gün`;
}

export function previewIntervals(card: Card, at = new Date()): Record<Rating, string> {
  const outcomes = scheduler.repeat(fsrsCard(card), at);
  return {
    1: relativeDuration(outcomes[FsrsRating.Again].card.due.getTime() - at.getTime()),
    2: relativeDuration(outcomes[FsrsRating.Hard].card.due.getTime() - at.getTime()),
    3: relativeDuration(outcomes[FsrsRating.Good].card.due.getTime() - at.getTime()),
    4: relativeDuration(outcomes[FsrsRating.Easy].card.due.getTime() - at.getTime())
  };
}

export function schedule(card: Card, rating: Rating, reviewedAt = new Date()): Card {
  const result = scheduler.next(fsrsCard(card), reviewedAt, rating as unknown as Exclude<FsrsRating, FsrsRating.Manual>);
  const next = result.card;
  const priorWasReview = card.fsrs_state === 2;
  return {
    ...card,
    due_at: next.due.toISOString(),
    state: cardState(next.state),
    fsrs_state: next.state as 1 | 2 | 3,
    fsrs_step: next.learning_steps,
    stability: next.stability,
    difficulty: next.difficulty,
    last_review: reviewedAt.toISOString(),
    introduced_at: card.introduced_at ?? reviewedAt.toISOString(),
    interval_days: Math.max(0, (next.due.getTime() - reviewedAt.getTime()) / 86_400_000),
    reps: card.reps + 1,
    lapses: card.lapses + (rating === 1 && priorWasReview ? 1 : 0),
    updated_at: reviewedAt.toISOString()
  };
}

export function buildStudyQueue(cards: Card[], decks: Deck[], now = new Date()): { cards: Card[]; counts: QueueCounts } {
  const due = cards.filter((card) => new Date(card.due_at).getTime() <= now.getTime());
  const learning = due.filter((card) => card.state === "learning").sort((a, b) => a.due_at.localeCompare(b.due_at));
  const reviewByDeck = new Map<string, Card[]>();
  const newByDeck = new Map<string, Card[]>();
  due.forEach((card) => {
    const target = card.state === "review" ? reviewByDeck : card.state === "new" ? newByDeck : null;
    if (target) target.set(card.deck_id, [...(target.get(card.deck_id) ?? []), card]);
  });
  const sameLocalDay = (date: string | null) => date && new Date(date).toDateString() === now.toDateString();
  const review: Card[] = [];
  const newCards: Card[] = [];
  decks.forEach((deck) => {
    const deckReviews = (reviewByDeck.get(deck.id) ?? []).sort((a, b) => a.due_at.localeCompare(b.due_at));
    review.push(...deckReviews.slice(0, deck.max_reviews_per_day ?? 9999));
    const introducedToday = cards.filter((card) => card.deck_id === deck.id && sameLocalDay(card.introduced_at)).length;
    const allowance = Math.max(0, (deck.new_cards_per_day ?? 10) - introducedToday);
    const deckNew = (newByDeck.get(deck.id) ?? []).sort((a, b) => a.created_at.localeCompare(b.created_at));
    newCards.push(...deckNew.slice(0, allowance));
  });
  return {
    cards: [...learning, ...review.sort((a, b) => a.due_at.localeCompare(b.due_at)), ...newCards.sort((a, b) => a.created_at.localeCompare(b.created_at))],
    counts: { learning: learning.length, review: review.length, new: newCards.length, new_available: [...newByDeck.values()].reduce((total, items) => total + items.length, 0) }
  };
}
