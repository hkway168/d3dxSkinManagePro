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
from module import key_conflict as logic
from window import dialogs
from window import dpi
from window.interface.tools.cache_cleanup import muted_foreground
from window.interface.tools.loadouts import configure_style


class containe ():
    action = threading.Lock()
    instance = None


TIPS = ("扫描所有已加载 Mod 解压缓存中 [Key*] 节的 key / back 按键, 列出不同 Mod 之间会被同一次按键同时触发的绑定。\n"
        "未写出的修饰键不作要求, 因此 x 与 ctrl x 也会同时触发。"
        "带 condition (如 $active == 1) 的切换键通常只在对应角色出场时生效, "
        "双方都带生效条件时标记为「低」, 不同角色之间往往可以共存。\n"
        "冲突的 Mod 在选择列表中名称前显示 ⚠, 鼠标悬停可查看冲突详情。")

LEVEL_TEXT = {logic.LEVEL_HIGH: "高", logic.LEVEL_LOW: "低"}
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

        frame_list = ttkbootstrap.Frame(self.window)
        frame_list.pack(side="top", fill="both", expand=True, padx=10, pady=10)

        columns = (("object", "对象", 130), ("section", "节", 130), ("text", "写法", 150),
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
            from window.interface.mods_manage import COLOR_STATE_DARK, COLOR_STATE_LIGHT, TAG_CACHED
            light = core.window.style.theme.mode == "light"
            self.treeview.tag_configure(logic.LEVEL_HIGH, foreground=(COLOR_STATE_LIGHT if light else COLOR_STATE_DARK)[TAG_CACHED])
            self.treeview.tag_configure(logic.LEVEL_LOW, foreground=muted_foreground())
        except Exception: ...

        self.button_focus = ttkbootstrap.Button(frame_action, text="定位 Mod", width=12, bootstyle="info-outline",
                                                command=self.bin_focus)
        self.button_edit = ttkbootstrap.Button(frame_action, text="编辑切换键", width=12, bootstyle="success-outline",
                                               command=self.bin_edit)
        self.button_unload = ttkbootstrap.Button(frame_action, text="卸载该 Mod", width=12, bootstyle="danger-outline",
                                                 command=self.bin_unload)
        self.button_focus.pack(side="left")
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
        state = "normal" if self.selected_entry() is not None else "disabled"
        for button in (self.button_focus, self.button_edit, self.button_unload):
            button.config(state=state)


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

        for gi, group in enumerate(groups):
            mods = len(group.shas())
            kinds = "、".join(KIND_TEXT[x] for x in (logic.KIND_SAME, logic.KIND_OVERLAP) if x in group.kinds)
            parent = f"group-{gi}"
            tree.insert("", "end", iid=parent, open=True, tags=(group.level,),
                        text=f"{group.entries[0].binding.key}    {mods} 个 Mod · {LEVEL_TEXT[group.level]}",
                        values=("", "", kinds, ""))

            for ei, entry in enumerate(group.entries):
                iid = f"entry-{gi}-{ei}"
                item = core.module.mods_index.get_item(entry.sha)
                item = item if isinstance(item, dict) else {}
                tree.insert(parent, "end", iid=iid, tags=(group.level,),
                            text=str(item.get(K.INDEX.NAME, entry.sha)),
                            values=(item.get(K.INDEX.OBJECT, "?"), entry.section,
                                    f"{entry.kind} = {entry.text}", entry.condition or "无"))
                self.entries[iid] = entry
                if selected_key == (entry.sha, entry.ini, entry.section, entry.kind, entry.text): reselect = iid

        if reselect:
            tree.selection_set(reselect)
            tree.see(reselect)

        if not scanned_at:
            status = "正在扫描..."
        else:
            high = sum(1 for g in groups if g.level == logic.LEVEL_HIGH)
            at = time.strftime("%H:%M:%S", time.localtime(scanned_at))
            status = f"已扫描 {scanned} 个已加载的 Mod ({at})"
            status += f", 发现 {len(groups)} 组冲突 (高 {high} 组)" if groups else ", 未发现冲突"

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
