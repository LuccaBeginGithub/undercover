import { Badge } from "./Shared";
import { money, outcomes, type Outcome, type Status } from "./claims";

const states = {
  todo: { tone: "waiting", label: "To do" },
  in_progress: { tone: "in_progress", label: "In progress" },
  done: { tone: "decided", label: "Done" },
  needs_handler: { tone: "needs_handler", label: "Left for a handler" },
} as const;

interface RunItem {
  claim_id: string;
  state: keyof typeof states;
  attempts: number;
  outcome: Outcome | null;
  payout: number | null;
  claim_status: Status;
}

export interface QueueReview {
  status: "running" | "finished" | "interrupted";
  total: number;
  items: RunItem[];
  summary: string | null;
}

export function QueueRun({ review }: { readonly review: QueueReview }) {
  const settled = review.items.filter(
    (item) => item.state === "done" || item.state === "needs_handler",
  ).length;
  return (
    <section className="panel run-panel" aria-labelledby="run-heading">
      <div className="run-heading">
        <h2 id="run-heading">Run to-do list</h2>
        <span className="counter">
          {settled} of {review.total} worked
        </span>
      </div>
      <p role="status">
        {review.summary ??
          (review.status === "running" && review.items.length === 0
            ? "Planning reviews…"
            : "Queue review " + review.status + ".")}
      </p>
      {review.items.length > 0 && (
        <ol className="run-items">
          {review.items.map((item) => (
            <li key={item.claim_id}>
              <a className="identifier" href={"#claims/" + item.claim_id}>
                {item.claim_id}
              </a>
              <Badge
                tone={states[item.state].tone}
                text={states[item.state].label}
              />
              {item.outcome && (
                <span className="run-result">
                  {outcomes[item.outcome]} · {money(item.payout ?? 0)}
                  {item.claim_status === "waiting_for_sign_off" &&
                    " · Awaiting sign-off"}
                </span>
              )}
              {item.state === "todo" && item.attempts > 0 && (
                <span className="run-result">Ready to retry</span>
              )}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
