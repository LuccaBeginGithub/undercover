# Context implementation plan

Approved Context plan. Requires [Security](PLAN_SECURE.md). Delivers the tool boundary, decision records and memory used by [Runtime](PLAN_RUNTIME.md) and [Copilot](PLAN_COPILOT.md).

## Dependencies and scope

The checkout already has the seven governance files under `context/`. `backend/references.py` currently reads the legacy documents, `backend/payout_api.py` returns a calculation without saving it, and `backend/settlement.py` stores an agent-written calculation and a fixed decision maker. Reuse the payout engine, numbered-section behavior, and decision read paths. Use additive upgrades for existing claims, evaluations, decisions and checkpoints.

| Requirement | Treatment |
| --- | --- |
| Read-only business context, provenance, claim-scoped tools, complete decision record and audit trail | Retain the rules and the order of the brief. Governance files remain the source for plans and documents. The app owns claim records, payout calculation and settlement. |
| Gateway and policy | Run a small authenticated MCP gateway over HTTP with a fixed tool allowlist, separate claim and context-only access scopes, and a deterministic $1,000 agent payment ceiling enforced in cents. Keep direct mode for local development with equivalent model tools. |
| Customer memory | Use LangGraph PostgresStore, a scoped background extractor and relevance-ranked retrieval. Use the configured non-GPT generation model for extraction and rank short notes inside the selected namespace without a separate embedding service. Keep PostgresSaver for graph progress. |
| AWS-specific requirements to remove | Drop AgentCore Gateway, Cedar, AgentCore Memory and its AWS checkpoint adapter, SigV4, IAM, Lambda and AWS CLI configuration. Replace deployment-notebook checks with portable service and Compose checks. |

Course reference only. Review `labs/week3day3.ipynb` without running it for provenance, tool naming, policy refusals, and the returning-customer example. Follow the Context brief for business behavior. [Context brief](../labs/week3day3_product_CONTEXT.md)

## Phase 1. Put the claim tools behind deterministic policy

Use an explicit registry of operations and typed wrappers on both the direct and MCP routes. Present the same model-visible names and schemas on both. Inject the assigned claim, policy and customer from the trusted review context. Keep payment in the graph and route it through the gateway in gateway mode. Send review bookkeeping, screening and its referral, versions, runs and improver calls directly to the backend with the agent key. Preserve one canonical evidence projection for screening and both tool routes.

Use `UNDERCOVER_GATEWAY_URL` to select gateway mode. Authenticate the agent to the gateway with a dedicated service credential. Give the gateway a backend credential for its fixed upstream and permit only registered operations, using the `undercover-app___` and `undercover-context___` prefixes on MCP. A separate context-only credential can list and call only context tools. No generic HTTP or forwarded identity inputs are needed. Use bounded request timeouts and a synchronous bridge to MCP that leaves the caller’s event loop intact. Load configuration when the graph is built so the CLI sees `.env`. Use a context stand-in for gateway contract checks until Phase 2 is ready.

- [x] Compare the two tool manifests and responses, including app refusals and the identical screened claim view. Model arguments cannot select a different claim, policy or customer. The gateway rejects unregistered tools, bad credentials and attempts by the context-only principal to call app tools.
- [x] In gateway mode, $1,000.00 passes the gateway policy and $1,000.01 is refused before an upstream call even if the app limit is higher. Record the gateway refusal as a distinct typed event. A refusal of an otherwise valid approved, unpaid claim holds it through an agent-only bookkeeping operation with a recorded reason. Dana can pay it via the existing sign-off. A timeout or unrelated backend error follows the existing recovery path. Hold and bookkeeping operations are absent from the model API.

## Phase 2. Serve the seven context tools with FastMCP

Load YAML and Markdown once per process, validate their source metadata, and split documents at numbered headings while keeping front matter as metadata. Serve stateless JSON over Streamable HTTP at `/mcp` under Uvicorn. Preserve the default `UNDERCOVER_CONTEXT` of `http://127.0.0.1:8006/mcp` and add `uv run -m context` to `npm run dev`. Use a private context service endpoint in Compose with service authentication and the actual allowed hosts configured. Use the gateway in the portable deployment and keep the loopback direct route for local checks.

Change seed and upgrade logic to import context plans and the versioned wording and manual into the backend’s own records. The backend uses the same plan limits for calculation and builds claim instructions ending with both documents from the database, including when it serves an approved configuration. Remove the obsolete backend document-tool operations and retain any handler reads still used by the dashboard.

- [ ] Call `lookup_term(term)`, `describe_fields(record)`, `get_plan(plan)`, `get_claim_rules()`, `search_reference_data(query)`, `search_documents(query)` and `read_section(document, number)` through MCP against the real files. Check required inputs, one-line descriptions, case-insensitive glossary and all-word reference searches, unknown glossary terms, missing sections, completed provenance on every result and per-file provenance on document hits. List and call tools on successive requests in one Uvicorn process. [FastMCP server source for the locked MCP version](https://github.com/modelcontextprotocol/python-sdk/blob/v1.30.0/src/mcp/server/fastmcp/server.py)
- [ ] Verify a fresh seed and a non-destructive upgrade use context plans and preserve manual and wording versions. The backend starts with prepared database data and serves requests without reading legacy plan or document files. The filtered agent API now contains exactly `get_claim`, `get_policy`, `get_claim_history`, `calculate_payout`, `record_decision` and `pay_claim`.
- [ ] An isolated `context` group import check passes in `npm run check`. The Compose gateway and context service are healthy and stay private. A stub model invokes the seven lookups through both routes and sees typed refusals when the app, gateway or context service denies a call.

## Phase 3. Enforce complete decision records

Save the latest authoritative payout calculation for each active review attempt. In the claim transaction, compare an approval’s amount to that calculation in cents and prevent a later calculation or retry from altering a saved decision. Have the wrapper supply the configuration version in `decided_by`; the security referral supplies its fixed attribution. Persist the decision, USD payout, calculation lines, citations, reason, maker, UTC decision time, applicable manual version, and linked sign-off fields. Use the data dictionary names and adapt existing readers for legacy fields. Normalize current routes and fixture helpers onto these rules.

- [ ] Missing or blank reason, section or maker, zero approval, and nonzero decline/referral return section 14 errors before claim lookup. Missing or stale calculation and mismatched amounts return explanatory 422 responses. Correcting a submission on the same review can succeed. Replaying an identical decision is idempotent.
- [ ] A valid approval records the backend’s calculation and the matching payout. A decline, ordinary referral and security referral have no calculation. Existing decisions keep their original manual versions and legacy calculation text. Verify new records carry the manual version from the database and sign-off adds the right handler and time.

## Phase 4. Remember earlier claims for the same customer

Enable customer memory with `UNDERCOVER_CUSTOMER_MEMORY_ENABLED` against PostgreSQL. Use stable event keys in a customer namespace for the allowed claim fields (summary, benefit, date, place and items) and the final decision (payout, section and reason). Extract compact customer facts and claim summaries in a bounded worker from these events, using a durable pending record and idempotent upserts keyed by claim and decision. Keep source text framed as data and keep stories, documents, medical details and unnecessary identity fields out of memory. Only the graph initiates writes. The claim model can request a lookup. When Runtime restores the approval pause, run this write after sign-off for held decisions.

Scope `search_memory(query)` to the assigned customer before ranking results. Include relevant customer facts and earlier claim summaries, exclude the current claim’s summary and facts derived solely from it, and keep the existing claim history authoritative for repeat claims. A store outage records a warning on save and a tool refusal on search while preserving the claim result.

- [ ] Stub and PostgreSQL checks cover two allowed source events, extraction, lookup for paraphrased or recent earlier-claim queries, no cross-customer results, replay without duplicates, restart of pending extraction, and absence of sensitive fields. Security referrals and evaluation copies produce no events. Evaluation graphs and memory-disabled graphs have no memory tool. No model call runs against live services in the automated suite. [LangGraph PostgresStore and long-term memory](https://docs.langchain.com/oss/python/langgraph/add-memory)

## Phase 5. Show provenance, decisions and refusals

Extend the stored activity and TypeScript types with tool, context lookup, memory search/save and refusal events. Capture tool names, inputs and provenance in typed data. In the dashboard, group deduplicated lookups by file in **Context used**, display decisions and calculation lines, and distinguish the gateway’s reasons from backend validation. Retain support for old activity messages. Revise the claim instructions for context and memory and update the corresponding tool list in the improver recipe.

- [ ] Browser tests show each activity type, deduplicated file provenance, section 14 correction, gateway-held payment and a complete decision in both themes. Claim instructions and the dashboard continue to show the saved citations.
- [ ] `npm run check` passes without `.env`. With one seed in the live verification database, run CLM-1005, then CLM-1006 on the direct route with memory off, dispatch the rest at 25, and run the evaluation set’s five tiny claims. Check both claims in Playwright and report spend. On the Compose gateway, separately verify a policy refusal and retrieve CLM-1005’s extracted note for CLM-1006 with memory enabled.
- [ ] Update `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md`, `docs/STATUS.md` and `data/README.md`. Verify existing Langfuse claim/run tags, optional tracing and reset of memory records. During implementation, tick each verified criterion and commit each phase with the hook enabled.
