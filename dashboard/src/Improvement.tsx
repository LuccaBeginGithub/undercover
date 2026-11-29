import { useState } from "react";
import { api, useResource } from "./api";
import { useHandler } from "./auth";
import { ChangeDialog } from "./ChangeDialog";
import { CurrentConfiguration, type ClaimConfiguration } from "./Configuration";
import { ImprovementHistory, Recipes } from "./ImprovementHistory";
import { RoundDetails, RoundStatus, type Round } from "./ImprovementRound";
import { Notice } from "./Shared";
import { dateTime, money } from "./claims";
import { Icon } from "./Icon";

interface Overview {
  current: ClaimConfiguration;
  round: Round | null;
  enabled: boolean;
  approval_limit_cents?: number;
}

const load = () => api<Overview>("improvement/overview");
const pollDelay = (value?: Overview) => (value?.round ? 1500 : 0);

type Intent = "start" | "stop" | "approve" | "reject";

function RoundPermission({ limit }: { readonly limit?: number }) {
  const threshold =
    limit === undefined ? "the approval limit" : money(limit / 100);
  return (
    <p className="permission-note">
      Only handlers who can sign off payouts over {threshold} can start a round.
    </p>
  );
}

function useRoundAction(active: Round | undefined, refresh: () => void) {
  const [intent, setIntent] = useState<Intent>();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  async function act() {
    const action = intent === "stop" ? "stop" : "review";
    const path =
      intent === "start"
        ? "improvement"
        : `improvement/${active?.id ?? ""}/${action}`;
    setBusy(true);
    setFailure("");
    try {
      await api(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body:
          intent === "approve" || intent === "reject"
            ? JSON.stringify({ approved: intent === "approve", reason })
            : undefined,
      });
      setIntent(undefined);
      setReason("");
      refresh();
    } catch (problem) {
      setFailure(
        problem instanceof Error ? problem.message : "Round action failed.",
      );
      setIntent(undefined);
      refresh();
    } finally {
      setBusy(false);
    }
  }
  return { intent, setIntent, reason, setReason, busy, failure, act };
}

function ProposalActions({
  setIntent,
}: {
  readonly setIntent: (intent: Intent) => void;
}) {
  return (
    <div className="trial-actions">
      <button
        className="primary"
        onClick={() => {
          setIntent("approve");
        }}
      >
        Approve proposal
      </button>
      <button
        className="secondary"
        onClick={() => {
          setIntent("reject");
        }}
      >
        Reject proposal
      </button>
    </div>
  );
}

function ActiveRound({
  round,
  setIntent,
}: {
  readonly round: Round;
  readonly setIntent: (intent: Intent) => void;
}) {
  const senior = useHandler()?.can_approve_over_limit;
  return (
    <div className="open-round">
      <div className="section-head">
        <div>
          <h3>Current round</h3>
          <time className="muted" dateTime={round.started_at}>
            {dateTime(round.started_at)}
          </time>
        </div>
        <div role="status">
          <RoundStatus round={round} />
        </div>
      </div>
      <RoundDetails round={round}>
        {senior && round.status.startsWith("waiting_") && (
          <ProposalActions setIntent={setIntent} />
        )}
      </RoundDetails>
    </div>
  );
}

function RoundControl({
  enabled,
  active,
  setIntent,
}: {
  readonly enabled: boolean;
  readonly active: boolean;
  readonly setIntent: (intent: Intent) => void;
}) {
  return active ? (
    <button
      className="secondary"
      onClick={() => {
        setIntent("stop");
      }}
    >
      Stop round
    </button>
  ) : (
    <button
      className="primary"
      disabled={!enabled}
      onClick={() => {
        setIntent("start");
      }}
    >
      Start round
    </button>
  );
}

export function Improvement() {
  const { data, error, refresh } = useResource(load, pollDelay);
  const handler = useHandler();
  const senior = handler?.can_approve_over_limit;
  const [revision, setRevision] = useState(0);
  const active = data?.round ?? undefined;
  const update = () => {
    refresh();
    setRevision((value) => value + 1);
  };
  const action = useRoundAction(active, update);
  const { setIntent, failure } = action;
  const message = failure || error;
  const historyRevision = [revision, data?.current.id, active?.id].join(":");
  return (
    <div className="stack dashboard-page improvement">
      <header className="page-title">
        <div>
          <h1>Improvement</h1>
          <p>Try and review changes that improve claim agent accuracy.</p>
        </div>
        <button
          className="icon-button refresh-button"
          type="button"
          aria-label="Refresh improvement"
          title="Refresh improvement"
          onClick={update}
        >
          <Icon name="refresh" />
        </button>
      </header>
      {message && <Notice message={message} retry={update} />}
      {!data && !message && <p role="status">Loading agent overview…</p>}
      {data && (
        <>
          {!senior && <RoundPermission limit={data.approval_limit_cents} />}
          {!data.enabled && (
            <p className="permission-note">
              Improvement rounds require a model and judge with grading enabled.
            </p>
          )}
          <ImprovementHistory
            current={data.current.id}
            revision={historyRevision}
            round={
              active && <ActiveRound round={active} setIntent={setIntent} />
            }
            controls={
              senior && (
                <RoundControl
                  enabled={data.enabled}
                  active={Boolean(active)}
                  setIntent={setIntent}
                />
              )
            }
          />
          <Recipes revision={historyRevision} />
        </>
      )}
      <RoundDialog action={action} />
    </div>
  );
}

export function ConfigurationPage({
  showInstructions = false,
}: {
  readonly showInstructions?: boolean;
}) {
  const { data, error, refresh } = useResource(load);
  return (
    <div className="stack dashboard-page">
      <header className="page-title">
        <div>
          <h1>Configuration</h1>
          <p>Review the active claim agent model and instructions.</p>
        </div>
      </header>
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">Loading configuration…</p>}
      {data && (
        <CurrentConfiguration
          value={data.current}
          showInstructions={showInstructions}
        />
      )}
      <a className="text-link" href="#improvement">
        See versions tried in Improvement <Icon name="arrow-right" />
      </a>
    </div>
  );
}

function RoundDialog({
  action,
}: {
  readonly action: ReturnType<typeof useRoundAction>;
}) {
  const { intent, setIntent, reason, setReason, busy, act } = action;
  if (!intent) return null;
  return (
    <ChangeDialog
      title={`${intent[0].toUpperCase()}${intent.slice(1)} ${intent === "start" || intent === "stop" ? "round" : "proposal"}?`}
      disabled={busy || (intent === "reject" && !reason.trim())}
      confirm={() => {
        void act();
      }}
      cancel={() => {
        setIntent(undefined);
      }}
    >
      {intent === "reject" ? (
        <label>
          Reason for rejection
          <textarea
            value={reason}
            onChange={(event) => {
              setReason(event.target.value);
            }}
          />
        </label>
      ) : (
        <p>
          {intent === "approve" &&
            "The improver will resume with your approval."}
          {intent === "start" &&
            "The improver will use the current configuration and Settings to evaluate and propose changes."}
          {intent === "stop" &&
            "The round and any evaluation it started will stop. Saved reviews and results will stay in the round history."}
        </p>
      )}
    </ChangeDialog>
  );
}
