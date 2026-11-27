"""Prepare the selected database without resetting its records."""

import os
from argparse import ArgumentParser

from dotenv import load_dotenv

from backend import settlement, store


def prepare_database() -> None:
    store.initialize()
    settlement.settle_legacy_signoffs()


def main() -> None:
    parser = ArgumentParser(description="Prepare the claims database.")
    parser.add_argument("--require-postgres", action="store_true")
    options = parser.parse_args()
    load_dotenv()
    if options.require_postgres and not os.getenv("DATABASE_URL"):
        parser.error("DATABASE_URL is required for this deployment.")
    prepare_database()
    print("Claims database ready.")


if __name__ == "__main__":
    main()
