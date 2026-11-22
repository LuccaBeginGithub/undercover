"""Start or resume a run through the UnderCover services."""

from argparse import ArgumentParser

import httpx
from dotenv import load_dotenv

from agent.main import backend
from backend.agent_client import agent_url


def main() -> None:
    parser = ArgumentParser(description="Start or resume an UnderCover queue run.")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--max-claims", type=int)
    target.add_argument("--claim")
    options = parser.parse_args()
    load_dotenv()
    with backend() as client:
        pending = client.get("/api/agent/work")
        pending.raise_for_status()
        work = pending.json()
        queue = work["queue"]
        active = queue and queue["run_id"] and queue["status"] != "finished"
        if work["claims"] or active:
            response = httpx.post(f"{agent_url()}/work", timeout=10)
        elif options.claim:
            response = client.post(f"/api/claims/{options.claim}/run")
        elif options.max_claims is not None:
            response = client.post(
                "/api/queue-review/capped", json={"max_claims": options.max_claims}
            )
        else:
            response = client.post("/api/queue-review")
        if response.is_error:
            parser.exit(1, f"{response.json().get('detail', response.reason_phrase)}\n")
        print(response.json())


if __name__ == "__main__":
    main()
