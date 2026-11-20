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
import { QueueRun, type QueueReview } from "./QueueRun";

async function loadQueue() {
  const [claims, review] = await Promise.all([
    api<QueueRow[]>("claims"),
    api<QueueReview | null>("queue-review"),
  ]);
  return { claims, review };
}

function QueueHeader({
  data,
  refresh,
  onStarted,
}: {
  readonly data: Awaited<ReturnType<typeof loadQueue>> | undefined;
  readonly refresh: () => void;
  readonly onStarted: (review: QueueReview) => void;
}) {
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState("");
  const [trialLimit, setTrialLimit] = useState("5");
  const claims = data?.claims ?? [];
  const review = data?.review;
  const running = review?.status === "running";
  const canStart =
    !starting &&
    !running &&
    !claims.some((row) => row.status === "in_progress") &&
    claims.some((row) => row.status === "waiting");
  const limit = Number(trialLimit);
  const validLimit = Number.isSafeInteger(limit) && limit > 0;
  async function processQueue(cap?: number) {
    setStarting(true);
    setStartError("");
    try {
      const review = await (cap === undefined
        ? api<QueueReview>("queue-review", { method: "POST" })
        : api<QueueReview>("queue-review/capped", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ max_claims: cap }),
          }));
      onStarted(review);
    } catch (e) {
      setStartError(
        e instanceof Error ? e.message : "Unable to start the queue.",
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
          <div className="queue-actions">
            <span className="counter">{claims.length} claims</span>
            <button
              type="button"
              className="primary"
              disabled={!canStart}
              onClick={() => {
                void processQueue();
              }}
            >
              {starting || running ? "Processing queue…" : "Process queue"}
            </button>
            <form
              className="trial-actions"
              onSubmit={(event) => {
                event.preventDefault();
                if (canStart && validLimit) void processQueue(limit);
              }}
            >
              <label htmlFor="trial-limit">Trial limit</label>
              <input
                id="trial-limit"
                type="number"
                min="1"
                step="1"
                required
                value={trialLimit}
                disabled={!canStart}
                onChange={(event) => {
                  setTrialLimit(event.target.value);
                }}
              />
              <button
                type="submit"
                className="secondary"
                disabled={!canStart || !validLimit}
              >
                Run trial
              </button>
            </form>
          </div>
        )}
      </header>
      {startError && <Notice message={startError} />}
    </>
  );
}

export function Queue() {
  const { data, error, refresh, setData } = useResource(loadQueue, 2000);
  const [filter, setFilter] = useState<Status | null>(null);
  const claims = data?.claims ?? [];
  const rows = claims.filter((row) => !filter || row.status === filter);
  return (
    <>
      <QueueHeader
        data={data}
        refresh={refresh}
        onStarted={(review) => {
          setData((current) => current && { ...current, review });
        }}
      />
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
          {data.review && <QueueRun review={data.review} />}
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
