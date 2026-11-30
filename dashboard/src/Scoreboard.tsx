import { useLocale, type Locale } from "./i18n/locale";
import { useCallback, useState } from "react";
import { api, useResource } from "./api";
import type { Outcome } from "./claims";
import {
  maxConcurrency,
  runTone,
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
const evaluationName = (run: Evaluation, t: Locale["t"]) =>
  t(run.dataset === "held_out" ? "Held-out set" : "Evaluation set") +
  " · " +
  t(run.tiny ? "Tiny" : "Full");
const percent = (value: number) => (100 * value).toFixed(1) + "%";

function EvaluationForm({
  running,
  refresh,
}: {
  readonly running: boolean;
  readonly refresh: () => void;
}) {
  const { t } = useLocale();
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
      <h2 id="evaluation-form-heading">{t("Start an evaluation")}</h2>
      <form
        className="evaluation-form"
        onSubmit={(event) => {
          event.preventDefault();
          if (canStart) void start();
        }}
      >
        <div className="field">
          <label htmlFor="dataset">{t("Dataset")}</label>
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
            <option value="evaluation">{t("Evaluation set")}</option>
            <option value="held_out">{t("Held-out set")}</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="evaluation-count">{t("Claim count")}</label>
          <select
            id="evaluation-count"
            className="field-control"
            value={tiny ? "5" : "25"}
            onChange={(event) => {
              setTiny(event.target.value === "5");
            }}
          >
            <option value="25">{t("25 claims · Full set")}</option>
            <option value="5">{t("5 claims · Tiny set")}</option>
          </select>
        </div>
        <div className="field count-field">
          <label htmlFor="eval-concurrency">{t("Claim agents at once")}</label>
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
          {t("Start evaluation")}
        </button>
      </form>
      {error && <Notice message={error} />}
    </section>
  );
}

function yesNo(t: Locale["t"], value?: number | null) {
  if (value == null) return "—";
  return value >= 0.5 ? t("Yes") : t("No");
}

function ScoreCells({ run }: { readonly run: Evaluation }) {
  const { t, cost, money, seconds } = useLocale();
  const score = run.scores;
  return (
    <>
      <td>
        <strong className="table-number">{percent(score.accuracy)}</strong>
        <small>
          {t("{value} decision accuracy", {
            value: percent(score.decision_accuracy),
          })}
        </small>
      </td>
      <td>
        <strong className="table-number">
          {percent(score.straight_through)}
        </strong>
        <small>
          {t("{amount} mistake cost", {
            amount: money(score.cost_of_mistakes),
          })}
        </small>
      </td>
      <td>
        <strong className="table-number">
          {score.grade?.toFixed(2) ?? "—"}
        </strong>
        <small>
          {t("{amount} judge cost", { amount: cost(run.judge_cost ?? 0) })}
        </small>
      </td>
      <td>
        <strong className="table-number">{cost(score.cost_per_claim)}</strong>
        <small>
          {t("{value} per claim", { value: seconds(score.seconds_per_claim) })}
        </small>
      </td>
      <td className="numeric">{seconds(run.seconds)}</td>
    </>
  );
}

function EvaluationHistory({ runs }: { readonly runs: Evaluation[] }) {
  const { t, dateTime, label } = useLocale();
  return (
    <section className="panel table-panel" aria-labelledby="evaluation-history">
      <div className="panel-heading">
        <h2 id="evaluation-history">{t("Evaluation history")}</h2>
      </div>
      {!runs.length ? (
        <p className="empty">{t("No evaluations yet.")}</p>
      ) : (
        <div
          className="table-scroll"
          role="region"
          aria-label={t("Evaluation results")}
        >
          <table className="data-table score-table">
            <thead>
              <tr>
                <th scope="col">{t("Evaluation")}</th>
                <th scope="col">{t("Status")}</th>
                <th scope="col">{t("Accuracy")}</th>
                <th scope="col">{t("Straight-through")}</th>
                <th scope="col">{t("Average grade")}</th>
                <th scope="col">{t("Model cost per claim")}</th>
                <th scope="col" className="amount">
                  {t("Use time")}
                </th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.id}>
                  <th scope="row">
                    <a href={"#scoreboard/" + run.id}>
                      {evaluationName(run, t)}
                    </a>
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
  const { t } = useLocale();
  const { data, error, refresh } = useResource(loadEvaluations, 2000);
  return (
    <div className="stack dashboard-page">
      <header className="page-title">
        <div>
          <h1>{t("Scoreboard")}</h1>
          <p>
            {t(
              "Compare claim decisions and explanation grades across evaluations.",
            )}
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
      {!data && !error && <p role="status">{t("Loading evaluations…")}</p>}
      {data && <EvaluationHistory runs={data} />}
    </div>
  );
}

export function EvaluationPage({ id }: { readonly id: string }) {
  const { t } = useLocale();
  const load = useCallback(
    () => api<EvaluationDetail>("evaluations/" + encodeURIComponent(id)),
    [id],
  );
  const { data, error, refresh } = useResource(load, 2000);
  return (
    <div className="stack dashboard-page">
      <a className="back" href="#scoreboard">
        {t("← Scoreboard")}
      </a>
      {error && <Notice message={error} retry={refresh} />}
      {!data && !error && <p role="status">{t("Loading evaluation…")}</p>}
      {data && <EvaluationResults run={data} />}
    </div>
  );
}

function EvaluationResults({ run }: { readonly run: EvaluationDetail }) {
  const { t, label, money, cost, seconds, effort, outcome, text } = useLocale();
  return (
    <>
      <header className="page-title">
        <div>
          <h1>{evaluationName(run, t)}</h1>
          <p>
            {label(run.status)} ·{" "}
            {t("{count} agents", { count: run.concurrency })} · {run.model} ·{" "}
            {t("{effort} reasoning", { effort: effort(run.reasoning_effort) })}
            {run.version
              ? " · " + t("Version {number}", { number: run.version })
              : ""}
          </p>
        </div>
      </header>
      {!!run.judge_models?.length && (
        <p>
          {t("Explanation judge")} · {run.judge_models.join(", ")}
        </p>
      )}
      {run.stop_reason && <p>{text(run.stop_reason)}</p>}
      {run.missing_usage > 0 && (
        <p>
          {t("Cost unavailable for {count} model replies.", {
            count: run.missing_usage,
          })}
        </p>
      )}
      <section
        className="panel table-panel"
        aria-labelledby="claim-comparisons"
      >
        <div className="panel-heading">
          <h2 id="claim-comparisons">{t("Claim comparisons")}</h2>
        </div>
        <div
          className="table-scroll"
          role="region"
          aria-label={t("Claim comparisons table")}
        >
          <table className="data-table comparison-table">
            <thead>
              <tr>
                <th>{t("Claim")}</th>
                <th>{t("Handler decision")}</th>
                <th>{t("Agent decision")}</th>
                <th>{t("Result")}</th>
                <th>{t("Agent reason")}</th>
                <th className="numeric">{t("Grade")}</th>
                <th>{t("Same grounds")}</th>
                <th>{t("Same section")}</th>
                <th className="numeric">{t("Model cost")}</th>
                <th className="numeric">{t("Work time")}</th>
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
                      {outcome(item.handler_outcome)} ·{" "}
                      {money(item.handler_payout)}
                    </strong>
                    {item.handler_reason && (
                      <small className="comparison-reason">
                        {item.handler_reason} · {item.handler_reference}
                      </small>
                    )}
                  </td>
                  <td>
                    {outcome(item.outcome ? item.agent_outcome : null)} ·{" "}
                    {money(item.payout)}
                  </td>
                  <td>
                    <strong className={item.match ? undefined : "score-miss"}>
                      {item.match ? t("Match") : t("Miss")}
                    </strong>
                  </td>
                  <td className="comparison-reason">{item.reason ?? "—"}</td>
                  <td className="numeric">{item.letter ?? t("Not graded")}</td>
                  <td>{yesNo(t, item.same_grounds)}</td>
                  <td>{yesNo(t, item.same_section)}</td>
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
