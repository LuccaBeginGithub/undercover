import { lazy, Suspense } from "react";
import { label, money } from "./claims";
import type { CopilotStep, PilotReport, ToolKind, Turn } from "./copilot";

const Reply = lazy(() => import("./CopilotReply"));

const glyphs: Record<ToolKind, string> = {
  claim: "▤",
  customer: "◉",
  context: "◇",
  work: "↻",
  memory: "◈",
  action: "↗",
};

function elapsed(start: string, end: string | null) {
  return Math.max(
    0,
    ((end ? Date.parse(end) : Date.now()) - Date.parse(start)) / 1000,
  );
}

function ToolCard({ step }: { readonly step: CopilotStep }) {
  return (
    <details className={"copilot-step " + step.kind}>
      <summary>
        <span className="copilot-tool-icon" aria-label={label(step.kind)}>
          {glyphs[step.kind]}
        </span>
        <span className="copilot-tool-label">
          <strong>{step.name}</strong>
          {step.main_input && <small>{step.main_input}</small>}
        </span>
        <span className={"copilot-step-state " + step.status}>
          {step.status === "working" && (
            <i className="copilot-spinner" aria-hidden="true" />
          )}
          {label(step.status)} ·{" "}
          {elapsed(step.started_at, step.finished_at).toFixed(1)} s
        </span>
      </summary>
      {step.reason && <p>{step.reason}</p>}
      <div className="copilot-tool-detail">
        <small>Input</small>
        <pre>{step.inputs}</pre>
        {step.result && (
          <>
            <small>Result</small>
            <pre>{step.result}</pre>
          </>
        )}
      </div>
    </details>
  );
}

function criterionStatus(met: boolean | null) {
  if (met === null) return "Unavailable";
  return met ? "Met" : "Not met";
}

function Report({ report }: { readonly report: PilotReport }) {
  return (
    <div className="copilot-report">
      <table>
        <caption>Pilot success criteria</caption>
        <thead>
          <tr>
            <th>Criterion</th>
            <th>Target</th>
            <th>Actual</th>
            <th>Result</th>
          </tr>
        </thead>
        <tbody>
          {report.criteria.map((row) => (
            <tr key={row.criterion}>
              <th scope="row">{row.criterion}</th>
              <td>{row.target}</td>
              <td>{row.actual ?? "Unavailable"}</td>
              <td className={row.met ? "criterion-met" : undefined}>
                {criterionStatus(row.met)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {report.detail && <p>{report.detail}</p>}
      {report.evaluation_id && (
        <a href={"#scoreboard/" + report.evaluation_id}>Open evaluation</a>
      )}
    </div>
  );
}

export function CopilotRun({
  turn,
  disabled,
  onConfirm,
}: {
  readonly turn: Turn;
  readonly disabled: boolean;
  readonly onConfirm: (turn: Turn, approved: boolean) => void;
}) {
  const pending = turn.confirmation;
  return (
    <article className="copilot-turn">
      <p className="copilot-user-message">{turn.message}</p>
      {turn.steps.map((step) => (
        <ToolCard key={step.id} step={step} />
      ))}
      {turn.status === "working" && (
        <p className="copilot-progress" role="status">
          <i className="copilot-spinner" aria-hidden="true" /> Copilot is
          working…
        </p>
      )}
      {pending && (
        <section className="copilot-confirm" aria-label="Confirm payment">
          <h3>Confirm payment</h3>
          <a className="identifier" href={"#claims/" + pending.claim_id}>
            {pending.claim_id}
          </a>
          <p>{pending.customer}</p>
          <strong className="copilot-amount">{money(pending.payout)}</strong>
          <p>{pending.reason}</p>
          <div className="copilot-confirm-buttons">
            <button
              type="button"
              className="primary"
              disabled={disabled}
              onClick={() => {
                onConfirm(turn, true);
              }}
            >
              Sign off and pay
            </button>
            <button
              type="button"
              className="copilot-secondary"
              disabled={disabled}
              onClick={() => {
                onConfirm(turn, false);
              }}
            >
              Cancel
            </button>
          </div>
        </section>
      )}
      {turn.error && (
        <div className="copilot-error" role="alert">
          <p>{turn.error}</p>
          {turn.steps.some((step) => step.status === "done" && step.result) && (
            <p>
              Expand the completed tool cards to see the records Copilot
              retrieved.
            </p>
          )}
        </div>
      )}
      {turn.answer && (
        <div className="copilot-reply">
          <Suspense fallback={<p>{turn.answer}</p>}>
            <Reply text={turn.answer} />
          </Suspense>
          {turn.report && <Report report={turn.report} />}
          <p className="copilot-turn-meta" title={turn.model}>
            {turn.calls} model calls · ${turn.cost.toFixed(4)} ·{" "}
            {elapsed(turn.created_at, turn.finished_at).toFixed(1)} s
          </p>
        </div>
      )}
    </article>
  );
}
