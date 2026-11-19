"""Reset the local claims pilot database to the seed data."""

from argparse import ArgumentParser

from dotenv import load_dotenv

from backend import store


def main() -> None:
    parser = ArgumentParser(
        description="Clear the pilot database and reload the seed claims."
    )
    parser.parse_args()
    load_dotenv(override=True)
    try:
        store.initialize(reset=True)
    except store.ResetBlocked as exc:
        parser.exit(1, f"{exc}\n")
    print("Claims database reset. The seed claims are waiting for review.")


if __name__ == "__main__":
    main()
