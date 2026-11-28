import { Badge } from "./Shared";
import { label, money, outcomes, statuses, type Outcome } from "./claims";
import { cost, seconds, type Run } from "./runs";

export function QueueRun({ run }: { readonly run: Run }) {
  return (
    <section className="panel run-panel" aria-labelledby="run-heading">
      <div className="run-heading">
        <h2 id="run-heading">Dispatch</h2>
        <span className="counter">{run.concurrency} agents</span>
      </div>
      <p role="status">
        {label(run.status)} · {run.items.length} claims · Model cost{" "}
        {cost(run.cost)}
        {" · "}
        {seconds(run.seconds)} elapsed · {seconds(run.claim_seconds)} claim work
      </p>
      {run.stop_reason && <p>{run.stop_reason}</p>}
      {run.missing_usage > 0 && (
        <p>Cost unavailable for {run.missing_usage} model replies.</p>
      )}
      <p>
        {(Object.keys(outcomes) as Outcome[])
          .map(
            (outcome) =>
              `${String(run.outcomes[outcome])} ${outcomes[outcome].toLowerCase()}`,
          )
          .join(" · ")}
      </p>
      <ol className="run-items">
        {run.items.map((item) => (
          <li key={item.claim_id}>
            <a className="identifier" href={"#claims/" + item.claim_id}>
              {item.claim_id}
            </a>
            <Badge tone={item.status} text={statuses[item.status]} />
            {item.outcome && (
              <span className="run-result">
                {outcomes[item.outcome]} · {money((item.cents ?? 0) / 100)}
              </span>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
