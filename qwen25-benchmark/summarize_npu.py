"""Aggregate actual msprof op_summary CSVs, when an NPU model can execute."""
import argparse
import collections
import csv
from pathlib import Path
from common import write_json


def summarize(root, forwards):
    groups = collections.defaultdict(lambda: [0, 0.])
    paths = sorted(Path(root).rglob('op_summary*.csv'))
    if not paths:
        raise RuntimeError('No msprof op_summary CSV: no NPU operator timing can be reported')
    used = []
    for path in paths:
        with path.open(encoding='utf-8-sig', newline='') as f:
            reader = csv.DictReader(f)
            fields = reader.fieldnames or []
            kind = next((k for k in ('Op Type', 'OP Type', 'op_type') if k in fields), None)
            duration = next((k for k in ('Task Duration(us)', 'Task Duration(us)', 'Duration(us)') if k in fields), None)
            if not kind or not duration:
                raise RuntimeError(f'Unsupported msprof schema in {path}: {fields}')
            for row in reader:
                if row[duration].strip() in ('', 'N/A'):
                    continue
                groups[row[kind]][0] += 1
                groups[row[kind]][1] += float(row[duration])
            used.append(str(path))
    total = sum(v[1] for v in groups.values())
    rows = [dict(op_type=k, launches=v[0], duration_sum_us=v[1],
                 duration_mean_us=v[1]/v[0], share_of_duration_sum=v[1]/total if total else 0,
                 launches_per_forward=v[0]/forwards if forwards else None)
            for k, v in groups.items()]
    rows.sort(key=lambda r: r['duration_sum_us'], reverse=True)
    result = dict(backend='msprof_actual_npu', files=used, profiled_forwards=forwards or 'unspecified',
                  warning='sum of task durations may overlap across streams; not end-to-end wall time; includes profiled warmup',
                  operators=rows)
    write_json(Path(root) / 'npu-operator-counts.json', result)
    if rows:
        with (Path(root)/'npu-operator-counts.csv').open('w', newline='') as f:
            w=csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(rows[:15])


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('csv_root')
    p.add_argument('--forwards', type=int, default=0)
    args=p.parse_args()
    summarize(args.csv_root, args.forwards)
