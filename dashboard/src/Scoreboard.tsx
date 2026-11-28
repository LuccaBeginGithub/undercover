import { useCallback, useState } from "react";
import { api, useResource } from "./api";
import { date, label, money, outcomes, type Outcome } from "./claims";
import {
  cost,
  maxConcurrency,
  seconds,
  startRun,
  validConcurrency,
  type Run,
  type RunClaim,
} from "./runs";
import { Badge, Notice } from "./Shared";

type Dataset = "evaluation" | "held_out";
interface Evaluation extends Omit<Run, "items"> {
  dataset: Dataset;
  tiny: boolean;
  model: string;
  reasoning_effort: string;
  started_at: string;
  version?: number;
  judge_cost?: number;
  judge_models?: string[];
  scores: {
    decision_accuracy: number;
    grade?: number | null;
    accuracy: number;
    cost_of_mistakes: number;
    straight_through: number;
    cost_per_claim: number;
    seconds_per_claim: number;
  };
}

interface Comparison extends RunClaim {
  source_id: string;
  handler_outcome: Outcome;
  handler_payout: number;
  agent_outcome: Outcome;
  payout: number;
  match: boolean;
  letter?: string | null;
  same_grounds?: number | null;
  same_section?: number | null;
  handler_reason?: string;
  handler_reference?: string;
}

interface EvaluationDetail extends Evaluation {
  items: Comparison[];
}

const loadEvaluations = () => api<Evaluation[]>("evaluations");
const datasetName = (dataset: Dataset) =>
  dataset === "held_out" ? "Held-out set" : "Evaluation set";
const evaluationName = (run: Evaluation) =>
  datasetName(run.dataset) + (run.tiny ? " · Tiny" : " · Full");
const percent = (value: number) => (100 * value).toFixed(1) + "%";

function EvaluationForm({
  running,
  refresh,
}: {
  readonly running: boolean;
  readonly refresh: () => void;
}) {
  const [dataset, setDataset] = useState<Dataset>("evaluation");
  const [tiny, setTiny] = useState(false);
  const [concurrency, setConcurrency] = useState("3");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");
  const count = Number(concurrency);
  const canStart = !starting && !running && validConcurrency(count);
  async function start() {
    setStarting(true);
    setError("");
    try {
      await startRun("evaluations", { dataset, tiny, concurrency: count });
    } catch (problem) {
      setError(
        problem instanceof Error
          ? problem.message
          : "Unable to start evaluation.",
      );
    } finally {
      refresh();
      setStarting(false);
    }
  }
  return (
    <section className="panel">
      <h2>Start an evaluation</h2>
      <form
        className="evaluation-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (canStart) void start();
        }}
      >
        <div className="field">
          <label htmlFor="dataset">Dataset</label>
          <select
            id="dataset"
            value={dataset}
            onChange={(event) => {
              setDataset(
                event.target.value === "held_out" ? "held_out" : "evaluation",
              );
            }}
          >
            <option value="evaluation">Evaluation set</option>
            <option value="held_out">Held-out set</option>
          </select>
        </div>
        <label>
          <input
            type="checkbox"
            checked={tiny}
            onChange={(event) => {
              setTiny(event.target.checked);
            }}
          />{" "}
          Five tiny claims
        </label>
        <div className="field count-field">
          <label htmlFor="eval-concurrency">Claim agents</label>
          <input
            id="eval-concurrency"
            type="number"
            min="1"
            max={maxConcurrency}
            required
            value={concurrency}
            onChange={(event) => {
              setConcurrency(event.target.value);
            }}
          />
        </div>
        <button className="primary" disabled={!canStart}>
          Start evaluation
        </button>
      </form>
      {error && <Notice message={error} />}
    </section>
  );
}

function yesNo(value?: number | null) {
  if (value == null) return "—";
  return value >= 0.5 ? "Yes" : "No";
}

const statusTone = {
  running: "in_progress",
  finished: "decided",
  stopped: "needs_handler",
} as const;

function ScoreCells({ run }: { readonly run: Evaluation }) {
  const score = run.scores;
  return (
    <>
      <td className="numeric">{percent(score.decision_accuracy)}</td>
      <td className="numeric">{percent(score.accuracy)}</td>
      <td className="numeric">{score.grade?.toFixed(2) ?? "—"}</td>
      <td className="numeric">{cost(run.judge_cost ?? 0)}</td>
      <td className="numeric">{money(score.cost_of_mistakes)}</td>
      <td className="numeric">{percent(score.straight_through)}</td>
      <td className="numeric">{cost(score.cost_per_claim)}</td>
      <td className="numeric">{seconds(score.seconds_per_claim)}</td>
      <td className="numeric">{seconds(run.seconds)}</td>
    </>
  );
}

export function Scoreboard() {
  const { data, error, refresh } = useResource(loadEvaluations, 2000);
  return (
    <div className="stack">
      <header className="page-title">
        <div>
          <h1>Scoreboard</h1>
          <p>
            Compare claim decisions and explanation grades across evaluations.
          </p>
        </div>
      </header>
      <EvaluationForm
        running={
          data?.some((run) => run.status === "running" && !run.recoverable) ??
          false
        }
        refresh={refresh}
      />
      {error && <Notice message={error} retry={refresh} />}
      {data?.length === 0 && <p>No evaluations yet.</p>}
      {!!data?.length && (
        <section className="panel table-scroll score-table">
          <table>
            <thead>
              <tr>
                <th>Evaluation</th>
                <th>Status</th>
                <th className="numeric">Decision accuracy</th>
                <th className="numeric">Accuracy</th>
                <th className="numeric">Average grade</th>
                <th className="numeric">Judge cost</th>
                <th className="numeric">Mistake cost</th>
                <th className="numeric">Straight-through rate</th>
                <th className="numeric">Model cost per claim</th>
                <th className="numeric">Time per claim</th>
                <th className="numeric">Run time</th>
              </tr>
            </thead>
            <tbody>
              {data.map((run) => (
                <tr key={run.id}>
                  <th scope="row">
                    <a href={"#scoreboard/" + run.id}>{evaluationName(run)}</a>
                    <div>{date(run.started_at)}</div>
                  </th>
                  <td>
                    <Badge
                      text={label(run.status)}
                      tone={statusTone[run.status]}
                    />
                  </td>
                  <ScoreCells run={run} />
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}

export function EvaluationPage({ id }: { readonly id: string }) {
  const load = useCallback(
    () => api<EvaluationDetail>("evaluations/" + encodeURIComponent(id)),
    [id],
  );
  const { data, error, refresh } = useResource(load, 2000);
  return (
    <div className="stack">
      <a className="back" href="#scoreboard">
        ← Scoreboard
      </a>
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">Loading evaluation…</p>}
      {data && <EvaluationResults run={data} />}
    </div>
  );
}

function EvaluationResults({ run }: { readonly run: EvaluationDetail }) {
  return (
    <>
      <h1>{evaluationName(run)}</h1>
      <p>
        {label(run.status)} · {run.concurrency} agents · {run.model} ·{" "}
        {run.reasoning_effort} reasoning
        {run.version ? ` · Version ${String(run.version)}` : ""}
      </p>
      {!!run.judge_models?.length && (
        <p>Explanation judge · {run.judge_models.join(", ")}</p>
      )}
      {run.stop_reason && <p>{run.stop_reason}</p>}
      {run.missing_usage > 0 && (
        <p>Cost unavailable for {run.missing_usage} model replies.</p>
      )}
      <section className="panel table-scroll">
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              <th>Handler decision</th>
              <th>Agent decision</th>
              <th>Result</th>
              <th>Agent reason</th>
              <th className="numeric">Grade</th>
              <th>Same grounds</th>
              <th>Same section</th>
              <th className="numeric">Model cost</th>
              <th className="numeric">Work time</th>
            </tr>
          </thead>
          <tbody>
            {run.items.map((item) => (
              <tr key={item.claim_id}>
                <th scope="row">
                  <a href={"#claims/" + item.claim_id}>{item.source_id}</a>
                </th>
                <td>
                  {outcomes[item.handler_outcome]} ·{" "}
                  {money(item.handler_payout)}
                  {item.handler_reason && (
                    <div>
                      {item.handler_reason} · {item.handler_reference}
                    </div>
                  )}
                </td>
                <td>
                  {item.outcome ? outcomes[item.agent_outcome] : "No decision"}{" "}
                  · {money(item.payout)}
                </td>
                <td>
                  <strong className={item.match ? undefined : "score-miss"}>
                    {item.match ? "Match" : "Miss"}
                  </strong>
                </td>
                <td>{item.reason ?? "—"}</td>
                <td className="numeric">{item.letter ?? "Not graded"}</td>
                <td>{yesNo(item.same_grounds)}</td>
                <td>{yesNo(item.same_section)}</td>
                <td className="numeric">{cost(item.cost)}</td>
                <td className="numeric">{seconds(item.seconds)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}
