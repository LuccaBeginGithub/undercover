import { useState } from "react";
import { api, useResource } from "./api";
import { useHandler } from "./auth";
import { ChangeDialog } from "./ChangeDialog";
import { CurrentConfiguration, type ClaimConfiguration } from "./Configuration";
import { ImprovementHistory } from "./ImprovementHistory";
import { RoundDetails, RoundStatus, type Round } from "./ImprovementRound";
import { Notice } from "./Shared";

interface Overview {
  current: ClaimConfiguration;
  round: Round | null;
  enabled: boolean;
}

const load = () => api<Overview>("improvement/overview");
const pollDelay = (value?: Overview) => (value?.round ? 1500 : 0);

type Intent = "start" | "stop" | "approve" | "reject";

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

function RoundControls({
  enabled,
  active,
  setIntent,
}: {
  readonly enabled: boolean;
  readonly active: Round | undefined;
  readonly setIntent: (intent: Intent) => void;
}) {
  const senior = useHandler()?.can_approve_over_limit;
  if (!senior)
    return (
      <p>
        A senior claims handler can start or stop a round and review proposals.
      </p>
    );
  return (
    <div className="queue-actions">
      {active ? (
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
      )}
      {active?.proposal && (
        <>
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
        </>
      )}
    </div>
  );
}

function RoundOverview({
  enabled,
  active,
  setIntent,
}: {
  readonly enabled: boolean;
  readonly active: Round | undefined;
  readonly setIntent: (intent: Intent) => void;
}) {
  return (
    <section className="panel" aria-labelledby="current-round">
      <h2 id="current-round">Improvement round</h2>
      {active ? (
        <p role="status">
          <RoundStatus round={active} />
        </p>
      ) : (
        <p>No round is open.</p>
      )}
      {!enabled && (
        <p>
          Improvement rounds require a model and judge with grading enabled.
        </p>
      )}
      <RoundControls enabled={enabled} active={active} setIntent={setIntent} />
      {active && <RoundDetails round={active} />}
    </section>
  );
}

export function Improvement({
  showInstructions = false,
  showVersions = false,
}: {
  readonly showInstructions?: boolean;
  readonly showVersions?: boolean;
}) {
  const { data, error, refresh } = useResource(load, pollDelay);
  const [revision, setRevision] = useState(0);
  const active = data?.round ?? undefined;
  const update = () => {
    refresh();
    setRevision((value) => value + 1);
  };
  const action = useRoundAction(active, update);
  const { setIntent, failure } = action;
  const message = failure || error;
  const historyRevision = [
    revision,
    data?.current.id,
    active?.id,
    active?.status,
    active?.progress,
  ].join(":");
  return (
    <div className="stack improvement">
      <header className="page-title">
        <div>
          <h1>Agent Improvement</h1>
          <p>Review the claim agent’s configuration and proposed changes.</p>
        </div>
        <button className="secondary" onClick={update}>
          Refresh
        </button>
      </header>
      {message && <Notice message={message} retry={update} />}
      {!data && !error && <p role="status">Loading agent overview…</p>}
      {data && (
        <div className="improvement-overview">
          <CurrentConfiguration
            value={data.current}
            showInstructions={showInstructions}
          />
          <RoundOverview
            enabled={data.enabled}
            active={active}
            setIntent={setIntent}
          />
        </div>
      )}
      <ImprovementHistory
        current={data?.current.id}
        revision={historyRevision}
        showVersions={showVersions}
      />
      <RoundDialog action={action} />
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
          {intent === "approve"
            ? "The improver will resume with your approval."
            : "This changes the work the improver can run."}
        </p>
      )}
    </ChangeDialog>
  );
}
