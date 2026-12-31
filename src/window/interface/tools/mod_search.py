# -*- coding: utf-8 -*-
"""全局搜索窗口

跨分类、跨对象搜索本地全部 Mod (名称 / 作者 / 标签 / 对象 / 分类 / 分级 / SHA),
可按分类与「只看已加载 / 只看有缓存 / 只看置顶」组合过滤; 结果可定位到主界面或直接加载。
查询解析与匹配见 module.mod_search。主界面按 Ctrl+F 打开。
"""

# std
import os
import threading

# site
import ttkbootstrap

# local
import core
from constant import *
from module import mod_search as logic
from window import dialogs
from window import dpi
from window.interface.tools.cache_cleanup import muted_foreground
from window.interface.tools.loadouts import configure_style, state_colors
from window.interface.tools.key_conflict import focus_mod


class containe ():
    action = threading.Lock()
    instance = None


ALL_CLASSES = "全部分类"
UNCLASSIFIED = "未分类"
MAX_ROWS = 1000
DEBOUNCE_MS = 150

TIPS = ("空格分隔多个关键字 (需同时满足), 默认在名称、对象、作者、标签、分类、分级中匹配, 也可按 SHA 开头匹配;\n"
        "限定字段: 名称: 作者: 标签: 对象: 分类: 分级: sha: (也可写 name: author: tag: object: class: grade:);"
        "  ! 开头排除, 如 !标签:NSFW;  含空格的关键字用引号, 如 名称:\"Summer Dress\"")


class ModSearchWindow (object):
    def __init__(self, query: str = ""):
        if not containe.action.acquire(timeout=0.01):
            if containe.instance is not None:
                dialogs.bring_to_front(containe.instance.window)
                if query: containe.instance.set_query(query)
            return

        containe.instance = self
        self.records: list[logic.ModRecord] = []
        self.shown: dict[str, logic.ModRecord] = {}
        self._events: list[int] = []
        self._search_job = None
        self._rebuild_job = None

        try:
            self.install()

        except Exception:
            containe.instance = None
            containe.action.release()
            try: self.window.destroy()
            except Exception: ...
            raise

        self.rebuild()
        self.set_query(query)
        self.entry.focus_set()


    def install(self):
        S = dpi.scale
        style = configure_style()

        self.value_query = ttkbootstrap.StringVar()
        self.value_class = ttkbootstrap.StringVar(value=ALL_CLASSES)
        self.value_loaded = ttkbootstrap.BooleanVar(value=False)
        self.value_cached = ttkbootstrap.BooleanVar(value=False)
        self.value_pinned = ttkbootstrap.BooleanVar(value=False)

        self.window = ttkbootstrap.Toplevel("全局搜索")
        self.window.withdraw()
        self.window.transient(core.window.mainwindow)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_close)
        dialogs._set_icon(self.window)

        frame_query = ttkbootstrap.Frame(self.window)
        frame_query.pack(side="top", fill="x", padx=10, pady=(10, 0))

        self.entry = ttkbootstrap.Entry(frame_query, textvariable=self.value_query)
        self.entry.pack(side="left", fill="x", expand=True)
        self.combobox_class = ttkbootstrap.Combobox(frame_query, textvariable=self.value_class, state="readonly", width=14)
        self.combobox_class.pack(side="left", padx=(10, 0))

        frame_filter = ttkbootstrap.Frame(self.window)
        frame_filter.pack(side="top", fill="x", padx=10, pady=(8, 0))
        for text, var in (("只看已加载", self.value_loaded), ("只看有缓存", self.value_cached), ("只看置顶", self.value_pinned)):
            ttkbootstrap.Checkbutton(frame_filter, text=text, variable=var, bootstyle="round-toggle",
                                     command=self.schedule_search).pack(side="left", padx=(0, 16))

        ttkbootstrap.Label(self.window, text=TIPS, anchor="w", justify="left", foreground=muted_foreground(),
                           wraplength=S(860)).pack(side="top", fill="x", padx=10, pady=(8, 0))

        frame_option = ttkbootstrap.Frame(self.window)
        frame_option.pack(side="bottom", fill="x", padx=10, pady=(0, 10))

        frame_list = ttkbootstrap.Frame(self.window)
        frame_list.pack(side="top", fill="both", expand=True, padx=10, pady=10)

        columns = (("object", "对象", 120), ("class", "分类", 100), ("author", "作者", 100), ("tags", "标签", 160),
                   ("grading", "分级", 50), ("state", "状态", 90))
        self.treeview = ttkbootstrap.Treeview(frame_list, columns=[x[0] for x in columns], show="tree headings",
                                              selectmode="browse", height=16, style=style)
        self.treeview.heading("#0", text="名称", anchor="w")
        self.treeview.column("#0", width=S(240), minwidth=S(120), stretch=True, anchor="w")
        for key, text, width in columns:
            self.treeview.heading(key, text=text, anchor="w")
            self.treeview.column(key, width=S(width), minwidth=S(40), stretch=True, anchor="w")

        scrollbar = ttkbootstrap.Scrollbar(frame_list, command=self.treeview.yview)
        self.treeview.config(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(S(2), 0))
        self.treeview.pack(side="left", fill="both", expand=True)

        try:
            colors = state_colors()
            self.treeview.tag_configure("loaded", foreground=colors["loaded"])
            self.treeview.tag_configure("cached", foreground=colors["pending"])
        except Exception: ...

        self.label_status = ttkbootstrap.Label(frame_option, text="", anchor="w")
        self.label_status.pack(side="left", fill="x", expand=True)
        ttkbootstrap.Button(frame_option, text="关闭", width=10, bootstyle="warning-outline",
                            command=self.bin_close).pack(side="right")
        self.button_load = ttkbootstrap.Button(frame_option, text="加载", width=10, bootstyle="success-outline",
                                               command=self.bin_load)
        self.button_load.pack(side="right", padx=(0, 10))
        self.button_focus = ttkbootstrap.Button(frame_option, text="定位 Mod", width=10, bootstyle="info-outline",
                                                command=self.bin_focus)
        self.button_focus.pack(side="right", padx=(0, 10))
        ttkbootstrap.Button(frame_option, text="刷新", width=8, bootstyle="secondary-outline",
                            command=self.rebuild).pack(side="right", padx=(0, 10))

        self.value_query.trace_add("write", lambda *_: self.schedule_search())
        self.combobox_class.bind("<<ComboboxSelected>>", lambda *_: self.schedule_search())
        self.entry.bind("<Return>", self.bin_entry_return)
        self.entry.bind("<Down>", self.bin_entry_down)
        self.treeview.bind("<<TreeviewSelect>>", lambda *_: self.update_buttons())
        self.treeview.bind("<Double-1>", self.bin_double)
        self.treeview.bind("<Return>", self.bin_focus)
        self.window.bind("<Escape>", self.bin_close)

        _alt_set = core.window.annotation_toplevel.register
        _alt_set(self.button_focus, "在主界面中选中该 Mod (双击结果或按回车也可定位)", 2)
        _alt_set(self.button_load, "加载该 Mod, 同一对象已加载的 Mod 会被替换", 2)

        for event in (E.MOD_LOADED, E.MOD_UNLOADED, E.MODS_MANAGE_CACHE_REFRESHED):
            self._events.append(core.construct.event.register(event, self._on_mods_changed))
        self._events.append(core.construct.event.register(E.USER_LOGGED_OUT, self._on_logged_out))

        dialogs.center_window(self.window, width=S(960), height=S(600))
        self.window.minsize(S(680), S(400))
        self.window.deiconify()


    def _alive(self) -> bool:
        try: return bool(self.window.winfo_exists())
        except Exception: return False


    # ---------------------------------------------- 数据
    def rebuild(self, *_):
        """重新读取本地全部 Mod 的信息与状态, 然后重新搜索"""
        self._rebuild_job = None
        if not self._alive(): return

        manage = core.module.mods_manage
        index = core.module.mods_index
        from additional import choices_sort

        records = []
        if core.userenv.user_name is not Ellipsis:
            loaded = set(manage.get_loaded_table().values())
            try: cached = logic.cached_shas(os.listdir(core.userenv.directory.work_mods), K.DISABLED)
            except Exception: cached = set()

            classes_of: dict[str, tuple] = {}
            for SHA in manage.get_local_sha_list():
                item = index.get_item(SHA)
                if not isinstance(item, dict): continue
                object_ = item.get(K.INDEX.OBJECT, "")
                if object_ not in classes_of:
                    try: classes_of[object_] = tuple(manage.get_object_classes(object_))
                    except Exception: classes_of[object_] = ()

                try: pinned = choices_sort.is_pinned(SHA)
                except Exception: pinned = False
                records.append(logic.make_record(SHA, item, classes_of[object_], SHA in loaded, SHA in cached, pinned))

        self.records = records

        try: class_list = manage.get_class_list()
        except Exception: class_list = []
        if UNCLASSIFIED not in class_list: class_list.append(UNCLASSIFIED)
        values = [ALL_CLASSES] + class_list
        self.combobox_class.config(values=values)
        if self.value_class.get() not in values: self.value_class.set(ALL_CLASSES)

        self.search()


    def _on_mods_changed(self, *_):
        # 事件在后台线程中触发, 合并短时间内的多次变化后回到主线程刷新
        def schedule():
            if not self._alive() or self._rebuild_job is not None: return
            self._rebuild_job = self.window.after(200, self.rebuild)
        try: core.window.mainwindow.after(0, schedule)
        except Exception: ...


    def _on_logged_out(self, *_):
        try: core.window.mainwindow.after(0, self.bin_close)
        except Exception: ...


    # ---------------------------------------------- 搜索
    def set_query(self, query: str):
        if not self._alive(): return
        if query is not None and query != self.value_query.get(): self.value_query.set(query)
        self.entry.icursor("end")


    def filters(self) -> logic.Filters:
        class_ = self.value_class.get()
        return logic.Filters(
            class_name=None if class_ in ("", ALL_CLASSES) else class_,
            loaded=self.value_loaded.get(), cached=self.value_cached.get(), pinned=self.value_pinned.get(),
            unclassified=UNCLASSIFIED,
        )


    def schedule_search(self, *_):
        if not self._alive(): return
        if self._search_job is not None:
            try: self.window.after_cancel(self._search_job)
            except Exception: ...
        self._search_job = self.window.after(DEBOUNCE_MS, self.search)


    def search(self):
        self._search_job = None
        if not self._alive(): return

        result = logic.search(self.records, self.value_query.get(), self.filters())
        selected = self.selected()

        tree = self.treeview
        tree.delete(*tree.get_children())
        self.shown = {}

        for record in result[:MAX_ROWS]:
            if record.loaded: state, tag = "已加载", "loaded"
            elif record.cached: state, tag = "有缓存", "cached"
            else: state, tag = "", ""
            if record.pinned: state = f"{state} · 置顶" if state else "置顶"

            tree.insert("", "end", iid=record.sha, text=record.name or record.sha, tags=(tag,) if tag else (),
                        values=(record.object, "、".join(record.classes) or UNCLASSIFIED, record.author or "-",
                                " ".join(record.tags), record.grading, state))
            self.shown[record.sha] = record

        if selected and selected.sha in self.shown:
            tree.selection_set(selected.sha)
            tree.see(selected.sha)

        if core.userenv.user_name is Ellipsis:
            status = "请先登录用户环境"
        else:
            status = f"共 {len(self.records)} 个 Mod, 匹配 {len(result)} 个"
            if len(result) > MAX_ROWS: status += f" (仅显示前 {MAX_ROWS} 个, 请补充关键字缩小范围)"
        self.label_status.config(text=status)
        self.update_buttons()


    def selected(self) -> logic.ModRecord | None:
        try: selection = self.treeview.selection()
        except Exception: return None
        return self.shown.get(selection[0]) if selection else None


    def update_buttons(self):
        if not self._alive(): return
        record = self.selected()
        self.button_focus.config(state="normal" if record else "disabled")
        self.button_load.config(state="normal" if record and not record.loaded else "disabled")


    # ---------------------------------------------- 操作
    def bin_entry_return(self, *_):
        """回车: 选中第一个结果; 已有选中项时定位该 Mod"""
        if self._search_job is not None: self.search()
        if self.selected() is not None:
            self.bin_focus()
            return "break"

        children = self.treeview.get_children()
        if children:
            self.treeview.selection_set(children[0])
            self.treeview.focus(children[0])
            self.treeview.see(children[0])
            self.update_buttons()
        return "break"


    def bin_entry_down(self, *_):
        children = self.treeview.get_children()
        if not children: return
        target = self.treeview.selection()[0] if self.treeview.selection() else children[0]
        self.treeview.selection_set(target)
        self.treeview.focus(target)
        self.treeview.focus_set()
        return "break"


    def bin_double(self, event):
        if self.treeview.identify_region(event.x, event.y) not in ("tree", "cell"): return
        self.bin_focus()


    def bin_focus(self, *_):
        record = self.selected()
        if record is not None: focus_mod(record.sha)


    def bin_load(self, *_):
        record = self.selected()
        if record is None or record.loaded: return

        manage = core.module.mods_manage
        if not manage.is_local_sha(record.sha):
            self.rebuild()
            return

        try:
            manage.load(record.sha, delete_old_cache=True)
            from additional import choices_sort
            choices_sort.record_recent(record.sha)

        except Exception as e:
            core.log.error(f"全局搜索加载 Mod 失败 {record.sha} {e.__class__} {e}", L.WINDOW)
            core.window.messagebox.showerror(title="加载失败", message=f"{e.__class__.__name__}: {e}", parent=self.window)
            return

        try:
            if manage.get_switch_cache_deleted() is False:
                core.window.status.set_status("Mod 已切换, 但旧缓存删除失败（可能被游戏占用）", 2)
            else:
                core.window.status.set_status(f"已加载 \"{record.name}\", 请在游戏中按 F10 重新加载")
        except Exception: ...
        # MOD_LOADED 事件会触发 rebuild 刷新状态


    def bin_close(self, *_):
        for iid in self._events:
            try: core.construct.event.unregister(iid)
            except Exception: ...
        self._events = []

        for job in (self._search_job, self._rebuild_job):
            if job is None: continue
            try: self.window.after_cancel(job)
            except Exception: ...

        try: self.window.destroy()
        except Exception: ...
        try: core.window.annotation_toplevel.withdraw()
        except Exception: ...

        if containe.instance is self:
            containe.instance = None
            containe.action.release()


def open_window(query: str = ""):
    if core.userenv.user_name is Ellipsis:
        core.window.messagebox.showerror(title="无法打开", message="请先登录用户环境")
        return

    core.window.exec_in_main_thread(ModSearchWindow, query)


__all__ = ["ModSearchWindow", "open_window"]
