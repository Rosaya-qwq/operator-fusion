#!/usr/bin/env python3
"""Check Git snapshots without printing private values. No third-party dependencies."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BLOCKED_PARTS = {'presentations', 'presentation', 'slides', 'private', 'secrets',
                 'deployment-logs', 'deps', 'models', '.venv', '.bootstrap', 'runs', 'evidence'}
BLOCKED_SUFFIXES = {'.pdf', '.ppt', '.pptx', '.typ', '.zip', '.gz', '.run', '.deb',
                    '.safetensors', '.om', '.log', '.pem', '.key'}
BLOCKED_NAMES = {'env.sh', 'config.local.sh', 'ssh-login.sh', 'start-server-proxy.ps1',
                 '.env', '.git-credentials', 'id_rsa', 'id_ed25519'}
PATTERNS = {
    'student identifier': re.compile(rb'(?i)\bPB[0-9]{6,}\b'),
    'GitHub token': re.compile(rb'(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}'),
    'private key': re.compile(rb'-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY-----'),
    'cloud access key': re.compile(rb'\bAKIA[A-Z0-9]{16}\b'),
}


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args])


def private_terms():
    path = Path(os.environ.get('OPERATOR_FUSION_PRIVATE_TERMS',
                str(Path.home()/'.config/operator-fusion/private-terms.txt')))
    if not path.is_file():
        return []
    return [s.strip().encode('utf-8') for s in path.read_text().splitlines()
            if s.strip() and not s.lstrip().startswith('#')]


def inspect(relative, data):
    path = Path(relative)
    errors = []
    if set(path.parts) & BLOCKED_PARTS or path.suffix.lower() in BLOCKED_SUFFIXES:
        errors.append('excluded directory or file type')
    if path.name in BLOCKED_NAMES or path.name.startswith('.env.'):
        errors.append('local environment or access file')
    if any(w in path.name for w in ['讲稿', '汇报', '通讯录', '学号']):
        errors.append('private presentation or member file')
    if len(data) > 1024*1024:
        errors.append('file larger than 1 MiB')
    for category, pattern in PATTERNS.items():
        if pattern.search(data):
            errors.append(category)
    if any(term in data for term in private_terms()):
        errors.append('local private term')
    return errors


def main():
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--staged', action='store_true')
    mode.add_argument('--tracked', action='store_true')
    mode.add_argument('--worktree', action='store_true')
    args = p.parse_args()
    if args.worktree:
        names = git('ls-files', '-z', '--cached', '--others', '--exclude-standard')
    elif args.tracked:
        names = git('ls-files', '-z')
    else:
        names = git('diff', '--cached', '--name-only', '--diff-filter=ACMR', '-z')
    failures = 0
    paths = sorted(set(n.decode() for n in names.split(b'\0') if n))
    for name in paths:
        path = ROOT/name
        if args.worktree:
            if path.is_symlink():
                errors = ['symlink requires manual review']
            elif not path.is_file():
                continue
            else:
                errors = inspect(name, path.read_bytes())
        else:
            errors = inspect(name, git('show', ':'+name))
        if errors:
            failures += 1
            print(f'BLOCKED {name}: '+', '.join(errors), file=sys.stderr)
    print(f'Public content check: {len(paths)} files, {failures} blocked.')
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
