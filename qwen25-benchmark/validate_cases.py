"""Three fixed-shape input cases; unchanged, predeclared ACL tolerances."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import numpy as np
import torch
from common import load_model, write_json

if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--compile-dir', required=True)
    p.add_argument('--out', required=True)
    args=p.parse_args()
    compiled=Path(args.compile_dir).resolve()
    out=Path(args.out).resolve(); out.mkdir(parents=True,exist_ok=True)
    shape=np.load(compiled/'input_ids.npy').shape
    model,tokenizer=load_model()
    seq_len=shape[1]
    text=tokenizer('算子融合能够减少中间结果的访存和内核启动。',return_tensors='pt').input_ids
    text=text.repeat(1,(seq_len+text.shape[1]-1)//text.shape[1])[:,:seq_len]
    cases={'ascending':torch.arange(seq_len).reshape(1,-1)+100,'text':text,
           'random':torch.randint(100,model.config.vocab_size-100,shape)}
    records=[]
    for name,ids in cases.items():
        case=out/name; case.mkdir(exist_ok=True)
        (case/'qwen-prefill.om').symlink_to(compiled/'qwen-prefill.om')
        mask=torch.ones_like(ids)
        with torch.inference_mode():
            logits=model(input_ids=ids,attention_mask=mask,use_cache=False).logits[:,-1,:]
        np.save(case/'input_ids.npy',ids.numpy())
        np.save(case/'attention_mask.npy',mask.numpy())
        np.save(case/'reference-logits.npy',logits.numpy())
        proc=subprocess.run([sys.executable,str(Path(__file__).with_name('acl_bench.py')),
            '--compile-dir',str(case),'--out',str(case),'--warmup','0','--repeats','1'])
        result=json.loads((case/'acl-summary.json').read_text())
        records.append(dict(case=name,status=result['status'],returncode=proc.returncode,
            max_abs_error=result.get('max_abs_error'),top1_match=result.get('top1_match')))
    write_json(out/'validation-summary.json',dict(cases=records,rtol=0.05,atol=0.15))
    raise SystemExit(0 if all(r['returncode']==0 for r in records) else 1)
