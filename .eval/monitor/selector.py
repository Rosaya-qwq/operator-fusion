"""设备状态表与自动选择器（面板内运行，不需要中心服务）。

数据来自各设备代理发布的 retained 消息 `<prefix>/status/<route>`：

    {"device": "orange-a", "backend": "orange", "queued": 0, "running": false,
     "capacity": 3, "hostname": "orangepiaipro-20t", "ts": 1794980000.0}

选择规则（学生不可见）：
  1. backend 匹配
  2. 心跳在 TTL 内（默认 15 秒）
  3. 未完成作业数 < MAX_QUEUE（默认 3）
  4. queued 最小者优先，并列随机
全部不可用返回 None，由调用方进入等待（默认 30 秒超时）。
"""

import random
import time
import os

MAX_QUEUE = 3
STATUS_TTL = 15.0


class DeviceTable:
    def __init__(self, max_queue=MAX_QUEUE, ttl=STATUS_TTL, clock=None):
        self._devices = {}
        self._max_queue = max_queue
        self._ttl = ttl
        self._clock = clock or time.time
        self._allowed = set(filter(None, os.environ.get("EVAL_DEVICES", "").split(",")))

    def observe(self, event):
        """喂入一条 status 消息；字段缺失或非法时忽略而不是崩溃。"""
        if not isinstance(event, dict):
            return
        device = event.get("device")
        if not isinstance(device, str) or not device:
            return
        if self._allowed and device not in self._allowed:
            return
        try:
            queued = int(event.get("queued") or 0)
            capacity = int(event.get("capacity") or self._max_queue)
        except (TypeError, ValueError):
            return
        if queued < 0:
            return
        # 用心跳自带的设备时间判断新鲜度：retained 消息里的旧心跳会立即过期，
        # 不会让已停掉的设备在 TTL 内"复活"被派单。
        now = self._clock()
        try:
            ts = float(event.get("ts"))
        except (TypeError, ValueError):
            ts = now
        # 合理区间：真实心跳是 epoch 秒；测试/异常值退回本地时间
        if not 1e9 < ts < now + 60:
            ts = now
        self._devices[device] = {
            "device": device,
            "backend": event.get("backend"),
            "queued": queued,
            "running": bool(event.get("running")),
            "capacity": max(1, min(self._max_queue, capacity)),
            "hostname": event.get("hostname"),
            "health": event.get("health") or "unknown",
            "health_note": str(event.get("health_note") or "")[:160],
            "ts": ts,
        }

    def expire(self):
        """清理超过 TTL 的设备（离线或代理挂掉）。"""
        now = self._clock()
        for name in [
            name
            for name, dev in self._devices.items()
            if now - dev["ts"] > self._ttl
        ]:
            del self._devices[name]

    def candidates(self, backend):
        self.expire()
        return [
            dev
            for dev in self._devices.values()
            if dev["backend"] == backend
            and dev["queued"] + int(dev["running"]) < dev["capacity"]
            and dev["health"] not in ("fail", "absent", "error", "offline", "unhealthy")
        ]

    def pick(self, backend, rng=None):
        """返回选中的 device 名；没有可用设备返回 None。"""
        candidates = self.candidates(backend)
        if not candidates:
            return None
        best = min(dev["queued"] + int(dev["running"]) for dev in candidates)
        tied = [dev["device"] for dev in candidates
                if dev["queued"] + int(dev["running"]) == best]
        return (rng or random).choice(sorted(tied))

    def snapshot(self):
        self.expire()
        return [dict(dev) for dev in self._devices.values()]
