"""CPU reference counter: separate prefill and one cached decode step.

CPU times select hypotheses only; they do not rank NPU kernels conclusively.
Module inclusive times overlap. ATen self times are aggregated separately.
"""
import argparse
import collections
import csv
import statistics
import time
from pathlib import Path
import torch
from common import load_model, metadata, write_json


def csv_write(path, rows):
    if not rows:
        return
    with path.open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def hooks_for(model):
    handles = []
    stacks = collections.defaultdict(list)
    for name, module in model.named_modules():
        if module.__class__.__name__ not in {
            'Qwen2RMSNorm', 'Qwen2MLP', 'Qwen2Attention', 'Linear', 'Qwen2RotaryEmbedding'}:
            continue
        label = f'module::{module.__class__.__name__}::{name}'
        def pre(_m, _a, label=label):
            ctx = torch.profiler.record_function(label)
            ctx.__enter__()
            stacks[label].append(ctx)
        def post(_m, _a, _o, label=label):
            stacks[label].pop().__exit__(None, None, None)
        handles.extend([module.register_forward_pre_hook(pre), module.register_forward_hook(post)])
    return handles


@torch.inference_mode()
def run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    model, tokenizer = load_model(args.threads)
    ids = tokenizer('请简单介绍一下算子融合。', return_tensors='pt').input_ids
    ids = ids.repeat(1, (args.seq_len + ids.shape[1] - 1) // ids.shape[1])[:, :args.seq_len]
    mask = torch.ones_like(ids)
    prefill_kwargs = dict(input_ids=ids, attention_mask=mask, use_cache=True, return_dict=True)
    prefill = model(**prefill_kwargs)
    token = prefill.logits[:, -1:].argmax(-1)

    def call(phase):
        if phase == 'prefill':
            return model(**prefill_kwargs)
        # Legacy tuple cache is immutable in this Transformers version: each
        # repetition has identical KV length, rather than a growing decode.
        return model(input_ids=token, attention_mask=torch.ones(1, args.seq_len + 1, dtype=torch.long),
                     past_key_values=prefill.past_key_values, use_cache=True, return_dict=True)

    results = {'metadata': metadata(), 'backend': 'pytorch_cpu_reference',
               'dtype': 'float32', 'threads': args.threads,
               'input_shape': list(ids.shape), 'warmup': args.warmup, 'repeats': args.repeats,
               'timing_scope': 'host perf_counter, full forward including KV outputs; no tokenizer/load',
               'warning': 'CPU profile is not NPU performance; inclusive module times overlap', 'phases': {}}
    for phase in ('prefill', 'decode'):
        for _ in range(args.warmup):
            call(phase)
        times = []
        for _ in range(args.repeats):
            t = time.perf_counter()
            call(phase)
            times.append((time.perf_counter() - t) * 1000)
        handles = hooks_for(model)
        try:
            with torch.profiler.profile(activities=[torch.profiler.ProfilerActivity.CPU],
                                        record_shapes=True, profile_memory=True) as prof:
                for _ in range(args.profile_repeats):
                    call(phase)
        finally:
            for h in handles:
                h.remove()
        prof.export_chrome_trace(str(out / f'{phase}-trace.json'))
        # Attribute ATen *self* time to the nearest enclosing module of interest.
        # This avoids using whole-MLP GEMM time as the budget for SiLU+Mul fusion.
        budgets = collections.defaultdict(lambda: [0., 0.])
        for event in prof.events():
            if not event.name.startswith('aten::'):
                continue
            parent = event.cpu_parent
            while parent is not None:
                if parent.name.startswith('module::'):
                    kind = parent.name.split('::')[1]
                    eligible = (kind == 'Qwen2RMSNorm' or
                                kind == 'Qwen2MLP' and event.name in {'aten::silu', 'aten::mul'} or
                                kind == 'Qwen2Attention' and event.name in {
                                    'aten::add', 'aten::mul', 'aten::neg', 'aten::cat',
                                    'aten::copy_', 'aten::clone', 'aten::contiguous'})
                    if eligible:
                        budgets[kind][0] += event.self_cpu_time_total / args.profile_repeats
                        budgets[kind][1] += 1 / args.profile_repeats
                    break
                parent = parent.cpu_parent
        ops, modules, types = [], [], collections.defaultdict(lambda: [0, 0., 0.])
        for e in prof.key_averages(group_by_input_shape=True):
            row = dict(name=e.key, input_shapes=str(e.input_shapes),
                       calls_total=e.count, calls_per_forward=e.count / args.profile_repeats,
                       self_us_per_forward=e.self_cpu_time_total / args.profile_repeats,
                       inclusive_us_per_forward=e.cpu_time_total / args.profile_repeats,
                       self_allocated_bytes_total=e.self_cpu_memory_usage)
            if e.key.startswith('aten::'):
                ops.append(row)
            elif e.key.startswith('module::'):
                modules.append(row)
                kind = e.key.split('::')[1]
                types[kind][0] += e.count / args.profile_repeats
                types[kind][1] += e.cpu_time_total / args.profile_repeats
                types[kind][2] += e.self_cpu_time_total / args.profile_repeats
        ops.sort(key=lambda r: r['self_us_per_forward'], reverse=True)
        modules.sort(key=lambda r: r['inclusive_us_per_forward'], reverse=True)
        csv_write(out / f'{phase}-operators.csv', ops)
        csv_write(out / f'{phase}-modules.csv', modules)
        groups = [dict(module=k, calls_per_forward=v[0], inclusive_us_per_forward=v[1],
                       self_us_per_forward=v[2]) for k, v in types.items()]
        groups.sort(key=lambda r: r['inclusive_us_per_forward'], reverse=True)
        candidates = []
        for kind, pattern, benefit, caveat in [
            ('Qwen2RMSNorm', 'Residual Add + RMSNorm', 'reduce elementwise launches and intermediate traffic',
             'profiled Norm time excludes preceding residual Add; check graph users and reduction legality'),
            ('Qwen2MLP', 'SiLU(gate) + Mul(up)', 'avoid writing the SiLU temporary',
             'MLP inclusive time includes three GEMMs; it is not recoverable fusion time'),
            ('Qwen2Attention', 'RoPE / GQA / attention subgraphs', 'reduce layout/copy and elementwise intermediates',
             'attention inclusive time includes projections and matmuls; inspect support and KV layout')]:
            item = next((r for r in groups if r['module'] == kind), None)
            if item:
                candidates.append(dict(pattern=pattern, module_evidence=item, expected_benefit=benefit,
                                       eligible_aten_self_us=budgets[kind][0],
                                       eligible_aten_calls_per_forward=budgets[kind][1],
                                       caveat=caveat, npu_priority='unverified'))
        candidates.sort(key=lambda c: c['eligible_aten_self_us'], reverse=True)
        results['phases'][phase] = dict(raw_forward_ms=times, median_ms=statistics.median(times),
            module_groups=groups, top_operators=ops[:25], fusion_candidates=candidates,
            profiled_forwards=args.profile_repeats)
        print(phase, 'CPU median ms', statistics.median(times), flush=True)
        for r in groups:
            print(r, flush=True)
    prompt = tokenizer.apply_chat_template([{'role': 'user', 'content': '你好，请用一句话介绍自己。'}],
                                           tokenize=False, add_generation_prompt=True)
    inp = tokenizer(prompt, return_tensors='pt')
    t = time.perf_counter()
    generated = model.generate(**inp, max_new_tokens=16, do_sample=False)
    results['smoke'] = dict(text=tokenizer.decode(generated[0, inp.input_ids.shape[1]:], skip_special_tokens=True),
                            elapsed_s=time.perf_counter()-t, new_tokens=generated.shape[1]-inp.input_ids.shape[1])
    write_json(out / 'profile-summary.json', results)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', required=True)
    p.add_argument('--seq-len', type=int, default=16)
    p.add_argument('--threads', type=int, default=4)
    p.add_argument('--warmup', type=int, default=2)
    p.add_argument('--repeats', type=int, default=5)
    p.add_argument('--profile-repeats', type=int, default=2)
    args = p.parse_args()
    if min(args.seq_len, args.threads, args.repeats, args.profile_repeats) < 1 or args.warmup < 0:
        p.error('lengths/threads/repeats must be positive; warmup must be nonnegative')
    run(args)
