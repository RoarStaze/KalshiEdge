# KalshiEdge Brain M2 — local Qwen chat

M2 is an opt-in, read-only retrieval-augmented chat CLI. It is not a trained forecasting model and has no tools, execution access, trading integration, persistence or access to market outcomes.

## Design and implementation

Use the merged M1 index and existing httpx dependency rather than installing a new agent framework. For each independent question, check that the index belongs to current HEAD; retrieve up to eight excerpts and revalidate them against committed regular Git blobs. Bound the serialized evidence to 9,000 bytes and the question to 1,500 UTF-8 bytes. The prompt treats source as untrusted data, distinguishes hypotheses and forbids fabricated probabilities. The model response must be completed JSON with valid source IDs; citations are mapped to actual commit, file, blob and line ranges. A valid citation is not proof that a claim follows from the source. No matching evidence means no inference request.

Only the fixed loopback Ollama endpoint is used, with proxies and redirects disabled. The model must be listed locally as GGUF, must use a Qwen tag, and must not be marked remote. This does not attest daemon behavior: configure a trusted local Ollama server with cloud disabled before using private code. The CLI requires explicit confirmation of this prerequisite. It never pulls a model or sends credentials. M1 secret detection is heuristic, not exhaustive; use only an approved private index and never use this as a fine-tuning dataset. No source is transmitted outside the loopback client, but the user is responsible for the daemon configuration and host isolation.

## Windows setup

Use an installed local Qwen model (default qwen3.5:4b; see ollama list). Quit the existing Ollama server normally, then launch a local-only server from a separate PowerShell window:

```powershell
$env:OLLAMA_NO_CLOUD = "1"
$env:OLLAMA_HOST = "127.0.0.1:11434"
ollama serve
```

Verify the startup log confirms cloud disabled and that the server is not exposed through a tunnel or proxy. If the port is occupied, stop the other Ollama instance normally; do not use an unverified service. If the model is missing, install the local model separately without exposing any source. References: https://docs.ollama.com/faq and https://docs.ollama.com/api/chat and https://docs.ollama.com/api/tags.

After the verified main update, in the KalshiEdge PowerShell window:

```powershell
cd "$HOME\Desktop\KalshiEdge"
$rev = git rev-parse --short HEAD
$index = "$HOME\Desktop\KalshiEdge-research\brain\repo-$rev.json"
if (!(Test-Path $index)) {
    & .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.brain_repo_index build --repo . --output $index
    if ($LASTEXITCODE -ne 0) { throw "Index build failed" }
}
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.brain_chat --repo . --index $index --model qwen3.5:4b --confirm-local
```

Type a question at Brain> or exit to quit. To run one question, append it as a quoted positional argument. Each question is stateless and the model is released from memory after each response. Rebuild the index for each new Git commit; no production application state changes. The configured context is 8192 tokens; if the local hardware cannot run it, report the error instead of increasing load blindly.

## Verification and limitations

Synthetic committed repository tests exercise HTTP request shape, valid citations, unknown/empty citations, incomplete or malformed JSON, no evidence, stale commit, cloud tag/metadata, question budget and tampered excerpt rejection. HTTP uses a simulated server; the actual Qwen response quality, resource usage, and local daemon behavior require a laptop smoke test. Lexical retrieval can miss relevant code. Valid citations are not semantic entailment checks, and model answers can be wrong. No accuracy improvement is measured or claimed.
