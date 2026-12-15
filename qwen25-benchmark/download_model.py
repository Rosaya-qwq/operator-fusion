"""Download a pinned official model snapshot, with resumable curl and LFS SHA-256."""
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

from_model = 'Qwen/Qwen2.5-0.5B-Instruct'
revision = '7ae557604adf67be50417f59c2c2f167def9a775'
root = Path(__file__).resolve().parent / 'models/Qwen2.5-0.5B-Instruct'
root.mkdir(parents=True, exist_ok=True)
files = ['config.json', 'generation_config.json', 'tokenizer.json', 'tokenizer_config.json',
         'vocab.json', 'merges.txt', 'LICENSE', 'model.safetensors']
info = json.load(urllib.request.urlopen(
    f'https://huggingface.co/api/models/{from_model}/revision/{revision}?blobs=true', timeout=60))
hashes = []
for name in files:
    path = root / name
    subprocess.run(['curl', '-fL', '--retry', '4', '--connect-timeout', '20', '-C', '-',
                    '-o', str(path), f'https://huggingface.co/{from_model}/resolve/{revision}/{name}'], check=True)
    digest = hashlib.file_digest(path.open('rb'), 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else None
    if digest is None:
        h = hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda: f.read(1024*1024), b''):
                h.update(block)
        digest = h.hexdigest()
    item = next(x for x in info['siblings'] if x['rfilename'] == name)
    expected = item.get('lfs', {}).get('sha256')
    if expected and digest != expected:
        raise RuntimeError(f'{name}: upstream LFS checksum mismatch')
    hashes.append(f'{digest}  {name}')
(root / 'SHA256SUMS').write_text('\n'.join(hashes) + '\n')
(root / 'REVISION').write_text(revision + '\n')
(root / 'upstream-info.json').write_text(json.dumps(info, indent=2) + '\n')
print('Pinned model downloaded and checksummed:', root)
