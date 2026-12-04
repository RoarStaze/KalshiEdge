# KalshiEdge — shared multi-agent development protocol

These repository-wide instructions apply to every human-directed AI coding agent and every task in this repository. Read this file from the latest origin/main at the beginning of each task. If narrower instructions exist, follow them only where consistent with this protocol. The user's explicitly requested scope governs product changes.

## Mandatory main-branch delivery — applies to every agent

**The user requires every KalshiEdge agent, in every chat, to deliver all completed authorized repository changes to GitHub main. This is not optional and applies to research code, benchmark commands, model-development tooling, UI, fixes, documentation and all other milestones.** A feature branch, pushed commit, open PR, patch, or local-only change is not a completed deliverable. Agents must take ownership of integration, resolve conflicts with current main without losing other agents' work, run verification, and merge the PR themselves when authorized and eligible. Do not ask the user to merge or switch branches as a substitute for delivery.

Temporary branches and isolated worktrees are implementation tools, not final delivery destinations. Research-only software belongs on main as safe, isolated, explicitly invoked code; merging research code does not promote its model, authorize live orders or permit use of the protected holdout. If an experiment is not validated, keep it disabled by default or in a research namespace with explicit execution controls. Local data, credentials, private artifacts and generated model weights are not required to be committed.

Fix failing tests or integration problems before merge. If a real permission, verification, conflict or safety blocker cannot be resolved in the current task, state it explicitly and identify the PR and remaining work; do not label the task complete or bypass protections. Every subsequent continuation must resume the outstanding integration rather than treating the feature branch as the finished product.

## Canonical integration and coordination

- GitHub main is the canonical integrated production code. The user's Windows installation at $HOME\Desktop\KalshiEdge is the production checkout and stays on the named main branch.
- Before editing, fetch origin and inspect the current main SHA, open PRs, active relevant branches, recent commits, and existing instructions. Do not assume another conversation is working from the same base.
- Use a unique task branch based on current origin/main. GitHub-only agents use an isolated remote branch. Local agents use a separate named worktree outside the production checkout (and separate virtual environment, configuration and output directory when running code).
- Record scope, branch, base SHA, affected paths, dependencies and intended tests in a GitHub issue or draft PR before substantial changes. Update it as the task progresses. Inspect overlapping PRs and coordinate the order of integration in GitHub comments. Do not claim a comment is a mutual-exclusion lock.
- If overlapping changes are in progress, limit your change to independent paths, coordinate the shared-file changes, or explicitly integrate the dependency in a reviewed PR. Do not replace whole files from older branches or discard another agent's code to resolve conflicts.
- Keep branches and PRs small and reviewable. Never merge an entire unrelated research branch merely to recover one UI feature. If integrating a dependent branch, inspect all included changes and their security/behavior implications first.
- Before merging, refresh main, reconcile against its latest SHA, rerun impacted tests and full CI, inspect the complete diff, and verify that no unrelated capabilities disappeared. Use expected-head SHA when merging. If main or the PR head moves, recheck compatibility and verification; do not blindly retry. Merge only verified, authorized changes through a PR. Never force-push main or bypass branch protection.
- Communicate the exact merged SHA, PR URL, test outcomes, remaining blockers, and local update command. Do not describe a PR as merged before verifying GitHub's result. Use Superpowers and Dyslex.ai for coding workflows when available.

## Production checkout — mandatory Windows workflow

Never run or instruct the user to run git switch --detach, git checkout <sha>, git switch <feature-branch>, git reset --hard, git clean, a force push, or a destructive stash operation in the primary installation. Never move that checkout to a research branch to test an experiment. Never delete another agent's branch, worktree, commits, data or stashes.

Stop the running application normally before updating code; respect active training and its pause/checkpoint controls. Do not kill unrelated processes. Use this guard for production updates after a verified merge:

```powershell
cd "$HOME\Desktop\KalshiEdge"
if ((git branch --show-current) -ne "main") {
    throw "Production checkout is not on main. Preserve the current work before switching."
}
git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed" }
git merge --ff-only origin/main
if ($LASTEXITCODE -ne 0) { throw "Update blocked; inspect divergence without resetting" }
kalshiedge start
```

If the checkout is detached, dirty, or diverged, inspect git status --short --branch, git branch --show-current, git log --oneline --left-right HEAD...origin/main, and relevant stashes first. Preserve the current commit with a uniquely named backup branch before switching. Do not discard working changes. Do not automatically merge a divergent local production branch into main. Report the situation and use a non-destructive recovery appropriate to the observed state.

For development-stage testing that cannot yet safely merge, use an isolated named worktree (never the production checkout). This is a temporary exception for testing, not a delivery option. Merge verified research code into main before presenting the final milestone command. Example for an already pushed, unique research branch; replace the branch, local name, and directory with actual verified values:

```powershell
cd "$HOME\Desktop\KalshiEdge"
git fetch origin
if ($LASTEXITCODE -ne 0) { throw "Fetch failed" }
git worktree add -b research/local-example "$HOME\Desktop\KalshiEdge-Research-example" origin/research/example
if ($LASTEXITCODE -ne 0) { throw "Worktree creation failed" }
cd "$HOME\Desktop\KalshiEdge-Research-example"
```

Create a separate virtual environment and install the worktree's pinned dependencies before running its commands. Never run the production editable installation's Python against another branch by accident. Use explicitly isolated data/output roots supported by the research command; copy immutable inputs or read authorized source data read-only. Never point an experimental writer at the production model store or live trading configuration. Do not run an additional live order service or reuse its port. If a safe separate data root is not supported, add one before running the experiment.

## Preserve product capabilities

Changes must be additive and scoped unless the user explicitly requests removal. Preserve the existing UI, artwork, vector logos, exchange and market routing (including Kalshi and Polymarket when integrated), Standard/Reversal selectors, contract momentum and reversal risk, 3D workspace, forecast lock, trading controls, history, training and weather/gold modules. Verify features present in the current integrated tree and any relevant open dependency PR before changing shared headers or routes. Keep Strat retired as requested; preserve historical records. Do not alter exchange order behavior, enable live execution, or change model promotion criteria without explicit authorization.

Shared hot spots include bootstrap/site_pages.py, dashboard_ui.py, final_history.py, live_dashboard.py, live.py, runtime_identity.py, theme/renderer files, and model/holdout modules under src/kalshi_edge. Inspect open work before editing these paths; add tests for retained behavior as well as the new feature. Do not remove meaningful assertions merely to turn CI green.

## Research and safety

- Preserve all protected 1,000-market holdout windows. Never use reserved markets for training, preprocessing fitting, calibration, hyperparameter selection, threshold tuning or feature selection. Keep prospective evaluation frozen, and do not repeatedly optimize against it.
- Preserve causal point-in-time feature construction, market-grouped chronological evaluation, model identity, verified settlement labels, and reproducible experiment metadata. Separate development metrics from prospective holdout results.
- Stay faithful to King's strategy where trading research is requested: calibrated probability versus executable price, positive expected value net of fees and spreads, settlement value versus exit value, position sizing and uncertainty. No guarantee of profits. Never equate a heuristic score with a calibrated probability or a quote with a fill.
- Use isolated artifacts and explicit promotion gates. Do not overwrite production model pointers or consume reserved evaluation data to advance a milestone. No automatic live order enablement as a side effect of research.
- Never expose credentials or secrets in logs, commits, issues or PRs.

## Completion checklist

1. Task registration and latest-main/dependency inspection recorded.
2. Scoped change with regression tests; existing functionality retained.
3. Exact tested head and integration base verified; full CI green before production merge.
4. PR merged and confirmed, or explicitly report the blocker and do not claim completion.
5. Supply the guarded production update and kalshiedge start command above after every verified merge, including research milestones. Supply any additional research command against the merged revision with a separate data/output root where needed; do not make the user switch the production checkout to a feature branch.

Agents cannot assume they can see another chat's context. GitHub issues, PRs, commits, this file, and checked-in documentation are the shared coordination record. These instructions are not a technical lock or substitute for branch protection. If tools or permissions prevent any required check, report that limitation and do not claim it was performed.
