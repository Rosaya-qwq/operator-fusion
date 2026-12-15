#!/usr/bin/env python3
"""Export only reviewed source/result files; never copy entire runtime directories."""
import argparse
from pathlib import Path
import shutil
from check_public_content import inspect

ROOT = Path(__file__).resolve().parents[1]
ALLOWLIST = {
 'fusion-benchmark': ['build.sh', 'generate.py', 'benchmark.cpp', 'run.sh', 'result.json', 'ir-analysis.json'],
 'qwen25-benchmark': ['common.py', 'profile_ops.py', 'summarize_npu.py', 'bench_npuir.py',
  'setup.sh', 'run.sh', 'chat.py', 'README.md', 'RESULTS.md', 'acl_bench.py', 'requirements.txt',
  'profile_npu.py', 'inspect_om.py', 'compile_bench.py', 'validate_cases.py', 'download_model.py', '.gitignore'],
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workspace', type=Path, default=Path.home()/'ascend-workspace')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    selected = []
    for folder, names in ALLOWLIST.items():
        for name in names:
            rel = folder+'/'+name
            source = workspace/rel
            if source.is_symlink() or not source.is_file():
                raise SystemExit('Missing or symlinked allowlisted source: '+rel)
            if source.resolve() == (ROOT/rel).resolve():
                raise SystemExit('Workspace and repository sources must differ')
            errors = inspect(rel, source.read_bytes())
            if errors:
                raise SystemExit('Blocked '+rel+': '+', '.join(errors))
            selected.append((rel, source))
    # Preflight every selected file before making any change. Never delete files.
    for rel, source in selected:
        target = ROOT/rel
        if not target.exists() or source.read_bytes() != target.read_bytes():
            print(('WOULD COPY ' if args.dry_run else 'COPY ')+rel)
            if not args.dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                if target.suffix == ".sh":
                    target.chmod(target.stat().st_mode | 0o111)
    print('Reviewed '+str(len(selected))+' allowlisted files. Inspect git diff before staging.')


if __name__ == '__main__':
    main()
