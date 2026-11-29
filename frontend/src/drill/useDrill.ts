/**
 * Verbindet den Reducer mit der API. Im Gerät wird nur die ID der laufenden Runde gespeichert
 * (ADR-13); beim Fortsetzen kommt der Stand vom Server.
 */
import { useCallback, useReducer } from "react";
import { ApiError, type Api, type DrillRound } from "../api/client";
import { currentItem, fromServer, reducer } from "./state";

const STORAGE_KEY = "tutor.drill.roundId.v1";

export function loadSavedRoundId(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

export function saveRoundId(roundId: string): void {
  try {
    localStorage.setItem(STORAGE_KEY, roundId);
  } catch {
    // ohne Speicher lässt sich die Runde nur nicht fortsetzen, sie läuft trotzdem
  }
}

export function clearSavedRoundId(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignorieren
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Unerwarteter Fehler. Versuch es noch einmal.";
}

export function useDrill(api: Api, round: DrillRound) {
  const [state, dispatch] = useReducer(reducer, round, fromServer);
  const { roundId } = state;
  const item = currentItem(state);
  const itemId = item?.id;

  const answer = useCallback(
    async (text: string) => {
      if (!itemId) return;
      dispatch({ type: "requested", pending: "attempt" });
      try {
        const result = await api.submitDrillAnswer(roundId, itemId, text);
        dispatch({ type: "attemptSucceeded", itemId, result });
      } catch (error) {
        dispatch({ type: "failed", message: errorMessage(error) });
      }
    },
    [api, roundId, itemId],
  );

  const hint = useCallback(async () => {
    if (!itemId) return;
    dispatch({ type: "requested", pending: "hint" });
    try {
      const result = await api.revealDrillHint(roundId, itemId);
      dispatch({ type: "hintSucceeded", itemId, result });
    } catch (error) {
      dispatch({ type: "failed", message: errorMessage(error) });
    }
  }, [api, roundId, itemId]);

  const next = useCallback(() => dispatch({ type: "next" }), []);

  const end = useCallback(async () => {
    dispatch({ type: "requested", pending: "end" });
    try {
      dispatch({ type: "endSucceeded", summary: await api.endDrill(roundId) });
    } catch (error) {
      dispatch({ type: "failed", message: errorMessage(error) });
    }
  }, [api, roundId]);

  return { state, answer, hint, next, end };
}
