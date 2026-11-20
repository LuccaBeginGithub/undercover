import { useCallback, useState } from "react";
import { api, useResource } from "./api";
import {
  date,
  label,
  money,
  statuses,
  type Claim,
  type Handler,
  type Step,
} from "./claims";
import { Badge, Notice } from "./Shared";
import { Evidence } from "./Evidence";

function Decision({
  claim,
  handlers,
}: {
  readonly claim: Claim;
  readonly handlers: Handler[];
}) {
  const { decision, payment } = claim;
  if (claim.status === "needs_handler")
    return (
      <p>Two reviews ended without a decision. Check the review activity.</p>
    );
  if (!decision)
    return (
      <p>
        {claim.status === "in_progress"
          ? "Review underway."
          : "Awaiting review."}
      </p>
    );
  const handler = handlers.find((h) => h.handler_id === payment?.handler_id);
  return (
    <>
      <p className="outcome">{label(decision.outcome)}</p>
      <p>{decision.reason}</p>
      <p className="citation">{decision.section}</p>
      {(decision.manual_sections?.length ?? 0) > 0 && (
        <p className="citation">
          Claims manual {decision.manual_version} ·{" "}
          {decision.manual_sections?.join(", ")}
        </p>
      )}
      {decision.calculation && decision.calculation !== decision.reason && (
        <p>{decision.calculation}</p>
      )}
      {decision.outcome === "approve" && (
        <div className="payout">
          <small>Approved payout</small>
          <strong>{money(decision.payout)}</strong>
          {payment ? (
            <p>
              Simulated payment recorded{handler ? " · " + handler.name : ""}
            </p>
          ) : (
            <p>
              {claim.status === "waiting_for_sign_off"
                ? "Payment held for sign-off"
                : "Payment pending"}
            </p>
          )}
        </div>
      )}
    </>
  );
}
export function ClaimView({ id }: { readonly id: string }) {
  const path = "claims/" + encodeURIComponent(id);
  const load = useCallback(async () => {
    const [claim, activity, handlers] = await Promise.all([
      api<Claim>(path),
      api<Step[]>(path + "/activity"),
      api<Handler[]>("handlers"),
    ]);
    return { claim, activity, handlers };
  }, [path]);
  const { data, error, refresh } = useResource(load, 1000);
  const [handler, setHandler] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  async function act(action: "run" | "sign-off") {
    setProblem("");
    setBusy(true);
    try {
      await api(path + "/" + action, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body:
          action === "sign-off"
            ? JSON.stringify({ handler_id: handler })
            : undefined,
      });
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "Action failed.");
    } finally {
      refresh();
      setBusy(false);
    }
  }
  if (!data)
    return error ? (
      <Notice message={error} retry={refresh} />
    ) : (
      <p role="status">Loading claim…</p>
    );
  const { claim, activity, handlers } = data;
  return (
    <>
      <a className="back" href="#queue">
        ← Claims queue
      </a>
      <header className="case-head">
        <div className="case-label">
          <span className="identifier">{id}</span>
          <Badge tone={claim.status} text={statuses[claim.status]} />
        </div>
        <h1>{claim.summary}</h1>
        <p>
          {claim.customer.name}
          <span> · </span>
          {date(claim.submitted_on)}
          <span> · </span>
          {money(claim.amount_claimed)} requested
        </p>
      </header>
      {(error || problem) && <Notice message={problem || error} />}
      <div className="case-grid">
        <Evidence claim={claim} />
        <aside className="stack">
          <section className="panel">
            <h2>Decision</h2>
            <Decision claim={claim} handlers={handlers} />
            {claim.status === "waiting" && (
              <button
                className="primary"
                disabled={busy}
                onClick={() => {
                  void act("run");
                }}
              >
                Start review
              </button>
            )}
            {claim.status === "waiting_for_sign_off" && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void act("sign-off");
                }}
              >
                <label htmlFor="handler">Signing handler</label>
                <select
                  id="handler"
                  required
                  value={handler}
                  onChange={(e) => {
                    setHandler(e.target.value);
                  }}
                >
                  <option value="">Select a handler</option>
                  {handlers
                    .filter((h) => h.can_approve_over_limit)
                    .map((h) => (
                      <option key={h.handler_id} value={h.handler_id}>
                        {h.name}
                      </option>
                    ))}
                </select>
                <button className="primary" disabled={!handler || busy}>
                  Sign off payment
                </button>
              </form>
            )}
          </section>
          <section className="panel">
            <h2>Review activity</h2>
            {activity.length ? (
              <ol className="timeline">
                {activity.map((s) => (
                  <li key={s.id}>
                    <span>{s.message}</span>
                    <small>{s.recorded_at.slice(11, 19)} UTC</small>
                  </li>
                ))}
              </ol>
            ) : (
              <p>No activity yet.</p>
            )}
          </section>
        </aside>
      </div>
    </>
  );
}
