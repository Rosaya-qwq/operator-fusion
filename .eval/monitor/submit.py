"""面板侧提交构造：挑战配置 + 仓库信息 → 设备可执行的 protocol 4 请求。

与 server.py 分开，便于单测（不需要 broker）。
"""

import os
import re
import uuid

import generate_data
import recipe


class SubmitError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


CALLER_PATTERN = re.compile(r"^submit-[0-9a-f]{16}$")


def caller_id(path):
    """会话身份：结果按它投递，必须唯一且持久化。

    优先级：PANEL_CALLER_ID（平台注入）> 持久文件 > 新生成。
    文件内容不合法（被改写/损坏）时重新生成——它直接拼进 MQTT 主题，
    不能信任任意字符串。
    """
    explicit = (os.environ.get("PANEL_CALLER_ID") or "").strip()
    if explicit:
        if not CALLER_PATTERN.match(explicit):
            raise ValueError("PANEL_CALLER_ID 格式非法：需要 submit-<16位十六进制>")
        return explicit
    try:
        with open(path, "r", encoding="utf-8") as stream:
            value = stream.read().strip()
    except OSError:
        value = ""
    if CALLER_PATTERN.match(value):
        return value
    value = "submit-" + uuid.uuid4().hex[:16]
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(value)
    os.chmod(path, 0o600)
    return value


def load_teacher_script(name, root=None):
    """读老师维护的执行脚本（平台 /data/shixunfiles 下的文件）。读不到返回 None。"""
    if not name:
        return None
    base = root or os.environ.get("PRECHECK_TEACHER_ROOT", "/data/shixunfiles")
    path = os.path.join(base, name)
    real = os.path.realpath(path)
    if not real.startswith(os.path.realpath(base) + os.sep):
        return None
    try:
        with open(real, "r", encoding="utf-8") as stream:
            data = stream.read()
    except OSError:
        return None
    return data[:65536]


def build_request(doc, challenge, repo_url, branch, caller, job_id=None):
    """构造教师脚本或学生仓库脚本的执行请求。

    teacher 模式注入教师目录中的副本；repo 模式不注入任何脚本文本，
    设备 clone 指定提交后直接在沙箱内执行仓库中的相对路径。
    Raises SubmitError with a stable code on any configuration problem.
    """
    try:
        item = recipe.challenge(doc, challenge)
    except recipe.RecipeError as exc:
        raise SubmitError("SUBMIT_INVALID", str(exc))
    if not item:
        raise SubmitError("SUBMIT_INVALID", "关卡不存在: %s" % challenge)
    if not repo_url:
        raise SubmitError("SUBMIT_INVALID", "repository url is not configured")
    if not branch:
        raise SubmitError("SUBMIT_INVALID", "branch is not configured")

    script = item["script"]
    script_source = item.get("script_source", "teacher")
    request = {
        "job_id": job_id or uuid.uuid4().hex,
        "operation": "test",
        "protocol": 4,
        "backend": item["backend"],
        "reply_to": caller,
        "challenge": str(challenge),
        "repo": {"url": repo_url, "branch": branch},
        "test": {
            "script": script,
            "script_source": script_source,
            "steps": [{"tool": "bash", "args": [script]}],
            "timeout": item["timeout"],
        },
        "timeout": item["timeout"],
        "queue_timeout": item["queue_timeout"],
    }
    if script_source == "repo":
        # Never load or overlay a same-named teacher file in repository mode.
        # REQUIRE_TEACHER_SCRIPT continues to protect teacher-mode challenges.
        return request
    teacher = load_teacher_script(script)
    if (teacher is None or not teacher.strip()) and os.environ.get("REQUIRE_TEACHER_SCRIPT") == "1":
        raise SubmitError("SUBMIT_INVALID", "教师评测脚本不存在，请联系管理员")
    if teacher is not None:
        request["teacher_script"] = teacher
    return request


def challenge_list(doc):
    try:
        return recipe.challenge_list(doc)
    except recipe.RecipeError as exc:
        raise SubmitError("SUBMIT_INVALID", str(exc))
