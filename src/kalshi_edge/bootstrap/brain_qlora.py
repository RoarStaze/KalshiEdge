"""Opt-in, local-only QLoRA smoke experiment on a source-reviewed seed curriculum."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess

SOURCE_COMMIT = 'f1fc21a2605870789d717b2591a44408e1c63ddb'
SOURCES = {
    'docs/brain-repository-index.md': '8e44ec9fa455b0d4db2bd95abb2b089a25f7e99b',
    'docs/brain-local-chat.md': '25c54fbd9bd8e9f09c4fc6589effff8ed9304ba1',
    'docs/brain-failure-audit.md': '1dcf8b45d2681a45aeff36fed8851af038c14c4c',
    'docs/brain-meta-480.md': 'bcba674d76113c35e0e665906a52e3d885843f75',
    'src/kalshi_edge/bootstrap/protected_holdout.py': 'f80811818f9f043c1c6fce5907b0bc0020ef6055',
    'src/kalshi_edge/bootstrap/final_forecast.py': 'c8c1de4667e8e280574d89536da8ae219aa0049c',
    'src/kalshi_edge/trading/risk.py': '33214e7ba5f89ba633fdd44c97c969e87d162ce5',
}
INDEX, CHAT, AUDIT, META, HOLDOUT, FINAL, RISK = SOURCES
SYSTEM = 'You are a read-only KalshiEdge research assistant. Distinguish evidence from hypotheses. Never invent a forecast, settlement, or profitability claim.'
# Authored paraphrases of the pinned sources; not generated from logs, raw code, or market outcomes.
TRAIN = (
    (INDEX, 'What is the repository index?', 'It is a local lexical retrieval index of selected committed Git source blobs, not a trained model.'),
    (INDEX, 'What happens when source code changes?', 'Build a new index for the new Git commit. Do not overwrite the existing immutable index.'),
    (INDEX, 'Is a repository index safe to use directly for fine-tuning?', 'No. Its credential filter is heuristic. A separate review and holdout screening are required.'),
    (CHAT, 'How does local Brain chat obtain evidence?', 'It retrieves bounded excerpts and verifies their committed blobs, then sends them to a trusted local Ollama server with cloud disabled.'),
    (CHAT, 'What does a valid citation establish?', 'It establishes source provenance, not that the model claim logically follows from that source.'),
    (AUDIT, 'How are historical failures assessed?', 'Use immutable forecasts and verified saved settlements before the frozen development cutoff. Exclude protected windows and report descriptive error cohorts.'),
    (AUDIT, 'Does the failure audit establish the causes of losses?', 'No. Associations may suggest hypotheses; sparse cohorts and unverified executions limit causal conclusions.'),
    (AUDIT, 'How are directional ties and coverage handled?', 'A 50 percent tie is excluded from directional accuracy. Coverage is the fraction of eligible markets with an issued directional call.'),
    (META, 'What is the incumbent-anchored residual benchmark?', 'It compares the issued predictor, midpoint, intercept calibration, ridge residual and shallow XGBoost residual on the same chronological blocks.'),
    (META, 'What is the walk-forward split?', 'Use at least 200 fitting markets, 60 separate calibration markets and disjoint 100-market test blocks with a 30-minute receipt embargo.'),
    (META, 'What inputs can the residual challenger use?', 'Checkpoint-time incumbent probability, market midpoint, spread, direction, strike-risk features and missing-risk indicator. No future outcomes are inputs.'),
    (META, 'Can a research benchmark replace the live predictor automatically?', 'No. It is exploratory and does not promote models. A frozen independent forward test is necessary.'),
    (HOLDOUT, 'What is a protected market window?', 'A permanent prospective window of 1000 consecutive BTC market closes, separate from training. Valid manifests must be checked before research.'),
    (FINAL, 'When is the current immutable final forecast locked?', 'At the eight-minute checkpoint, using the actual observation time. Missing the deadline or failing integrity checks leads to SKIP.'),
    (FINAL, 'What does the coin-flip risk z measure?', 'It is a normalized near-strike distance heuristic, not a calibrated probability of a coin flip. The current veto threshold is 0.20.'),
    (RISK, 'What does the estimated fee reserve mean?', 'It is a conservative general-schedule research estimate with a rounding buffer. Product-specific fees can differ, so it is not a guaranteed live debit cap.'),
    (META, 'Why compare a candidate with the matched incumbent?', 'Comparisons must use the same test markets and cost assumptions. Changing friction or eligible observations can otherwise distort net-return comparisons.'),
    (CHAT, 'Can the Brain submit orders?', 'No. The read-only chat has no execution tools or live market access and cannot supply verified trading probabilities.'),
)
EVAL = (
    (INDEX, 'An uncommitted local edit contradicts retrieved source. Which version is indexed?', 'The selected committed Git version. Rebuild from the intended new commit after the edit is committed; dirty files are not indexed.'),
    (CHAT, 'A response cites a real file but makes an unsupported claim. Is the claim verified?', 'No. The citation identifies source evidence but does not validate the semantic claim; check the code or report uncertainty.'),
    (AUDIT, 'A settlement was fetched after the exclusive research cutoff. Can this audit use it?', 'No. The verified receipt must occur after close and strictly before the development cutoff.'),
    (META, 'A challenger wins on one inspected historical cohort. Is that independent validation?', 'No. It is exploratory development evidence. Freeze the method and evaluate independently without consuming the protected window for tuning.'),
    (HOLDOUT, 'A reserved market would improve a training set. Can it be included?', 'No. Protected market windows must remain separate from training.'),
    (RISK, 'A hypothetical quote-based net return is positive. Does that establish executed profit?', 'No. Actual fills, executable depth and applicable costs must be verified; a research fee reserve is not a live guarantee.'),
)


def curriculum():
    def records(items, prefix):
        return [dict(id=f'{prefix}-{i:03d}',source=source,question=q,answer=a) for i,(source,q,a) in enumerate(items,1)]
    data=dict(scope='CURATED_SEED_ONLY_NO_MARKET_OUTCOMES',source_commit=SOURCE_COMMIT,source_blobs=dict(SOURCES),train=records(TRAIN,'train'),evaluation=records(EVAL,'eval'))
    data['sha256']=hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
    return data


def verify_sources(repo, revision=SOURCE_COMMIT, sources=SOURCES):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_NO_LAZY_FETCH='1',GIT_TERMINAL_PROMPT='0')
    def git(*args):
        return subprocess.check_output(['git','--no-replace-objects','-C',str(repo),*args],env=env,stderr=subprocess.DEVNULL,timeout=30).decode().strip()
    git('merge-base','--is-ancestor',revision,'HEAD')
    for path,blob in sources.items():
        if git('rev-parse','--verify',f'{revision}:{path}') != blob:
            raise ValueError('reviewed source blob mismatch')


def external(repo, output):
    output=Path(output)
    if output.is_symlink():
        raise ValueError('output must not be a symlink')
    resolved=output.resolve()
    if resolved.is_relative_to(Path(repo).resolve()):
        raise ValueError('output must be outside repository')
    if resolved.exists():
        raise FileExistsError(resolved)
    return resolved


def write_seed(repo, output):
    p=external(repo,output); p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('x',encoding='utf-8') as f:
        json.dump(curriculum(),f,indent=2,ensure_ascii=True)


def read_seed(path):
    path=Path(path)
    if path.stat().st_size > 100_000:
        raise ValueError('curated seed size exceeded')
    data=json.loads(path.read_text(encoding='utf-8'))
    if data != curriculum():
        raise ValueError('only the exact curated seed is accepted')
    return data


def mask_tokens(prompt, completion, limit):
    if not prompt or not completion or len(prompt)+len(completion)>limit:
        raise ValueError('empty or oversized training example')
    return prompt+completion,[-100]*len(prompt)+completion


def train(repo, seed, model_dir, output, steps):
    if not 1<=steps<=32:
        raise ValueError('steps must be 1 to 32')
    verify_sources(repo)
    data=read_seed(seed); dest=external(repo,output)
    model_dir=Path(model_dir).resolve(strict=True)
    if not model_dir.is_dir() or model_dir.is_relative_to(Path(repo).resolve()) or dest.is_relative_to(model_dir):
        raise ValueError('model must be a separate local checkpoint directory')
    config=json.loads((model_dir/'config.json').read_text(encoding='utf-8'))
    if config.get('model_type')!='qwen3' or not 0<config.get('hidden_size',0)<=2048 or not 0<config.get('num_hidden_layers',0)<=28:
        raise ValueError('use a local Qwen3 0.6B or 1.7B checkpoint')
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('CUDA GPU with BF16 support required')
    torch.manual_seed(480); torch.cuda.manual_seed_all(480)
    tok=AutoTokenizer.from_pretrained(str(model_dir),local_files_only=True,trust_remote_code=False)
    if tok.eos_token_id is None:
        raise ValueError('checkpoint tokenizer lacks EOS')
    def encode(row):
        prompt=tok.apply_chat_template([dict(role='system',content=SYSTEM),dict(role='user',content=row['question'])],tokenize=False,add_generation_prompt=True,enable_thinking=False)
        return mask_tokens(tok.encode(prompt,add_special_tokens=False),tok.encode(row['answer'],add_special_tokens=False)+[tok.eos_token_id],512)
    encoded=[encode(r) for r in data['train']]; held=[encode(r) for r in data['evaluation']]
    quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.bfloat16)
    model=AutoModelForCausalLM.from_pretrained(str(model_dir),local_files_only=True,trust_remote_code=False,use_safetensors=True,quantization_config=quant,device_map={'':0},torch_dtype=torch.bfloat16)
    model.config.use_cache=False
    model=prepare_model_for_kbit_training(model,use_gradient_checkpointing=True)
    model=get_peft_model(model,LoraConfig(r=8,lora_alpha=16,lora_dropout=.05,target_modules=['q_proj','k_proj','v_proj','o_proj'],task_type='CAUSAL_LM'))
    params=[p for p in model.parameters() if p.requires_grad]
    if not params:
        raise RuntimeError('no trainable adapter parameters')
    opt=torch.optim.AdamW(params,lr=1e-4)
    def loss(pair):
        ids,labels=pair
        return model(input_ids=torch.tensor([ids],device='cuda:0'),labels=torch.tensor([labels],device='cuda:0')).loss
    def evaluate():
        model.eval()
        with torch.no_grad():
            result=sum(float(loss(pair)) for pair in held)/len(held)
        if not math.isfinite(result):
            raise RuntimeError('nonfinite evaluation loss')
        return result
    baseline=evaluate(); model.train()
    for step in range(steps):
        opt.zero_grad(set_to_none=True); total=0.
        for j in range(4):
            value=loss(encoded[(step*4+j)%len(encoded)])/4
            if not torch.isfinite(value):
                raise RuntimeError('nonfinite training loss')
            value.backward(); total+=float(value.detach())
        norm=torch.nn.utils.clip_grad_norm_(params,1.0,error_if_nonfinite=True)
        opt.step()
        print(json.dumps(dict(step=step+1,loss=total,gradient_norm=float(norm))),flush=True)
    after=evaluate()
    dest.mkdir(parents=True,exist_ok=False)
    model.save_pretrained(str(dest),safe_serialization=True)
    report=dict(status='SEED_ADAPTER_TRAINED_NOT_PROMOTED',seed_sha256=data['sha256'],source_commit=SOURCE_COMMIT,steps=steps,train_examples=len(encoded),evaluation_examples=len(held),base_loss=baseline,adapter_loss=after,device=torch.cuda.get_device_name(0),peak_allocated_bytes=torch.cuda.max_memory_allocated(0))
    (dest/'research-report.json').write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',required=True,type=Path)
    subs=parser.add_subparsers(dest='command',required=True)
    p=subs.add_parser('prepare'); p.add_argument('--output',required=True,type=Path)
    t=subs.add_parser('train'); t.add_argument('--seed',required=True,type=Path); t.add_argument('--model-dir',required=True,type=Path); t.add_argument('--output',required=True,type=Path); t.add_argument('--steps',type=int,default=8)
    args=parser.parse_args()
    root=Path(subprocess.check_output(['git','-C',str(args.repo),'rev-parse','--show-toplevel'],text=True).strip()).resolve()
    if args.command=='prepare':
        verify_sources(root); write_seed(root,args.output); data=curriculum()
        result=dict(status=data['scope'],train=len(data['train']),evaluation=len(data['evaluation']),sha256=data['sha256'])
    else:
        result=train(root,args.seed,args.model_dir,args.output,args.steps)
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=='__main__':
    main()
