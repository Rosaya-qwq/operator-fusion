"""Time the existing MLIR -> native NPU kernel build in a private directory.

This is the established add2/add3 microbenchmark, not a Qwen full-model compiler.
"""
import argparse
import hashlib
from pathlib import Path
import shutil
import statistics
import subprocess
import time
from common import metadata, write_json

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', required=True)
    p.add_argument('--repeats', type=int, default=3)
    args = p.parse_args()
    if args.repeats < 1:
        p.error('repeats must be positive')
    out = Path(args.out).resolve()
    src = out / 'source'
    src.mkdir(parents=True, exist_ok=True)
    original = Path.home() / 'ascend-workspace/fusion-benchmark'
    hashes = {}
    for name in ['build.sh', 'generate.py', 'benchmark.cpp', 'run.sh']:
        shutil.copy2(original/name, src/name)
        hashes[name] = hashlib.sha256((src/name).read_bytes()).hexdigest()
    records = []
    result = dict(metadata=metadata(), source_sha256=hashes,
        scope='complete build.sh: generate MLIR, bishengir/hivmc, patch, ccec, link, host g++; add2 and add3',
        warning='existing 65536 i16 add microbenchmark, not full Qwen; persistent OS/tool caches uncontrolled',
        samples=records)
    for i in range(args.repeats):
        t = time.perf_counter()
        with (out / f'build-{i}.log').open('w') as log:
            proc = subprocess.run(['bash', str(src/'build.sh')], cwd=src,
                                  stdout=log, stderr=subprocess.STDOUT)
        records.append(dict(wall_s=time.perf_counter()-t, returncode=proc.returncode))
        print(records[-1], flush=True)
        if proc.returncode:
            break
    result['status'] = 'passed' if all(r['returncode']==0 for r in records) else 'failed'
    if result['status'] == 'passed':
        result['median_build_s'] = statistics.median(r['wall_s'] for r in records)
    write_json(out/'npuir-compile-summary.json', result)
    raise SystemExit(0 if result['status']=='passed' else 1)
