"""Run successfully compiled static ONNX/ATC model; no silent CPU fallback."""
import argparse
import json
from pathlib import Path
import statistics
import time
import numpy as np
from common import metadata, write_json


def checked(ret, what):
    if ret != 0:
        raise RuntimeError(f'{what}: ACL error {ret}')


def run(args):
    out = Path(args.compile_dir).resolve()
    result_dir = Path(args.out).resolve() if args.out else out
    result_dir.mkdir(parents=True, exist_ok=True)
    result = dict(backend='acl_Ascend310B1', metadata=metadata(), status='failed',
                  timing_scope='host synchronous acl.mdl.execute; excludes alloc/load/H2D/D2H',
                  warmup=args.warmup, repeats=args.repeats, rtol=0.05, atol=0.15)
    allocs, buffers, datasets = [], [], []
    model_id = desc = context = None
    initialized = False
    try:
        import acl
        checked(acl.init(), 'acl.init')
        initialized = True
        checked(acl.rt.set_device(0), 'set_device')
        context, ret = acl.rt.create_context(0)
        checked(ret, 'create_context')
        t = time.perf_counter()
        model_id, ret = acl.mdl.load_from_file(str(out / 'qwen-prefill.om'))
        checked(ret, 'load_model')
        result['model_load_s'] = time.perf_counter() - t
        desc = acl.mdl.create_desc()
        checked(acl.mdl.get_desc(desc, model_id), 'get_desc')
        inputs, outputs = acl.mdl.create_dataset(), acl.mdl.create_dataset()
        datasets.extend([inputs, outputs])
        arrays = [np.load(out / 'input_ids.npy'), np.load(out / 'attention_mask.npy')]
        if acl.mdl.get_num_inputs(desc) != len(arrays):
            raise RuntimeError('unexpected compiled input count')
        for i, arr in enumerate(arrays):
            size = acl.mdl.get_input_size_by_index(desc, i)
            if size != arr.nbytes:
                raise RuntimeError(f'input {i} byte size differs: {size} vs {arr.nbytes}')
            ptr, ret = acl.rt.malloc(size, 0)
            checked(ret, 'input malloc'); allocs.append(ptr)
            checked(acl.rt.memcpy(ptr, size, acl.util.numpy_to_ptr(arr), size, 1), 'H2D')
            buf = acl.create_data_buffer(ptr, size); buffers.append(buf)
            _, ret = acl.mdl.add_dataset_buffer(inputs, buf); checked(ret, 'add_input')
        if acl.mdl.get_num_outputs(desc) != 1:
            raise RuntimeError('unexpected compiled output count')
        size = acl.mdl.get_output_size_by_index(desc, 0)
        ptr, ret = acl.rt.malloc(size, 0); checked(ret, 'output malloc'); allocs.append(ptr)
        buf = acl.create_data_buffer(ptr, size); buffers.append(buf)
        _, ret = acl.mdl.add_dataset_buffer(outputs, buf); checked(ret, 'add_output')
        t = time.perf_counter()
        checked(acl.mdl.execute(model_id, inputs, outputs), 'first execute')
        result['first_execute_ms'] = (time.perf_counter()-t)*1000
        for _ in range(args.warmup):
            checked(acl.mdl.execute(model_id, inputs, outputs), 'warmup')
        times = []
        for _ in range(args.repeats):
            t = time.perf_counter()
            checked(acl.mdl.execute(model_id, inputs, outputs), 'execute')
            times.append((time.perf_counter()-t)*1000)
        dtype_code = acl.mdl.get_output_data_type(desc, 0)
        dtype = {0: np.float32, 1: np.float16}.get(dtype_code)
        if dtype is None:
            raise RuntimeError(f'unexpected output dtype {dtype_code}')
        dims, ret = acl.mdl.get_output_dims(desc, 0); checked(ret, 'get_output_dims')
        data = np.empty(size // np.dtype(dtype).itemsize, dtype=dtype)
        checked(acl.rt.memcpy(acl.util.numpy_to_ptr(data), size, ptr, size, 2), 'D2H')
        actual = data.reshape(dims['dims']).astype(np.float32)
        ref = np.load(out / 'reference-logits.npy')
        np.save(result_dir / 'npu-logits.npy', actual)
        result.update(raw_execute_ms=times, median_ms=statistics.median(times),
                      max_abs_error=float(np.max(np.abs(actual-ref))),
                      top1_match=bool(np.argmax(actual)==np.argmax(ref)),
                      numerical_pass=bool(np.allclose(actual, ref, rtol=0.05, atol=0.15)))
        result['status'] = 'passed' if result['numerical_pass'] else 'numerical_failure'
    except Exception as exc:
        result['error'] = repr(exc)
    finally:
        if initialized:
            for ds in datasets:
                acl.mdl.destroy_dataset(ds)
            for buf in buffers:
                acl.destroy_data_buffer(buf)
            for ptr in allocs:
                acl.rt.free(ptr)
            if desc is not None:
                acl.mdl.destroy_desc(desc)
            if model_id is not None:
                acl.mdl.unload(model_id)
            if context is not None:
                acl.rt.destroy_context(context)
            acl.finalize()
    write_json(result_dir / 'acl-summary.json', result)
    print(json.dumps({k:v for k,v in result.items() if k != 'metadata'}, indent=2))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--compile-dir', required=True)
    p.add_argument('--out')
    p.add_argument('--warmup', type=int, default=3)
    p.add_argument('--repeats', type=int, default=10)
    raise SystemExit(run(p.parse_args()))
