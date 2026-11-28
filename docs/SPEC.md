# UnderCover claims

From the head of claims operations at UnderCover Travel Insurance.

## How claims work today

UnderCover sells travel insurance on three plans: Economy, Premium and First. Our three claims handlers work through a queue of claims by hand. For each claim, a handler reads the customer's story and documents and checks them against the policy and our policy wording. Then they approve the claim with a payout, decline it or refer it. A claim is referred when it needs someone's judgment or more information, as the claims manual explains.

## The UnderCover Agent

We want an AI agent, the UnderCover Agent, to work the queue the way a handler does. For each claim it should:

- read the claim, the customer's policy and claim history, and the relevant sections of the policy wording and claims manual
- use the read-only context layer for definitions, record fields, plans, claim rules and reference data
- approve, decline or refer the claim
- calculate the payout with UnderCover's payout rules when it approves
- explain the decision in two or three sentences and record the relevant wording and manual references

When customer memory is enabled, the agent can look up notes from the same customer's earlier claims. It saves the permitted claim details and decision for background extraction after its work ends. Customer stories, supporting documents and medical details stay on the claim. The agent keeps evaluation copies and security referrals out of memory. It uses the claim history in our records to apply the repeat-claim rule.

Handlers choose how many claim agents to run at once and start a dispatch. The dispatcher works eligible claims oldest submitted first. A stopped review resumes on its saved attempt the next time it is dispatched. Rate limits and timeouts retry from the last saved step. Other failures get a fresh attempt, and a second failed attempt leaves the claim for a handler.

Handlers can also run an evaluation on copies from either labelled set, choosing all 25 claims or its five tiny claims. Approvals above the limit count as evaluated while they await sign-off. Evaluation copies cannot be signed off.

When an approval needs sign-off, the claim waits for a senior handler. Signing off records the sign-off and the exact simulated payment in one transaction and sets the claim to **Decided**, even when the agent is offline.

A senior handler can send a held queue decision back with a note of up to 1,000 characters. The claim keeps the prior decision, the note, the handler and the UTC time. It moves to **Sent back** until a worker takes it. The agent reviews the note against the policy wording and claims manual with a fresh model-call allowance. The new decision follows the usual calculation and sign-off rules. A dispatch picks up a sent-back claim when the individual resume could not run.

A dispatch, an evaluation and an improvement round that is executing share one work slot. An improvement round waiting for a proposal review releases the slot. Individual claim resumes can run alongside work in the slot. A new start stops earlier work after five minutes without a heartbeat and leaves unfinished queue claims available on their saved reviews.

Our goal is to handle claims straight through, as accurately as our handlers do.

## Handler sign-in and improvements

Handlers sign in with their UnderCover email and password. The system records the signed-in handler on actions that require approval. Senior handlers can approve held payouts, manage improvement rounds and change platform settings.

The improver proposes versioned changes to the claim agent's instructions, model and reasoning effort, as well as its own recipe. Dana approves or rejects each proposal. Full evaluations measure the candidate against the current version using the same explanation judge for both. The system keeps a candidate only when it meets the round's objectives and improves within its tolerances. Each round uses its starting settings and has a spending limit.

## What the team needs to see

- The queue shows which claims are waiting, in progress, waiting for sign-off, sent back, decided or left for a handler.
- Each dispatch's claims, outcomes, payouts awaiting sign-off, model cost and working time.
- Each claim in full, with the decision, reason, citations, manual version, maker, UTC time, payout calculation and any later sign-off.
- The agent's tool calls, context sources, memory activity and refusals. The Context used panel groups lookups by source file and shows its owner, system and review date.
- The claim agent's current configuration, earlier versions and their differences.
- Improvement rounds with proposal reviews, held-out results, verdicts and spending.
- The platform's settings, including approval limits and the objectives for improvement.
- A scoreboard with evaluation accuracy, mistake cost, straight-through rate, model cost, time and claim comparisons.

## Pilot success criteria

- At least 70% of claims run straight through on a full held-out evaluation.
- Accuracy on that full evaluation meets the accuracy objective in Settings.
- Every queue payout above the current approval limit carries a matching handler sign-off. The criterion is met when no queue payout has crossed that limit.

The Copilot starts a full held-out evaluation when asked to check the criteria. It uses that run's saved scores, the Settings objective and the backend's payment audit to calculate the report.

## Handler Copilot

The dashboard sidebar keeps each handler's conversations and shows the Copilot's tool activity as it works. A handler can ask about queue claims, policies, customers, governance documents, settings and run summaries, and can start dispatches and evaluations. A senior handler can send a held decision back with a note or confirm payment for the exact decision shown on the card. Copilot actions use the same permissions and execution limits as the dashboard. Optional memory carries a handler's stated preferences and durable facts into their later conversations.

## Rules

- A payout over the approval limit in effect when the decision was made needs a senior handler's sign-off. The initial limit is $1,000. The agent can approve such a claim, but the payment waits until a handler signs off. The system must block the payment until then, even if the agent tries to pay.
- The agent authenticates to the backend with a service key. Handler actions require their own verified session and the appropriate role. Six backend tool operations have a separate API description. The gateway uses scoped service credentials and applies a fixed $1,000 ceiling to agent payments.
- Claims manual section 14 governs the decision record. An approval must match the latest saved payout calculation from the current review. Declines and referrals carry zero payout.
- A security model screens all customer-submitted claim evidence before the claim model reads it. Text that tries to instruct the handler sends the claim to a handler with the screening reason and zero payout. An unreadable or failed screen keeps the evidence from the claim model.
- The policy wording is the contract. The claims manual governs how UnderCover interprets it, checks evidence and handles exceptions.
- Handler decisions in `data/evals/` are used for scoring and grading. The claim agent sees only claim evidence. The improver can read handler decisions and reasons from the evaluation set and aggregate scores from the held-out set.
- Copilot can read evaluation aggregates. Handler answer keys and Improvement Round operations are outside its tool permissions.
- Amounts are in US dollars.

## Our records

The files in `data/` describe the claims queue, policies, customers and handlers. The governance files in `context/` provide the plans, policy wording, claims manual and other read-only reference material. The held-out claims in `data/evals/` are for evaluations and stay out of the queue. See [Seed data](../data/README.md).

## Not for now

- No real payments.
- No messages to customers.
