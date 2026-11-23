"""Start or resume one claim through the UnderCover services."""

from argparse import ArgumentParser
from urllib.parse import quote

import httpx
from dotenv import load_dotenv

from agent.main import backend
from backend.agent_client import agent_url


def main() -> None:
    parser = ArgumentParser(description="Start or resume an UnderCover claim.")
    parser.add_argument("claim_id")
    options = parser.parse_args()
    load_dotenv()
    claim_id = quote(options.claim_id, safe="")
    with backend() as client:
        response = client.get(f"/api/claims/{claim_id}")
        if response.is_success:
            claim = response.json()
            if claim["evaluation_copy"]:
                parser.exit(1, "Evaluation claims are worked by their evaluation.\n")
            if claim["status"] == "in_progress":
                response = httpx.post(
                    f"{agent_url()}/claims/{claim_id}/resume", timeout=3
                )
            else:
                response = client.post(f"/api/claims/{claim_id}/run")
        if response.is_error:
            parser.exit(1, f"{response.json().get('detail', response.reason_phrase)}\n")
        print(response.json())


if __name__ == "__main__":
    main()
