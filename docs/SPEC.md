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

Handlers choose how many claim agents to run at once and start a dispatch. The dispatcher works eligible claims oldest submitted first. A stopped review resumes on its saved attempt the next time it is dispatched. Rate limits and timeouts retry from the last saved step. Other failures get a fresh attempt, and a second failed attempt leaves the claim for a handler.

Handlers can also run an evaluation on copies from either labelled set, choosing all 25 claims or its five tiny claims. Approvals above the limit count as evaluated while they await sign-off. Evaluation copies cannot be signed off.

When an approval needs sign-off, the claim waits for a senior handler. Signing off records the sign-off and the exact simulated payment in one transaction and sets the claim to **Decided**, even when the agent is offline.

Our goal is to handle claims straight through, as accurately as our handlers do.

## Handler sign-in and improvements

Handlers sign in with their UnderCover email and password. The system records the signed-in handler on actions that require approval. Senior handlers can approve held payouts, manage improvement rounds and change platform settings.

The improver proposes versioned changes to the claim agent's instructions, model and reasoning effort, as well as its own recipe. Dana approves or rejects each proposal. Full evaluations measure the candidate against the current version using the same explanation judge for both. The system keeps a candidate only when it meets the round's objectives and improves within its tolerances. Each round uses its starting settings and has a spending limit.

## What the team needs to see

- The queue shows which claims are waiting, in progress, waiting for sign-off, decided or left for a handler.
- Each dispatch's claims, outcomes, payouts awaiting sign-off, model cost and working time.
- Each claim in full, with the agent's decision and its reasons.
- The agent's steps as it works, including which wording and manual sections it read.
- The claim agent's current configuration, earlier versions and their differences.
- Improvement rounds with proposal reviews, held-out results, verdicts and spending.
- The platform's settings, including approval limits and the objectives for improvement.
- A scoreboard with evaluation accuracy, mistake cost, straight-through rate, model cost, time and claim comparisons.

## Rules

- A payout over the approval limit in effect when the decision was made needs a senior handler's sign-off. The initial limit is $1,000. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- The agent authenticates to the backend with a service key. Handler actions require their own verified session and the appropriate role. The agent's tools have a separate API description with eight operations.
- A security model screens all customer-submitted claim evidence before the claim model reads it. Text that tries to instruct the handler sends the claim to a handler with the screening reason and zero payout. An unreadable or failed screen keeps the evidence from the claim model.
- The policy wording is the contract. The claims manual governs how UnderCover interprets it, checks evidence and handles exceptions.
- Handler decisions in `data/evals/` are used for scoring and grading. The claim agent sees only claim evidence. The improver can read handler decisions and reasons from the evaluation set and aggregate scores from the held-out set.
- Amounts are in US dollars.

## Our records

Everything is in `data/`, described in `data/README.md`: the claims queue, the policies, the customers, the plans, the handlers, the policy wording and the claims manual. The held-out claims in `data/evals/` are for evaluations and stay out of the queue.

## Not for now

- No real payments.
- No messages to customers.
