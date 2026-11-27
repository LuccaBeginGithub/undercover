"""Start or resume one claim through the UnderCover services."""

from argparse import ArgumentParser
from urllib.parse import quote

from dotenv import load_dotenv

from agent.main import backend


def main() -> None:
    parser = ArgumentParser(description="Start or resume an UnderCover claim.")
    parser.add_argument("claim_id")
    options = parser.parse_args()
    load_dotenv()
    claim_id = quote(options.claim_id, safe="")
    with backend() as client:
        response = client.post(f"/api/agent/claims/{claim_id}/review")
        if response.is_error:
            parser.exit(1, f"{response.json().get('detail', response.reason_phrase)}\n")
        print(response.json())


if __name__ == "__main__":
    main()
