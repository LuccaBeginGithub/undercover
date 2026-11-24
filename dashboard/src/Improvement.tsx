import { useState } from "react";
import { api, useResource } from "./api";
import { useHandler } from "./auth";
import { ChangeDialog } from "./ChangeDialog";
import { Diff, VersionList, type Version } from "./Configuration";
import { cost } from "./runs";
import { Badge, Notice } from "./Shared";

interface Score {
  accuracy?: number;
  grade?: number | null;
  cost_per_claim?: number;
  seconds_per_claim?: number;
}
interface Proposal {
  kind: "change" | "recipe";
  diff: string;
  args: { reason: string; model?: string; reasoning_effort?: string };
  previous_model?: string;
  previous_effort?: string;
}
interface Round {
  id: string;
  status: keyof typeof statuses;
  progress: number;
  started_at: string;
  proposal: Proposal | null;
  candidate: number | null;
  before: Score;
  after: Score;
  cost: number;
  recipe_version: number;
  settings: { budget: number; concurrency: number };
  verdict: string | null;
  verdict_reason: string | null;
  stop_reason: string | null;
  reviews: (Proposal & {
    approved: boolean;
    handler_id: string;
    review_reason: string;
    at: string;
  })[];
}
const statuses = {
  baseline: "Baseline evaluations",
  working: "Improver working",
  waiting_change: "Configuration awaiting approval",
  evaluating: "Candidate evaluations",
  verdict: "Verdict recorded",
  waiting_recipe: "Recipe awaiting approval",
  finished: "Finished",
  stopped: "Stopped",
};
const load = () =>
  api<{ rounds: Round[]; recipes: Version[]; enabled: boolean }>("improvement");
const accuracy = (score: Score) =>
  score.accuracy === undefined ? "—" : (score.accuracy * 100).toFixed(1) + "%";
function tone(status: Round["status"]) {
  if (status.startsWith("waiting")) return "waiting_for_sign_off";
  return status === "finished" ? "decided" : "in_progress";
}

function ScoreTable({ round }: { readonly round: Round }) {
  if (!round.candidate) return null;
  return (
    <table>
      <thead>
        <tr>
          <th>Held-out measures</th>
          <th>Accuracy</th>
          <th>Grade</th>
          <th>Cost per claim</th>
          <th>Time per claim (s)</th>
        </tr>
      </thead>
      <tbody>
        {(
          [
            ["Before", round.before],
            ["After", round.after],
          ] as const
        ).map(([label, score]) => (
          <tr key={label}>
            <th scope="row">{label}</th>
            <td className="numeric">{accuracy(score)}</td>
            <td className="numeric">{score.grade?.toFixed(2) ?? "—"}</td>
            <td className="numeric">
              {score.cost_per_claim === undefined
                ? "—"
                : cost(score.cost_per_claim)}
            </td>
            <td className="numeric">
              {score.seconds_per_claim?.toFixed(1) ?? "—"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Chart({ rounds }: { readonly rounds: Round[] }) {
  const points = rounds
    .filter((round) => round.candidate && round.after.accuracy !== undefined)
    .toReversed();
  if (!points.length)
    return <p>Completed candidate evaluations will appear here.</p>;
  const width = Math.max(320, points.length * 90 + 40);
  return (
    <>
      <p>Held-out accuracy and grade by version. Grade uses a 0–3 scale.</p>
      <svg
        role="img"
        aria-label="Held-out accuracy and grade by configuration version"
        viewBox={`0 0 ${String(width)} 145`}
        className="chart"
      >
        {points.map((round, index) => {
          const x = 30 + index * 90;
          const a = (round.after.accuracy ?? 0) * 100;
          const g = ((round.after.grade ?? 0) * 100) / 3;
          return (
            <g key={round.id}>
              <title>
                Version {round.candidate} · {accuracy(round.after)} accuracy ·
                Grade {round.after.grade?.toFixed(2) ?? "unavailable"}
              </title>
              <rect
                x={x}
                y={110 - a}
                width="24"
                height={a}
                className="accuracy-bar"
              />
              <rect
                x={x + 28}
                y={110 - g}
                width="24"
                height={g}
                className="grade-bar"
              />
              <text x={x} y="130">
                V{round.candidate}
              </text>
            </g>
          );
        })}
      </svg>
      <p>Sea green shows accuracy. Marigold shows grade.</p>
    </>
  );
}

function RoundRecord({
  round,
  active,
}: {
  readonly round: Round;
  readonly active: boolean;
}) {
  const progress = round.status === "baseline" || round.status === "evaluating";
  return (
    <details className="panel" open={active ? true : undefined}>
      <summary>
        {new Date(round.started_at).toLocaleString()} ·{" "}
        <Badge tone={tone(round.status)} text={statuses[round.status]} />{" "}
        {progress && `${String(round.progress)} of 3`}
      </summary>
      <p>
        Recipe {round.recipe_version} · {round.settings.concurrency} agents ·{" "}
        {cost(round.cost)} spent of {cost(round.settings.budget)}
      </p>
      {round.verdict && (
        <p>
          <strong>{round.verdict === "kept" ? "Kept" : "Rolled back"}</strong> ·{" "}
          {round.verdict_reason}
        </p>
      )}
      {round.stop_reason && <p>{round.stop_reason}</p>}
      <ScoreTable round={round} />
      {round.proposal && (
        <section>
          <h3>Proposal</h3>
          <p>{round.proposal.args.reason}</p>
          {round.proposal.kind === "change" && (
            <p>
              {round.proposal.previous_model} ({round.proposal.previous_effort})
              → {round.proposal.args.model} (
              {round.proposal.args.reasoning_effort})
            </p>
          )}
          <Diff value={round.proposal.diff} />
        </section>
      )}
      {round.reviews.map((review, index) => (
        <details key={review.at + String(index)}>
          <summary>
            {review.approved ? "Approved" : "Rejected"} · {review.handler_id} ·{" "}
            {new Date(review.at).toLocaleString()}
          </summary>
          <p>{review.args.reason}</p>
          <p>{review.review_reason}</p>
          <Diff value={review.diff} />
        </details>
      ))}
    </details>
  );
}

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

export function Improvement() {
  const { data, error, refresh } = useResource(load, 1500);
  const active = data?.rounds.find(
    (round) => !["finished", "stopped"].includes(round.status),
  );
  const action = useRoundAction(active, refresh);
  const { setIntent, failure } = action;
  return (
    <div className="stack">
      <header className="page-title">
        <div>
          <h1>Improvement</h1>
          <p>
            Review proposed changes and compare their results on held-out
            claims.
          </p>
        </div>
      </header>
      {(error || failure) && (
        <Notice message={failure || error} retry={refresh} />
      )}
      {!data && !error && <p role="status">Loading rounds…</p>}
      {data && (
        <>
          {!data.enabled && (
            <p>
              Improvement rounds require a model and judge with grading enabled.
            </p>
          )}
          <RoundControls
            enabled={data.enabled}
            active={active}
            setIntent={setIntent}
          />
          {data.rounds.length === 0 && (
            <p>
              No rounds yet. Start a round to evaluate the current
              configuration.
            </p>
          )}
          {data.rounds.map((round) => (
            <RoundRecord
              key={round.id}
              round={round}
              active={active?.id === round.id}
            />
          ))}
          <section className="panel">
            <h2>Version results</h2>
            <Chart rounds={data.rounds} />
          </section>
          <h2>Recipe versions</h2>
          <VersionList versions={data.recipes} current={data.recipes[0]?.id} />
        </>
      )}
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
