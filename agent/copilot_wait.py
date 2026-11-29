"""Follow the exact Runtime run a handler started."""

from time import monotonic, sleep

from agent.copilot_client import TurnContext

WAIT_SECONDS = 15 * 60
POLL_SECONDS = 3


def tool_for(dataset: str) -> str:
    return "read_dispatch" if dataset == "queue" else "read_evaluation"


def wait_for_run(turn: TurnContext, accepted: dict) -> dict:
    name = tool_for(accepted["dataset"])
    inputs = {"run_id": accepted["id"]}
    return turn.card("work", name, inputs, lambda: poll(turn, name, inputs))


def poll(turn: TurnContext, name: str, inputs: dict) -> dict:
    deadline = monotonic() + WAIT_SECONDS
    while True:
        run = turn.read(name, inputs)
        if run["status"] != "running":
            return run
        remaining = deadline - monotonic()
        if remaining <= 0:
            return run
        sleep(min(POLL_SECONDS, remaining))


def needs_handler(turn: TurnContext) -> str:
    queue = turn.card("claim", "list_claims", {}, lambda: turn.read("list_claims", {}))
    if isinstance(queue, dict):
        return "I could not load the [Claims queue](#queue). Try opening it directly."
    sections = {
        "waiting_for_sign_off": ("Payouts awaiting sign-off", []),
        "refer": ("Referred claims", []),
        "needs_handler": ("Claims left for a handler", []),
        "sent_back": ("Sent back and awaiting review", []),
    }
    for row in queue:
        status = row["status"]
        if status == "decided" and row["decision_outcome"] == "refer":
            status = "refer"
        if status in sections:
            text = row["claim_id"]
            if status == "waiting_for_sign_off" and row["payout"] is not None:
                text += f" · ${row['payout']:,.2f}"
            sections[status][1].append(text)
    lines = [
        f"- **{title}** · {', '.join(values)}"
        for title, values in sections.values()
        if values
    ]
    return "\n".join(lines) or "No claims currently need a handler."


def follow(turn: TurnContext, action: dict, grant: dict) -> str:
    title = "Dispatch" if action["dataset"] == "queue" else "Evaluation"
    link = (
        "[Claims queue](#queue)"
        if title == "Dispatch"
        else (f"[Scoreboard](#scoreboard/{action['id']})")
    )
    if not grant["wait"]:
        note = action.get("delivery")
        return f"{note or title + ' started.'} Follow it on the {link}."
    result = wait_for_run(turn, action)
    status = result.get("status")
    if status == "running":
        return f"{title} is still running. Follow it on the {link}."
    if status != "finished":
        reason = (
            result.get("stop_reason")
            or result.get("failed")
            or result.get("refused")
            or action.get("delivery")
        )
        return f"{title} stopped. {reason or 'Open the results for details.'} {link}"
    if title == "Dispatch":
        return (
            f"Dispatch finished. Here is what needs a handler.\n\n{needs_handler(turn)}"
        )
    scores = result["scores"]
    return (
        f"Evaluation finished with {scores['accuracy']:.1%} accuracy and "
        f"{scores['straight_through']:.1%} straight through. See the {link}."
    )
