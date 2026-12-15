"""Shared, offline-only model loading and experiment metadata."""
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path
import torch
import transformers

ROOT = Path(__file__).resolve().parent
MODEL = ROOT / 'models/Qwen2.5-0.5B-Instruct'


def load_model(threads=4):
    torch.manual_seed(2026)
    torch.set_num_threads(threads)
    model = transformers.AutoModelForCausalLM.from_pretrained(
        MODEL, local_files_only=True, torch_dtype=torch.float32,
        attn_implementation='eager').eval()
    tokenizer = transformers.AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    return model, tokenizer


def metadata():
    sources = list(ROOT.glob('*.py')) + list(ROOT.glob('*.sh')) + [ROOT/'requirements.txt']
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sources if p.is_file()}
    try:
        smi = subprocess.run(['npu-smi', 'info'], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        smi = str(exc)
    cann = Path(os.environ.get('ASCEND_HOME_PATH', '/nonexistent'))
    versions = {str(p.relative_to(cann)): p.read_text(errors='replace')
                for p in (cann/'compiler/version.info', cann/'opp/version.info') if p.exists()}
    return dict(host=platform.node(), platform=platform.platform(), cann_versions=versions,
                torch=torch.__version__, transformers=transformers.__version__,
                model=str(MODEL), revision=(MODEL / 'REVISION').read_text().strip(),
                model_hashes=(MODEL / 'SHA256SUMS').read_text(),
                source_sha256=hashes, seed=2026, npu_smi=smi)


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
