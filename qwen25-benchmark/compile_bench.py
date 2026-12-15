"""Fixed-shape ONNX export -> ATC. Records failures without claiming NPU success."""
import argparse
import collections
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import torch
from common import load_model, metadata, write_json


class Prefill(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, input_ids, attention_mask):
        return self.model(input_ids=input_ids, attention_mask=attention_mask,
                          use_cache=False, return_dict=False)[0][:, -1, :]


def graph_counter(path):
    import onnx
    graph = onnx.load(str(path), load_external_data=False).graph
    producers = {output: node for node in graph.node for output in node.output}
    counts = collections.Counter(n.op_type for n in graph.node)
    edges = collections.Counter()
    silu_mul = []
    consumers = collections.defaultdict(list)
    for node in graph.node:
        for inp in node.input:
            consumers[inp].append(node)
    swiglu = []
    projection_slice = []
    for node in graph.node:
        if node.op_type == 'Gather' and producers.get(node.input[0]) is not None:
            parent = producers[node.input[0]]
            if parent.op_type == 'MatMul':
                projection_slice.append([parent.name, node.name])
        for inp in node.input:
            if inp in producers:
                edges[f'{producers[inp].op_type} -> {node.op_type}'] += 1
        if node.op_type == 'Mul':
            parents = [producers.get(x) for x in node.input]
            if any(p is not None and p.op_type == 'Sigmoid' for p in parents):
                # Count only x*sigmoid(x), not arbitrary adjacent Sigmoid/Mul.
                for p in parents:
                    if p is not None and p.op_type == 'Sigmoid' and p.input[0] in node.input:
                        silu_mul.append(node.name)
                        following = consumers[node.output[0]]
                        if len(following) == 1 and following[0].op_type == 'Mul':
                            swiglu.append([p.name, node.name, following[0].name])
    return dict(node_count=len(graph.node), operators=dict(counts.most_common()),
                producer_consumer_edges=dict(edges.most_common()), silu_patterns=silu_mul,
                single_consumer_swiglu_patterns=swiglu,
                projection_then_gather_candidates=projection_slice,
                warning='ONNX graph adjacency, not device launch counts or proof ATC missed fusion')


def run(args):
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    result = dict(metadata=metadata(), backend='onnx_to_atc_Ascend310B1',
                  shape=[1, args.seq_len], export_dtype='float32', use_cache=False,
                  scope='static full-model prefill, last-token logits; not cached decode',
                  npu_execution='not_run', timings_s={})
    try:
        import numpy as np
        onnx_path = out / 'qwen-prefill.onnx'
        if args.reuse_export:
            onnx_path = Path(args.reuse_export).resolve()
            for name in ['reference-logits.npy', 'input_ids.npy', 'attention_mask.npy']:
                shutil.copy2(onnx_path.parent / name, out / name)
            if list(np.load(out / 'input_ids.npy').shape) != [1, args.seq_len]:
                raise ValueError('reused export shape differs from requested shape')
            result['reused_export'] = str(onnx_path)
        else:
            model, _ = load_model(args.threads)
            wrapper = Prefill(model).eval()
            ids = torch.arange(args.seq_len).reshape(1, -1) + 100
            mask = torch.ones_like(ids)
            with torch.inference_mode():
                np.save(out / 'reference-logits.npy', wrapper(ids, mask).numpy())
                np.save(out / 'input_ids.npy', ids.numpy())
                np.save(out / 'attention_mask.npy', mask.numpy())
                t = time.perf_counter()
                print('ONNX export started', flush=True)
                torch.onnx.export(wrapper, (ids, mask), str(onnx_path),
                    input_names=['input_ids', 'attention_mask'], output_names=['logits'],
                    opset_version=14, do_constant_folding=True, dynamo=False)
                result['timings_s']['onnx_export'] = time.perf_counter() - t
        write_json(out / 'graph-counts.json', graph_counter(onnx_path))
        atc = shutil.which('atc')
        if not atc:
            raise RuntimeError('atc unavailable: source server env.sh first')
        cmd = [atc, '--framework=5', f'--model={onnx_path}',
               f'--output={out / "qwen-prefill"}', '--soc_version=Ascend310B1',
               '--input_format=ND', f'--input_shape=input_ids:1,{args.seq_len};attention_mask:1,{args.seq_len}',
               '--precision_mode=allow_fp32_to_fp16', '--log=info']
        result['atc_command'] = cmd
        result['compile_cache'] = 'fresh output directory; CANN persistent/op caches uncontrolled'
        t = time.perf_counter()
        print('ATC compilation started', flush=True)
        with (out / 'atc.log').open('w') as log:
            proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=args.timeout)
        result['timings_s']['atc_wall'] = time.perf_counter() - t
        result['atc_returncode'] = proc.returncode
        if proc.returncode or not (out / 'qwen-prefill.om').exists():
            raise RuntimeError('ATC failed; see atc.log')
        result['status'] = 'compiled_not_executed'
    except Exception as exc:
        result['status'] = 'failed'
        result['error'] = repr(exc)
    write_json(out / 'compile-summary.json', result)
    print(json.dumps({k: v for k, v in result.items() if k != 'metadata'}, indent=2), flush=True)
    return 0 if result['status'] != 'failed' else 1


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--out', required=True)
    p.add_argument('--seq-len', type=int, default=16)
    p.add_argument('--threads', type=int, default=4)
    p.add_argument('--timeout', type=int, default=900)
    p.add_argument('--reuse-export', help='existing ONNX path; external weights stay alongside it')
    args = p.parse_args()
    if min(args.seq_len, args.threads, args.timeout) < 1:
        p.error('seq-len, threads and timeout must be positive')
    raise SystemExit(run(args))
