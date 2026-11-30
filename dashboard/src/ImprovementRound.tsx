import { useLocale } from "./i18n/locale";
import type { ReactNode } from "react";
import { Diff } from "./Configuration";
import { cost } from "./runs";
import { Badge } from "./Shared";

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
export interface Round {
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
  verdict: "kept" | "rolled_back" | null;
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
} as const;
const accuracy = (score: Score) =>
  score.accuracy === undefined ? "—" : (score.accuracy * 100).toFixed(1) + "%";
export function VerdictLabel({
  verdict,
}: {
  readonly verdict: NonNullable<Round["verdict"]>;
}) {
  const { t } = useLocale();
  return verdict === "kept" ? t("Kept") : t("Rolled back");
}
function tone(status: Round["status"]) {
  if (status.startsWith("waiting")) return "waiting_for_sign_off";
  if (status === "stopped") return "no_decision";
  return status === "finished" ? "decided" : "in_progress";
}

function ScoreTable({ round }: { readonly round: Round }) {
  const { t } = useLocale();
  if (!round.candidate) return null;
  return (
    <table className="round-scores">
      <thead>
        <tr>
          <th>{t("Held-out measures")}</th>
          <th className="numeric">{t("Accuracy")}</th>
          <th className="numeric">{t("Grade")}</th>
          <th className="numeric">{t("Cost per claim")}</th>
          <th className="numeric">{t("Time per claim (s)")}</th>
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
            <th scope="row">{t(label)}</th>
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

export function RoundStatus({ round }: { readonly round: Round }) {
  const { t } = useLocale();
  const progress = round.status === "baseline" || round.status === "evaluating";
  return (
    <span className="round-status">
      <Badge tone={tone(round.status)} text={t(statuses[round.status])} />
      {progress && <span>{t("{count} of 3", { count: round.progress })}</span>}
    </span>
  );
}

export function RoundDetails({
  round,
  children,
}: {
  readonly round: Round;
  readonly children?: ReactNode;
}) {
  const { t, text, localDateTime, effort } = useLocale();
  return (
    <div className="round-details">
      <p>
        {t("Recipe {number}", { number: round.recipe_version })} ·{" "}
        {t("{count} agents", { count: round.settings.concurrency })} ·{" "}
        {t("{spent} spent of {budget}", {
          spent: cost(round.cost),
          budget: cost(round.settings.budget),
        })}
      </p>
      {round.verdict && (
        <p>
          <strong>
            <VerdictLabel verdict={round.verdict} />
          </strong>{" "}
          · {round.verdict_reason}
        </p>
      )}
      {round.stop_reason && <p>{text(round.stop_reason)}</p>}
      <div className="table-scroll">
        <ScoreTable round={round} />
      </div>
      {round.proposal && (
        <section className="round-proposal">
          <h3>{t("Proposal")}</h3>
          <p>{round.proposal.args.reason}</p>
          {round.proposal.kind === "change" && (
            <p>
              {round.proposal.previous_model} (
              {effort(round.proposal.previous_effort ?? "")}) →{" "}
              {round.proposal.args.model} (
              {effort(round.proposal.args.reasoning_effort ?? "")})
            </p>
          )}
          <Diff value={round.proposal.diff} />
          {children}
        </section>
      )}
      {round.reviews.map((review, index) => (
        <details key={review.at + String(index)}>
          <summary>
            {review.approved ? t("Approved") : t("Rejected")} ·{" "}
            {review.handler_id} · {localDateTime(review.at)}
          </summary>
          <p>{review.args.reason}</p>
          <p>{review.review_reason}</p>
          <Diff value={review.diff} />
        </details>
      ))}
    </div>
  );
}
