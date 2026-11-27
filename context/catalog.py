"""Load and query the business files once per service process."""

from pathlib import Path

from undercover_core.governance import DOCUMENT_FILES, GOVERNANCE, document, read_yaml
from undercover_core.mcp_client import ToolRefusal
from undercover_core.tool_contracts import CONTEXT_TOOLS, Document, Plan, Record


def words(query: str) -> list[str]:
    return query.casefold().split()


class Catalog:
    def __init__(self, directory: Path = GOVERNANCE):
        self.glossary = read_yaml(directory / "glossary.yaml")
        self.dictionary = read_yaml(directory / "data_dictionary.yaml")
        self.plans = read_yaml(directory / "plans.yaml")
        self.rules = read_yaml(directory / "claim_rules.yaml")
        self.reference = read_yaml(directory / "reference_data.yaml")
        self.documents = {
            name: document(directory / filename, name)
            for name, filename in DOCUMENT_FILES.items()
        }

    def invoke(self, name: str, arguments: dict) -> dict:
        spec = CONTEXT_TOOLS[name]
        return getattr(self, name)(**spec.inputs.model_validate(arguments).model_dump())

    def lookup_term(self, term: str) -> dict:
        """Look up a term in the policy glossary."""
        entries = self.glossary["terms"]
        source = self.glossary["source"]
        for entry in entries:
            if entry["term"].casefold() == term.strip().casefold():
                return {**entry, "source": source}
        return {"terms": [entry["term"] for entry in entries], "source": source}

    def describe_fields(self, record: Record) -> dict:
        """Describe fields in a business record."""
        return next(
            {**entry, "source": self.dictionary["source"]}
            for entry in self.dictionary["records"]
            if entry["record"] == record
        )

    def get_plan(self, plan: Plan) -> dict:
        """Read a plan's benefits, limits and add-ons."""
        return next(
            {
                **entry,
                "source": self.plans["source"],
                "deductible_applies_to": self.plans["deductible_applies_to"],
                "add_ons": self.plans["add_ons"],
            }
            for entry in self.plans["plans"]
            if entry["plan"] == plan
        )

    def get_claim_rules(self) -> dict:
        """Read the rules claims operations applies."""
        return self.rules

    def search_reference_data(self, query: str) -> dict:
        """Find facts containing every query word."""
        terms = words(query)
        matches = [
            {"topic": entry["topic"], "fact": fact}
            for entry in self.reference["topics"]
            for fact in entry["facts"]
            if terms and all(term in fact.casefold() for term in terms)
        ]
        return {"matches": matches, "source": self.reference["source"]}

    def search_documents(self, query: str) -> dict:
        """Find numbered reference sections by text."""
        terms = words(query)
        matches = [
            {key: value for key, value in section.items() if key != "text"}
            for record in self.documents.values()
            for section in record["sections"]
            if all(
                term in f"{section['title']} {section['text']}".casefold()
                for term in terms
            )
        ]
        return {
            "matches": matches,
            "sources": [record["source"] for record in self.documents.values()],
        }

    def read_section(self, document: Document, number: int) -> dict:
        """Read one numbered wording or manual section."""
        for section in self.documents[document]["sections"]:
            if section["number"] == number:
                return section
        raise ToolRefusal("context", "Reference section not found.", "not_found")
