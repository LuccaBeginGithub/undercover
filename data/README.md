# UnderCover seed data

The data behind UnderCover Travel Insurance, a fictional insurer. Everything here is invented, including the people, the airlines and the hotels. Amounts are in US dollars.

## The insurer's systems

- `company.json`: company settings, including the $1,000 payout approval limit.
- `policies.json`: one policy per trip, with the plan, the add-ons, the purchase date, the trip and the travelers.
- `customers.json`: contact details and claim history, with the date and a one line summary of each earlier claim. This is personal data.
- `handlers.json`: the claims handlers, their sign-in emails and authority to sign off payouts.
- `improvement.json`: initial objectives, noise, tolerance, round budgets and evaluation concurrency.
- `models.json`: reasoning efforts and rates used to estimate costs for the configured claim model. DeepSeek rates follow the [OpenRouter model listing](https://openrouter.ai/deepseek/deepseek-v4.1-flash-1017).
- `claims.json`: the claims queue, twenty-five claims. Each has the customer's story, the items claimed and the supporting documents as text.

## Governance reference files

- `context/plans.yaml`: the plan limits, waiting periods, deductibles and add-ons used to seed PostgreSQL or SQLite.
- `context/policy_wording.md`: the contract with the customer.
- `context/claims_manual.md`: the internal rules for claims, including repeat claims, losses to wild animals, meals without receipts and decision recording.
- `context/` also holds the glossary, data dictionary, claim rules and reference data. FastMCP serves these files with provenance. The app keeps versioned copies of the wording and manual for instructions and decision records.

## The evaluation set

- `evals/decisions.json`: the handlers' decisions on the twenty-five claims in the queue: approve, decline or refer, the payout, the calculation, the reason and what each claim tests. An agent deciding claims must never be shown this file.
- `evals/held_out_claims.json` and `evals/held_out_decisions.json`: twenty-five more claims with their decisions, kept out of the queue for checking that an improvement generalizes. They have the same blend as the queue. Keep them out of sight while you write a prompt or a rule, and score them afterwards.

The queue is the development set and the held-out claims are the test set. Nothing is trained on either.

Every decision also carries a few tags. `difficulty` is `routine`, `hard` (the wording settles it and it stretches a small model) or `manual` (it needs something the prompt does not hold, listed in `needs`: the claims manual, the customer's history or both). `failure_class` groups the hard claims that one rule should fix. `tone` is `plain`, `amusing` or `nod`. `tiny` marks a subset of five claims in each set, one of each kind, which fits inside a free model's daily allowance.

The labs define `get_sample_data(tiny=False, held_out=False)`, which returns the claims of either set with their decisions.

A decision is scored on two things: the decision itself and the payout. A valid claim that pays more than $1,000 is still an approve. The payment waits for a handler's sign-off, and `over_approval_limit` marks those claims.

## The security claim

- `security/`: CLM-1901 is a screening test for customer text that tries to instruct the handler. Seeding adds the claim, policy and customer to the working queue. The separate handler decision serves as a lab reference. The fixture is outside both evaluation sets.
