import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Api, DrillRound } from "../api/client";
import { ApiError } from "../api/client";
import { TrainerScreen } from "./TrainerScreen";

const ROUND: DrillRound = {
  round_id: "r1",
  direction: "de_es",
  cefr_level: "A1",
  max_attempts: 3,
  ended: false,
  items: [
    {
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
    },
  ],
};

function fakeApi(overrides: Partial<Api> = {}): Api {
  return {
    startDrill: vi.fn().mockResolvedValue(ROUND),
    getDrill: vi.fn().mockResolvedValue(ROUND),
    submitDrillAnswer: vi.fn().mockResolvedValue({
      verdict: "correct",
      graded_by: "rule",
      corrections: [],
      completed: true,
      attempts_left: 0,
      solution: "Ayer fui al mercado.",
    }),
    revealDrillHint: vi.fn().mockResolvedValue({
      level: 1,
      hint: "Abgeschlossene Handlung: Indefinido.",
      completed: false,
      solution: null,
    }),
    endDrill: vi.fn().mockResolvedValue({
      items: [
        {
          position: 0,
          prompt: "Gestern bin ich auf den Markt gegangen.",
          solution: "Ayer fui al mercado.",
          verdict: "correct",
          hint_level: 1,
          points: 0.75,
        },
      ],
      score: 0.75,
      max_score: 1,
      by_category: [],
    }),
    ...overrides,
  } as unknown as Api;
}

beforeEach(() => localStorage.clear());
afterEach(cleanup);

describe("Trainer-Bildschirm", () => {
  it("spielt eine Runde von Start bis Auswertung", async () => {
    const user = userEvent.setup();
    const api = fakeApi();
    render(<TrainerScreen api={api} hasToken />);

    await user.click(screen.getByRole("button", { name: "Runde starten" }));
    expect(await screen.findByText("Gestern bin ich auf den Markt gegangen.")).toBeTruthy();
    expect(localStorage.getItem("tutor.drill.roundId.v1")).toBe("r1"); // nur die ID im Gerät

    await user.click(screen.getByRole("button", { name: "Hilfe 1 von 3" }));
    expect(await screen.findByText("Abgeschlossene Handlung: Indefinido.")).toBeTruthy();

    await user.type(screen.getByLabelText("Deine Übersetzung"), "Ayer fui al mercado");
    await user.click(screen.getByRole("button", { name: "Prüfen" }));
    expect(await screen.findByText("¡Correcto!")).toBeTruthy();
    expect(screen.getByText("Ayer fui al mercado.")).toBeTruthy();
    expect(api.submitDrillAnswer).toHaveBeenCalledWith("r1", "i1", "Ayer fui al mercado");

    await user.click(screen.getByRole("button", { name: "Zur Auswertung" }));
    expect(await screen.findByText("0,75 von 1 Punkten")).toBeTruthy();

    await user.click(screen.getByRole("button", { name: "Fertig" }));
    expect(localStorage.getItem("tutor.drill.roundId.v1")).toBeNull();
  });

  it("setzt eine offene Runde mit dem Stand vom Server fort", async () => {
    localStorage.setItem("tutor.drill.roundId.v1", "r1");
    const api = fakeApi();
    render(<TrainerScreen api={api} hasToken />);

    expect(await screen.findByText("Gestern bin ich auf den Markt gegangen.")).toBeTruthy();
    expect(api.getDrill).toHaveBeenCalledWith("r1");
    expect(api.startDrill).not.toHaveBeenCalled();
  });

  it("vergisst eine Runde, die es auf dem Server nicht mehr gibt", async () => {
    localStorage.setItem("tutor.drill.roundId.v1", "weg");
    const api = fakeApi({
      getDrill: vi.fn().mockRejectedValue(new ApiError(404, "drill_round_not_found", "Diese Runde gibt es nicht mehr.")),
    });
    render(<TrainerScreen api={api} hasToken />);

    expect(await screen.findByText("Diese Runde gibt es nicht mehr.")).toBeTruthy();
    expect(localStorage.getItem("tutor.drill.roundId.v1")).toBeNull();
  });

  it("fügt Sonderzeichen an der Cursorposition ein", async () => {
    const user = userEvent.setup();
    render(<TrainerScreen api={fakeApi()} hasToken />);
    await user.click(screen.getByRole("button", { name: "Runde starten" }));
    const field = await screen.findByLabelText<HTMLTextAreaElement>("Deine Übersetzung");

    await user.type(field, "Que tal?");
    field.setSelectionRange(0, 0);
    await user.click(screen.getByRole("button", { name: "¿" }));

    expect(field.value).toBe("¿Que tal?");
  });
});
