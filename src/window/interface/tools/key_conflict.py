# -*- coding: utf-8 -*-
"""快捷键冲突检测窗口

列出已加载 Mod 之间会被同一次按键同时触发的 key / back 绑定 (按主按键分组),
可定位到对应 Mod、编辑其切换键或卸载其中一个。
扫描逻辑见 module.key_conflict 与 additional.key_conflict (加载状态变化后自动重新扫描)。
"""

# std
import time
import threading

# site
import ttkbootstrap

# local
import core
from constant import *
from module import key_condition
from module import key_conflict as logic
from window import dialogs
from window import dpi
from window.interface.tools.cache_cleanup import muted_foreground
from window.interface.tools.loadouts import configure_style


class containe ():
    action = threading.Lock()
    instance = None


TIPS = ("默认只列出需要检查的绑定：无生效条件为「高风险」，同一对象或无法判断是否限制角色时为「待确认」。\n"
        "不同对象的角色激活条件通常可以共存。勾选下方选项可查看受其他绑定影响的按键和低风险项。\n"
        "选中无条件的绑定可「一键加条件」，修改前会备份缓存中的 INI。未指定修饰键时，x 和 ctrl x 可能同时触发。")

LEVEL_TEXT = {logic.LEVEL_HIGH: "高风险", logic.LEVEL_REVIEW: "待确认",
              logic.LEVEL_AFFECTED: "受影响", logic.LEVEL_LOW: "低风险"}
KIND_TEXT = {logic.KIND_SAME: "按键相同", logic.KIND_OVERLAP: "组合键重叠"}


def focus_mod(SHA: str) -> None:
    """切换到 Mods 管理页并选中指定 Mod"""
    try:
        core.window.interface.notebook.select(0)
        core.window.interface.mods_manage.sbin_select_mod(SHA)
        core.window.mainwindow.lift()

    except Exception as e:
        core.log.error(f"定位 Mod 失败 {SHA} {e.__class__} {e}", L.WINDOW)


class KeyConflictWindow (object):
    def __init__(self):
        from additional import key_conflict as service
        self.service = service

        if not containe.action.acquire(timeout=0.01):
            if containe.instance is not None: dialogs.bring_to_front(containe.instance.window)
            return

        containe.instance = self
        self.entries: dict[str, logic.KeyEntry] = {}

        try:
            self.install()

        except Exception:
            containe.instance = None
            containe.action.release()
            try: self.window.destroy()
            except Exception: ...
            raise

        self.refresh()
        self.bin_scan()


    def install(self):
        S = dpi.scale
        style = configure_style()

        self.window = ttkbootstrap.Toplevel("快捷键冲突检测")
        self.window.withdraw()
        self.window.transient(core.window.mainwindow)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_close)
        dialogs._set_icon(self.window)

        ttkbootstrap.Label(self.window, text=TIPS, anchor="w", justify="left", foreground=muted_foreground(),
                           wraplength=S(760)).pack(side="top", fill="x", padx=10, pady=(10, 0))

        frame_option = ttkbootstrap.Frame(self.window)
        frame_option.pack(side="bottom", fill="x", padx=10, pady=(0, 10))

        frame_action = ttkbootstrap.Frame(self.window)
        frame_action.pack(side="bottom", fill="x", padx=10, pady=(0, 10))

        self.show_all = ttkbootstrap.BooleanVar(value=False)
        self.check_all = ttkbootstrap.Checkbutton(frame_action, variable=self.show_all, command=self.refresh)
        self.check_all.pack(side="right")

        frame_list = ttkbootstrap.Frame(self.window)
        frame_list.pack(side="top", fill="both", expand=True, padx=10, pady=10)

        columns = (("level", "风险", 80), ("object", "对象", 100), ("section", "节", 110), ("text", "写法", 120),
                   ("condition", "生效条件", 170))
        self.treeview = ttkbootstrap.Treeview(frame_list, columns=[x[0] for x in columns], show="tree headings",
                                              selectmode="browse", height=14, style=style)
        self.treeview.heading("#0", text="按键 / Mod", anchor="w")
        self.treeview.column("#0", width=S(240), minwidth=S(120), stretch=True, anchor="w")
        for key, text, width in columns:
            self.treeview.heading(key, text=text, anchor="w")
            self.treeview.column(key, width=S(width), minwidth=S(60), stretch=True, anchor="w")

        scrollbar = ttkbootstrap.Scrollbar(frame_list, command=self.treeview.yview)
        self.treeview.config(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(S(2), 0))
        self.treeview.pack(side="left", fill="both", expand=True)

        try:
            from window.interface.mods_manage import COLOR_STATE_DARK, COLOR_STATE_LIGHT, TAG_CACHED, TAG_LOADED
            light = core.window.style.theme.mode == "light"
            colors = COLOR_STATE_LIGHT if light else COLOR_STATE_DARK
            self.treeview.tag_configure(logic.LEVEL_HIGH, foreground="#b91c1c" if light else "#f87171")
            self.treeview.tag_configure(logic.LEVEL_REVIEW, foreground=colors[TAG_CACHED])
            self.treeview.tag_configure(logic.LEVEL_AFFECTED, foreground=muted_foreground())
            self.treeview.tag_configure(logic.LEVEL_LOW, foreground=colors[TAG_LOADED])
        except Exception: ...

        self.button_focus = ttkbootstrap.Button(frame_action, text="定位 Mod", width=10, bootstyle="info-outline",
                                                command=self.bin_focus)
        self.button_condition = ttkbootstrap.Button(frame_action, text="一键加条件", width=10, bootstyle="success",
                                                    command=self.bin_condition)
        self.button_edit = ttkbootstrap.Button(frame_action, text="编辑切换键", width=10, bootstyle="success-outline",
                                               command=self.bin_edit)
        self.button_unload = ttkbootstrap.Button(frame_action, text="卸载该 Mod", width=10, bootstyle="danger-outline",
                                                 command=self.bin_unload)
        self.button_focus.pack(side="left")
        self.button_condition.pack(side="left", padx=(10, 0))
        self.button_edit.pack(side="left", padx=(10, 0))
        self.button_unload.pack(side="left", padx=(10, 0))

        self.label_status = ttkbootstrap.Label(frame_option, text="", anchor="w")
        self.label_status.pack(side="left", fill="x", expand=True)
        ttkbootstrap.Button(frame_option, text="关闭", width=10, bootstyle="warning-outline",
                            command=self.bin_close).pack(side="right")
        self.button_scan = ttkbootstrap.Button(frame_option, text="重新扫描", width=12, bootstyle="info-outline",
                                               command=self.bin_scan)
        self.button_scan.pack(side="right", padx=(0, 10))

        self.treeview.bind("<<TreeviewSelect>>", lambda *_: self.update_buttons())
        self.treeview.bind("<Double-1>", self.bin_double)
        self.window.bind("<Escape>", self.bin_close)

        self.service.add_listener(self.refresh)

        dialogs.center_window(self.window, width=S(900), height=S(560))
        self.window.minsize(S(640), S(360))
        self.window.deiconify()


    def _alive(self) -> bool:
        try: return bool(self.window.winfo_exists())
        except Exception: return False


    def selected_entry(self) -> logic.KeyEntry | None:
        selection = self.treeview.selection()
        return self.entries.get(selection[0]) if selection else None


    def update_buttons(self):
        if not self._alive(): return
        entry = self.selected_entry()
        state = "normal" if entry is not None else "disabled"
        for button in (self.button_focus, self.button_edit, self.button_unload):
            button.config(state=state)
        self.button_condition.config(state="normal" if entry and not entry.condition else "disabled")


    # ---------------------------------------------- 列表
    def refresh(self):
        if not self._alive(): return

        groups, scanned, scanned_at = self.service.get_result()
        selected = self.selected_entry()
        selected_key = (selected.sha, selected.ini, selected.section, selected.kind, selected.text) if selected else None

        tree = self.treeview
        tree.delete(*tree.get_children())
        self.entries = {}
        reselect = None

        show_all = self.show_all.get()
        high = review = secondary = 0
        for gi, group in enumerate(groups):
            warnings = [e for e in group.entries if e.needs_attention]
            high += sum(e.level == logic.LEVEL_HIGH for e in warnings)
            review += sum(e.level == logic.LEVEL_REVIEW for e in warnings)
            secondary += len(group.entries) - len(warnings)
            if not show_all and not warnings: continue

            mods = len(group.shas())
            kinds = "、".join(KIND_TEXT[x] for x in (logic.KIND_SAME, logic.KIND_OVERLAP) if x in group.kinds)
            parent = f"group-{gi}"
            tree.insert("", "end", iid=parent, open=True,
                        text=f"{group.key}    共 {mods} 个 Mod · {len(warnings)} 条需检查",
                        values=("", "", "", kinds, ""))

            for ei, entry in enumerate(group.entries if show_all else warnings):
                iid = f"entry-{gi}-{ei}"
                item = core.module.mods_index.get_item(entry.sha)
                item = item if isinstance(item, dict) else {}
                tree.insert(parent, "end", iid=iid, tags=(entry.level,),
                            text=str(item.get(K.INDEX.NAME, entry.sha)),
                            values=(LEVEL_TEXT[entry.level], item.get(K.INDEX.OBJECT, "?"), entry.section,
                                    f"{entry.kind} = {entry.text}", entry.condition or "无"))
                self.entries[iid] = entry
                if selected_key == (entry.sha, entry.ini, entry.section, entry.kind, entry.text): reselect = iid

        if reselect:
            tree.selection_set(reselect)
            tree.see(reselect)

        self.check_all.config(text=f"显示受影响和低风险项（{secondary} 条）")
        if not scanned_at:
            status = "正在扫描..."
        else:
            at = time.strftime("%H:%M:%S", time.localtime(scanned_at))
            status = f"已扫描 {scanned} 个 Mod ({at}) · "
            status += f"高风险 {high} 条，待确认 {review} 条" if high or review else "没有需要检查的绑定"

        self.label_status.config(text=status)
        self.update_buttons()


    # ---------------------------------------------- 操作
    def bin_scan(self, *_):
        self.label_status.config(text="正在扫描...")
        self.service.rescan_async()


    def bin_double(self, event):
        if self.treeview.identify_region(event.x, event.y) not in ("tree", "cell"): return
        self.bin_focus()


    def bin_focus(self, *_):
        entry = self.selected_entry()
        if entry is not None: focus_mod(entry.sha)


    def bin_edit(self, *_):
        entry = self.selected_entry()
        if entry is None: return
        from additional import modify_key_swap
        modify_key_swap.modify_key_swap(entry.sha)


    def bin_condition(self, *_):
        entry = self.selected_entry()
        if entry is None or entry.condition: return
        from additional import modify_key_swap
        if modify_key_swap.selfstatus.action.locked():
            core.window.messagebox.showwarning(title="一键加条件", message="请先关闭「编辑 Mod 切换键」窗口。", parent=self.window)
            return

        try:
            user = core.userenv.user_name
            if user is Ellipsis or not core.module.mods_manage.is_loaded_sha(entry.sha):
                raise ValueError("该 Mod 已卸载，请重新扫描。")
            work = core.userenv.directory.work_mods
            edit = key_condition.prepare(entry, work)
            message = (f"{self.service.describe(entry.sha)}\n{edit.path.name}  [{entry.section}]\n\n"
                       f"添加 condition = {edit.condition}\n该节内所有 key / back 都会受此条件限制。")
            if edit.position:
                message += f"\n\n将新增 $active 变量，在 {edit.position} 绘制时激活，并在每帧结束后复位。"
            message += "\n\n仅修改解压缓存，原文件将备份到同目录。确认保存？"
            if not core.window.messagebox.askyesno(title="一键加条件", message=message, parent=self.window): return
            if (core.userenv.user_name != user or core.userenv.directory.work_mods != work
                    or not core.module.mods_manage.is_loaded_sha(entry.sha)):
                raise ValueError("当前用户或 Mod 加载状态已变化，请重新扫描。")
            backup = key_condition.save(edit)
        except (OSError, ValueError) as exc:
            core.window.messagebox.showerror(title="无法添加条件", message=str(exc), parent=self.window)
            self.bin_scan()
            return

        core.log.info(f"已添加快捷键条件 {edit.path} [{entry.section}]，备份：{backup}", "key-conflict")
        core.window.status.set_status("已添加快捷键条件，请在游戏中按 F10 重新加载")
        self.bin_scan()


    def bin_unload(self, *_):
        entry = self.selected_entry()
        if entry is None: return

        item = core.module.mods_index.get_item(entry.sha)
        object_ = item.get(K.INDEX.OBJECT) if isinstance(item, dict) else None
        if not object_ or core.module.mods_manage.get_load_object_sha(object_) != entry.sha:
            self.bin_scan()
            return

        name = item.get(K.INDEX.NAME, entry.sha)
        if not core.window.messagebox.askyesno(title="卸载 Mod", message=f"卸载对象 \"{object_}\" 的 Mod \"{name}\"?\n(保留解压缓存)",
                                               parent=self.window):
            return

        # 卸载后 MOD_UNLOADED 事件会触发重新扫描并刷新本窗口
        core.module.mods_manage.unload_objects([object_])
        try: core.window.status.set_status(f"已卸载 \"{name}\", 请在游戏中按 F10 重新加载")
        except Exception: ...


    def bin_close(self, *_):
        self.service.remove_listener(self.refresh)
        try: self.window.destroy()
        except Exception: ...
        containe.instance = None
        containe.action.release()


def open_window():
    if core.userenv.user_name is Ellipsis:
        core.window.messagebox.showerror(title="无法打开", message="请先登录用户环境")
        return

    core.window.exec_in_main_thread(KeyConflictWindow)


__all__ = ["KeyConflictWindow", "open_window", "focus_mod"]
