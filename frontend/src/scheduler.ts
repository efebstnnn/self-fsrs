import type { Card, CardState, Rating } from "./types";

export function schedule(card: Card, rating: Rating, reviewedAt = new Date()): Card {
  let state: CardState = card.state;
  let interval = card.interval_days;
  let due: Date;
  let lapses = card.lapses;

  if (rating === 1) {
    due = new Date(reviewedAt.getTime() + 10 * 60_000);
    state = "learning";
    interval = 0;
    lapses += 1;
  } else if (card.state === "new") {
    if (rating === 2) {
      due = new Date(reviewedAt.getTime() + 15 * 60_000);
      state = "learning";
      interval = 0;
    } else {
      interval = rating === 3 ? 1 : 4;
      due = new Date(reviewedAt.getTime() + interval * 86_400_000);
      state = "review";
    }
  } else if (card.state === "learning" && card.interval_days < 1) {
    if (rating === 2) {
      due = new Date(reviewedAt.getTime() + 12 * 3_600_000);
      interval = 0.5;
      state = "learning";
    } else {
      interval = rating === 3 ? 1 : 3;
      due = new Date(reviewedAt.getTime() + interval * 86_400_000);
      state = "review";
    }
  } else {
    const factor = rating === 2 ? 1.25 : rating === 3 ? 2.4 : 3.6;
    interval = Math.max(1, Math.round(Math.max(1, card.interval_days) * factor));
    due = new Date(reviewedAt.getTime() + interval * 86_400_000);
    state = "review";
  }

  return {
    ...card,
    due_at: due.toISOString(),
    state,
    interval_days: interval,
    reps: card.reps + 1,
    lapses,
    updated_at: reviewedAt.toISOString()
  };
}

