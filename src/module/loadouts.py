# -*- coding: utf-8 -*-
"""组合预设 (Loadouts)

按用户保存 "当前已加载 Mod 集合" 的命名快照, 之后可一键恢复。
数据保存在 home/<用户名>/loadouts.json:

    {
        "version": 1,
        "loadouts": [
            {
                "name": "日常",
                "created": 1767000000.0,
                "updated": 1767000000.0,
                "mods": [{"sha": "...", "object": "胡桃", "name": "礼服"}, ...]
            }
        ]
    }

mods 中的 object / name 只是保存时的快照, 用于 Mod 已被删除时仍能显示是什么;
应用时以索引中 SHA 当前所属的对象为准 (对象被重命名或 Mod 被改到其他对象后依然有效)。

本模块不依赖 core, 所有外部数据由调用方传入, 便于在测试中使用。
"""

# std
import os
import json
import time
from dataclasses import dataclass, field
from collections.abc import Callable

# local
from libs import atomic


FILE_VERSION = 1
NAME_MAX_LENGTH = 64


class LoadoutFileError (Exception):
    """预设文件无法解析, 异常信息可直接展示给用户

    文件损坏时不能当作空列表覆盖保存, 否则会丢失用户的全部预设
    """


@dataclass
class Plan (object):
    """应用预设的执行计划"""
    to_load: list[str] = field(default_factory=list)      # 需要加载的 SHA
    to_unload: list[str] = field(default_factory=list)    # 需要卸载的对象
    unchanged: list[str] = field(default_factory=list)    # 已处于加载状态的 SHA
    missing: list[dict] = field(default_factory=list)     # 已不存在 (索引中没有或本地没有原始文件) 的条目
    duplicated: list[dict] = field(default_factory=list)  # 与预设中其他 Mod 属于同一对象而被跳过的条目

    def is_noop(self) -> bool:
        return not self.to_load and not self.to_unload


# -------------------------------------------------- 名称

def check_name(name: str, loadouts: list[dict], exclude: str | None = None) -> str | None:
    """检查预设名称, 合法返回 None, 否则返回错误信息

    exclude: 重命名时排除的原名称 (允许仅修改大小写)
    """
    if not isinstance(name, str) or not name.strip(): return "预设名称不能为空"
    if name != name.strip(): return "预设名称首尾不能有空格"
    if len(name) > NAME_MAX_LENGTH: return f"预设名称不能超过 {NAME_MAX_LENGTH} 个字符"
    if any(not char.isprintable() for char in name): return "预设名称不能包含控制字符"

    for loadout in loadouts:
        other = loadout["name"]
        if exclude is not None and other == exclude: continue
        if other.casefold() == name.casefold(): return f"预设 \"{other}\" 已存在"

    return None


def suggest_name(loadouts: list[dict], prefix: str = "预设") -> str:
    """生成一个未被占用的默认名称, 例如 "预设 3" """
    used = {x["name"].casefold() for x in loadouts}
    index = len(loadouts) + 1
    while f"{prefix} {index}".casefold() in used: index += 1
    return f"{prefix} {index}"


def find(loadouts: list[dict], name: str) -> dict | None:
    for loadout in loadouts:
        if loadout["name"] == name: return loadout
    return None


# -------------------------------------------------- 读写

def _normalize_entry(data) -> dict | None:
    if not isinstance(data, dict): return None
    sha = data.get("sha")
    if not isinstance(sha, str) or not sha: return None
    object_ = data.get("object")
    name = data.get("name")
    return {
        "sha": sha,
        "object": object_ if isinstance(object_, str) else "",
        "name": name if isinstance(name, str) else "",
    }


def _normalize_loadout(data) -> dict | None:
    if not isinstance(data, dict): return None
    name = data.get("name")
    if not isinstance(name, str) or not name.strip(): return None

    mods, seen = [], set()
    for item in data.get("mods", []) if isinstance(data.get("mods"), list) else []:
        entry = _normalize_entry(item)
        if entry is None or entry["sha"] in seen: continue
        seen.add(entry["sha"])
        mods.append(entry)

    def _time(key):
        value = data.get(key)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0

    return {"name": name, "created": _time("created"), "updated": _time("updated"), "mods": mods}


def normalize(data) -> list[dict]:
    """校验并规范化文件内容, 丢弃无效条目; 同名预设只保留第一个"""
    if not isinstance(data, dict) or not isinstance(data.get("loadouts"), list):
        raise LoadoutFileError("文件结构错误: 缺少 loadouts 列表")

    result, names = [], set()
    for item in data["loadouts"]:
        loadout = _normalize_loadout(item)
        if loadout is None or loadout["name"].casefold() in names: continue
        names.add(loadout["name"].casefold())
        result.append(loadout)

    return result


def read(path: str) -> list[dict]:
    """读取预设列表; 文件不存在返回空列表, 文件损坏抛出 LoadoutFileError"""
    if not os.path.isfile(path): return []

    try:
        with open(path, "r", encoding="utf-8") as file_object:
            data = json.load(file_object)

    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise LoadoutFileError(f"无法读取预设文件 {path}\n{e.__class__.__name__}: {e}") from e

    return normalize(data)


def write(path: str, loadouts: list[dict]) -> None:
    atomic.write_json(path, {"version": FILE_VERSION, "loadouts": loadouts}, ensure_ascii=False, indent=4)


# -------------------------------------------------- 编辑 (原地修改列表)

def make_entries(loaded: dict[str, str], describe: Callable[[str], dict | None]) -> list[dict]:
    """根据已加载表 {对象: SHA} 生成预设条目, 按对象名称排序

    describe(SHA) 返回索引项 (含 object / name), 取不到时使用已加载表中的对象名称
    """
    entries = []
    for object_, sha in sorted(loaded.items(), key=lambda x: x[0]):
        item = describe(sha) or {}
        entries.append({
            "sha": sha,
            "object": str(item.get("object") or object_),
            "name": str(item.get("name") or ""),
        })
    return entries


def create(loadouts: list[dict], name: str, entries: list[dict], now: float | None = None) -> dict:
    error = check_name(name, loadouts)
    if error is not None: raise ValueError(error)

    now = time.time() if now is None else now
    loadout = {"name": name, "created": now, "updated": now, "mods": [dict(x) for x in entries]}
    loadouts.append(loadout)
    return loadout


def overwrite(loadouts: list[dict], name: str, entries: list[dict], now: float | None = None) -> dict:
    loadout = find(loadouts, name)
    if loadout is None: raise KeyError(name)
    loadout["mods"] = [dict(x) for x in entries]
    loadout["updated"] = time.time() if now is None else now
    return loadout


def rename(loadouts: list[dict], old: str, new: str) -> dict:
    loadout = find(loadouts, old)
    if loadout is None: raise KeyError(old)
    error = check_name(new, loadouts, exclude=old)
    if error is not None: raise ValueError(error)
    loadout["name"] = new
    return loadout


def remove(loadouts: list[dict], name: str) -> bool:
    loadout = find(loadouts, name)
    if loadout is None: return False
    loadouts.remove(loadout)
    return True


def move(loadouts: list[dict], name: str, offset: int) -> bool:
    """在列表中上移 (offset < 0) 或下移, 返回是否有变化"""
    loadout = find(loadouts, name)
    if loadout is None: return False
    index = loadouts.index(loadout)
    target = max(0, min(len(loadouts) - 1, index + offset))
    if target == index: return False
    loadouts.insert(target, loadouts.pop(index))
    return True


def migrate_sha(loadouts: list[dict], old_sha: str, new_sha: str) -> bool:
    """Mod 的 SHA 发生变化 (应用到原始文件) 时更新所有预设, 返回是否有改动"""
    changed = False
    for loadout in loadouts:
        shas = {x["sha"] for x in loadout["mods"]}
        for entry in loadout["mods"]:
            if entry["sha"] != old_sha: continue
            changed = True
            if new_sha in shas: entry["sha"] = None  # 新 SHA 已在该预设中, 删除旧条目
            else: entry["sha"] = new_sha
        loadout["mods"] = [x for x in loadout["mods"] if x["sha"]]
    return changed


# -------------------------------------------------- 应用

def plan_apply(loadout: dict, loaded: dict[str, str], resolve: Callable[[str], str | None],
               replace: bool = True) -> Plan:
    """计算应用预设需要执行的操作

    loaded:  当前已加载表 {对象: SHA}
    resolve: 返回 SHA 当前所属的对象, Mod 已不存在 (无索引或无原始文件) 时返回 None
    replace: True 时卸载预设之外的已加载 Mod, 使已加载集合与预设完全一致;
             False 时只加载预设中的 Mod, 保留其余已加载的 Mod
    """
    plan = Plan()
    target: dict[str, str] = {}

    for entry in loadout.get("mods", []):
        object_ = resolve(entry["sha"])
        if object_ is None:
            plan.missing.append(entry)
            continue

        # 预设中的多个 Mod 现在属于同一对象 (例如修改过 Mod 的作用对象), 同一对象只能加载一个
        if object_ in target:
            plan.duplicated.append(entry)
            continue

        target[object_] = entry["sha"]

    for object_, sha in target.items():
        if loaded.get(object_) == sha: plan.unchanged.append(sha)
        else: plan.to_load.append(sha)

    if replace:
        plan.to_unload = [x for x in loaded if x not in target]

    return plan


def entry_state(entry: dict, loaded: dict[str, str], resolve: Callable[[str], str | None]) -> str:
    """单个条目当前的状态: loaded 已加载 / pending 待加载 / missing 已不存在"""
    object_ = resolve(entry["sha"])
    if object_ is None: return "missing"
    return "loaded" if loaded.get(object_) == entry["sha"] else "pending"


__all__ = [
    "LoadoutFileError", "Plan",
    "check_name", "suggest_name", "find",
    "normalize", "read", "write",
    "make_entries", "create", "overwrite", "rename", "remove", "move", "migrate_sha",
    "plan_apply", "entry_state",
]
