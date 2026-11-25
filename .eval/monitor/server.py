#!/usr/bin/env python3
"""评测队列只读监控面板。

两种数据源：
  1. MQTT 只读订阅 `<prefix>/+/result/#`（部署在头歌容器里的正式模式）
  2. `--replay <jsonl>` 从审计事件回放（本地调试，不需要 broker）

只读：不解码学生源码，不发布任何消息。配置全部走环境变量或参数。
"""

import argparse
import glob
import json
import os
import queue
import socketserver
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
def resolve_log_dir():
    """学生容器里放 /data/workspace/log；没有该目录时用后端同级的 log/。"""
    explicit = os.environ.get("COMPILE_LOG_DIR")
    if explicit:
        return explicit
    workspace = os.environ.get("WORKSPACE_ROOT", "/data/workspace")
    if os.path.isdir(workspace) and os.access(workspace, os.W_OK):
        return os.path.join(workspace, "log")
    return os.path.join(HERE, "log")


DEFAULT_LOG_DIR = resolve_log_dir()

import paho.mqtt.client as paho

import precheck
import recipe
from selector import DeviceTable
import submit

MAX_JOBS = 200
FIELDS = (
    "seq",
    "backend",
    "device",
    "hostname",
    "status",
    "enqueued_at",
    "started_at",
    "finished_at",
    "elapsed_s",
    "message",
    "timings",
    "source_commit",
)


class Monitor:
    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = {}
        self._order = []
        self.state = {
            "connected": False,
            "source": "starting",
            "messages": 0,
            "last_error": "",
            "since": time.time(),
        }

    def ingest(self, event):
        if not isinstance(event, dict):
            return
        job = event.get("job_id")
        if not isinstance(job, str) or not job:
            return
        with self._lock:
            rec = self._jobs.get(job)
            if rec is None:
                rec = {"job_id": job, "seq": None, "backend": None, "device": None,
                       "hostname": None, "status": None, "enqueued_at": None,
                       "started_at": None, "finished_at": None, "elapsed_s": None,
                       "message": ""}
                self._jobs[job] = rec
                self._order.append(job)
                if len(self._order) > MAX_JOBS:
                    self._jobs.pop(self._order.pop(0), None)
            for key in FIELDS:
                value = event.get(key)
                if value is not None:
                    rec[key] = value
            self.state["messages"] += 1

    def set_state(self, **kwargs):
        with self._lock:
            self.state.update(kwargs)

    def snapshot(self):
        with self._lock:
            jobs = [dict(self._jobs[j]) for j in self._order]
            state = dict(self.state)
        for rec in jobs:
            enq, sta, fin = rec["enqueued_at"], rec["started_at"], rec["finished_at"]
            rec["wait_s"] = round(sta - enq, 3) if enq is not None and sta is not None else None
            rec["run_s"] = round(fin - sta, 3) if sta is not None and fin is not None else None
        jobs.sort(key=lambda r: (r["seq"] is None, r["seq"] or 0), reverse=True)
        return {"state": state, "jobs": jobs, "server_time": time.time()}


def replay(path, monitor, delay=0.0):
    """把 JSONL 事件按时间顺序喂进面板；delay 用于模拟实时到达。"""
    events = []
    with open(path, "r", encoding="utf-8") as stream:
        for line in stream:
            line = line.strip()
            if line:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
    events.sort(key=lambda e: float(e.get("timestamp") or 0))
    monitor.set_state(source="replay:" + os.path.basename(path), connected=True)
    for event in events:
        monitor.ingest(event)
        if delay:
            time.sleep(delay)
    monitor.set_state(last_error="replay finished")


class Hub:
    """SSE 订阅者集合：MQTT 消息到达时推给所有打开的面板页面。"""

    def __init__(self):
        self._subs = []
        self._lock = threading.Lock()

    def subscribe(self):
        q = queue.Queue(maxsize=16)
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def publish(self, payload):
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass  # 慢客户端直接丢帧，下一次快照会补上


def current_repo():
    """当前使用的仓库与分支，与提交时的取值顺序一致。"""
    root = os.environ.get("PRECHECK_STUDENT_ROOT") or None
    url, branch = None, None
    try:
        url, branch = precheck.read_repo(root)
    except Exception:
        pass
    if url and branch:
        return {"repo": url, "branch": branch, "source": "workspace"}
    url = os.environ.get("EVAL_REPO", "")
    branch = os.environ.get("EVAL_BRANCH", "main")
    if url:
        return {"repo": url, "branch": branch, "source": "env"}
    return {"repo": "", "branch": "", "source": "none"}


def _latest_output(runtime):
    """只带最近一次容器输出，避免每帧推几十 KB。"""
    with runtime._lock:
        if not runtime.result_output:
            return None
        job = max(runtime.result_output, key=lambda j: runtime.result_output[j]["ts"])
        return {"job_id": job, "logs": runtime.result_output[job]["logs"]}


def snapshot(monitor, runtime, initial=False):
    """SSE 帧的顶层结构：state / jobs / devices 各一层，前端直接读。

    initial=True 表示这是一次新连接的首帧：终端不渲染里面的历史事件。
    """
    current = monitor.snapshot()
    return {
        "state": current["state"],
        "jobs": current["jobs"],
        "devices": runtime.selector.snapshot(),
        "active_job": runtime.active_job,
        "health_details": dict(runtime.health_details),
        "stage_events": list(runtime.stage_events),
        "result_output": _latest_output(runtime),
        "initial": bool(initial),
    }


class Runtime:
    """面板运行时：挑战配置、会话身份、设备表、可发布的 MQTT 连接。"""

    def __init__(self, doc, caller, clock=None, log_dir=None):
        self.doc = doc
        self.caller = caller
        self.selector = DeviceTable(clock=clock)
        self._client = None
        self._lock = threading.Lock()
        self.hub = Hub()
        self._clock = clock or time.monotonic
        # 同一面板同时只允许一个未完成任务：提交即占位，收到终态才释放。
        self.active_job = None
        self.active_since = 0.0
        self.health_details = {}   # device -> 完整自检结果
        self.check_jobs = {}       # job_id -> device（等待回包）
        self.stage_events = []     # [{job_id, stage, message, ts}]（执行过程，最多 50 条）
        self.pending = set()       # 自己发起、等待结果的 job_id
        self.result_output = {}    # job_id -> {logs, ts}（容器 stdout/stderr，最多 5 条）
        self.log_dir = log_dir or DEFAULT_LOG_DIR
        try:
            os.makedirs(self.log_dir, mode=0o700, exist_ok=True)
        except OSError:
            self.log_dir = None

    def expect(self, job):
        with self._lock:
            self.pending.add(job)

    def accept(self, job, terminal=True):
        """只接受本会话发起的 job 的结果；终态消费后不再接受。"""
        if not job:
            return False
        with self._lock:
            if job not in self.pending:
                return False
            if terminal:
                self.pending.discard(job)
            return True

    def request_check(self, device):
        job = uuid.uuid4().hex
        with self._lock:
            self.check_jobs[job] = device
            self.pending.add(job)
        self.publish(
            "edu/device/" + device + "/cmd",
            {"job_id": job, "operation": "npu_check", "reply_to": self.caller},
        )
        return job

    def record_output(self, job, logs):
        """评测/编译容器内的输出，给终端展示。"""
        if not job or not logs:
            return
        with self._lock:
            full = str(logs)
            self.result_output[job] = {
                "logs": full[:65536],
                "ts": time.time(),
            }
            # 完整日志落盘，便于失败时排查（设备侧不保留）
            if self.log_dir:
                try:
                    path = os.path.join(self.log_dir, "result-%s.log" % job)
                    with open(path, "w", encoding="utf-8") as stream:
                        stream.write(full)
                    os.chmod(path, 0o600)
                except OSError:
                    pass
            while len(self.result_output) > 5:
                self.result_output.pop(next(iter(self.result_output)))

    def record_stage(self, event):
        """执行阶段（克隆/构建/运行），只给终端显示，不进任务表。"""
        job = event.get("job_id")
        if not job:
            return
        with self._lock:
            self.stage_events.append({
                "job_id": job,
                "stage": event.get("stage"),
                "message": str(event.get("message") or "")[:200],
                "ts": time.time(),
            })
            while len(self.stage_events) > 50:
                self.stage_events.pop(0)

    def store_health(self, event):
        with self._lock:
            device = self.check_jobs.pop(event.get("job_id"), None) or event.get(
                "device"
            )
            if device:
                self.health_details[device] = event.get("result") or {}

    def claim_submission(self, job_id, ttl):
        with self._lock:
            now = self._clock()
            if self.active_job and now - self.active_since < ttl:
                return False
            self.active_job = job_id
            self.active_since = now
            return True

    def release_submission(self, job_id=None):
        with self._lock:
            if job_id is None or self.active_job == job_id:
                self.active_job = None
                self.active_since = 0.0

    def attach(self, client):
        with self._lock:
            self._client = client

    def detach(self):
        with self._lock:
            self._client = None

    def publish(self, topic, payload, qos=1):
        with self._lock:
            client = self._client
        if client is None:
            raise RuntimeError("broker not connected")
        client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=qos)


def mqtt_loop(monitor, runtime, host, port, username, password, ca_file,
              tls_name=None):
    """paho 回调式订阅：连接、重连、收发都由库处理。"""
    status_topic = "edu/device/+/status"
    result_topic = "edu/task/" + runtime.caller + "/+/result"

    def on_connect(client, userdata, flags, reason, properties):
        if reason != 0:
            monitor.set_state(connected=False, last_error="connect: %s" % reason)
            return
        client.subscribe(status_topic, qos=1)
        client.subscribe(result_topic, qos=1)
        runtime.attach(client)
        monitor.set_state(connected=True, source="mqtt " + result_topic,
                          last_error="")

    def on_disconnect(client, userdata, flags, reason, properties):
        runtime.detach()
        monitor.set_state(connected=False, last_error="disconnected: %s" % reason)

    def on_message(client, userdata, msg):
        try:
            payload = json.loads(msg.payload)
        except ValueError:
            return
        if not isinstance(payload, dict):
            return
        if "queued" in payload and "device" in payload:
            runtime.selector.observe(payload)
            return
        terminal = bool(payload.get("terminal"))
        if not runtime.accept(payload.get("job_id"), terminal):
            # 不是本会话发起的任务（别的学生/别的实例），直接丢弃
            return
        if payload.get("stage") == "check":
            runtime.store_health(payload)
        elif payload.get("stage") == "test":
            if payload.get("terminal"):
                if payload.get("logs"):
                    runtime.record_output(
                        payload.get("job_id"), payload.get("logs"))
                monitor.ingest(payload)
                runtime.release_submission(payload.get("job_id"))
            else:
                runtime.record_stage(payload)
        elif payload.get("stage") in (
                "fetch", "compile", "sandbox", "run", "done", "test") and not payload.get(
                "terminal"):
            runtime.record_stage(payload)
        else:
            if payload.get("logs"):
                runtime.record_output(payload.get("job_id"), payload.get("logs"))
            monitor.ingest(payload)
            if payload.get("terminal"):
                runtime.release_submission(payload.get("job_id"))
        runtime.hub.publish(snapshot(monitor, runtime))

    while True:
        try:
            client = paho.Client(
                paho.CallbackAPIVersion.VERSION2, client_id=runtime.caller
            )
            client.username_pw_set(username, password)
            client.tls_set(ca_certs=ca_file)
            if tls_name:
                # 隧道场景：连 127.0.0.1 而证书 SAN 是真实地址，跳过主机名校验。
                client.tls_insecure_set(True)
            client.reconnect_delay_set(1, 15)
            client.on_connect = on_connect
            client.on_disconnect = on_disconnect
            client.on_message = on_message
            client.connect(host, port, 60)
            client.loop_forever()
        except Exception as exc:
            runtime.detach()
            monitor.set_state(connected=False,
                              last_error="%s: %s" % (type(exc).__name__, exc))
            time.sleep(3)


PAGE = open(os.path.join(HERE, "page.html"), encoding="utf-8").read()


class Handler(BaseHTTPRequestHandler):
    # SSE 需要 HTTP/1.1 的 keep-alive 语义；默认的 1.0 会让浏览器的
    # EventSource 把流当成一次普通响应然后关闭。
    protocol_version = "HTTP/1.1"
    monitor = None
    runtime = None

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif path == "/api/jobs":
            self._send(200, json.dumps(self.monitor.snapshot(), ensure_ascii=False),
                       "application/json; charset=utf-8")
        elif path == "/api/challenges":
            self._challenges()
        elif path == "/api/devices":
            self._send(200, json.dumps(self.runtime.selector.snapshot(),
                                       ensure_ascii=False),
                       "application/json; charset=utf-8")
        elif path in ("/app.js", "/static/app.js"):
            try:
                with open(os.path.join(HERE, "static", "app.js"), "rb") as stream:
                    body = stream.read()
            except OSError:
                self._send(404, b"not found", "text/plain")
                return
            self._send(200, body, "application/javascript; charset=utf-8")
        elif path == "/api/repo":
            self._json(200, current_repo())
        elif path == "/api/stream":
            self._stream()
        elif path == "/healthz":
            self._send(200, b"ok", "text/plain")
        else:
            self._send(404, b"not found", "text/plain")

    def _stream(self):
        hub = self.runtime.hub
        sub = hub.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            first = snapshot(self.monitor, self.runtime, initial=True)
            self.wfile.write(("data: %s\n\n" % json.dumps(first, ensure_ascii=False)).encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    payload = sub.get(timeout=10)
                except queue.Empty:
                    # 没有事件时也推一次快照：首帧丢失或长时间空闲时页面不会空白
                    payload = snapshot(self.monitor, self.runtime)
                    self.wfile.write(
                        ("data: %s\n\n" % json.dumps(payload, ensure_ascii=False))
                        .encode("utf-8"))
                else:
                    self.wfile.write(("data: %s\n\n" % json.dumps(payload, ensure_ascii=False)).encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            hub.unsubscribe(sub)

    def _audit_precheck(self, job_id, challenge_id, verdict):
        """真实原因只写审计日志：学生看不到哪个文件被改。"""
        log_dir = getattr(self.runtime, "log_dir", None) or HERE
        try:
            os.makedirs(log_dir, mode=0o700, exist_ok=True)
            path = os.path.join(log_dir, "precheck-audit.log")
            with open(path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps({
                    "job_id": job_id,
                    "challenge": challenge_id,
                    "student_root": verdict["student_root"],
                    "teacher_root": verdict["teacher_root"],
                    "fallback": verdict["fallback"],
                    "problems": verdict["problems"],
                }, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def _json(self, code, payload):
        self._send(code, json.dumps(payload, ensure_ascii=False),
                   "application/json; charset=utf-8")

    def _challenges(self):
        try:
            rows = submit.challenge_list(self.runtime.doc)
        except submit.SubmitError as exc:
            self._json(400, {"error": exc.code, "message": exc.message})
            return
        self._json(200, {"challenges": [
            {"id": cid, "title": title, "backend": backend}
            for cid, title, backend in rows
        ]})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/device-check":
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                device = json.loads(raw.decode("utf-8")).get("device", "")
            except ValueError:
                self._json(400, {"error": "BAD_REQUEST", "message": "invalid json"})
                return
            if not device:
                self._json(400, {"error": "BAD_REQUEST", "message": "device required"})
                return
            try:
                job = self.runtime.request_check(device)
            except Exception as exc:
                self._json(500, {"error": "INTERNAL", "message": str(exc)})
                return
            self._json(202, {"job_id": job, "device": device})
            return
        if path != "/api/submit":
            self._send(404, b"not found", "text/plain")
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            self._json(400, {"error": "SUBMIT_INVALID", "message": "invalid json"})
            return
        try:
            # 仓库与分支：请求体 > 学生工作区的 git > 环境变量
            repo_url = payload.get("repo")
            branch = payload.get("branch")
            if not repo_url or not branch:
                ws_url, ws_branch = precheck.read_repo(
                    os.environ.get("PRECHECK_STUDENT_ROOT") or None)
                repo_url = repo_url or ws_url or os.environ.get("EVAL_REPO", "")
                branch = branch or ws_branch or os.environ.get("EVAL_BRANCH", "main")
            request = submit.build_request(
                self.runtime.doc,
                payload.get("challenge"),
                repo_url,
                branch,
                self.runtime.caller,
            )
            # 先确认工作区已推送：否则设备 clone 到的是旧代码
            push = precheck.check_pushed(
                os.environ.get("PRECHECK_STUDENT_ROOT") or None)
            if not push["ok"]:
                self._json(409, {
                    "error": "NOT_PUSHED",
                    "message": "代码未提交到仓库，请先推送后再执行",
                })
                return
            # 提交前预检：评测脚本是否被改动。通过才进队列。
            workspace_repo, workspace_branch = precheck.read_repo(
                os.environ.get("PRECHECK_STUDENT_ROOT") or None)
            if push.get("commit") and (repo_url, branch) == (workspace_repo, workspace_branch):
                request["repo"]["commit"] = push["commit"]
            challenge_id = str(payload.get("challenge") or "").split("/")[-1]
            entry = self.runtime.doc.get("challenges", {}).get(challenge_id) or {}
            overlay = (entry.get("build") or {}).get("overlay") or []
            if overlay:
                verdict = precheck.check(overlay)
                if not verdict["ok"]:
                    self._audit_precheck(request["job_id"], challenge_id, verdict)
                    self._json(403, {
                        "error": "PRECHECK_FAILED",
                        "message": "提交未通过校验，请联系老师",
                    })
                    return
            self.runtime.expect(request["job_id"])
            ttl = request["queue_timeout"] + request["timeout"] + 60
            if not self.runtime.claim_submission(request["job_id"], ttl):
                self._json(409, {"error": "BUSY",
                                 "message": "上一个任务还没完成，请等待结果返回"})
                return
            try:
                device = self.runtime.selector.pick(request["backend"])
                if not device:
                    self.runtime.release_submission(request["job_id"])
                    online = [d for d in self.runtime.selector.snapshot()
                              if d["backend"] == request["backend"]]
                    if online:
                        message = "所有 %s 设备都在忙（每台最多 3 个未完成任务）" % (
                            request["backend"],)
                    else:
                        message = "当前没有在线的 %s 设备" % request["backend"]
                    self._json(503, {"error": "NO_DEVICE", "message": message})
                    return
                if os.environ.get("PANEL_DEBUG"):
                    print("submit job=%s op=%s teacher_len=%d test=%s" % (
                        request["job_id"], request.get("operation"),
                        len(request.get("teacher_script") or ""),
                        bool(request.get("test"))), flush=True)
                self.runtime.publish("edu/device/" + device + "/cmd", request, qos=1)
            except Exception:
                self.runtime.release_submission(request["job_id"])
                raise
            self._json(202, {"job_id": request["job_id"], "device": device,
                             "backend": request["backend"]})
        except submit.SubmitError as exc:
            self._json(400, {"error": exc.code, "message": exc.message})
        except Exception as exc:  # 发布失败等
            self._json(500, {"error": "INTERNAL", "message": str(exc)})


class Server(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    parser = argparse.ArgumentParser(description="评测队列只读监控面板")
    parser.add_argument("--port", type=int, default=int(os.environ.get("MONITOR_PORT", "8088")))
    parser.add_argument("--replay", help="回放 JSONL 审计事件（本地调试，不连 broker）")
    args = parser.parse_args()

    monitor = Monitor()
    Handler.monitor = monitor

    doc = {}
    # 关卡配置优先读老师目录（/data/shixunfiles），本地开发回退面板目录
    challenges_path = os.environ.get("CHALLENGES")
    if not challenges_path:
        teacher_root = os.environ.get("PRECHECK_TEACHER_ROOT", "/data/shixunfiles")
        candidate = os.path.join(teacher_root, "challenges.yaml")
        challenges_path = candidate if os.path.exists(candidate) else os.path.join(
            HERE, "challenges.yaml")
    if os.path.exists(challenges_path):
        doc = recipe.load(challenges_path)
    caller = submit.caller_id(os.environ.get("CALLER_FILE", os.path.join(HERE, "caller_id")))
    print("panel caller:", caller, "（结果主题按它隔离）", flush=True)
    runtime = Runtime(doc, caller)
    Handler.runtime = runtime

    replay_path = args.replay or os.environ.get("MONITOR_REPLAY")
    if replay_path:
        threading.Thread(target=replay, args=(replay_path, monitor), daemon=True).start()
    else:
        # CA 默认用面板目录下的 broker.crt（部署时放好即可，不必每次传环境变量）
        ca_file = (os.environ.get("BROKER_CA")
                   or os.path.join(HERE, "broker.crt"))
        if not ca_file or not os.path.exists(ca_file):
            # 兜底：没有证书时只提供 HTTP（页面/接口可验证），MQTT 跳过
            print("WARN: 找不到 broker.crt（%s），跳过 MQTT（仅 HTTP 模式）"
                  % ca_file,
                  flush=True)
            serve_http(args.port, replay_path)
            return
        threading.Thread(
            target=mqtt_loop,
            args=(
                monitor,
                runtime,
                os.environ.get("BROKER_HOST", "202.38.86.231"),
                int(os.environ.get("BROKER_PORT", "31884")),
                os.environ.get("BROKER_USER", "panel"),
                os.environ.get("BROKER_PASS", ""),
                ca_file,
                os.environ.get("BROKER_TLS_NAME") or None,
            ),
            daemon=True,
        ).start()

    serve_http(args.port, replay_path)


def serve_http(port, replay_path=None):
    server = Server(("0.0.0.0", port), Handler)
    print("monitor listening on 0.0.0.0:%d replay=%s"
          % (port, replay_path or "-"), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
