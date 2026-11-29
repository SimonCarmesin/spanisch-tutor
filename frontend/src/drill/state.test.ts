import { describe, expect, it } from "vitest";
import type { DrillItem, DrillRound } from "../api/client";
import { attemptsLeft, completedCount, currentItem, fromServer, isLastItem, reducer } from "./state";

function item(overrides: Partial<DrillItem> = {}): DrillItem {
  return {
    id: "i1",
    position: 0,
    prompt: "Gestern bin ich auf den Markt gegangen.",
    focus: "preterito_indefinido",
    is_review: false,
    hint_level: 0,
    hints: [],
    attempts: 0,
    verdict: null,
    completed: false,
    solution: null,
    ...overrides,
  };
}

function round(items: DrillItem[]): DrillRound {
  return { round_id: "r1", direction: "de_es", cefr_level: "A2", max_attempts: 3, ended: false, items };
}

const correction = {
  original: "voy",
  corrected: "fui",
  category: "preterito_indefinido" as const,
  explanation: "Abgeschlossene Handlung. Deshalb „fui“.",
};

describe("Trainer-Zustand", () => {
  it("setzt beim Fortsetzen bei der ersten offenen Aufgabe an", () => {
    const state = fromServer(
      round([item({ id: "a", completed: true, verdict: "correct" }), item({ id: "b", position: 1 })]),
    );
    expect(currentItem(state)?.id).toBe("b");
    expect(completedCount(state)).toBe(1);
  });

  it("bleibt bei der letzten Aufgabe, wenn alle abgeschlossen sind", () => {
    const state = fromServer(round([item({ id: "a", completed: true }), item({ id: "b", completed: true })]));
    expect(state.current).toBe(1);
    expect(isLastItem(state)).toBe(true);
  });

  it("zeigt bei falscher Antwort Korrekturen, aber keine Lösung", () => {
    let state = fromServer(round([item()]));
    state = reducer(state, { type: "requested", pending: "attempt" });
    state = reducer(state, {
      type: "attemptSucceeded",
      itemId: "i1",
      result: {
        verdict: "wrong",
        graded_by: "model",
        corrections: [correction],
        completed: false,
        attempts_left: 2,
        solution: null,
      },
    });

    const current = currentItem(state)!;
    expect(state.pending).toBeNull();
    expect(current.feedback?.corrections).toEqual([correction]);
    expect(current.completed).toBe(false);
    expect(current.verdict).toBeNull(); // endgültig erst nach Abschluss
    expect(current.solution).toBeNull();
    expect(attemptsLeft(state, current)).toBe(2);
  });

  it("schließt die Aufgabe mit richtiger Antwort ab und übernimmt die Lösung", () => {
    const state = reducer(fromServer(round([item()])), {
      type: "attemptSucceeded",
      itemId: "i1",
      result: {
        verdict: "correct",
        graded_by: "rule",
        corrections: [],
        completed: true,
        attempts_left: 0,
        solution: "Ayer fui al mercado.",
      },
    });
    const current = currentItem(state)!;
    expect(current.completed).toBe(true);
    expect(current.verdict).toBe("correct");
    expect(current.solution).toBe("Ayer fui al mercado.");
    expect(attemptsLeft(state, current)).toBe(0);
  });

  it("sammelt die Hilfen in Stufenreihenfolge", () => {
    let state = fromServer(round([item()]));
    state = reducer(state, {
      type: "hintSucceeded",
      itemId: "i1",
      result: { level: 1, hint: "Indefinido von 'ir'.", completed: false, solution: null },
    });
    state = reducer(state, {
      type: "hintSucceeded",
      itemId: "i1",
      result: { level: 2, hint: "Ayer …", completed: false, solution: null },
    });
    expect(currentItem(state)?.hints).toEqual(["Indefinido von 'ir'.", "Ayer …"]);
    expect(currentItem(state)?.hint_level).toBe(2);
  });

  it("behält bei Fehlern den Zustand und zeigt die Meldung", () => {
    let state = fromServer(round([item()]));
    state = reducer(state, { type: "requested", pending: "attempt" });
    state = reducer(state, { type: "failed", message: "Keine Verbindung." });
    expect(state.pending).toBeNull();
    expect(state.error).toBe("Keine Verbindung.");
    expect(currentItem(state)?.attempts).toBe(0);
  });

  it("geht nicht über die letzte Aufgabe hinaus", () => {
    let state = fromServer(round([item({ id: "a" }), item({ id: "b", position: 1 })]));
    state = reducer(state, { type: "next" });
    state = reducer(state, { type: "next" });
    expect(currentItem(state)?.id).toBe("b");
  });
});
