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

function dateTime(value: string) {
  const iso = value.replace(" ", "T").replace(/([+-]\d{2})$/, "$1:00");
  const utc = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : iso + "Z";
  return (
    new Intl.DateTimeFormat("en-US", {
      dateStyle: "medium",
      timeStyle: "medium",
      timeZone: "UTC",
    }).format(new Date(utc)) + " UTC"
  );
}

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
            <>
              <p>
                Simulated payment recorded{handler ? " · " + handler.name : ""}
              </p>
              {payment.signed_off_at && (
                <p>Signed off {dateTime(payment.signed_off_at)}</p>
              )}
            </>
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
function claimPollInterval(claim?: Claim) {
  return claim?.status === "in_progress" &&
    claim.decision?.outcome === "approve"
    ? 200
    : 1000;
}

const loadHandlers = () => api<Handler[]>("handlers");

export function ClaimView({ id }: { readonly id: string }) {
  const path = "claims/" + encodeURIComponent(id);
  const loadClaim = useCallback(() => api<Claim>(path), [path]);
  const loadActivity = useCallback(
    () => api<Step[]>(path + "/activity"),
    [path],
  );
  const claimResource = useResource(loadClaim, claimPollInterval);
  const activityResource = useResource(loadActivity, 2000);
  const handlerResource = useResource(loadHandlers);
  const error =
    claimResource.error || activityResource.error || handlerResource.error;
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  function refresh() {
    claimResource.refresh();
    activityResource.refresh();
    if (handlerResource.error) handlerResource.refresh();
  }

  async function act(action: "run" | "sign-off", handler?: string) {
    setProblem("");
    setBusy(true);
    try {
      const saved = await api<Claim>(path + "/" + action, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body:
          action === "sign-off"
            ? JSON.stringify({ handler_id: handler })
            : undefined,
      });
      if (action === "sign-off") {
        claimResource.setData(saved);
      }
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "Action failed.");
    } finally {
      refresh();
      setBusy(false);
    }
  }
  const activity = activityResource.data;
  const handlers = handlerResource.data;
  if (!claimResource.data || !activity || !handlers)
    return error ? (
      <Notice message={error} retry={refresh} />
    ) : (
      <p role="status">Loading claim…</p>
    );
  const claim = claimResource.data;
  return (
    <>
      <a
        className="back"
        href={claim.evaluation_copy ? "#scoreboard" : "#queue"}
      >
        {claim.evaluation_copy ? "← Scoreboard" : "← Claims queue"}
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
            <ClaimActions
              claim={claim}
              handlers={handlers}
              busy={busy}
              act={act}
            />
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

function ClaimActions({
  claim,
  handlers,
  busy,
  act,
}: {
  readonly claim: Claim;
  readonly handlers: Handler[];
  readonly busy: boolean;
  readonly act: (action: "run" | "sign-off", handler?: string) => Promise<void>;
}) {
  const [handler, setHandler] = useState("");
  if (claim.evaluation_copy) return null;
  if (claim.status === "waiting")
    return (
      <button
        className="primary"
        disabled={busy}
        onClick={() => {
          void act("run");
        }}
      >
        Start review
      </button>
    );
  if (claim.status !== "waiting_for_sign_off") return null;
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void act("sign-off", handler);
      }}
    >
      <label htmlFor="handler">Signing handler</label>
      <select
        id="handler"
        required
        value={handler}
        onChange={(event) => {
          setHandler(event.target.value);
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
  );
}
