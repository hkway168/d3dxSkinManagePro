# -*- coding: utf-8 -*-
"""组合预设: 读取 / 保存当前用户的预设, 快照当前已加载 Mod, 应用预设

数据结构与纯逻辑见 module.loadouts, 管理窗口见 window.interface.tools.loadouts。
"""

# std
import os
import threading

# project
import core
from constant import *
from module import loadouts as logic


LOG_NAME = "loadouts"

# 应用预设涉及解压, 放在后台执行; 同一时间只允许一个应用任务
_apply_lock = threading.Lock()
_file_lock = threading.RLock()

# 应用完成后的回调 (管理窗口刷新用), 在主线程中调用
_listeners: list = []


def _path() -> str | None:
    try: path = core.userenv.file.loadouts
    except Exception: return None
    return path if isinstance(path, str) else None


def is_ready() -> bool:
    return core.userenv.user_name is not Ellipsis and _path() is not None


def read() -> list[dict]:
    """读取当前用户的预设列表, 文件损坏时抛出 logic.LoadoutFileError"""
    path = _path()
    if path is None: return []
    with _file_lock:
        return logic.read(path)


def write(loadouts: list[dict]) -> None:
    path = _path()
    if path is None: raise RuntimeError("未登录用户环境")
    with _file_lock:
        logic.write(path, loadouts)


def edit(action) -> object:
    """读取 -> action(loadouts) -> 保存, 返回 action 的返回值; 文件损坏时不保存并抛出异常"""
    with _file_lock:
        loadouts = read()
        result = action(loadouts)
        write(loadouts)
        return result


def names() -> list[str]:
    try: return [x["name"] for x in read()]
    except Exception: return []


# -------------------------------------------------- 状态

def resolve(SHA: str) -> str | None:
    """SHA 当前所属的对象; Mod 已不存在 (无索引或本地无原始文件) 时返回 None"""
    item = core.module.mods_index.get_item(SHA)
    if not isinstance(item, dict): return None
    if not core.module.mods_manage.is_local_sha(SHA): return None
    object_ = item.get(K.INDEX.OBJECT)
    return object_ if isinstance(object_, str) and object_ else None


def loaded_table() -> dict[str, str]:
    return core.module.mods_manage.get_loaded_table()


def snapshot_entries() -> list[dict]:
    """当前已加载 Mod 的预设条目"""
    return logic.make_entries(loaded_table(), core.module.mods_index.get_item)


def describe_entry(entry: dict) -> tuple[str, str]:
    """条目的 (对象, 名称), 优先使用索引中的最新信息"""
    item = core.module.mods_index.get_item(entry["sha"])
    if isinstance(item, dict):
        return str(item.get(K.INDEX.OBJECT) or entry["object"]), str(item.get(K.INDEX.NAME) or entry["name"])
    return entry["object"], entry["name"]


def migrate_sha(old_SHA: str, new_SHA: str) -> None:
    """Mod 的 SHA 改变 (应用到原始文件) 时同步更新预设"""
    if not is_ready(): return
    try:
        with _file_lock:
            loadouts = read()
            if logic.migrate_sha(loadouts, old_SHA, new_SHA): write(loadouts)

    except Exception as e:
        core.log.error(f"更新组合预设中的 SHA 失败 {old_SHA} -> {new_SHA} {e.__class__} {e}", LOG_NAME)


# -------------------------------------------------- 应用

def add_listener(callback) -> None:
    if callback not in _listeners: _listeners.append(callback)


def remove_listener(callback) -> None:
    if callback in _listeners: _listeners.remove(callback)


def _notify_listeners(message: str) -> None:
    for callback in list(_listeners):
        try: core.window.mainwindow.after(0, callback, message)
        except Exception as e: core.log.error(f"组合预设回调失败 {e.__class__} {e}", LOG_NAME)


def is_applying() -> bool:
    return _apply_lock.locked()


def summary_text(plan: logic.Plan) -> str:
    lines = []
    if plan.to_load: lines.append(f"加载 {len(plan.to_load)} 个 Mod")
    if plan.to_unload: lines.append(f"卸载 {len(plan.to_unload)} 个预设之外的 Mod")
    if plan.unchanged: lines.append(f"{len(plan.unchanged)} 个 Mod 已处于加载状态")
    if plan.missing: lines.append(f"{len(plan.missing)} 个 Mod 已不存在, 将跳过")
    if plan.duplicated: lines.append(f"{len(plan.duplicated)} 个 Mod 与预设中的其他 Mod 属于同一对象, 将跳过")
    return "\n".join(lines)


def apply(name: str, replace: bool = True, confirm: bool = True, parent=None) -> bool:
    """应用预设 (在主线程中调用), 已开始执行返回 True"""
    title = "应用组合预设"
    options = {} if parent is None else {"parent": parent}

    if is_applying():
        core.window.messagebox.showwarning(title=title, message="上一个预设仍在应用中, 请稍候", **options)
        return False

    try:
        loadout = logic.find(read(), name)
    except Exception as e:
        core.window.messagebox.showerror(title=title, message=f"读取组合预设失败\n{e}", **options)
        return False

    if loadout is None:
        core.window.messagebox.showerror(title=title, message=f"预设 \"{name}\" 不存在", **options)
        return False

    plan = logic.plan_apply(loadout, loaded_table(), resolve, replace)
    if plan.is_noop():
        message = f"当前已加载的 Mod 与预设 \"{name}\" 一致, 无需应用"
        if plan.missing or plan.duplicated: message += "\n\n" + summary_text(plan)
        core.window.messagebox.showinfo(title=title, message=message, **options)
        return False

    if confirm:
        message = f"应用预设 \"{name}\":\n\n{summary_text(plan)}\n\n是否继续?"
        if not core.window.messagebox.askyesno(title=title, message=message, **options): return False

    if not _apply_lock.acquire(blocking=False): return False

    try:
        core.construct.taskpool.newtask(_task_apply, (name, plan))

    except Exception:
        _apply_lock.release()
        raise

    try: core.window.status.set_status(f"正在应用组合预设 \"{name}\"...")
    except Exception: ...
    return True


def _task_apply(name: str, plan: logic.Plan) -> None:
    loaded, failed = 0, []
    unloaded = 0
    mods_manage = core.module.mods_manage
    work_mods = core.userenv.directory.work_mods

    try:
        try:
            # 批量卸载始终保留解压缓存, 只发出一次 MOD_UNLOADED
            if plan.to_unload: unloaded = mods_manage.unload_objects(plan.to_unload)

            for SHA in plan.to_load:
                try:
                    mods_manage.load(SHA, _notify=False)
                    # 解压失败时 load 不会抛出异常, 以工作目录中是否出现该 Mod 为准
                    if not os.path.isdir(os.path.join(work_mods, SHA)):
                        raise RuntimeError("工作目录中未找到解压结果")
                    loaded += 1

                except Exception as e:
                    failed.append(SHA)
                    core.log.error(f"应用组合预设 \"{name}\" 时加载 Mod 失败 {SHA} {e.__class__} {e}", LOG_NAME)

        finally:
            if plan.to_load: core.construct.event.set_event(E.MOD_LOADED)

    except Exception as e:
        core.log.error(f"应用组合预设 \"{name}\" 失败 {e.__class__} {e}", LOG_NAME)
        failed.append(f"{e.__class__.__name__}: {e}")

    finally:
        _apply_lock.release()

    message = f"已应用组合预设 \"{name}\": 加载 {loaded} 个"
    if unloaded: message += f", 卸载 {unloaded} 个"
    if failed: message += f", {len(failed)} 个失败"
    message += ", 请在游戏中按 F10 重新加载"
    core.log.info(message, LOG_NAME)

    # 当前位于后台线程, 界面操作统一投递回主线程
    try: core.window.mainwindow.after(0, core.window.status.set_status, message, 2 if failed else 0)
    except Exception: ...

    _notify_listeners(message)

    if failed:
        core.window.messagebox.showwarning(
            title="应用组合预设",
            message=f"{len(failed)} 个 Mod 加载失败 (可能被游戏占用或解压失败), 详情请查看日志。")


# -------------------------------------------------- 右键菜单

def add_to_menu(menu, separator: bool = True) -> None:
    """向 PopupMenu 追加 "组合预设" 子菜单"""
    from window.interface.tools import loadouts as loadouts_window

    if separator: menu.add_separator()
    ready = is_ready()

    items = []
    lst = names() if ready else []
    busy = is_applying()
    for name in lst:
        items.append((f"应用: {name}", lambda n=name: apply(n), not busy))

    if not lst: items.append(("（暂无预设）", None, False))
    items.append((None, None, False))
    items.append(("保存当前加载为预设…", lambda: loadouts_window.open_window(new=True), ready))
    items.append(("管理组合预设…", loadouts_window.open_window, ready))

    menu.add_cascade("组合预设", items, enabled=ready)


__all__ = [
    "is_ready", "read", "write", "edit", "names",
    "resolve", "loaded_table", "snapshot_entries", "describe_entry", "migrate_sha",
    "add_listener", "remove_listener", "is_applying", "summary_text", "apply",
    "add_to_menu",
]
