/**
 * Satztrainer (FR-23, FR-25): Runde starten oder fortsetzen, Sätze übersetzen, Auswertung.
 * Den Stand einer Runde hält der Server; im Gerät liegt nur ihre ID (ADR-13).
 */
import { type FormEvent, useEffect, useRef, useState } from "react";
import { type Api, ApiError, type DrillDirection, type DrillRound, type DrillSummary } from "../api/client";
import { CATEGORY_LABELS, CorrectionCard } from "../components/CorrectionCard";
import { HintIcon } from "../components/Icons";
import { attemptsLeft, completedCount, type DrillState, isLastItem, type ItemView } from "../drill/state";
import { clearSavedRoundId, errorMessage, loadSavedRoundId, saveRoundId, useDrill } from "../drill/useDrill";

const DIRECTIONS: { id: DrillDirection; label: string; text: string }[] = [
  { id: "de_es", label: "Deutsch → Spanisch", text: "Trainiert das Sprechen" },
  { id: "es_de", label: "Spanisch → Deutsch", text: "Trainiert das Verstehen" },
];

const ACCENTS = ["á", "é", "í", "ó", "ú", "ñ", "ü", "¿", "¡"];

type Phase =
  | { kind: "start"; message: string | null }
  | { kind: "loading"; text: string }
  | { kind: "playing"; round: DrillRound };

export function TrainerScreen({ api, hasToken }: { api: Api; hasToken: boolean }) {
  const [phase, setPhase] = useState<Phase>(() =>
    loadSavedRoundId() ? { kind: "loading", text: "Runde wird geladen …" } : { kind: "start", message: null },
  );
  const [direction, setDirection] = useState<DrillDirection>("de_es");

  // Offene Runde automatisch fortsetzen: Der Stand kommt vom Server, nicht aus dem Gerät
  useEffect(() => {
    const savedId = loadSavedRoundId();
    if (!savedId || !hasToken) {
      setPhase({ kind: "start", message: null });
      return;
    }
    let cancelled = false;
    api.getDrill(savedId).then(
      (round) => {
        if (cancelled) return;
        if (round.ended) {
          clearSavedRoundId();
          setPhase({ kind: "start", message: null });
        } else {
          setPhase({ kind: "playing", round });
        }
      },
      (error: unknown) => {
        if (cancelled) return;
        // Runde existiert nicht mehr (zum Beispiel neue Datenbank): vergessen statt endlos scheitern
        if (error instanceof ApiError && error.status === 404) clearSavedRoundId();
        setPhase({ kind: "start", message: errorMessage(error) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [api, hasToken]);

  const start = async () => {
    setPhase({ kind: "loading", text: "Deine Sätze werden geschrieben …" });
    try {
      const round = await api.startDrill(direction);
      saveRoundId(round.round_id);
      setPhase({ kind: "playing", round });
    } catch (error) {
      setPhase({ kind: "start", message: errorMessage(error) });
    }
  };

  const finish = () => {
    clearSavedRoundId();
    setPhase({ kind: "start", message: null });
  };

  if (phase.kind === "loading") {
    return (
      <section className="screen trainer">
        <div className="drill-loading" role="status">
          <div className="drill-skeleton" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <p className="muted">{phase.text}</p>
        </div>
      </section>
    );
  }

  if (phase.kind === "playing") {
    return <DrillRun key={phase.round.round_id} api={api} round={phase.round} onFinished={finish} onRestart={start} />;
  }

  return (
    <section className="screen trainer">
      <h1>Satztrainer</h1>
      <p className="muted">Ganze Alltagssätze übersetzen. Mit Glühbirne, wenn du nicht weiterkommst.</p>
      {!hasToken && <p className="inline-error">Trag zuerst in den Einstellungen dein Token ein.</p>}
      <div className="direction-options" role="radiogroup" aria-label="Richtung">
        {DIRECTIONS.map((d) => (
          <button
            key={d.id}
            type="button"
            role="radio"
            aria-checked={direction === d.id}
            className={`scenario-card ${direction === d.id ? "featured" : ""}`}
            onClick={() => setDirection(d.id)}
          >
            <span>
              <strong>{d.label}</strong>
              <small>{d.text}</small>
            </span>
          </button>
        ))}
      </div>
      {phase.message && <p className="inline-error">{phase.message}</p>}
      <button type="button" className="primary-button wide" onClick={() => void start()} disabled={!hasToken}>
        Runde starten
      </button>
    </section>
  );
}

interface RunProps {
  api: Api;
  round: DrillRound;
  onFinished: () => void;
  onRestart: () => Promise<void>;
}

function DrillRun({ api, round, onFinished, onRestart }: RunProps) {
  const { state, answer, hint, next, end } = useDrill(api, round);
  const item = state.items[state.current];

  if (state.summary) {
    return <DrillSummaryView summary={state.summary} onFinished={onFinished} onRestart={onRestart} />;
  }
  if (!item) {
    // Leere Runde sollte es nicht geben; falls doch, direkt beenden lassen
    return <DrillSummaryView summary={{ items: [], score: 0, max_score: 0, by_category: [] }} onFinished={onFinished} onRestart={onRestart} />;
  }

  const done = completedCount(state);
  return (
    <section className="screen trainer">
      <header className="conversation-header">
        <div className="conversation-title">
          <span>
            Satz {state.current + 1} von {state.items.length} · Nivel {state.level}
          </span>
          <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={state.items.length} aria-valuenow={done}>
            <div style={{ width: `${(done / state.items.length) * 100}%` }} />
          </div>
        </div>
        <button type="button" className="text-button" onClick={() => void end()} disabled={state.pending !== null}>
          {state.pending === "end" ? "…" : "Beenden"}
        </button>
      </header>
      <DrillTask key={item.id} state={state} item={item} onAnswer={answer} onHint={hint} onNext={next} onEnd={end} />
      {state.error && <p className="inline-error center">{state.error}</p>}
    </section>
  );
}

interface TaskProps {
  state: DrillState;
  item: ItemView;
  onAnswer: (text: string) => Promise<void>;
  onHint: () => Promise<void>;
  onNext: () => void;
  onEnd: () => Promise<void>;
}

const VERDICT_TEXT = { correct: "¡Correcto!", almost: "Fast richtig", wrong: "Noch nicht ganz" } as const;

function DrillTask({ state, item, onAnswer, onHint, onNext, onEnd }: TaskProps) {
  const [draft, setDraft] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);
  const toSpanish = state.direction === "de_es";
  const busy = state.pending !== null;
  const left = attemptsLeft(state, item);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const text = draft.trim();
    if (!text || busy || item.completed) return;
    void onAnswer(text);
  };

  // Sonderzeichen an der Cursorposition einfügen (am Rechner fehlen sie auf der Tastatur)
  const insert = (char: string) => {
    const field = input.current;
    const start = field?.selectionStart ?? draft.length;
    const endPos = field?.selectionEnd ?? draft.length;
    setDraft(draft.slice(0, start) + char + draft.slice(endPos));
    requestAnimationFrame(() => {
      field?.focus();
      field?.setSelectionRange(start + char.length, start + char.length);
    });
  };

  return (
    <div className="drill-task">
      <p className="muted drill-instruction">
        {toSpanish ? "Übersetze ins Spanische" : "Übersetze ins Deutsche"}
        {item.is_review && (
          <span className="chip review-chip" title="Kam schon einmal dran und ist jetzt wieder fällig">
            Wiederholung
          </span>
        )}
      </p>
      <p className="drill-prompt" lang={toSpanish ? "de" : "es"}>
        {item.prompt}
      </p>

      {item.hints.length > 0 && (
        <ol className="drill-hints" aria-label="Hilfen">
          {item.hints.map((h, i) => (
            <li key={i}>{h}</li>
          ))}
        </ol>
      )}

      {item.feedback && (
        <div className={`drill-verdict ${item.feedback.verdict}`} role="status">
          <strong>{VERDICT_TEXT[item.feedback.verdict]}</strong>
          {!item.completed && (
            <span>
              {" "}
              · noch {left} {left === 1 ? "Versuch" : "Versuche"}
            </span>
          )}
        </div>
      )}
      {item.feedback?.corrections.map((c, i) => <CorrectionCard key={i} correction={c} />)}

      {item.completed ? (
        <>
          {item.solution && (
            <div className="drill-solution">
              <span className="chip">{CATEGORY_LABELS[item.focus]}</span>
              <p className="muted">{item.feedback ? "Musterlösung" : "Lösung"}</p>
              <p lang={toSpanish ? "es" : "de"}>{item.solution}</p>
            </div>
          )}
          <button
            type="button"
            className="primary-button wide"
            onClick={() => (isLastItem(state) ? void onEnd() : onNext())}
            disabled={busy}
          >
            {isLastItem(state) ? "Zur Auswertung" : "Weiter"}
          </button>
        </>
      ) : (
        <form className="drill-form" onSubmit={submit}>
          <textarea
            ref={input}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) submit(e);
            }}
            placeholder={toSpanish ? "Escribe en español …" : "Auf Deutsch …"}
            rows={3}
            maxLength={300}
            lang={toSpanish ? "es" : "de"}
            autoCapitalize="sentences"
            autoComplete="off"
            spellCheck={false} // die Rechtschreibprüfung würde Fehler vor dem Prüfen verraten
            enterKeyHint="done"
            aria-label="Deine Übersetzung"
            disabled={busy}
          />
          {toSpanish && (
            <div className="accent-row" aria-label="Sonderzeichen">
              {ACCENTS.map((char) => (
                <button key={char} type="button" onClick={() => insert(char)} disabled={busy}>
                  {char}
                </button>
              ))}
            </div>
          )}
          <div className="drill-actions">
            <button
              type="button"
              className="secondary-button hint-button"
              onClick={() => void onHint()}
              disabled={busy}
              aria-label={`Hilfe ${item.hint_level + 1} von 3`}
            >
              <HintIcon /> {item.hint_level === 2 ? "Lösung" : "Hilfe"}
            </button>
            <button type="submit" className="primary-button" disabled={!draft.trim() || busy}>
              {state.pending === "attempt" ? "Prüfe …" : "Prüfen"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

const MARKS = { correct: "✓", almost: "≈", wrong: "✗" } as const;

function DrillSummaryView({
  summary,
  onFinished,
  onRestart,
}: {
  summary: DrillSummary;
  onFinished: () => void;
  onRestart: () => Promise<void>;
}) {
  return (
    <section className="screen summary">
      <h1>{summary.score >= summary.max_score * 0.8 ? "¡Muy bien!" : "¡Sigue así!"}</h1>
      <p className="muted">
        {summary.score.toLocaleString("de-DE")} von {summary.max_score} Punkten
      </p>
      {summary.by_category.length > 0 && (
        <div className="chip-row">
          {summary.by_category.map((c) => (
            <span key={c.category} className="chip">
              {CATEGORY_LABELS[c.category]} · {c.count}
            </span>
          ))}
        </div>
      )}
      <ul className="drill-results">
        {summary.items.map((r) => (
          <li key={r.position} className={r.verdict ?? "open"}>
            <span className="drill-mark" aria-label={r.verdict ?? "nicht gelöst"}>
              {r.verdict ? MARKS[r.verdict] : "–"}
            </span>
            <span>
              <small>{r.prompt}</small>
              <strong>{r.solution}</strong>
              {r.hint_level > 0 && <small>{r.hint_level === 3 ? "Lösung angezeigt" : `${r.hint_level} Hilfe${r.hint_level > 1 ? "n" : ""}`}</small>}
            </span>
          </li>
        ))}
      </ul>
      <div className="button-row">
        <button
          type="button"
          className="primary-button"
          onClick={() => {
            onFinished();
            void onRestart();
          }}
        >
          Neue Runde
        </button>
        <button type="button" className="secondary-button" onClick={onFinished}>
          Fertig
        </button>
      </div>
    </section>
  );
}
