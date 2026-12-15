"""Count optimized OM graph operators and expose existing/default partial fusions."""
import argparse
import collections
import json
from pathlib import Path
import subprocess
from common import write_json


def inspect(graph_file):
    model = json.loads(Path(graph_file).read_text())
    ops = [op for graph in model['graph'] for op in graph.get('op', [])]
    types = collections.Counter(op['type'] for op in ops)
    fused = collections.Counter()
    examples = collections.defaultdict(list)
    engines = collections.Counter()
    details = []
    for op in ops:
        attrs = {a['key']: a.get('value') or {} for a in op.get('attr', [])}
        engine = attrs.get('_ge_attr_op_kernel_lib_name', {}).get('s')
        if engine:
            engines[engine] += 1
        original = attrs.get('_datadump_original_op_types', {}).get('list', {}).get('s', [])
        if op['type'] != 'Const' and len(original) > 1:
            sig = ' + '.join(original) + ' => ' + op['type']
            fused[sig] += 1
            examples[sig].append(op['name'])
        if op['type'] not in {'Const', 'Data', 'NetOutput'}:
            details.append(dict(name=op['name'], type=op['type'], engine=engine,
                original_types=original, inputs=op.get('input'),
                outputs=op.get('output_desc'), kernel=attrs.get('_kernelname', {}).get('s')))
    return dict(graph_file=str(Path(graph_file).resolve()), node_count=len(ops),
        operator_types=dict(types.most_common()), engine_node_counts=dict(engines),
        candidate_evidence=dict(
            norm_div_mul_fragments=sum(v for k,v in fused.items() if k=='RealDiv + Mul => AutomaticBufferFusionOp'),
            already_fused_silu=sum(v for k,v in fused.items() if k=='Sigmoid + Mul => AutomaticBufferFusionOp'),
            separate_gate_product_nodes=sum('/mlp/Mul' in o['name'] and o['type']!='Const' and
                any('/act_fn/Sigmoid' in x for x in o.get('input',[])) for o in ops),
            casts=types['Cast'], layout_conversions=types['TransData'],
            lm_head_outputs=[o.get('output_desc') for o in ops if '/lm_head/' in o['name'] and o['type']=='BatchMatMulV2']),
        partial_fusions=[dict(pattern=k, occurrences=v, examples=examples[k][:3])
                        for k,v in fused.most_common()],
        warning='optimized static graph nodes, not measured runtime launch counts or NPU durations',
        operators=details)


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--out', required=True)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--graph')
    group.add_argument('--compile-dir')
    args=p.parse_args()
    out=Path(args.out).resolve(); out.mkdir(parents=True, exist_ok=True)
    graph=args.graph
    if not graph:
        graph=str(out/'compiled-graph.json')
        with (out/'dump-om.log').open('w') as f:
            subprocess.run(['atc','--mode=1',f'--om={Path(args.compile_dir).resolve()/"qwen-prefill.om"}',
                            f'--json={graph}'],stdout=f,stderr=subprocess.STDOUT,check=True)
    result=inspect(graph)
    write_json(out/'compiled-counts.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='operators'},indent=2))
