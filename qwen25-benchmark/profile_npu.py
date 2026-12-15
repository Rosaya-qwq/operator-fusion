"""msprof collection, separate from clean latency measurements."""
import argparse
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
from summarize_npu import summarize

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--compile-dir', required=True)
    p.add_argument('--out', required=True)
    args = p.parse_args()
    root = Path(__file__).resolve().parent
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    profiler = shutil.which('msprof')
    if not profiler:
        raise SystemExit('msprof not found; source CANN environment first')
    application = shlex.join([sys.executable, str(root/'acl_bench.py'),
        '--compile-dir', str(Path(args.compile_dir).resolve()), '--out', str(out),
        '--warmup', '3', '--repeats', '10'])
    proc = subprocess.run([profiler, f'--application={application}',
        f'--output={out/"msprof"}', '--model-execution=on', '--runtime-api=on', '--task-time=on'])
    if proc.returncode:
        raise SystemExit(proc.returncode)
    # First execution + 3 warmups + 10 timed executions, all visible in trace.
    summarize(out/'msprof', 14)
