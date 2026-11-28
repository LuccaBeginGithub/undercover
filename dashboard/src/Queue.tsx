import { useState } from "react";
import { api, useResource } from "./api";
import {
  date,
  label,
  money,
  outcomes,
  statuses,
  type QueueRow,
  type Status,
} from "./claims";
import { Badge, Notice } from "./Shared";
import { QueueRun } from "./QueueRun";
import { maxConcurrency, startRun, validConcurrency, type Run } from "./runs";

async function loadQueue() {
  const [claims, run] = await Promise.all([
    api<QueueRow[]>("claims"),
    api<Run | null>("dispatches/latest"),
  ]);
  return { claims, run };
}

function QueueHeader({
  data,
  refresh,
}: {
  readonly data: Awaited<ReturnType<typeof loadQueue>> | undefined;
  readonly refresh: () => void;
}) {
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState("");
  const [concurrency, setConcurrency] = useState("3");
  const claims = data?.claims ?? [];
  const running = data?.run?.status === "running" && !data.run.recoverable;
  const available = claims.some((row) =>
    ["waiting", "in_progress", "sent_back"].includes(row.status),
  );
  const count = Number(concurrency);
  const canStart =
    !starting && !running && available && validConcurrency(count);

  async function dispatch() {
    setStarting(true);
    setStartError("");
    try {
      await startRun("dispatches", { concurrency: count });
    } catch (error) {
      setStartError(
        error instanceof Error ? error.message : "Unable to start dispatch.",
      );
    } finally {
      refresh();
      setStarting(false);
    }
  }

  return (
    <>
      <header className="page-title">
        <h1>Claims queue</h1>
        {data && (
          <form
            className="queue-actions"
            onSubmit={(event) => {
              event.preventDefault();
              if (canStart) void dispatch();
            }}
          >
            <span className="counter">{claims.length} claims</span>
            <label htmlFor="dispatch-concurrency">Claim agents</label>
            <input
              id="dispatch-concurrency"
              type="number"
              min="1"
              max={maxConcurrency}
              required
              value={concurrency}
              disabled={starting || running}
              onChange={(event) => {
                setConcurrency(event.target.value);
              }}
            />
            <button type="submit" className="primary" disabled={!canStart}>
              {starting || running ? "Dispatch running…" : "Start dispatch"}
            </button>
          </form>
        )}
      </header>
      {startError && <Notice message={startError} />}
    </>
  );
}

export function Queue() {
  const { data, error, refresh } = useResource(loadQueue, 2000);
  const [filter, setFilter] = useState<Status | null>(null);
  const claims = data?.claims ?? [];
  const rows = claims.filter((row) => !filter || row.status === filter);
  return (
    <>
      <QueueHeader data={data} refresh={refresh} />
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">Loading queue…</p>}
      {data && (
        <>
          <div className="metrics" aria-label="Filter claims by status">
            {(Object.keys(statuses) as Status[]).map((status) => (
              <button
                key={status}
                type="button"
                className={"metric " + status}
                aria-pressed={filter === status}
                onClick={() => {
                  setFilter(filter === status ? null : status);
                }}
              >
                <span>
                  <i className="dot" />
                  {statuses[status]}
                </span>
                <strong>
                  {claims.filter((c) => c.status === status).length}
                </strong>
              </button>
            ))}
          </div>
          {data.run && <QueueRun run={data.run} />}
          <section className="panel queue">
            <div className="section-head">
              <h2>{filter ? statuses[filter] + " claims" : "All claims"}</h2>
              {filter && (
                <button
                  className="text-button"
                  onClick={() => {
                    setFilter(null);
                  }}
                >
                  Show all claims
                </button>
              )}
            </div>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Claim</th>
                    <th>Customer</th>
                    <th>Claim type</th>
                    <th>Submitted</th>
                    <th className="amount">Requested</th>
                    <th>Decision</th>
                    <th className="amount">Payout</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.claim_id}>
                      <td>
                        <a
                          className="identifier"
                          href={"#claims/" + row.claim_id}
                        >
                          {row.claim_id}
                        </a>
                      </td>
                      <td>{row.customer_name}</td>
                      <td>{label(row.claim_type)}</td>
                      <td>{date(row.submitted_on)}</td>
                      <td className="amount numeric">
                        {money(row.amount_claimed)}
                      </td>
                      <td>
                        <Badge
                          tone={row.decision_outcome ?? "no_decision"}
                          text={
                            row.decision_outcome
                              ? outcomes[row.decision_outcome]
                              : "No decision"
                          }
                        />
                      </td>
                      <td className="amount numeric">
                        {row.payout === null ? "—" : money(row.payout)}
                      </td>
                      <td>
                        <Badge tone={row.status} text={statuses[row.status]} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!rows.length && <p className="empty">No claims in this view.</p>}
          </section>
        </>
      )}
    </>
  );
}
