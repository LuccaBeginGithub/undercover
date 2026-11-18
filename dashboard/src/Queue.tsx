import { useState } from "react";
import { api, useResource } from "./api";
import {
  date,
  label,
  money,
  statuses,
  type QueueRow,
  type Status,
} from "./claims";
import { Badge, Notice } from "./Shared";

const loadQueue = () => api<QueueRow[]>("claims");
export function Queue() {
  const { data, error, refresh } = useResource(loadQueue, 2000);
  const [filter, setFilter] = useState<Status | null>(null);
  const rows = data?.filter((row) => !filter || row.status === filter) ?? [];
  return (
    <>
      <header className="page-title">
        <div>
          <p className="eyebrow">Claims operations</p>
          <h1>Claims queue</h1>
        </div>
        {data && <span className="counter">{data.length} claims</span>}
      </header>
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
                  {data.filter((c) => c.status === status).length}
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
