"""Reproducible FP16 matrix inputs. Run without NumPy or PyTorch."""

import argparse
import json
from pathlib import Path
import random
import struct


def fp16(x):
    return struct.unpack("<e", struct.pack("<e", float(x)))[0]


def generate_cases(seed=20261103):
    rng = random.Random(str(seed))
    cases = [
        {
            "name": "known_signed",
            "m": 2,
            "k": 3,
            "n": 2,
            "a": [1.0, -2.0, 0.5, 0.0, 3.0, -1.0],
            "b": [2.0, 1.0, -1.0, 0.0, 4.0, -2.0],
        }
    ]
    for name, m, k, n in [
        ("random_rectangular", 31, 47, 23),
        ("random_square", 128, 128, 128),
    ]:
        cases.append(
            {
                "name": name,
                "m": m,
                "k": k,
                "n": n,
                "a": [fp16(rng.randint(-16, 16) / 32) for _ in range(m * k)],
                "b": [fp16(rng.randint(-16, 16) / 32) for _ in range(k * n)],
            }
        )
    for case in cases:
        case["dtype"] = "float16"
    return cases


def cpu_reference(case):
    # FP16 inputs, FP32-or-better accumulation, then FP16 output rounding.
    # Dyadic inputs keep products and sums exact in FP32 for these dimensions.
    from math import fsum

    m, k, n = case["m"], case["k"], case["n"]
    a, b = case["a"], case["b"]
    return [
        fp16(fsum(a[i * k + t] * b[t * n + j] for t in range(k)))
        for i in range(m)
        for j in range(n)
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", default="20261103")
    parser.add_argument("--output", type=Path, default=Path("matrix_inputs.json"))
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(generate_cases(args.seed), indent=2), encoding="utf-8"
    )
    print("Wrote three FP16 input cases to", args.output)
