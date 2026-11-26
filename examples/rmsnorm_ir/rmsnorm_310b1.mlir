module {
  func.func @rmsnorm(%x: memref<256xf32>, %weight: memref<32xf32>, %y: memref<256xf32>) {
    %c0 = arith.constant 0 : index
    %c1 = arith.constant 1 : index
    %c8 = arith.constant 8 : index
    %c32 = arith.constant 32 : index
    %zero = arith.constant 0.0 : f32
    %one = arith.constant 1.0 : f32
    %inv_n = arith.constant 0.03125 : f32
    %eps = arith.constant 1.0e-5 : f32
    scf.for %row = %c0 to %c8 step %c1 {
      %base = arith.muli %row, %c32 : index
      %sum = scf.for %col = %c0 to %c32 step %c1 iter_args(%acc = %zero) -> (f32) {
        %idx = arith.addi %base, %col : index
        %v = memref.load %x[%idx] : memref<256xf32>
        %square = arith.mulf %v, %v : f32
        %next = arith.addf %acc, %square : f32
        scf.yield %next : f32
      }
      %mean = arith.mulf %sum, %inv_n : f32
      %variance = arith.addf %mean, %eps : f32
      %root = math.sqrt %variance : f32
      %inv_rms = arith.divf %one, %root : f32
      scf.for %col = %c0 to %c32 step %c1 {
        %idx = arith.addi %base, %col : index
        %v = memref.load %x[%idx] : memref<256xf32>
        %gamma = memref.load %weight[%col] : memref<32xf32>
        %normal = arith.mulf %v, %inv_rms : f32
        %result = arith.mulf %normal, %gamma : f32
        memref.store %result, %y[%idx] : memref<256xf32>
      }
    }
    return
  }
}
