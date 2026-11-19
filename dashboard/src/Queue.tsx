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

interface QueueReview {
  status: "running" | "finished" | "interrupted";
  total: number;
  attempted: number;
  needs_retry: number;
}

const progressLabel = {
  running: "Queue review in progress",
  finished: "Queue review finished",
  interrupted: "Queue review interrupted",
};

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
}: {
  readonly data: Awaited<ReturnType<typeof loadQueue>> | undefined;
  readonly refresh: () => void;
}) {
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState("");
  const claims = data?.claims ?? [];
  const review = data?.review;
  const running = review?.status === "running";
  const canStart =
    !starting &&
    !running &&
    !claims.some((row) => row.status === "in_progress") &&
    claims.some((row) => row.status === "waiting");
  async function processQueue() {
    setStarting(true);
    setStartError("");
    try {
      await api<QueueReview>("queue-review", { method: "POST" });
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
        <div>
          <p className="eyebrow">Claims operations</p>
          <h1>Claims queue</h1>
        </div>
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
          </div>
        )}
      </header>
      {startError && <Notice message={startError} />}
      {review && (
        <p className="queue-progress" role="status">
          {progressLabel[review.status]} · {review.attempted} of {review.total}{" "}
          attempted
          {review.needs_retry > 0 && <> · {review.needs_retry} to retry</>}
        </p>
      )}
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
                        {row.decision_outcome
                          ? outcomes[row.decision_outcome]
                          : "No decision"}
                      </td>
                      <td>
                        <Badge status={row.status} />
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
