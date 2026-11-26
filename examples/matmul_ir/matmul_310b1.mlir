module {
  func.func @matmul(%a: memref<256xf32>, %b: memref<256xf32>, %c: memref<256xf32>) {
    %c0 = arith.constant 0 : index
    %c1 = arith.constant 1 : index
    %c16 = arith.constant 16 : index
    %zero = arith.constant 0.0 : f32
    scf.for %m = %c0 to %c16 step %c1 {
      scf.for %n = %c0 to %c16 step %c1 {
        %sum = scf.for %k = %c0 to %c16 step %c1 iter_args(%acc = %zero) -> (f32) {
          %m16 = arith.muli %m, %c16 : index
          %ai = arith.addi %m16, %k : index
          %k16 = arith.muli %k, %c16 : index
          %bi = arith.addi %k16, %n : index
          %av = memref.load %a[%ai] : memref<256xf32>
          %bv = memref.load %b[%bi] : memref<256xf32>
          %prod = arith.mulf %av, %bv : f32
          %next = arith.addf %acc, %prod : f32
          scf.yield %next : f32
        }
        %m16 = arith.muli %m, %c16 : index
        %ci = arith.addi %m16, %n : index
        memref.store %sum, %c[%ci] : memref<256xf32>
      }
    }
    return
  }
}
