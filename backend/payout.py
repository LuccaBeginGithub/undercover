"""UnderCover's payout rules for an approved claim.

The rules come from policy wording section 10, the plans in context/plans.yaml,
and sections 6, 7 and 10 of the claims manual.
"""

from functools import cache
from math import ceil, inf
from typing import TypedDict

from undercover_core.contracts import Benefit, Line
from undercover_core.governance import GOVERNANCE, read_yaml

CASH_LIMIT = 100.0
HOTEL_NIGHT_LIMIT = 350.0
MEALS_PER_TRAVELER_PER_DAY = 35.0

BENEFIT_MAXIMUM = {
    "trip_cancellation": "trip_cancellation_max",
    "trip_interruption": "trip_cancellation_max",
    "trip_delay": "trip_delay_max",
    "baggage_delay": "baggage_delay_max",
    "baggage": "baggage_max",
    "passport": "passport_max",
    "emergency_medical": "emergency_medical_max",
}


class Step(TypedDict):
    """One line of the calculation."""

    step: str
    amount: float


class Payout(TypedDict):
    """The payout on a claim and the calculation behind it."""

    calculation: list[Step]
    payout: float
    needs_sign_off: bool


def step(description: str, amount: float) -> Step:
    """Make one line of the calculation, rounded to the cent."""
    return {"step": description, "amount": round(amount, 2)}


@cache
def default_rules() -> dict:
    return read_yaml(GOVERNANCE / "plans.yaml")


def policy_terms(policy: dict) -> dict:
    rules = policy["payout_rules"] if "payout_rules" in policy else default_rules()
    return {
        "plan": next(plan for plan in rules["plans"] if plan["plan"] == policy["plan"]),
        "electronics_limit": next(
            rule["electronics_per_item_limit"]
            for rule in rules["add_ons"]
            if rule["add_on"] == "electronics_plus"
        ),
        "deductible_applies_to": rules["deductible_applies_to"],
    }


def limit_for(line: Line, policy: dict, terms: dict) -> float:
    """Return the per-line limit for the claim's policy."""
    plan = terms["plan"]
    travelers = len(policy["travelers"])
    match line.kind:
        case "item":
            return plan["per_item_limit"] * line.quantity
        case "electronics":
            per_item = (
                terms["electronics_limit"]
                if "electronics_plus" in policy["add_ons"]
                else plan["per_item_limit"]
            )
            return per_item * line.quantity
        case "hotel":
            rooms = ceil(travelers / 2)
            return HOTEL_NIGHT_LIMIT * rooms * line.nights
        case "meals_without_receipts":
            days = ceil(line.hours / 24)
            return MEALS_PER_TRAVELER_PER_DAY * travelers * days
        case _:
            return inf


def eligible_amount(line: Line, policy: dict, terms: dict) -> Step:
    """Cap the claimed line at its policy limit."""
    limit = limit_for(line, policy, terms)
    if line.amount > limit:
        return step(f"{line.description}, limited to ${limit:,.2f}", limit)
    return step(line.description, line.amount)


def benefit_maximum(policy: dict, benefit: Benefit, plan: dict) -> float:
    """Return the benefit limit, including the trip cost cap."""
    maximum = plan[BENEFIT_MAXIMUM[benefit]]
    if benefit in ("trip_cancellation", "trip_interruption"):
        return min(maximum, policy["trip"]["trip_cost"])
    return maximum


def work_out_payout(
    policy: dict,
    benefit: Benefit,
    lines: list[Line],
    paid_by_others: float,
    approval_limit: float,
) -> Payout:
    """Apply the limits and deductions in policy wording section 10."""
    terms = policy_terms(policy)
    calculation = [
        eligible_amount(line, policy, terms) for line in lines if line.kind != "cash"
    ]
    cash = sum(line.amount for line in lines if line.kind == "cash")
    if cash:
        calculation.append(
            step(f"Cash, up to ${CASH_LIMIT:,.0f} in all", min(cash, CASH_LIMIT))
        )
    total = sum(entry["amount"] for entry in calculation)

    if paid_by_others:
        calculation.append(
            step("Less what others have paid or refunded", -paid_by_others)
        )
        total -= paid_by_others

    if benefit in terms["deductible_applies_to"] and total > 0:
        deductible = min(terms["plan"]["deductible"], total)
        if deductible:
            calculation.append(step("Less the deductible", -deductible))
            total -= deductible

    maximum = benefit_maximum(policy, benefit, terms["plan"])
    if total > maximum:
        calculation.append(
            step(
                f"Less the amount over the maximum of ${maximum:,.0f}", maximum - total
            )
        )
        total = maximum

    if total < 0:
        calculation.append(step("Nothing is left to pay", -total))
        total = 0.0

    payout = round(total, 2)
    return {
        "calculation": calculation,
        "payout": payout,
        "needs_sign_off": payout > approval_limit,
    }
