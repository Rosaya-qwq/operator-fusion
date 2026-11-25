"""关卡配置校验（面板侧）。

结构（单实验，无实训标识层）：
    challenges:
      1:
        title: 香橙派 310B1
        backend: orange
        script: run1.sh
        timeout: 120
        queue_timeout: 180

每个值都走白名单：backend 只能选内置设备类型，script 只能是
/data/shixunfiles 下的相对路径，绝不能是命令。
"""

import os

import yaml

BACKENDS = ("orange", "310p")
DEFAULT_TIMEOUT = 120
DEFAULT_QUEUE_TIMEOUT = 180
CHALLENGE_KEYS = ("title", "backend", "script", "timeout", "queue_timeout")


class RecipeError(Exception):
    """Configuration problem with a message meant for the teacher."""


def load(path):
    try:
        with open(path, "r", encoding="utf-8") as stream:
            doc = yaml.safe_load(stream)
    except OSError as exc:
        raise RecipeError("无法读取配置文件: %s" % exc)
    except yaml.YAMLError as exc:
        raise RecipeError("无法解析 YAML: %s" % exc)
    return validate(doc)


def validate(doc):
    if not isinstance(doc, dict) or not doc:
        raise RecipeError("配置文件必须是非空映射")
    challenges = doc.get("challenges")
    if not isinstance(challenges, dict) or not challenges:
        raise RecipeError("缺少 challenges（关卡映射）")
    parsed = {}
    for key, raw in challenges.items():
        parsed[str(key)] = _parse_challenge(str(key), raw)
    return {"challenges": parsed}


def _parse_challenge(cid, raw):
    where = "关卡 %s" % cid
    if not isinstance(raw, dict):
        raise RecipeError("%s: 必须是映射" % where)
    unknown = sorted(set(raw) - set(CHALLENGE_KEYS))
    if unknown:
        raise RecipeError("%s: 未知字段 %s" % (where, unknown))
    backend = raw.get("backend")
    if backend not in BACKENDS:
        raise RecipeError("%s: backend 必须是 %s（当前 %r）"
                          % (where, " / ".join(BACKENDS), backend))
    script = raw.get("script")
    if not isinstance(script, str) or not script:
        raise RecipeError("%s: 缺少 script（老师脚本）" % where)
    if os.path.isabs(script) or ".." in script.split("/"):
        raise RecipeError("%s: script 必须是 /data/shixunfiles 下的相对路径" % where)
    return {
        "title": str(raw.get("title", cid)),
        "backend": backend,
        "script": script,
        "timeout": _bounded(where, "timeout", raw.get("timeout"),
                            DEFAULT_TIMEOUT, 2, 300),
        "queue_timeout": _bounded(where, "queue_timeout",
                                  raw.get("queue_timeout"),
                                  DEFAULT_QUEUE_TIMEOUT, 1, 600),
    }


def _bounded(where, field, value, default, low, high):
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RecipeError("%s: %s 必须是数字" % (where, field))
    if not low <= value <= high:
        raise RecipeError("%s: %s 必须在 %s..%s 之间" % (where, field, low, high))
    return int(value)


def challenge_list(doc):
    """面板下拉用：[(id, title, backend)]，按数字/字典序排。"""
    items = doc.get("challenges", {})
    def key(item):
        cid = item[0]
        return (0, int(cid)) if cid.isdigit() else (1, cid)
    return [(cid, parsed["title"], parsed["backend"])
            for cid, parsed in sorted(items.items(), key=key)]


def challenge(doc, challenge_id):
    """取单个关卡配置；不存在返回 None。"""
    return doc.get("challenges", {}).get(str(challenge_id))
