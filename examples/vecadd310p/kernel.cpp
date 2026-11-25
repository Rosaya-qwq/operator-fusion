#include "kernel_operator.h"
extern "C" __global__ __aicore__ void add(GM_ADDR a, GM_ADDR b, GM_ADDR c) {
  AscendC::GlobalTensor<int16_t> ga, gb, gc;
  ga.SetGlobalBuffer((__gm__ int16_t*)a, 1024);
  gb.SetGlobalBuffer((__gm__ int16_t*)b, 1024);
  gc.SetGlobalBuffer((__gm__ int16_t*)c, 1024);
  AscendC::TPipe pipe;
  AscendC::TBuf<AscendC::TPosition::VECCALC> ba, bb, bc;
  pipe.InitBuffer(ba,2048);pipe.InitBuffer(bb,2048);pipe.InitBuffer(bc,2048);
  auto la=ba.Get<int16_t>();auto lb=bb.Get<int16_t>();auto lc=bc.Get<int16_t>();
  AscendC::DataCopy(la,ga,1024);AscendC::DataCopy(lb,gb,1024);
  AscendC::PipeBarrier<PIPE_ALL>();
  AscendC::Add(lc,la,lb,1024);
  AscendC::PipeBarrier<PIPE_ALL>();
  AscendC::DataCopy(gc,lc,1024);
  AscendC::PipeBarrier<PIPE_ALL>();
}
