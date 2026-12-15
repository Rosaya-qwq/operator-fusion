"""Minimal offline reference inference. NPU runner is acl_bench.py, not this file."""
import argparse
import torch
from common import load_model

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('prompt', nargs='?', default='你好，请用一句话介绍自己。')
    p.add_argument('--max-new-tokens', type=int, default=32)
    p.add_argument('--threads', type=int, default=4)
    args = p.parse_args()
    model, tokenizer = load_model(args.threads)
    text = tokenizer.apply_chat_template([{'role': 'user', 'content': args.prompt}],
                                         tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(text, return_tensors='pt')
    with torch.inference_mode():
        output = model.generate(**inputs, max_new_tokens=args.max_new_tokens, do_sample=False,
                                temperature=1.0, top_p=1.0, top_k=50)
    print('[backend=pytorch_cpu_reference, dtype=float32]')
    print(tokenizer.decode(output[0, inputs.input_ids.shape[1]:], skip_special_tokens=True))
