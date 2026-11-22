# UnderCover claims

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy and our policy wording. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The UnderCover Agent

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim, the customer's policy and claim history, and the relevant sections of the policy wording and claims manual
- approve, decline or refer the claim
- calculate the payout with UnderCover's payout rules when it approves
- explain the decision in two or three sentences and record the relevant wording and manual references

Handlers can start all waiting claims, limit a trial to a chosen number of claims, or start a review for one named claim. The queue agent chooses the order and delegates each claim to its own claim agent. The agent resumes an interrupted review on the same attempt and finishes a stopped queue run before new work. It checks for missed work and reports the outcomes at the end of the run. An undecided claim returns to waiting after its first failure. The queue agent retries it during the run. After two failed attempts, the claim is left for a handler.

When an approval needs sign-off, the claim agent pauses. The handler's sign-off moves the claim to **In progress** until the agent resumes and records the simulated payment. The sign-off stands if the agent is offline.

Our goal is to handle claims straight through, as accurately as our handlers do.

## What the team needs to see

- The queue shows which claims are waiting, in progress, waiting for sign-off, decided or left for a handler.
- The current run's ordered to-do list and its summary.
- Each claim in full, with the agent's decision and its reasons.
- The agent's steps as it works, including which wording and manual sections it read.
- The queue and claim agents' instructions, read only.

## Rules

- A payout over $1,000 needs a handler's sign-off. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- The policy wording is the contract. The claims manual governs how UnderCover interprets it, checks evidence and handles exceptions.
- Our handlers' own decisions on these claims are in `data/evals/`. We use them to check the agent's work. The agent must never see them.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` are for checking the agent later and stay out of the queue.

## Not for now

- No sign-in. Everyone who uses the screens sees everything.
- No real payments.
- No messages to customers.
