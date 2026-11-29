import { useState } from "react";
import { Badge, Notice } from "./Shared";
import {
  dateTime,
  label,
  money,
  outcomes,
  statuses,
  type Outcome,
} from "./claims";
import {
  cost,
  maxConcurrency,
  runTone,
  seconds,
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
          <label htmlFor="dispatch-concurrency">Claim agents at once</label>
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
          {busy ? "Dispatch running…" : "Start dispatch"}
        </button>
      </form>
      {error && <Notice message={error} />}
    </div>
  );
}

function DispatchSummary({ run }: { readonly run: Run }) {
  return (
    <>
      <dl className="run-facts">
        <div>
          <dt>Started</dt>
          <dd>
            <time dateTime={run.started_at}>{dateTime(run.started_at)}</time>
          </dd>
        </div>
        <div>
          <dt>Use time</dt>
          <dd className="numeric">{seconds(run.seconds)}</dd>
        </div>
        <div>
          <dt>Model cost</dt>
          <dd className="numeric">{cost(run.cost)}</dd>
        </div>
        <div>
          <dt>Claims</dt>
          <dd className="numeric">{run.items.length}</dd>
        </div>
      </dl>
      <div className="dispatch-outcomes" aria-label="Dispatch outcomes">
        {(Object.keys(outcomes) as Outcome[]).map((outcome) => (
          <Badge
            key={outcome}
            tone={outcome}
            text={`${String(run.outcomes[outcome])} ${outcomes[outcome].toLowerCase()}`}
          />
        ))}
      </div>
      {run.stop_reason && <p className="muted">{run.stop_reason}</p>}
      {run.missing_usage > 0 && (
        <p className="muted">
          Cost unavailable for {run.missing_usage} model replies.
        </p>
      )}
    </>
  );
}

function DispatchClaims({ run }: { readonly run: Run }) {
  return (
    <div
      className="table-scroll run-table-scroll"
      role="region"
      aria-label="Dispatch claims"
    >
      <table className="data-table">
        <thead>
          <tr>
            <th scope="col">Claim</th>
            <th scope="col">Status</th>
            <th scope="col">Decision</th>
            <th scope="col" className="amount">
              Payout
            </th>
            <th scope="col">Started</th>
            <th scope="col" className="amount">
              Work time
            </th>
            <th scope="col" className="amount">
              Model cost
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
                <Badge tone={item.status} text={statuses[item.status]} />
              </td>
              <td>
                <Badge
                  tone={item.outcome ?? "no_decision"}
                  text={item.outcome ? outcomes[item.outcome] : "No decision"}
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
  const running = run?.status === "running" && !run.recoverable;
  return (
    <section className="panel table-panel" aria-labelledby="run-heading">
      <div className="panel-heading dispatch-heading">
        <div>
          <h2 id="run-heading">Dispatch</h2>
          {run && (
            <div className="dispatch-status" role="status">
              <Badge
                tone={run.recoverable ? "needs_handler" : runTone[run.status]}
                text={run.recoverable ? "Recovery needed" : label(run.status)}
              />
              <span>{run.concurrency} agents</span>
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
            ? "Start a dispatch to process eligible claims."
            : "No claims are ready for dispatch."}
        </p>
      )}
      {!!run?.items.length && <DispatchClaims run={run} />}
    </section>
  );
}
