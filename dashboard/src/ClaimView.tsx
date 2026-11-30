import { useLocale, type Language } from "./i18n/locale";
import { useHandler } from "./auth";
import { useCallback, useState } from "react";
import { api, useResource } from "./api";
import { type Claim, type Handler, type Lookup, type Step } from "./claims";
import { Badge, Notice } from "./Shared";
import { Evidence } from "./Evidence";

function activityDateTime(value: string, language: Language) {
  const iso = value.replace(" ", "T").replace(/([+-]\d{2})$/, "$1:00");
  const utc = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso) ? iso : iso + "Z";
  return (
    new Intl.DateTimeFormat(language === "en" ? "en-US" : language, {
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
  const { t, money } = useLocale();
  const { decision } = claim;
  if (claim.status === "needs_handler")
    return (
      <p>
        {t("Two reviews ended without a decision. Check the review activity.")}
      </p>
    );
  if (claim.status === "sent_back")
    return (
      <p>
        {t(
          "If the agent is unavailable, the next dispatch will review the note.",
        )}
      </p>
    );
  if (!decision)
    return (
      <p>
        {claim.status === "in_progress"
          ? t("Review underway.")
          : t("Awaiting review.")}
      </p>
    );
  return (
    <>
      <DecisionRecord decision={decision} />
      {decision.outcome === "approve" ? (
        <Settlement claim={claim} decision={decision} handlers={handlers} />
      ) : (
        <p className="citation">
          {t("Payout {amount}", { amount: money(decision.payout) })}
        </p>
      )}
    </>
  );
}

function DecisionRecord({
  decision,
}: {
  readonly decision: NonNullable<Claim["decision"]>;
}) {
  const { t, label, language } = useLocale();
  return (
    <>
      <p className="outcome">{label(decision.outcome)}</p>
      <p>{decision.reason}</p>
      <p className="citation">{decision.section}</p>
      {decision.manual_version && (
        <p className="citation">
          {t("Claims manual {version}", { version: decision.manual_version })}
          {decision.manual_sections?.length
            ? " · " + decision.manual_sections.join(", ")
            : ""}
        </p>
      )}
      <Calculation decision={decision} />
      {decision.decided_by && (
        <p className="citation">
          {t("Decided by {name}", { name: decision.decided_by })}
          {decision.decided_at &&
            " · " + activityDateTime(decision.decided_at, language)}
        </p>
      )}
    </>
  );
}

function ReturnedDecisions({ claim }: { readonly claim: Claim }) {
  const { t, label, money, language } = useLocale();
  if (!claim.returned_decisions?.length) return null;
  return (
    <section className="panel">
      <h2>{t("Prior decisions")}</h2>
      {claim.returned_decisions.map((record) => (
        <details key={record.id} open>
          <summary>
            {label(record.decision.outcome)} · {money(record.decision.payout)}
          </summary>
          <p className="citation">
            {t("Sent back by {name}", { name: record.handler_name })} ·{" "}
            {activityDateTime(record.returned_at, language)}
          </p>
          <p className="handler-note">{record.note}</p>
          <DecisionRecord decision={record.decision} />
          {record.decision.hold_reason && <p>{record.decision.hold_reason}</p>}
        </details>
      ))}
    </section>
  );
}

function Calculation({
  decision,
}: {
  readonly decision: NonNullable<Claim["decision"]>;
}) {
  const { t, money } = useLocale();
  const { calculation, reason } = decision;
  if (!Array.isArray(calculation)) {
    return calculation && calculation !== reason ? <p>{calculation}</p> : null;
  }
  return (
    <ul className="calculation" aria-label={t("Payout calculation")}>
      {calculation.map(({ step, amount }, index) => (
        <li key={index}>
          <span>{step}</span>
          <span>{money(amount)}</span>
        </li>
      ))}
    </ul>
  );
}

function Settlement({
  claim,
  decision,
  handlers,
}: {
  readonly claim: Claim;
  readonly decision: NonNullable<Claim["decision"]>;
  readonly handlers: Handler[];
}) {
  const { t, money, language } = useLocale();
  const { payment } = claim;
  const signer = decision.signed_off_by ?? payment?.handler_id;
  const handler = handlers.find((item) => item.handler_id === signer);
  const signedAt = decision.signed_off_at ?? payment?.signed_off_at;
  return (
    <div className="payout">
      <small>{t("Approved payout")}</small>
      <strong>{money(decision.payout)}</strong>
      {payment ? (
        <>
          <p>
            {t("Simulated payment recorded")}
            {signer && " · " + (handler?.name ?? signer)}
          </p>
          {signedAt && (
            <p>
              {t("Signed off {time}", {
                time: activityDateTime(signedAt, language),
              })}
            </p>
          )}
        </>
      ) : (
        <>
          <p>
            {claim.status === "waiting_for_sign_off"
              ? t("Payment held for sign-off")
              : t("Payment pending")}
          </p>
          {decision.hold_reason && <p>{decision.hold_reason}</p>}
        </>
      )}
    </div>
  );
}

function ContextUsed({ activity }: { readonly activity: Step[] }) {
  const { t, date } = useLocale();
  const groups = new Map<string, { source: Lookup; items: Set<string> }>();
  for (const step of activity) {
    for (const lookup of step.detail?.lookups ?? []) {
      const group = groups.get(lookup.file);
      if (group) group.items.add(lookup.item);
      else
        groups.set(lookup.file, {
          source: lookup,
          items: new Set([lookup.item]),
        });
    }
  }
  if (!groups.size) return null;
  return (
    <section className="panel" aria-labelledby="context-used">
      <h2 id="context-used">{t("Context used")}</h2>
      <ul className="context-sources">
        {[...groups.values()].map(({ source, items }) => (
          <li key={source.file}>
            <strong>{source.file}</strong>
            <p className="citation">
              {source.system} · {source.owner} ·{" "}
              {t("Reviewed {date}", { date: date(source.reviewed) })}
            </p>
            <ul>
              {[...items].map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </section>
  );
}

const activityLabels = {
  tool: "Tool call",
  lookup: "Context lookup",
  memory_search: "Memory search",
  memory_save: "Memory save",
} as const;

function ActivityStep({ step }: { readonly step: Step }) {
  const { t, label } = useLocale();
  const detail = step.detail;
  const kind = detail?.kind;
  const tag =
    kind === "refusal"
      ? t("{source} refusal", { source: label(detail?.source ?? "tool") })
      : kind && t(activityLabels[kind]);
  return (
    <li className={kind === "refusal" ? "activity-refusal" : undefined}>
      <span>
        {tag && <strong className="activity-type">{tag}</strong>}
        {step.message}
        {detail?.main_input && detail.main_input !== step.message && (
          <span className="activity-input">{detail.main_input}</span>
        )}
        {detail?.lookups.length ? (
          <span className="activity-input">
            {[...new Set(detail.lookups.map((lookup) => lookup.file))].join(
              ", ",
            )}
          </span>
        ) : null}
      </span>
      <small>{step.recorded_at.slice(11, 19)} UTC</small>
    </li>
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
  const { t, date, money, status } = useLocale();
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

  async function act(action: "run" | "sign-off" | "send-back", note?: string) {
    setProblem("");
    setBusy(true);
    try {
      const saved = await api<Claim>(path + "/" + action, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: note === undefined ? undefined : JSON.stringify({ note }),
      });
      if (action !== "run") {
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
      <p role="status">{t("Loading claim…")}</p>
    );
  const claim = claimResource.data;
  return (
    <>
      <a
        className="back"
        href={claim.evaluation_copy ? "#scoreboard" : "#queue"}
      >
        {claim.evaluation_copy ? t("← Scoreboard") : t("← Claims queue")}
      </a>
      <header className="case-head">
        <div className="case-label">
          <span className="identifier">{id}</span>
          <Badge tone={claim.status} text={status(claim.status)} />
        </div>
        <h1>{claim.summary}</h1>
        <p>
          {claim.customer.name}
          <span> · </span>
          {date(claim.submitted_on)}
          <span> · </span>
          {t("{amount} requested", { amount: money(claim.amount_claimed) })}
        </p>
      </header>
      {(error || problem) && <Notice message={problem || error} />}
      <div className="case-grid">
        <Evidence claim={claim} />
        <aside className="stack">
          <section className="panel">
            <h2>{t("Decision")}</h2>
            <Decision claim={claim} handlers={handlers} />
            <ClaimActions claim={claim} busy={busy} act={act} />
          </section>
          <ReturnedDecisions claim={claim} />
          <ContextUsed activity={activity} />
          <section className="panel">
            <h2>{t("Review activity")}</h2>
            {activity.length ? (
              <ol className="timeline">
                {activity.map((step) => (
                  <ActivityStep key={step.id} step={step} />
                ))}
              </ol>
            ) : (
              <p>{t("No activity yet.")}</p>
            )}
          </section>
        </aside>
      </div>
    </>
  );
}

function ClaimActions({
  claim,
  busy,
  act,
}: {
  readonly claim: Claim;
  readonly busy: boolean;
  readonly act: (
    action: "run" | "sign-off" | "send-back",
    note?: string,
  ) => Promise<void>;
}) {
  const { t } = useLocale();
  const handler = useHandler();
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
        {t("Start review")}
      </button>
    );
  if (claim.status !== "waiting_for_sign_off") return null;
  if (!handler?.can_approve_over_limit)
    return <p>{t("A senior claims handler must sign off this payment.")}</p>;
  return <HandlerReview busy={busy} act={act} />;
}

function HandlerReview({
  busy,
  act,
}: {
  readonly busy: boolean;
  readonly act: (
    action: "sign-off" | "send-back",
    note?: string,
  ) => Promise<void>;
}) {
  const { t } = useLocale();
  const [addingNote, setAddingNote] = useState(false);
  const [note, setNote] = useState("");
  if (addingNote)
    return (
      <form
        className="handler-review"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy && note.trim()) void act("send-back", note.trim());
        }}
      >
        <label htmlFor="handler-review-note">
          {t("What should the agent review again?")}
        </label>
        <textarea
          id="handler-review-note"
          required
          maxLength={1000}
          rows={4}
          disabled={busy}
          value={note}
          onChange={(event) => {
            setNote(event.target.value);
          }}
        />
        <div className="handler-review-actions">
          <button
            type="submit"
            className="primary"
            disabled={busy || !note.trim()}
          >
            {t("Send back for review")}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setAddingNote(false);
            }}
          >
            {t("Cancel")}
          </button>
        </div>
      </form>
    );
  return (
    <div className="handler-review-actions">
      <button
        className="primary"
        disabled={busy}
        onClick={() => {
          void act("sign-off");
        }}
      >
        {t("Sign off payment")}
      </button>
      <button
        disabled={busy}
        onClick={() => {
          setAddingNote(true);
        }}
      >
        {t("Send back")}
      </button>
    </div>
  );
}
