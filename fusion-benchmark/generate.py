from pathlib import Path
import sys

n = int(sys.argv[1])
root = Path(sys.argv[2])
root.mkdir(parents=True, exist_ok=True)
tensor = f'tensor<{n}xi16>'
for count in (2, 3):
    arguments = ', '.join(f'%{name}: {tensor}' for name in 'abc'[:count])
    lines = [f'func.func @add{count}({arguments}) -> {tensor}',
             'attributes {hacc.function_kind = #hacc.function_kind<DEVICE>} {',
             f'  %empty0 = tensor.empty() : {tensor}',
             '  %ab = linalg.elemwise_binary { fun = #linalg.binary_fn<add> }',
             f'       ins(%a, %b : {tensor}, {tensor}) outs(%empty0 : {tensor}) -> {tensor}']
    if count == 3:
        lines.extend([f'  %empty1 = tensor.empty() : {tensor}',
                      '  %abc = linalg.elemwise_binary { fun = #linalg.binary_fn<add> }',
                      f'       ins(%ab, %c : {tensor}, {tensor}) outs(%empty1 : {tensor}) -> {tensor}'])
    result = '%ab' if count == 2 else '%abc'
    lines.extend([f'  return {result} : {tensor}', '}'])
    (root / f'add{count}.mlir').write_text('\n'.join(lines) + '\n')
