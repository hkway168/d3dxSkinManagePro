# -*- coding: utf-8 -*-
"""快捷键冲突检测: 后台扫描已加载 Mod 的切换键, 在选择列表中标记冲突的 Mod

加载 / 卸载 Mod 或刷新列表后自动在后台重新扫描 (ini 按修改时间缓存, 未变化的文件不会重复读取);
仅高风险和待确认的 Mod 在选择列表中显示 CONFLICT_MARK, 悬浮提示中列出对应按键与对方 Mod。
解析与冲突判定见 module.key_conflict, 详情窗口见 window.interface.tools.key_conflict。
"""

# std
import os
import time
import threading

# project
import core
from constant import *
from module import key_conflict as logic


LOG_NAME = "key-conflict"

# 选择列表中冲突 Mod 的名称前缀
CONFLICT_MARK = "⚠ "

_lock = threading.Lock()
_scan_lock = threading.Lock()
_pending = False
_cache = logic.IniCache()
_listeners: list = []

_state = {
    "user": None,
    "groups": [],
    "shas": set(),
    "scanned": 0,
    "time": 0.0,
}


def initial():
    """注册事件: Mod 加载状态变化后重新扫描, 注销后清空结果"""
    event = core.construct.event
    for name in (E.MOD_LOADED, E.MOD_UNLOADED, E.MODS_MANAGE_CACHE_REFRESHED):
        event.register(name, schedule_rescan)
    event.register(E.USER_LOGGED_OUT, clear)


def add_listener(callback) -> None:
    """扫描完成后在主线程中调用 callback()"""
    if callback not in _listeners: _listeners.append(callback)


def remove_listener(callback) -> None:
    if callback in _listeners: _listeners.remove(callback)


def clear(*_):
    with _lock:
        _state.update(user=None, groups=[], shas=set(), scanned=0, time=0.0)
    _cache.clear()


# -------------------------------------------------- 扫描

def schedule_rescan(*_) -> None:
    """请求重新扫描; 已有扫描在进行时合并为一次后续扫描 (可在任意线程调用, 会阻塞到扫描完成)"""
    global _pending
    with _lock: _pending = True

    while True:
        if not _scan_lock.acquire(blocking=False): return

        try:
            while True:
                with _lock:
                    if not _pending: break
                    _pending = False

                try: _scan_once()
                except Exception as e: core.log.error(f"快捷键冲突扫描失败 {e.__class__} {e}", LOG_NAME)

        finally:
            _scan_lock.release()

        # 释放锁的间隙中可能有新的请求未能获取到锁, 再检查一次
        with _lock:
            if not _pending: return


def rescan_async() -> None:
    threading.Thread(None, schedule_rescan, "key-conflict-scan", daemon=True).start()


def _scan_once() -> None:
    user = core.userenv.user_name
    if user is Ellipsis:
        clear()
        return

    work_mods = core.userenv.directory.work_mods
    entries, scanned = [], 0

    loaded = core.module.mods_manage.get_loaded_table()
    for SHA in loaded.values():
        path = os.path.join(work_mods, SHA)
        if not os.path.isdir(path): continue
        entries += logic.scan_mod_dir(path, SHA, _cache)
        scanned += 1

    groups = logic.find_conflicts(entries, {sha: name for name, sha in loaded.items()})
    shas = logic.conflict_shas(groups)

    with _lock:
        changed = shas != _state["shas"] or user != _state["user"]
        _state.update(user=user, groups=groups, shas=shas, scanned=scanned, time=time.time())

    if changed:
        core.log.info(f"快捷键重叠: {len(groups)} 组, 需检查 {len(shas)} 个 Mod", LOG_NAME)
        try: core.window.mainwindow.after(0, core.window.interface.mods_manage.update_choices_list)
        except Exception: ...

    for callback in list(_listeners):
        try: core.window.mainwindow.after(0, callback)
        except Exception: ...


# -------------------------------------------------- 查询

def _current_user_state() -> dict | None:
    with _lock:
        if _state["user"] is None or _state["user"] != core.userenv.user_name: return None
        return dict(_state)


def get_result() -> tuple[list, int, float]:
    """(冲突分组, 已扫描的 Mod 数, 扫描时间); 尚未扫描时返回 ([], 0, 0.0)"""
    state = _current_user_state()
    if state is None: return [], 0, 0.0
    return list(state["groups"]), state["scanned"], state["time"]


def is_conflict(SHA: str) -> bool:
    state = _current_user_state()
    return state is not None and SHA in state["shas"]


def mark(SHA: str) -> str:
    return CONFLICT_MARK if is_conflict(SHA) else ""


def describe(SHA: str) -> str:
    item = core.module.mods_index.get_item(SHA)
    if not isinstance(item, dict): return SHA
    return f"{item.get(K.INDEX.OBJECT, '?')} / {item.get(K.INDEX.NAME, SHA)}"


def hover_text(SHA: str) -> str:
    """悬浮提示中追加的冲突说明, 没有冲突时返回空字符串"""
    state = _current_user_state()
    if state is None or SHA not in state["shas"]: return ""

    lines = []
    for key, others in logic.conflicts_of(SHA, state["groups"]):
        lines.append(f"{key} 与 " + "、".join(describe(x) for x in others[:3]) + (" 等" if len(others) > 3 else ""))

    if not lines: return ""
    return "\n\n⚠ 快捷键可能冲突:\n" + "\n".join(lines[:8]) + ("\n……" if len(lines) > 8 else "")


__all__ = [
    "CONFLICT_MARK", "initial", "add_listener", "remove_listener", "clear",
    "schedule_rescan", "rescan_async", "get_result", "is_conflict", "mark", "describe", "hover_text",
]
