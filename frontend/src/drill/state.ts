/**
 * Zustand einer Trainer-Runde als reiner Reducer: ohne React, ohne Netz, leicht testbar.
 *
 * Der Server ist die Quelle der Wahrheit (ADR-13): Der Reducer startet immer aus einer
 * Antwort des Servers und übernimmt danach nur dessen Ergebnisse. Lösungen kennt er erst,
 * wenn der Server sie für eine abgeschlossene Aufgabe schickt (ADR-12).
 */
import type { Correction, DrillAttempt, DrillHint, DrillItem, DrillRound, DrillSummary, Verdict } from "../api/client";

/** Rückmeldung zum letzten Versuch. Nur im Speicher, nach einem Neustart reicht der Serverstand. */
export interface Feedback {
  verdict: Verdict;
  corrections: Correction[];
  gradedBy: string;
}

export interface ItemView extends DrillItem {
  feedback: Feedback | null;
}

export type Pending = "attempt" | "hint" | "end" | null;

export interface DrillState {
  roundId: string;
  direction: DrillRound["direction"];
  level: DrillRound["cefr_level"];
  maxAttempts: number;
  items: ItemView[];
  current: number; // Index der angezeigten Aufgabe
  pending: Pending; // laufende Anfrage; solange gesetzt, ist die Eingabe gesperrt
  error: string | null;
  summary: DrillSummary | null;
}

export type Action =
  | { type: "requested"; pending: Exclude<Pending, null> }
  | { type: "failed"; message: string }
  | { type: "attemptSucceeded"; itemId: string; result: DrillAttempt }
  | { type: "hintSucceeded"; itemId: string; result: DrillHint }
  | { type: "next" }
  | { type: "endSucceeded"; summary: DrillSummary };

/** Beim Fortsetzen geht es bei der ersten offenen Aufgabe weiter. */
function firstOpen(items: DrillItem[]): number {
  const index = items.findIndex((i) => !i.completed);
  return index === -1 ? Math.max(0, items.length - 1) : index;
}

export function fromServer(round: DrillRound): DrillState {
  return {
    roundId: round.round_id,
    direction: round.direction,
    level: round.cefr_level,
    maxAttempts: round.max_attempts,
    items: round.items.map((item) => ({ ...item, feedback: null })),
    current: firstOpen(round.items),
    pending: null,
    error: null,
    summary: null,
  };
}

function updateItem(state: DrillState, itemId: string, update: (item: ItemView) => ItemView): DrillState {
  return { ...state, items: state.items.map((item) => (item.id === itemId ? update(item) : item)) };
}

export function reducer(state: DrillState, action: Action): DrillState {
  switch (action.type) {
    case "requested":
      return { ...state, pending: action.pending, error: null };
    case "failed":
      return { ...state, pending: null, error: action.message };
    case "attemptSucceeded": {
      const { result } = action;
      const updated = updateItem(state, action.itemId, (item) => ({
        ...item,
        attempts: item.attempts + 1,
        completed: result.completed,
        verdict: result.completed ? result.verdict : null,
        solution: result.solution ?? item.solution,
        feedback: { verdict: result.verdict, corrections: result.corrections, gradedBy: result.graded_by },
      }));
      return { ...updated, pending: null };
    }
    case "hintSucceeded": {
      const { result } = action;
      const updated = updateItem(state, action.itemId, (item) => ({
        ...item,
        hint_level: result.level,
        hints: [...item.hints, result.hint],
        completed: result.completed,
        solution: result.solution ?? item.solution,
      }));
      return { ...updated, pending: null };
    }
    case "next":
      return {
        ...state,
        current: Math.min(state.current + 1, state.items.length - 1),
        error: null,
      };
    case "endSucceeded":
      return { ...state, pending: null, summary: action.summary };
  }
}

export function currentItem(state: DrillState): ItemView | undefined {
  return state.items[state.current];
}

export function isLastItem(state: DrillState): boolean {
  return state.current >= state.items.length - 1;
}

/** Abgeschlossene Aufgaben, für die Fortschrittsanzeige. */
export function completedCount(state: DrillState): number {
  return state.items.filter((item) => item.completed).length;
}

export function attemptsLeft(state: DrillState, item: ItemView): number {
  return item.completed ? 0 : Math.max(0, state.maxAttempts - item.attempts);
}
