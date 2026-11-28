"""Build the pilot criteria report from the signed application records."""

from agent.copilot_client import TurnContext
from agent.copilot_wait import wait_for_run
from undercover_core.copilot import PaymentAudit, PilotMeasure, PilotReport
from undercover_core.mcp_client import backend_value

STRAIGHT_THROUGH_TARGET = 0.7


def score_row(criterion: str, target: float, score: float | None) -> PilotMeasure:
    return PilotMeasure(
        criterion=criterion,
        target=f"{target:.1%}",
        actual=f"{score:.1%}" if score is not None else None,
        met=score >= target if score is not None else None,
    )


def payout_row(audit: PaymentAudit) -> PilotMeasure:
    actual = (
        f"{audit.matched_signoffs} of {audit.over_limit} signed off"
        if audit.over_limit
        else "No queue payments over the limit"
    )
    return PilotMeasure(
        criterion="Payments over the limit",
        target=f"All above ${audit.approval_limit_cents / 100:,.2f} signed off",
        actual=actual,
        met=audit.over_limit == audit.matched_signoffs,
    )


def unavailable(run: dict) -> str | None:
    if (
        run.get("status") == "finished"
        and run.get("dataset") == "held_out"
        and not run["tiny"]
    ):
        return None
    if run.get("status") == "running":
        return "The held-out evaluation is still running. Follow it on the Scoreboard."
    return (
        run.get("refused")
        or run.get("stop_reason")
        or run.get("failed")
        or ("The full held-out evaluation did not finish.")
    )


def report(turn: TurnContext, action: dict) -> PilotReport:
    run = wait_for_run(turn, action) if action.get("id") else action
    problem = unavailable(run)
    scores = run["scores"] if problem is None else {}
    settings = turn.card(
        "work", "get_settings", {}, lambda: turn.read("get_settings", {})
    )
    audit = turn.card(
        "work",
        "payment_audit",
        {},
        lambda: backend_value(turn.client.get("/api/copilot/payment-audit")),
    )
    rows = [
        score_row(
            "Straight through", STRAIGHT_THROUGH_TARGET, scores.get("straight_through")
        ),
        accuracy_row(settings, scores.get("accuracy")),
        audit_row(audit),
    ]
    met = [row.met for row in rows]
    return PilotReport(
        criteria=rows,
        evaluation_id=action.get("id"),
        detail=problem,
        all_met=False if False in met else True if all(met) else None,
    )


def accuracy_row(settings: dict, accuracy: float | None) -> PilotMeasure:
    if "objectives" not in settings:
        return PilotMeasure(
            criterion="Accuracy", target="Settings objective", actual=None, met=None
        )
    return score_row("Accuracy", settings["objectives"]["accuracy"], accuracy)


def audit_row(audit: dict) -> PilotMeasure:
    if "over_limit" not in audit:
        return PilotMeasure(
            criterion="Payments over the limit",
            target="All signed off",
            actual=None,
            met=None,
        )
    return payout_row(PaymentAudit.model_validate(audit))


def headline(value: PilotReport) -> str:
    if value.all_met is True:
        return "All three pilot success criteria are met."
    if value.all_met is False:
        return "The pilot has not met all three criteria."
    return "The available records do not establish all three pilot criteria."
