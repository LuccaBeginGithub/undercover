import { useCallback, useState } from "react";
import { api, useResource } from "./api";
import { dateTime, label, money, outcomes, type Outcome } from "./claims";
import {
  cost,
  maxConcurrency,
  runTone,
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
    <section
      className="panel evaluation-panel"
      aria-labelledby="evaluation-form-heading"
    >
      <h2 id="evaluation-form-heading">Start an evaluation</h2>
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
            className="field-control"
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
        <div className="field">
          <label htmlFor="evaluation-count">Claim count</label>
          <select
            id="evaluation-count"
            className="field-control"
            value={tiny ? "5" : "25"}
            onChange={(event) => {
              setTiny(event.target.value === "5");
            }}
          >
            <option value="25">25 claims · Full set</option>
            <option value="5">5 claims · Tiny set</option>
          </select>
        </div>
        <div className="field count-field">
          <label htmlFor="eval-concurrency">Claim agents at once</label>
          <input
            id="eval-concurrency"
            className="field-control"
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

function ScoreCells({ run }: { readonly run: Evaluation }) {
  const score = run.scores;
  return (
    <>
      <td>
        <strong className="table-number">{percent(score.accuracy)}</strong>
        <small>{percent(score.decision_accuracy)} decision accuracy</small>
      </td>
      <td>
        <strong className="table-number">
          {percent(score.straight_through)}
        </strong>
        <small>{money(score.cost_of_mistakes)} mistake cost</small>
      </td>
      <td>
        <strong className="table-number">
          {score.grade?.toFixed(2) ?? "—"}
        </strong>
        <small>{cost(run.judge_cost ?? 0)} judge cost</small>
      </td>
      <td>
        <strong className="table-number">{cost(score.cost_per_claim)}</strong>
        <small>{seconds(score.seconds_per_claim)} per claim</small>
      </td>
      <td className="numeric">{seconds(run.seconds)}</td>
    </>
  );
}

function EvaluationHistory({ runs }: { readonly runs: Evaluation[] }) {
  return (
    <section className="panel table-panel" aria-labelledby="evaluation-history">
      <div className="panel-heading">
        <h2 id="evaluation-history">Evaluation history</h2>
      </div>
      {!runs.length ? (
        <p className="empty">No evaluations yet.</p>
      ) : (
        <div
          className="table-scroll"
          role="region"
          aria-label="Evaluation results"
        >
          <table className="data-table score-table">
            <thead>
              <tr>
                <th scope="col">Evaluation</th>
                <th scope="col">Status</th>
                <th scope="col">Accuracy</th>
                <th scope="col">Straight-through</th>
                <th scope="col">Average grade</th>
                <th scope="col">Model cost per claim</th>
                <th scope="col" className="amount">
                  Use time
                </th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id}>
                  <th scope="row">
                    <a href={"#scoreboard/" + run.id}>{evaluationName(run)}</a>
                    <small>
                      <time dateTime={run.started_at}>
                        {dateTime(run.started_at)}
                      </time>
                    </small>
                  </th>
                  <td>
                    <Badge
                      text={label(run.status)}
                      tone={runTone[run.status]}
                    />
                  </td>
                  <ScoreCells run={run} />
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function Scoreboard() {
  const { data, error, refresh } = useResource(loadEvaluations, 2000);
  return (
    <div className="stack dashboard-page">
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
      {!data && !error && <p role="status">Loading evaluations…</p>}
      {data && <EvaluationHistory runs={data} />}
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
    <div className="stack dashboard-page">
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
      <header className="page-title">
        <div>
          <h1>{evaluationName(run)}</h1>
          <p>
            {label(run.status)} · {run.concurrency} agents · {run.model} ·{" "}
            {run.reasoning_effort} reasoning
            {run.version ? ` · Version ${String(run.version)}` : ""}
          </p>
        </div>
      </header>
      {!!run.judge_models?.length && (
        <p>Explanation judge · {run.judge_models.join(", ")}</p>
      )}
      {run.stop_reason && <p>{run.stop_reason}</p>}
      {run.missing_usage > 0 && (
        <p>Cost unavailable for {run.missing_usage} model replies.</p>
      )}
      <section
        className="panel table-panel"
        aria-labelledby="claim-comparisons"
      >
        <div className="panel-heading">
          <h2 id="claim-comparisons">Claim comparisons</h2>
        </div>
        <div
          className="table-scroll"
          role="region"
          aria-label="Claim comparisons table"
        >
          <table className="data-table comparison-table">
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
                    <strong>
                      {outcomes[item.handler_outcome]} ·{" "}
                      {money(item.handler_payout)}
                    </strong>
                    {item.handler_reason && (
                      <small className="comparison-reason">
                        {item.handler_reason} · {item.handler_reference}
                      </small>
                    )}
                  </td>
                  <td>
                    {item.outcome
                      ? outcomes[item.agent_outcome]
                      : "No decision"}{" "}
                    · {money(item.payout)}
                  </td>
                  <td>
                    <strong className={item.match ? undefined : "score-miss"}>
                      {item.match ? "Match" : "Miss"}
                    </strong>
                  </td>
                  <td className="comparison-reason">{item.reason ?? "—"}</td>
                  <td className="numeric">{item.letter ?? "Not graded"}</td>
                  <td>{yesNo(item.same_grounds)}</td>
                  <td>{yesNo(item.same_section)}</td>
                  <td className="numeric">{cost(item.cost)}</td>
                  <td className="numeric">{seconds(item.seconds)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
