# -*- coding: utf-8 -*-
"""组合预设管理窗口

左侧为预设列表, 右侧为选中预设包含的 Mod 及其当前状态;
可将当前已加载的 Mod 保存为新预设 / 覆盖已有预设, 重命名、排序、删除与应用预设。
数据读写与应用逻辑见 additional.loadouts 与 module.loadouts。
"""

# std
import time
import threading

# site
import ttkbootstrap

# local
import core
from constant import *
from module import loadouts as logic
from window import dialogs
from window import dpi
from window.interface.tools.cache_cleanup import muted_foreground


STYLE = "Tool.Treeview"

STATE_TEXT = {"loaded": "已加载", "pending": "待加载", "missing": "已不存在"}


class containe ():
    action = threading.Lock()
    instance = None


def configure_style() -> str:
    """工具窗口列表只显示单行文字, 使用独立样式覆盖主界面 Treeview 的双行行高"""
    try: core.window.style.configure(STYLE, rowheight=dpi.line_height() + dpi.scale(10))
    except Exception: ...
    return STYLE


def state_colors() -> dict[str, str]:
    from window.interface.mods_manage import COLOR_STATE_DARK, COLOR_STATE_LIGHT, TAG_LOADED, TAG_CACHED
    try: light = core.window.style.theme.mode == "light"
    except Exception: light = False
    table = COLOR_STATE_LIGHT if light else COLOR_STATE_DARK
    return {"loaded": table[TAG_LOADED], "pending": table[TAG_CACHED], "missing": muted_foreground()}


def _time_text(value: float) -> str:
    if not value: return "-"
    try: return time.strftime("%Y-%m-%d %H:%M", time.localtime(value))
    except Exception: return "-"


class LoadoutsWindow (object):
    def __init__(self, new: bool = False):
        from additional import loadouts as service
        self.service = service

        if not containe.action.acquire(timeout=0.01):
            # 已打开则直接置于最前, 不重复创建
            if containe.instance is not None:
                dialogs.bring_to_front(containe.instance.window)
                if new: containe.instance.prepare_new()
            return

        containe.instance = self
        self.loadouts: list[dict] = []
        self.broken: str | None = None
        self._events: list[int] = []

        try:
            self.install()

        except Exception:
            containe.instance = None
            containe.action.release()
            try: self.window.destroy()
            except Exception: ...
            raise

        self.reload()
        if new: self.prepare_new()


    # ---------------------------------------------- 界面
    def install(self):
        S = dpi.scale
        style = configure_style()

        self.window = ttkbootstrap.Toplevel("组合预设")
        self.window.withdraw()
        self.window.transient(core.window.mainwindow)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_close)
        dialogs._set_icon(self.window)

        self.value_name = ttkbootstrap.StringVar()
        self.value_keep = ttkbootstrap.BooleanVar(value=False)

        tips = ("将当前已加载的 Mod 保存为命名预设, 之后可一键切换。\n"
                "应用预设时会加载预设中的 Mod, 并卸载预设之外已加载的 Mod (保留解压缓存);"
                "勾选下方选项则只加载、不卸载。")
        self.label_tips = ttkbootstrap.Label(self.window, text=tips, anchor="w", justify="left",
                                             foreground=muted_foreground(), wraplength=S(720))
        self.label_tips.pack(side="top", fill="x", padx=10, pady=(10, 0))

        self.label_current = ttkbootstrap.Label(self.window, text="", anchor="w")
        self.label_current.pack(side="top", fill="x", padx=10, pady=(5, 0))

        # 底部区域先 pack, 窗口缩小时优先保证按钮可见
        self.frame_option = ttkbootstrap.Frame(self.window)
        self.frame_option.pack(side="bottom", fill="x", padx=10, pady=(0, 10))

        self.frame_edit = ttkbootstrap.Frame(self.window)
        self.frame_edit.pack(side="bottom", fill="x", padx=10, pady=(0, 10))

        self.frame_body = ttkbootstrap.Frame(self.window)
        self.frame_body.pack(side="top", fill="both", expand=True, padx=10, pady=10)

        # 左侧: 预设列表
        self.frame_left = ttkbootstrap.Frame(self.frame_body)
        self.frame_left.pack(side="left", fill="both")

        frame_list = ttkbootstrap.Frame(self.frame_left)
        frame_list.pack(side="top", fill="both", expand=True)
        self.tree_loadouts = ttkbootstrap.Treeview(frame_list, columns=("count", "updated"), show="tree headings",
                                                   selectmode="browse", height=12, style=style)
        self.tree_loadouts.heading("#0", text="预设", anchor="w")
        self.tree_loadouts.heading("count", text="Mod 数", anchor="w")
        self.tree_loadouts.heading("updated", text="更新时间", anchor="w")
        self.tree_loadouts.column("#0", width=S(160), minwidth=S(80), stretch=True, anchor="w")
        self.tree_loadouts.column("count", width=S(60), minwidth=S(50), stretch=False, anchor="w")
        self.tree_loadouts.column("updated", width=S(130), minwidth=S(80), stretch=False, anchor="w")
        scrollbar = ttkbootstrap.Scrollbar(frame_list, command=self.tree_loadouts.yview)
        self.tree_loadouts.config(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(S(2), 0))
        self.tree_loadouts.pack(side="left", fill="both", expand=True)

        frame_move = ttkbootstrap.Frame(self.frame_left)
        frame_move.pack(side="top", fill="x", pady=(5, 0))
        self.button_up = ttkbootstrap.Button(frame_move, text="上移", width=6, bootstyle="primary-outline",
                                             command=lambda: self.bin_move(-1))
        self.button_down = ttkbootstrap.Button(frame_move, text="下移", width=6, bootstyle="primary-outline",
                                               command=lambda: self.bin_move(1))
        self.button_delete = ttkbootstrap.Button(frame_move, text="删除", width=6, bootstyle="danger-outline",
                                                 command=self.bin_delete)
        self.button_up.pack(side="left")
        self.button_down.pack(side="left", padx=(5, 0))
        self.button_delete.pack(side="right")

        # 右侧: 预设内容
        self.frame_right = ttkbootstrap.Frame(self.frame_body)
        self.frame_right.pack(side="left", fill="both", expand=True, padx=(10, 0))

        self.tree_mods = ttkbootstrap.Treeview(self.frame_right, columns=("object", "name", "state"), show="headings",
                                               selectmode="browse", height=12, style=style)
        for key, text, width in (("object", "对象", 150), ("name", "Mod 名称", 220), ("state", "状态", 80)):
            self.tree_mods.heading(key, text=text, anchor="w")
            self.tree_mods.column(key, width=S(width), minwidth=S(60), stretch=key != "state", anchor="w")
        scrollbar = ttkbootstrap.Scrollbar(self.frame_right, command=self.tree_mods.yview)
        self.tree_mods.config(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(S(2), 0))
        self.tree_mods.pack(side="left", fill="both", expand=True)
        self.apply_tag_style()

        # 名称与保存
        ttkbootstrap.Label(self.frame_edit, text="名称：").pack(side="left")
        self.entry_name = ttkbootstrap.Entry(self.frame_edit, textvariable=self.value_name)
        self.button_rename = ttkbootstrap.Button(self.frame_edit, text="重命名", width=10, bootstyle="info-outline",
                                                 command=self.bin_rename)
        self.button_overwrite = ttkbootstrap.Button(self.frame_edit, text="用当前加载覆盖", bootstyle="warning-outline",
                                                    command=self.bin_overwrite)
        self.button_create = ttkbootstrap.Button(self.frame_edit, text="保存当前加载为新预设", bootstyle="success-outline",
                                                 command=self.bin_create)
        self.button_rename.pack(side="right", padx=(5, 0))
        self.button_overwrite.pack(side="right", padx=(5, 0))
        self.button_create.pack(side="right", padx=(10, 0))
        self.entry_name.pack(side="left", fill="x", expand=True)
        self.entry_name.bind("<Return>", self.bin_create)

        # 应用
        self.check_keep = ttkbootstrap.Checkbutton(self.frame_option, text="应用时保留预设之外已加载的 Mod",
                                                   variable=self.value_keep, bootstyle="round-toggle")
        self.check_keep.pack(side="left")
        self.button_close = ttkbootstrap.Button(self.frame_option, text="关闭", width=10, bootstyle="warning-outline",
                                                command=self.bin_close)
        self.button_apply = ttkbootstrap.Button(self.frame_option, text="应用预设", width=12, bootstyle="primary",
                                                command=self.bin_apply)
        self.button_close.pack(side="right")
        self.button_apply.pack(side="right", padx=(0, 10))
        self.label_status = ttkbootstrap.Label(self.frame_option, text="", anchor="w")
        self.label_status.pack(side="left", fill="x", expand=True, padx=(10, 10))

        self.tree_loadouts.bind("<<TreeviewSelect>>", self.bin_select)
        self.tree_loadouts.bind("<Double-1>", self.bin_apply)
        self.window.bind("<Escape>", self.bin_close)

        _alt_set = core.window.annotation_toplevel.register
        _alt_set(self.button_create, "把当前已加载的全部 Mod 保存为一个新预设\n名称取自左侧输入框", 2)
        _alt_set(self.button_overwrite, "用当前已加载的 Mod 替换选中预设的内容", 2)
        _alt_set(self.button_apply, "加载选中预设中的 Mod\n双击预设也可应用", 2)
        _alt_set(self.check_keep, "开启后应用预设只加载, 不卸载预设之外已加载的 Mod", 2)

        self.service.add_listener(self.on_applied)
        for event in (E.MOD_LOADED, E.MOD_UNLOADED, E.MODS_MANAGE_CACHE_REFRESHED):
            self._events.append(core.construct.event.register(event, self._on_mods_changed))

        dialogs.center_window(self.window, width=S(860), height=S(520))
        self.window.minsize(S(640), S(380))
        self.window.deiconify()


    def apply_tag_style(self):
        try:
            for state, color in state_colors().items():
                self.tree_mods.tag_configure(state, foreground=color)
        except Exception: ...


    def _alive(self) -> bool:
        try: return bool(self.window.winfo_exists())
        except Exception: return False


    def set_status(self, text: str, error: bool = False):
        if not self._alive(): return
        self.label_status.config(text=text, foreground="red" if error else "")


    # ---------------------------------------------- 数据
    def reload(self, select: str | None = None):
        if not self._alive(): return
        current = select if select is not None else self.selected()

        try:
            self.loadouts = self.service.read()
            self.broken = None

        except Exception as e:
            self.loadouts = []
            self.broken = str(e)
            core.log.error(f"读取组合预设失败 {e.__class__} {e}", L.WINDOW)

        tree = self.tree_loadouts
        tree.delete(*tree.get_children())
        for loadout in self.loadouts:
            tree.insert("", "end", iid=loadout["name"], text=loadout["name"],
                        values=(len(loadout["mods"]), _time_text(loadout["updated"])))

        target = current if current and tree.exists(current) else (self.loadouts[0]["name"] if self.loadouts else None)
        if target:
            tree.selection_set(target)
            tree.focus(target)
            tree.see(target)

        self.refresh_detail()

        if self.broken is not None:
            self.set_status("预设文件已损坏, 为避免覆盖已禁止保存, 请手动修复或删除该文件", True)
            core.window.messagebox.showerror(title="组合预设", message=self.broken, parent=self.window)


    def selected(self) -> str | None:
        try: selection = self.tree_loadouts.selection()
        except Exception: return None
        return selection[0] if selection else None


    def selected_loadout(self) -> dict | None:
        name = self.selected()
        return logic.find(self.loadouts, name) if name else None


    def refresh_detail(self):
        if not self._alive(): return

        loaded = self.service.loaded_table()
        self.label_current.config(text=f"当前已加载 {len(loaded)} 个 Mod")

        tree = self.tree_mods
        tree.delete(*tree.get_children())
        loadout = self.selected_loadout()

        if loadout is not None:
            for index, entry in enumerate(loadout["mods"]):
                state = logic.entry_state(entry, loaded, self.service.resolve)
                object_, name = self.service.describe_entry(entry)
                tree.insert("", "end", iid=str(index), values=(object_, name or entry["sha"], STATE_TEXT[state]),
                            tags=(state,))

        self.update_buttons()


    def update_buttons(self):
        if not self._alive(): return
        has = self.selected_loadout() is not None
        index = self.loadouts.index(self.selected_loadout()) if has else -1
        writable = self.broken is None
        busy = self.service.is_applying()

        def state(enabled): return "normal" if enabled else "disabled"
        self.button_create.config(state=state(writable))
        self.button_overwrite.config(state=state(writable and has))
        self.button_rename.config(state=state(writable and has))
        self.button_delete.config(state=state(writable and has))
        self.button_up.config(state=state(writable and index > 0))
        self.button_down.config(state=state(writable and 0 <= index < len(self.loadouts) - 1))
        self.button_apply.config(state=state(has and not busy))


    def prepare_new(self):
        """填入默认名称并聚焦输入框, 便于直接保存为新预设"""
        if not self._alive(): return
        self.value_name.set(logic.suggest_name(self.loadouts))
        self.entry_name.focus_set()
        self.entry_name.select_range(0, "end")
        self.entry_name.icursor("end")


    def _save(self, action, success: str, select: str | None = None) -> bool:
        """执行修改并保存, 失败时提示并重新读取文件"""
        if self.broken is not None: return False

        try:
            self.service.edit(action)

        except (ValueError, KeyError) as e:
            message = e.args[0] if e.args else str(e)
            self.set_status(message if isinstance(e, ValueError) else f"预设 \"{message}\" 不存在", True)
            self.reload()
            return False

        except Exception as e:
            core.log.error(f"保存组合预设失败 {e.__class__} {e}", L.WINDOW)
            core.window.messagebox.showerror(title="保存失败", message=f"{e.__class__.__name__}: {e}", parent=self.window)
            self.reload()
            return False

        self.reload(select)
        self.set_status(success)
        return True


    # ---------------------------------------------- 操作
    def bin_select(self, *_):
        loadout = self.selected_loadout()
        if loadout is not None: self.value_name.set(loadout["name"])
        self.set_status("")
        self.refresh_detail()


    def bin_create(self, *_):
        name = self.value_name.get()
        error = logic.check_name(name, self.loadouts)
        if error is not None:
            self.set_status(error, True)
            return

        entries = self.service.snapshot_entries()
        if not entries and not core.window.messagebox.askyesno(
                title="保存预设", message="当前没有已加载的 Mod, 是否仍保存为空预设?\n(应用空预设会卸载全部 Mod)",
                parent=self.window):
            return

        self._save(lambda lst: logic.create(lst, name, entries), f"已保存预设 \"{name}\" ({len(entries)} 个 Mod)", name)


    def bin_overwrite(self, *_):
        loadout = self.selected_loadout()
        if loadout is None: return
        name = loadout["name"]

        entries = self.service.snapshot_entries()
        message = f"用当前已加载的 {len(entries)} 个 Mod 覆盖预设 \"{name}\" 的内容?\n预设原有的 {len(loadout['mods'])} 个 Mod 记录将被替换。"
        if not core.window.messagebox.askyesno(title="覆盖预设", message=message, parent=self.window): return

        self._save(lambda lst: logic.overwrite(lst, name, entries), f"已更新预设 \"{name}\" ({len(entries)} 个 Mod)", name)


    def bin_rename(self, *_):
        loadout = self.selected_loadout()
        if loadout is None: return
        old, new = loadout["name"], self.value_name.get()
        if old == new: return

        error = logic.check_name(new, self.loadouts, exclude=old)
        if error is not None:
            self.set_status(error, True)
            return

        self._save(lambda lst: logic.rename(lst, old, new), f"已将预设 \"{old}\" 重命名为 \"{new}\"", new)


    def bin_delete(self, *_):
        loadout = self.selected_loadout()
        if loadout is None: return
        name = loadout["name"]

        if not core.window.messagebox.askyesno(title="删除预设", message=f"确定删除预设 \"{name}\"?\n不会卸载或删除任何 Mod。",
                                               parent=self.window):
            return

        self._save(lambda lst: logic.remove(lst, name), f"已删除预设 \"{name}\"")


    def bin_move(self, offset: int):
        loadout = self.selected_loadout()
        if loadout is None: return
        name = loadout["name"]
        self._save(lambda lst: logic.move(lst, name, offset), "", name)


    def bin_apply(self, event=None):
        # 双击表头 (调整列宽) 不应用
        if event is not None and self.tree_loadouts.identify_region(event.x, event.y) not in ("tree", "cell"): return
        loadout = self.selected_loadout()
        if loadout is None: return
        if self.service.apply(loadout["name"], replace=not self.value_keep.get(), parent=self.window):
            self.set_status(f"正在应用预设 \"{loadout['name']}\"...")
            self.update_buttons()


    # ---------------------------------------------- 回调
    def on_applied(self, message: str):
        if not self._alive(): return
        self.refresh_detail()
        self.set_status(message)


    def _on_mods_changed(self, *_):
        # 事件在后台线程中触发, 回到主线程刷新
        try: core.window.mainwindow.after(0, self.refresh_detail)
        except Exception: ...


    def bin_close(self, *_):
        self.service.remove_listener(self.on_applied)
        for iid in self._events:
            try: core.construct.event.unregister(iid)
            except Exception: ...
        self._events = []

        try: self.window.destroy()
        except Exception: ...
        try: core.window.annotation_toplevel.withdraw()
        except Exception: ...

        containe.instance = None
        containe.action.release()


def open_window(new: bool = False):
    """打开组合预设窗口 (需要已登录), 可在任意线程中调用"""
    if core.userenv.user_name is Ellipsis:
        core.window.messagebox.showerror(title="无法打开", message="请先登录用户环境")
        return

    core.window.exec_in_main_thread(LoadoutsWindow, new)


__all__ = ["LoadoutsWindow", "open_window", "configure_style", "STYLE"]
