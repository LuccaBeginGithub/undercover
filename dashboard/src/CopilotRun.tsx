import { useLocale, type Locale } from "./i18n/locale";
import { lazy, Suspense } from "react";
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
  const { t, label, seconds, text, language } = useLocale();
  const tool =
    language === "en"
      ? step.name
      : text(step.name.replace(/^undercover-context___/, ""));
  return (
    <details className={"copilot-step " + step.kind}>
      <summary>
        <span className="copilot-tool-icon" aria-label={label(step.kind)}>
          {glyphs[step.kind]}
        </span>
        <span className="copilot-tool-label">
          <strong title={tool === step.name ? undefined : step.name}>
            {tool}
          </strong>
          {step.main_input && <small>{step.main_input}</small>}
        </span>
        <span className={"copilot-step-state " + step.status}>
          {step.status === "working" && (
            <i className="copilot-spinner" aria-hidden="true" />
          )}
          {label(step.status)} ·{" "}
          {seconds(elapsed(step.started_at, step.finished_at))}
        </span>
      </summary>
      {step.reason && <p>{text(step.reason)}</p>}
      <div className="copilot-tool-detail">
        <small>{t("Input")}</small>
        <pre>{step.inputs}</pre>
        {step.result && (
          <>
            <small>{t("Result")}</small>
            <pre>{step.result}</pre>
          </>
        )}
      </div>
    </details>
  );
}

function criterionStatus(t: Locale["t"], met: boolean | null) {
  if (met === null) return t("Unavailable");
  return met ? t("Met") : t("Not met");
}

function reportValue(locale: Locale, value: string) {
  const target = /^All above (\$[\d,.]+) signed off$/.exec(value);
  if (target)
    return locale.t("All above {amount} signed off", { amount: target[1] });
  const count = /^(\d+) of (\d+) signed off$/.exec(value);
  if (count)
    return locale.t("{signed} of {total} signed off", {
      signed: count[1],
      total: count[2],
    });
  return locale.text(value);
}

function Report({ report }: { readonly report: PilotReport }) {
  const locale = useLocale();
  const { t, text } = locale;
  return (
    <div className="copilot-report">
      <table>
        <caption>{t("Pilot success criteria")}</caption>
        <thead>
          <tr>
            <th>{t("Criterion")}</th>
            <th>{t("Target")}</th>
            <th>{t("Actual")}</th>
            <th>{t("Result")}</th>
          </tr>
        </thead>
        <tbody>
          {report.criteria.map((row) => (
            <tr key={row.criterion}>
              <th scope="row">{text(row.criterion)}</th>
              <td>{reportValue(locale, row.target)}</td>
              <td>
                {row.actual
                  ? reportValue(locale, row.actual)
                  : t("Unavailable")}
              </td>
              <td className={row.met ? "criterion-met" : undefined}>
                {criterionStatus(t, row.met)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {report.detail && <p>{text(report.detail)}</p>}
      {report.evaluation_id && (
        <a href={"#scoreboard/" + report.evaluation_id}>
          {t("Open evaluation")}
        </a>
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
  const { t, text, money, cost, seconds } = useLocale();
  const pending = turn.confirmation;
  const answer = turn.report && turn.answer ? text(turn.answer) : turn.answer;
  return (
    <article className="copilot-turn">
      <p className="copilot-user-message">{turn.message}</p>
      {turn.steps.map((step) => (
        <ToolCard key={step.id} step={step} />
      ))}
      {turn.status === "working" && (
        <p className="copilot-progress" role="status">
          <i className="copilot-spinner" aria-hidden="true" />
          {t("Copilot is working…")}
        </p>
      )}
      {pending && (
        <section className="copilot-confirm" aria-label={t("Confirm payment")}>
          <h3>{t("Confirm payment")}</h3>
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
              {t("Sign off and pay")}
            </button>
            <button
              type="button"
              className="copilot-secondary"
              disabled={disabled}
              onClick={() => {
                onConfirm(turn, false);
              }}
            >
              {t("Cancel")}
            </button>
          </div>
        </section>
      )}
      {turn.error && (
        <div className="copilot-error" role="alert">
          <p>{text(turn.error)}</p>
          {turn.steps.some((step) => step.status === "done" && step.result) && (
            <p>
              {t(
                "Expand the completed tool cards to see the records Copilot retrieved.",
              )}
            </p>
          )}
        </div>
      )}
      {answer && (
        <div className="copilot-reply">
          <Suspense fallback={<p>{answer}</p>}>
            <Reply text={answer} />
          </Suspense>
          {turn.report && <Report report={turn.report} />}
          <p className="copilot-turn-meta" title={turn.model}>
            {t("{calls} model calls · {cost} · {duration}", {
              calls: turn.calls,
              cost: cost(turn.cost),
              duration: seconds(elapsed(turn.created_at, turn.finished_at)),
            })}
          </p>
        </div>
      )}
    </article>
  );
}
