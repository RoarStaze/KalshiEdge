# KalshiEdge Brain M1 — repository retrieval

This milestone builds a local lexical source index, not a trained model. The next milestone can use retrieved excerpts as untrusted evidence in a local chatbot. No market inputs, model promotion, trading controls or live code paths are modified.

## Design and implementation plan

- Alternative: fine-tuning on the repository immediately would require repeated training after code changes and a curated corpus. A local retrieval index is simpler, reversible and tied to a Git commit. Vector search can be added later if lexical retrieval quality is insufficient.
- Index regular committed Git blobs in src/kalshi_edge, tests, and selected root documents. Do not read the working tree, data directories, fixtures, generated artifacts or credentials. Skip suspicious content, binary/oversized files and long minified lines. Store overlapping chunks with path, line range, blob hash and commit hash. Publish a new JSON file outside the checkout without overwriting an existing file.
- Provide a read-only lexical query CLI, ordered deterministically by token overlap and path.
- Test in synthetic repositories: deterministic output, committed vs dirty/untracked files, sensitive files and data exclusions, query provenance, existing output preservation, in-checkout output rejection. Full GitHub CI is required before merging.

## Run from the Windows production checkout after merge

Use the existing virtual environment and an external, private research directory. Stop the application normally before updating it; do not switch branches. Build a fresh index whenever main changes.

```powershell
cd "$HOME\Desktop\KalshiEdge"
$rev = git rev-parse --short HEAD
$index = "$HOME\Desktop\KalshiEdge-research\brain\repo-$rev.json"
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.brain_repo_index build --repo . --output $index
if ($LASTEXITCODE -ne 0) { throw "Index build failed" }
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.brain_repo_index query --index $index "final forecast calibration reversal probability" --limit 5
```

Output includes commit, chunk count and skipped-file count; query returns excerpts with exact committed provenance. An existing index is not overwritten. Use a new filename to rebuild.

## Limits and safety

The heuristic secret filter is not an exhaustive secret scanner. Treat the corpus as private source code; do not upload it, fine-tune on it, or pass it to external services without separate review and stronger secret/holdout screening. Committed source or documentation can itself contain sensitive information, including hardcoded market examples. This corpus is not an approved training set. Only selected root docs are included in M1; broader curated research history and semantic retrieval are later milestones. Search is lexical, not semantic. No model training, accuracy improvement or holdout evaluation is claimed. Git must be installed and the checkout must have the required objects locally; publishing requires a filesystem supporting hard links (e.g. NTFS).
