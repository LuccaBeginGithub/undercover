import { useCallback, useEffect, useRef, useState } from "react";
import { api, useResource } from "./api";
import {
  date,
  label,
  money,
  outcomes,
  queueChangeEvent,
  statuses,
  type QueueRow,
  type Status,
} from "./claims";
import { Badge, Notice } from "./Shared";
import { Icon } from "./Icon";
import { QueueRun } from "./QueueRun";
import type { Run } from "./runs";

async function loadQueue() {
  const [claims, run] = await Promise.all([
    api<QueueRow[]>("claims"),
    api<Run | null>("dispatches/latest"),
  ]);
  return { claims, run };
}

const reviewPickupWindow = 15_000;

function useQueue() {
  const resumeUntil = useRef(0);
  const poll = useCallback((data?: Awaited<ReturnType<typeof loadQueue>>) => {
    if (!data || document.visibilityState === "hidden") return 0;
    const dispatch = data.run?.status === "running" && !data.run.recoverable;
    const reviewing = data.claims.some((row) => row.review_active);
    const awaitingPickup =
      resumeUntil.current > Date.now() &&
      data.claims.some((row) => row.status === "sent_back");
    return dispatch || reviewing || awaitingPickup ? 2000 : 0;
  }, []);
  const resource = useResource(loadQueue, poll);
  const { refresh } = resource;
  useEffect(() => {
    function onVisible() {
      if (document.visibilityState === "visible") refresh();
    }
    function onChange(event: Event) {
      if ((event as CustomEvent<boolean>).detail)
        resumeUntil.current = Date.now() + reviewPickupWindow;
      refresh();
    }
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener(queueChangeEvent, onChange);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener(queueChangeEvent, onChange);
    };
  }, [refresh]);
  return resource;
}

function ClaimList({
  rows,
  filter,
  reset,
}: {
  readonly rows: QueueRow[];
  readonly filter: Status | null;
  readonly reset: () => void;
}) {
  return (
    <section className="panel table-panel" aria-labelledby="claim-list">
      <div className="panel-heading">
        <h2 id="claim-list">
          {filter ? statuses[filter] + " claims" : "Claim list"}
        </h2>
        {filter && (
          <button className="text-button" onClick={reset}>
            Show all claims
          </button>
        )}
      </div>
      {rows.length ? (
        <div className="table-scroll" role="region" aria-label="Claims">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Claim</th>
                <th scope="col">Customer</th>
                <th scope="col" className="claim-summary">
                  Claim summary
                </th>
                <th scope="col">Submitted</th>
                <th scope="col" className="amount">
                  Requested
                </th>
                <th scope="col">Decision</th>
                <th scope="col" className="amount">
                  Payout
                </th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.claim_id}>
                  <th scope="row">
                    <a className="identifier" href={"#claims/" + row.claim_id}>
                      {row.claim_id}
                    </a>
                  </th>
                  <td>{row.customer_name}</td>
                  <td className="claim-summary">
                    {row.summary || "—"}
                    <small>{label(row.claim_type)}</small>
                  </td>
                  <td>
                    <time dateTime={row.submitted_on}>
                      {date(row.submitted_on)}
                    </time>
                  </td>
                  <td className="numeric">{money(row.amount_claimed)}</td>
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
                  <td className="numeric">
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
      ) : (
        <p className="empty">No claims in this view.</p>
      )}
    </section>
  );
}

export function Queue() {
  const { data, error, refresh } = useQueue();
  const [filter, setFilter] = useState<Status | null>(null);
  const claims = data?.claims ?? [];
  const rows = claims.filter((row) => !filter || row.status === filter);
  return (
    <div className="stack dashboard-page queue-page">
      <header className="page-title">
        <h1>Claims queue</h1>
        <div className="queue-actions">
          {data && <span className="count-pill">{claims.length} claims</span>}
          <button
            type="button"
            className="icon-button refresh-button"
            aria-label="Refresh queue"
            title="Refresh queue"
            onClick={refresh}
          >
            <Icon name="refresh" />
          </button>
        </div>
      </header>
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">Loading queue…</p>}
      {data && (
        <>
          <div
            className="metrics"
            role="group"
            aria-label="Filter claims by status"
          >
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
                  <i className="dot" aria-hidden="true" />
                  {statuses[status]}
                </span>
                <strong>
                  {claims.filter((row) => row.status === status).length}
                </strong>
              </button>
            ))}
          </div>
          <QueueRun
            run={data.run}
            available={claims.some((row) =>
              ["waiting", "in_progress", "sent_back"].includes(row.status),
            )}
            refresh={refresh}
          />
          <ClaimList
            rows={rows}
            filter={filter}
            reset={() => {
              setFilter(null);
            }}
          />
        </>
      )}
    </div>
  );
}
