# Agent Improvement workspace

Handlers can see which claim agent configuration is active, review a proposal and trace a candidate back to its evaluation in one dashboard workspace. This change supersedes the separate Configuration and Improvement navigation in the Improve brief.

## Phase 1. Serve the overview and history separately

Give the dashboard a signed-in overview with the active configuration and the open round. Keep version history, completed round details and recipe history out of the overview response. The overview can then refresh during an open round without recalculating historical scores or spending. Batch the history reads across versions and rounds, using the existing payout tolerance, judge-grade selection and cost rules. The version list only needs held-out accuracy and grade. Recorded round comparisons continue to show the scores used for the verdict.

- [x] On SQLite, the overview shows the seeded configuration, a proposal awaiting review and the updated active version after promotion. After a round closes, the overview omits it and history includes it.
- [x] History shows a version's scores from finished whole-set held-out evaluations belonging to rounds, including complete regrades selected by the configured judge. History preserves the before-and-after results and recorded verdict of each round, including rounds without a candidate.
- [x] A query-count test shows history uses a bounded number of SQL statements as versions and rounds accumulate. The new reads require a handler session and existing agent and handler actions pass their tests.

## Phase 2. Bring the workflow onto one page

Use one Agent Improvement navigation item. Show the current configuration and round actions first. Let handlers open version history and recipe history independently. The version list shows accuracy and grade once per version, with configuration changes, recorded round comparisons and spending available on expansion. Old dashboard links still reach the workspace. Refresh the overview while a round is open and reload visible history when the round state changes or a handler takes an action.

- [x] In the browser, the active version and round controls are usable before either history read starts. Old Configuration and Instructions links lead to the same workspace.
- [x] A handler can start a scripted round, reject a proposal, approve its revision, approve the recipe, and inspect the saved verdict and version diff on the same page.
- [x] Both history sections open independently, and the dashboard stops polling when there is no open round. Loading and retry states apply to the section being loaded.
- [x] The layout fits a laptop and a narrow viewport in light and dark mode. Run `npm run check` with stub services and record verification in `docs/STATUS.md`.
