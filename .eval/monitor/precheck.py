"""提交前预检：比对评测脚本是否被学生改动。

真实环境读两处：
  /data/workspace/myshixun   学生工作区
  /data/shixunfiles          老师上传的评测文件（平台固有目录）

两者任一不存在时退回后端同级的兜底目录，便于本地联调：
  eval-monitor/_testdata/workspace
  eval-monitor/_testdata/shixunfiles

只比对配置里 overlay 列出的文件；学生自己新增的文件不检查。
失败原因只写审计日志，不返回给学生（避免反推规则）。
"""

import hashlib
import os
import subprocess
import json
from urllib.parse import urlsplit, urlunsplit

HERE = os.path.dirname(os.path.abspath(__file__))
FALLBACK = os.path.join(HERE, "_testdata")

DEFAULT_STUDENT_ROOT = "/data/workspace/myshixun"
DEFAULT_TEACHER_ROOT = "/data/shixunfiles"


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def resolve_roots(student_root=None, teacher_root=None):
    """返回实际使用的 (student, teacher)，缺失时退回兜底目录。"""
    student = (student_root or os.environ.get("PRECHECK_STUDENT_ROOT")
               or DEFAULT_STUDENT_ROOT)
    teacher = (teacher_root or os.environ.get("PRECHECK_TEACHER_ROOT")
               or DEFAULT_TEACHER_ROOT)
    used_fallback = False
    if not os.path.isdir(student):
        student = os.path.join(FALLBACK, "workspace")
        used_fallback = True
    if not os.path.isdir(teacher):
        teacher = os.path.join(FALLBACK, "shixunfiles")
        used_fallback = True
    return student, teacher, used_fallback


def _git(args, cwd, timeout=20):
    try:
        proc = subprocess.run(
            ["git"] + args, cwd=cwd, timeout=timeout,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace")
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def read_repo(student_root=None, timeout=10):
    """从工作区 git 读 (origin url, 当前分支)；读不到返回 (None, None)。

    这样每个学生自动用自己的仓库，不依赖面板侧固定配置。
    """
    root = student_root or resolve_roots()[0]
    if not os.path.isdir(root) or not os.path.isdir(os.path.join(root, ".git")):
        return None, None
    code, url, _err = _git(["remote", "get-url", "origin"], root, timeout)
    if code != 0 or not url:
        return None, None
    code, branch, _err = _git(["rev-parse", "--abbrev-ref", "HEAD"], root, timeout)
    if code != 0 or not branch or branch == "HEAD":
        return None, None
    parts = urlsplit(url.strip())
    if parts.scheme in ("http", "https"):
        host = parts.hostname or ""
        if parts.port:
            host += ":" + str(parts.port)
        # Admin-supplied mapping only; never send workspace Git credentials.
        mapping = json.loads(os.environ.get("EVAL_GIT_HOST_MAP", "{}"))
        host = mapping.get(host, host)
        url = urlunsplit((parts.scheme, host, parts.path, "", ""))
    return url.strip(), branch.strip()


def check_pushed(student_root=None, branch=None, timeout=20):
    """确认工作区已推送：没有未提交改动，且 HEAD 已在远端分支上。

    返回 {"ok": bool, "reason": str, "skipped": str|None}
    reason ∈ dirty / not-pushed / no-branch / git-error
    """
    root = student_root or resolve_roots()[0]
    if not os.path.isdir(root):
        return {"ok": True, "skipped": "no-workspace"}
    if not os.path.isdir(os.path.join(root, ".git")):
        return {"ok": True, "skipped": "not-a-repo"}

    code, out, err = _git(["status", "--porcelain"], root)
    if code != 0:
        return {"ok": False, "reason": "git-error", "detail": err[:200]}
    if out:
        return {"ok": False, "reason": "dirty", "detail": out.splitlines()[:5]}

    code, head, err = _git(["rev-parse", "HEAD"], root)
    if code != 0 or not head:
        return {"ok": False, "reason": "git-error", "detail": err[:200]}

    if not branch:
        code, branch, err = _git(["rev-parse", "--abbrev-ref", "HEAD"], root)
        if code != 0 or not branch or branch == "HEAD":
            return {"ok": False, "reason": "no-branch"}
    code, remote, err = _git(
        ["ls-remote", "origin", "refs/heads/" + branch], root, timeout=timeout)
    if code != 0:
        return {"ok": False, "reason": "git-error",
                "detail": (err or "ls-remote failed")[:200]}
    if not remote:
        return {"ok": False, "reason": "not-pushed", "detail": "远端没有分支 " + branch}
    remote_sha = remote.split()[0]
    if remote_sha != head:
        return {"ok": False, "reason": "not-pushed",
                "detail": "本地 %s 远端 %s" % (head[:8], remote_sha[:8])}
    return {"ok": True, "reason": "pushed", "detail": head[:8], "commit": head}


def check(overlay, student_root=None, teacher_root=None):
    """按 overlay 映射逐项比对。

    overlay: [{"source": "...", "target": "..."}]
    返回 {"ok", "problems", "student_root", "teacher_root", "fallback"}
    problems 每项 {"path", "reason"}，reason ∈ missing/modified/error
    """
    student, teacher, fallback = resolve_roots(student_root, teacher_root)
    problems = []
    for item in overlay or []:
        source = os.path.join(teacher, item["source"])
        target = os.path.join(student, item["target"])
        if os.path.isdir(source):
            _compare_tree(source, target, problems)
        elif os.path.isfile(source):
            _compare_file(source, target, problems)
        else:
            problems.append({"path": item["source"], "reason": "missing"})
    return {
        "ok": not problems,
        "problems": problems,
        "student_root": student,
        "teacher_root": teacher,
        "fallback": fallback,
    }


def _compare_file(source, target, problems):
    if not os.path.isfile(target):
        problems.append({"path": os.path.basename(target), "reason": "missing"})
        return
    try:
        if _sha256(source) != _sha256(target):
            problems.append(
                {"path": os.path.basename(target), "reason": "modified"})
    except OSError:
        problems.append({"path": os.path.basename(target), "reason": "error"})


def _compare_tree(source, target, problems):
    """只检查老师侧存在的文件；学生多出来的文件不比较。"""
    for root, _dirs, files in os.walk(source):
        for name in files:
            src = os.path.join(root, name)
            rel = os.path.relpath(src, source)
            dst = os.path.join(target, rel)
            if not os.path.isfile(dst):
                problems.append({"path": os.path.join(
                    os.path.basename(target), rel), "reason": "missing"})
                continue
            try:
                if _sha256(src) != _sha256(dst):
                    problems.append({"path": os.path.join(
                        os.path.basename(target), rel), "reason": "modified"})
            except OSError:
                problems.append({"path": os.path.join(
                    os.path.basename(target), rel), "reason": "error"})
