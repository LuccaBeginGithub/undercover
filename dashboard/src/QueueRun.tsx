import { useLocale } from "./i18n/locale";
import { useState } from "react";
import { Badge, Notice } from "./Shared";
import { outcomes, type Outcome } from "./claims";
import {
  maxConcurrency,
  runTone,
  startRun,
  validConcurrency,
  type Run,
} from "./runs";

function DispatchForm({
  available,
  running,
  refresh,
}: {
  readonly available: boolean;
  readonly running: boolean;
  readonly refresh: () => void;
}) {
  const { t } = useLocale();
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const [concurrency, setConcurrency] = useState("3");
  const count = Number(concurrency);
  const busy = starting || running;
  const canStart = !busy && available && validConcurrency(count);

  async function dispatch() {
    setStarting(true);
    setError("");
    try {
      await startRun("dispatches", { concurrency: count });
    } catch (problem) {
      setError(
        problem instanceof Error
          ? problem.message
          : "Unable to start dispatch.",
      );
    } finally {
      refresh();
      setStarting(false);
    }
  }

  return (
    <div className="dispatch-controls">
      <form
        className="dispatch-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (canStart) void dispatch();
        }}
      >
        <div className="field">
          <label htmlFor="dispatch-concurrency">
            {t("Claim agents at once")}
          </label>
          <input
            id="dispatch-concurrency"
            className="field-control"
            type="number"
            min="1"
            max={maxConcurrency}
            required
            value={concurrency}
            disabled={busy}
            onChange={(event) => {
              setConcurrency(event.target.value);
            }}
          />
        </div>
        <button type="submit" className="primary" disabled={!canStart}>
          {busy ? t("Dispatch running…") : t("Start dispatch")}
        </button>
      </form>
      {error && <Notice message={error} />}
    </div>
  );
}

const outcomeCount = {
  approve: "{count} approved",
  decline: "{count} declined",
  refer: "{count} referred",
} as const;

function DispatchSummary({ run }: { readonly run: Run }) {
  const { t, dateTime, cost, seconds, text } = useLocale();
  return (
    <>
      <dl className="run-facts">
        <div>
          <dt>{t("Started")}</dt>
          <dd>
            <time dateTime={run.started_at}>{dateTime(run.started_at)}</time>
          </dd>
        </div>
        <div>
          <dt>{t("Use time")}</dt>
          <dd className="numeric">{seconds(run.seconds)}</dd>
        </div>
        <div>
          <dt>{t("Model cost")}</dt>
          <dd className="numeric">{cost(run.cost)}</dd>
        </div>
        <div>
          <dt>{t("Claims")}</dt>
          <dd className="numeric">{run.items.length}</dd>
        </div>
      </dl>
      <div className="dispatch-outcomes" aria-label={t("Dispatch outcomes")}>
        {(Object.keys(outcomes) as Outcome[]).map((outcome) => (
          <Badge
            key={outcome}
            tone={outcome}
            text={t(outcomeCount[outcome], { count: run.outcomes[outcome] })}
          />
        ))}
      </div>
      {run.stop_reason && <p className="muted">{text(run.stop_reason)}</p>}
      {run.missing_usage > 0 && (
        <p className="muted">
          {t("Cost unavailable for {count} model replies.", {
            count: run.missing_usage,
          })}
        </p>
      )}
    </>
  );
}

function DispatchClaims({ run }: { readonly run: Run }) {
  const { t, dateTime, status, outcome, money, seconds, cost } = useLocale();
  return (
    <div
      className="table-scroll run-table-scroll"
      role="region"
      aria-label={t("Dispatch claims")}
    >
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">{t("Claim")}</th>
            <th scope="col">{t("Status")}</th>
            <th scope="col">{t("Decision")}</th>
            <th scope="col" className="amount">
              {t("Payout")}
            </th>
            <th scope="col">{t("Started")}</th>
            <th scope="col" className="amount">
              {t("Work time")}
            </th>
            <th scope="col" className="amount">
              {t("Model cost")}
            </th>
          </tr>
        </thead>
        <tbody>
          {run.items.map((item) => (
            <tr key={item.claim_id}>
              <th scope="row">
                <a className="identifier" href={"#claims/" + item.claim_id}>
                  {item.claim_id}
                </a>
              </th>
              <td>
                <Badge tone={item.status} text={status(item.status)} />
              </td>
              <td>
                <Badge
                  tone={item.outcome ?? "no_decision"}
                  text={outcome(item.outcome)}
                />
              </td>
              <td className="numeric">
                {item.cents === null ? "—" : money(item.cents / 100)}
              </td>
              <td>
                {item.started_at ? (
                  <time dateTime={item.started_at}>
                    {dateTime(item.started_at)}
                  </time>
                ) : (
                  "—"
                )}
              </td>
              <td className="numeric">
                {item.started_at ? seconds(item.seconds) : "—"}
              </td>
              <td className="numeric">
                {item.started_at ? cost(item.cost) : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function QueueRun({
  run,
  available,
  refresh,
}: {
  readonly run: Run | null;
  readonly available: boolean;
  readonly refresh: () => void;
}) {
  const { t, label } = useLocale();
  const running = run?.status === "running" && !run.recoverable;
  return (
    <section className="panel table-panel" aria-labelledby="run-heading">
      <div className="panel-heading dispatch-heading">
        <div>
          <h2 id="run-heading">{t("Dispatch")}</h2>
          {run && (
            <div className="dispatch-status" role="status">
              <Badge
                tone={run.recoverable ? "needs_handler" : runTone[run.status]}
                text={
                  run.recoverable ? t("Recovery needed") : label(run.status)
                }
              />
              <span>{t("{count} agents", { count: run.concurrency })}</span>
            </div>
          )}
        </div>
        <DispatchForm
          available={available}
          running={running}
          refresh={refresh}
        />
      </div>
      {run ? (
        <DispatchSummary run={run} />
      ) : (
        <p className="empty">
          {available
            ? t("Start a dispatch to process eligible claims.")
            : t("No claims are ready for dispatch.")}
        </p>
      )}
      {!!run?.items.length && <DispatchClaims run={run} />}
    </section>
  );
}
