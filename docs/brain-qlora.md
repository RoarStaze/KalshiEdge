# KalshiEdge Brain M5 — curated QLoRA seed experiment

## Scope

This is an opt-in smoke experiment, not full-repository fine-tuning. Eighteen manually authored training Q&A examples and six distinct evaluation prompts are paraphrases of seven reviewed source files at commit f1fc21a2605870789d717b2591a44408e1c63ddb. The seed includes methodology, forecast locking, research costs, holdout protection, and evidence handling. Neither historical market records nor user-supplied logs, actual outcome labels, credentials, or the M1 raw index are loaded. Source commit ancestry and exact source blob hashes are checked; only the exact deterministic seed is accepted. The evaluation questions use similar source concepts to the training questions and are not an independent broad capability test. This small, self-reviewed corpus is intentionally insufficient for a claim of meaningful specialization. Larger independently reviewed examples and leakage checks are required.

The optional trainer uses a local Hugging Face Qwen3 checkpoint, 4-bit NF4 weights, BF16 computation, rank-8 attention-projection LoRA, one sequence at a time, four gradient accumulation microsteps, maximum 512 tokens per example, and 8 optimizer steps by default (1–32 allowed). Prompt tokens are masked from loss. Report mean per-example held-out completion loss before/after training and peak CUDA allocated memory. An adapter and report are written to a new external directory; no production changes, live inference, market training or Ollama import. The existing Qwen3.5:4b GGUF remains unchanged; its quantized serving file is not the trainable HF checkpoint. Choose Qwen3-1.7B for the first smoke test because the laptop has limited VRAM; actual fit is unverified. Stop if CUDA memory is insufficient; Qwen3-0.6B is an allowed smaller model family fallback. No live trading or automatic adapter promotion.

## Windows setup (after verified merge)

Create a dedicated Python 3.12 environment outside the production checkout. Python 3.12 must already be installed; install it separately if absent. The GPU driver must support the CUDA 12.8 PyTorch wheel. The suggested dependency versions are an isolated compatibility baseline, not a tested GPU lockfile. Quit Ollama and pause GPU-intensive training normally before running this test. Allow disk space for the Python environment and the original safetensors checkpoint.

```powershell
cd "$HOME\Desktop\KalshiEdge"
$root = "$HOME\Desktop\KalshiEdge-research\brain"
New-Item -ItemType Directory -Force $root | Out-Null
py -3.12 -m venv "$root\qlora-venv"
if ($LASTEXITCODE -ne 0) { throw "Research environment creation failed" }
$py = "$root\qlora-venv\Scripts\python.exe"
& $py -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128
if ($LASTEXITCODE -ne 0) { throw "PyTorch install failed" }
& $py -m pip install transformers==4.57.6 peft==0.18.1 bitsandbytes==0.48.2 "accelerate>=1.10,<2"
if ($LASTEXITCODE -ne 0) { throw "QLoRA dependencies failed" }
& $py -m pip check
if ($LASTEXITCODE -ne 0) { throw "Dependency conflict" }
& $py -c "import torch; assert torch.cuda.is_available() and torch.cuda.is_bf16_supported(); print(torch.cuda.get_device_name(0))"
if ($LASTEXITCODE -ne 0) { throw "CUDA BF16 unavailable" }

$model = "$root\Qwen3-1.7B-8d4744f"
& "$root\qlora-venv\Scripts\hf.exe" download Qwen/Qwen3-1.7B --revision 8d4744f9e13072f4920c326350fa81eedb74eae9 --local-dir $model --include "*.json" "*.safetensors" "*.txt" "*.jinja"
if ($LASTEXITCODE -ne 0) { throw "Model download failed" }

$env:PYTHONPATH = "$PWD\src"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$seed = "$root\seed-$stamp.json"
& $py -m kalshi_edge.bootstrap.brain_qlora --repo . prepare --output $seed
if ($LASTEXITCODE -ne 0) { throw "Seed validation failed" }
& $py -m kalshi_edge.bootstrap.brain_qlora --repo . train --seed $seed --model-dir $model --output "$root\adapter-$stamp" --steps 8
if ($LASTEXITCODE -ne 0) { throw "Adapter smoke test failed" }
Remove-Item Env:PYTHONPATH
```

Only the public checkpoint and dependencies are downloaded. Training uses local files only with remote model code disabled; no source or training examples are transmitted. Report is research-report.json in the adapter directory. Do not import or deploy the resulting adapter based on this small loss measurement alone. The seed tests and compile/CLI checks ran in a scratch environment; full repository CI is required. The actual optional CUDA dependencies, tokenizer, GPU training, adapter usability and generation quality must be verified on the target laptop.

References:
- https://huggingface.co/Qwen/Qwen3-1.7B/tree/8d4744f9e13072f4920c326350fa81eedb74eae9
- https://huggingface.co/docs/peft/en/developer_guides/quantization
- https://huggingface.co/docs/bitsandbytes/installation
- https://pytorch.org/get-started/previous-versions/
