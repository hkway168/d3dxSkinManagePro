# -*- coding: utf-8 -*-
"""库依赖检查窗口

扫描当前用户 work 目录中 3DMigoto 会加载的 ini, 列出已加载 Mod 引用但缺失的辅助库
(RabbitFX、ORFix、SlotFix 等), 以及被重复放置的库。纯本地扫描, 扫描逻辑见 module.lib_check。
"""

# std
import os
import threading

# site
import ttkbootstrap

# local
import core
from constant import *
from module import lib_check
from window import dialogs
from window import dpi
from window.interface.tools.cache_cleanup import muted_foreground, open_in_explorer
from window.interface.tools.loadouts import configure_style
from window.interface.tools.key_conflict import focus_mod


class containe ():
    action = threading.Lock()
    operation = threading.Lock()
    instance = None


TIPS = ("辅助库 (RabbitFX、ORFix、SlotFix 等) 是声明了命名空间 (namespace) 的 ini, "
        "Mod 通过 CommandList\\<命名空间>\\... 等写法引用它们。\n"
        "缺失的库: 已加载的 Mod 引用了没有任何已启用文件声明的命名空间, 游戏中对应效果会失效。"
        "若该库已作为 Mod 导入但未加载, 会列出「已禁用」的副本, 可直接加载。\n"
        "重复的库: 同一命名空间在 work\\Mods 的不同文件夹中各有一份, 或 Mods 中放了加载器已自带的库 (如旧版 ORFix), 请只保留一份。"
        "同一个库拆成多个文件共用命名空间属于正常情况; work\\Core 由 XXMI 加载器维护, 其中的库只作为已提供的依赖, 不会被报告。\n"
        "手动放置的库请放在 work\\Mods 下以 _ 开头的文件夹 (如 _Lib) 中, 或直接放在 work\\Mods 根目录; "
        "work\\Mods 中不以 _ 开头且不属于任何 Mod 的文件夹会在刷新时被程序当作残留清理。")

KIND_USER = "user"
KIND_DISABLED = "disabled"
KIND_FILE = "file"


class LibCheckWindow (object):
    def __init__(self):
        if not containe.action.acquire(timeout=0.01):
            if containe.instance is not None: dialogs.bring_to_front(containe.instance.window)
            return

        containe.instance = self
        self.report: lib_check.Report | None = None
        self.nodes: dict[str, tuple[str, str, str | None]] = {}  # iid -> (类型, 路径, SHA)

        try:
            self.install()

        except Exception:
            containe.instance = None
            containe.action.release()
            try: self.window.destroy()
            except Exception: ...
            raise

        self.bin_scan()


    def install(self):
        S = dpi.scale
        style = configure_style()

        self.work = os.path.abspath(core.userenv.directory.work)
        self.work_mods = os.path.abspath(core.userenv.directory.work_mods)

        self.window = ttkbootstrap.Toplevel("库依赖检查")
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

        self.treeview = ttkbootstrap.Treeview(frame_list, columns=("library", "detail"), show="tree headings",
                                              selectmode="browse", height=14, style=style)
        self.treeview.heading("#0", text="命名空间 / 文件", anchor="w")
        self.treeview.heading("library", text="可能的库", anchor="w")
        self.treeview.heading("detail", text="说明", anchor="w")
        self.treeview.column("#0", width=S(340), minwidth=S(160), stretch=True, anchor="w")
        self.treeview.column("library", width=S(120), minwidth=S(80), stretch=False, anchor="w")
        self.treeview.column("detail", width=S(320), minwidth=S(120), stretch=True, anchor="w")

        scrollbar = ttkbootstrap.Scrollbar(frame_list, command=self.treeview.yview)
        self.treeview.config(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(S(2), 0))
        self.treeview.pack(side="left", fill="both", expand=True)

        try:
            from window.interface.mods_manage import COLOR_STATE_DARK, COLOR_STATE_LIGHT, TAG_CACHED, TAG_LOADED
            table = COLOR_STATE_LIGHT if core.window.style.theme.mode == "light" else COLOR_STATE_DARK
            self.treeview.tag_configure("warn", foreground=table[TAG_CACHED])
            self.treeview.tag_configure("ok", foreground=table[TAG_LOADED])
            self.treeview.tag_configure("muted", foreground=muted_foreground())
        except Exception: ...

        self.button_focus = ttkbootstrap.Button(frame_action, text="定位 Mod", width=12, bootstyle="info-outline",
                                                command=self.bin_focus)
        self.button_load = ttkbootstrap.Button(frame_action, text="加载该库 Mod", width=14, bootstyle="success-outline",
                                               command=self.bin_load)
        self.button_open = ttkbootstrap.Button(frame_action, text="打开所在目录", width=14, bootstyle="info-outline",
                                               command=self.bin_open)
        self.button_focus.pack(side="left")
        self.button_load.pack(side="left", padx=(10, 0))
        self.button_open.pack(side="left", padx=(10, 0))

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

        dialogs.center_window(self.window, width=S(900), height=S(580))
        self.window.minsize(S(640), S(380))
        self.window.deiconify()


    def _alive(self) -> bool:
        try: return bool(self.window.winfo_exists())
        except Exception: return False


    def _ui(self, func, *args):
        try: core.window.mainwindow.after(0, func, *args)
        except Exception as e: core.log.error(f"库依赖检查界面更新失败 {e.__class__} {e}", L.WINDOW)


    # ---------------------------------------------- 扫描
    def bin_scan(self, *_):
        if not containe.operation.acquire(blocking=False): return
        self.button_scan.config(state="disabled")
        self.label_status.config(text="正在扫描...")
        core.construct.taskpool.newtask(self._task_scan)


    def _task_scan(self):
        try:
            report, status = lib_check.scan(self.work), None

        except Exception as e:
            core.log.error(f"库依赖扫描失败 {e.__class__} {e}", L.WINDOW)
            report, status = None, f"扫描失败: {e.__class__.__name__}: {e}"

        finally:
            containe.operation.release()

        self._ui(self.show_report, report, status)


    # ---------------------------------------------- 列表
    def describe(self, path: str) -> tuple[str, str | None]:
        """文件的显示文本与所属 Mod 的 SHA"""
        rel = os.path.relpath(path, self.work)
        SHA = lib_check.owner_sha(path, self.work_mods)
        item = core.module.mods_index.get_item(SHA) if SHA else None
        if isinstance(item, dict):
            return f"{item.get(K.INDEX.OBJECT, '?')} / {item.get(K.INDEX.NAME, SHA)}    ({rel})", SHA
        return rel, None


    def show_report(self, report: lib_check.Report | None, status: str | None = None):
        if not self._alive(): return
        self.report = report
        self.button_scan.config(state="normal")

        tree = self.treeview
        tree.delete(*tree.get_children())
        self.nodes = {}

        if report is None:
            self.label_status.config(text=status or "扫描失败")
            self.update_buttons()
            return

        tree.insert("", "end", iid="missing", open=True, tags=("warn" if report.missing else "ok",),
                    text=f"缺失的库 ({len(report.missing)})",
                    values=("", "已加载的 Mod 引用了未声明的命名空间" if report.missing else "未发现"))

        for i, dependency in enumerate(report.missing):
            parent = f"m-{i}"
            note = f"{len(dependency.users)} 个文件引用"
            if dependency.disabled: note += f", 有 {len(dependency.disabled)} 个已禁用的副本"
            tree.insert("missing", "end", iid=parent, open=True, tags=("warn",), text=dependency.namespace,
                        values=(dependency.library or "-", note))

            for j, path in enumerate(dependency.users):
                text, SHA = self.describe(path)
                iid = f"{parent}-u-{j}"
                tree.insert(parent, "end", iid=iid, text=text, values=("", "引用方"))
                self.nodes[iid] = (KIND_USER, path, SHA)

            for j, path in enumerate(dependency.disabled):
                text, SHA = self.describe(path)
                iid = f"{parent}-d-{j}"
                loadable = bool(SHA) and core.module.mods_manage.is_local_sha(SHA)
                tree.insert(parent, "end", iid=iid, text=text, tags=("ok",),
                            values=("", "已禁用的副本, 可点击「加载该库 Mod」" if loadable else "已禁用的副本"))
                self.nodes[iid] = (KIND_DISABLED, path, SHA)

        tree.insert("", "end", iid="dup", open=True, tags=("warn" if report.duplicates else "ok",),
                    text=f"重复的库 ({len(report.duplicates)})",
                    values=("", "同一命名空间在 Mods 中有多份" if report.duplicates else "未发现"))

        for i, duplicate in enumerate(report.duplicates):
            parent = f"d-{i}"
            if duplicate.builtin: note = "加载器已自带, 请删除 Mods 中的副本"
            else: note = f"{duplicate.units} 份, 请只保留一份"
            tree.insert("dup", "end", iid=parent, open=True, tags=("warn",), text=duplicate.namespace,
                        values=(duplicate.library or "-", note))

            for j, path in enumerate(duplicate.files):
                text, SHA = self.describe(path)
                iid = f"{parent}-f-{j}"
                tree.insert(parent, "end", iid=iid, text=text, values=("", "Mods 中的副本" if duplicate.builtin else ""))
                self.nodes[iid] = (KIND_FILE, path, SHA)

            for j, path in enumerate(duplicate.builtin):
                iid = f"{parent}-b-{j}"
                tree.insert(parent, "end", iid=iid, text=os.path.relpath(path, self.work), tags=("muted",),
                            values=("", "加载器自带, 无需处理"))
                self.nodes[iid] = (KIND_FILE, path, None)

        text = f"已扫描 {report.scanned} 个 ini"
        text += ", 未发现问题" if report.is_clean() else f", 缺失 {len(report.missing)} 个、重复 {len(report.duplicates)} 个"
        if report.errors: text += f", {len(report.errors)} 个文件读取失败 (详见日志)"
        for path, reason in report.errors: core.log.warning(f"库依赖检查读取失败 {path} {reason}", L.WINDOW)
        self.label_status.config(text=text)
        self.update_buttons()


    def selected_node(self) -> tuple[str, str, str | None] | None:
        selection = self.treeview.selection()
        return self.nodes.get(selection[0]) if selection else None


    def update_buttons(self):
        if not self._alive(): return
        node = self.selected_node()
        SHA = node[2] if node else None
        local = bool(SHA) and core.module.mods_manage.is_local_sha(SHA)

        def state(enabled): return "normal" if enabled else "disabled"
        self.button_focus.config(state=state(local))
        self.button_load.config(state=state(local and node[0] == KIND_DISABLED and not containe.operation.locked()))
        self.button_open.config(state=state(node is not None))


    # ---------------------------------------------- 操作
    def bin_double(self, event):
        if self.treeview.identify_region(event.x, event.y) not in ("tree", "cell"): return
        node = self.selected_node()
        if node is None: return
        if node[2] and core.module.mods_manage.is_local_sha(node[2]): self.bin_focus()
        else: self.bin_open()


    def bin_focus(self, *_):
        node = self.selected_node()
        if node and node[2]: focus_mod(node[2])


    def bin_open(self, *_):
        node = self.selected_node()
        if node is None: return
        try: open_in_explorer(node[1])
        except Exception as e:
            core.window.messagebox.showerror(title="打开失败", message=f"{e.__class__.__name__}: {e}", parent=self.window)


    def bin_load(self, *_):
        node = self.selected_node()
        if node is None or node[0] != KIND_DISABLED or not node[2]: return
        if not containe.operation.acquire(blocking=False): return

        self.button_scan.config(state="disabled")
        self.label_status.config(text="正在加载库 Mod...")
        core.construct.taskpool.newtask(self._task_load, (node[2],))


    def _task_load(self, SHA: str):
        error = None
        try:
            core.module.mods_manage.load(SHA)
        except Exception as e:
            core.log.error(f"加载库 Mod 失败 {SHA} {e.__class__} {e}", L.WINDOW)
            error = f"{e.__class__.__name__}: {e}"
        finally:
            containe.operation.release()

        if error:
            core.window.messagebox.showerror(title="加载失败", message=error)
            self._ui(lambda: self._alive() and self.button_scan.config(state="normal"))
            return

        self._ui(self.bin_scan)


    def bin_close(self, *_):
        if containe.operation.locked():
            core.window.messagebox.showwarning(title="请稍候", message="正在执行操作, 请等待完成后再关闭", parent=self.window)
            return

        try: self.window.destroy()
        except Exception: ...
        containe.instance = None
        containe.action.release()


def open_window():
    if core.userenv.user_name is Ellipsis:
        core.window.messagebox.showerror(title="无法打开", message="请先登录用户环境")
        return

    core.window.exec_in_main_thread(LibCheckWindow)


__all__ = ["LibCheckWindow", "open_window"]
