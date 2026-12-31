# -*- coding: utf-8 -*-
"""索引检查与修复工具

扫描当前用户的 Mod 索引与原始文件是否一致, 并提供非破坏性 (或先备份) 的修复,
扫描与修复逻辑见 module.index_check。

修复修改的是磁盘上的索引文件, 完成后会重新加载内存中的索引:
否则注销时程序会把内存中的旧数据写回磁盘, 覆盖修复结果。
"""

# std
import os
import threading

# site
import ttkbootstrap

# local
import core
from constant import *
from module import index_check
from window import dialogs
from window import dpi
from window.interface.tools.cache_cleanup import muted_foreground, open_in_explorer


class containe ():
    action = threading.Lock()
    operation = threading.Lock()
    instance = None


BROKEN = "broken"
MISSING = "missing"
ORPHAN = "orphan"
TEMP = "temp"

# key, 标题, 说明, 修复按钮文字, 按钮样式
LEVELS = (
    (BROKEN, "损坏的索引文件",
     "无法解析的索引文件, 登录时会加载失败。隔离后重命名为 disabled-broken-<时间>-<原名> 保留, 程序不再加载",
     "隔离", "warning-outline"),
    (MISSING, "缺少原始文件的条目",
     "索引中有记录, 但本地没有原始文件; 可能是原版在线仓库中未下载的 Mod, 也可能是文件被误删。移除前会备份索引文件",
     "移除条目", "danger-outline"),
    (ORPHAN, "无索引的原始文件",
     f"不被任何用户索引引用的原始文件。恢复后归入对象「{index_check.RECOVERED_OBJECT}」, 可再修改为正确的信息",
     "恢复到索引", "success-outline"),
    (TEMP, "残留临时文件",
     "写入或导入中断时留下的临时文件, 可放心清理",
     "清理", "success-outline"),
)

TITLES = {key: title for key, title, *_ in LEVELS}


def _size_text(size: int) -> str:
    if size >= 1024 * 1024: return f"{size / 1024 / 1024:.2f} MiB"
    if size >= 1024: return f"{size / 1024:.1f} KiB"
    return f"{size} B"


def _user_paths() -> dict:
    user = core.userenv.user_name
    home = os.path.abspath(core.env.base.home)
    return {
        "user": user,
        "home": home,
        "user_home": os.path.join(home, user),
        "mods": os.path.abspath(core.env.directory.resources.mods),
        "backup": os.path.join(os.path.abspath(core.env.directory.resources.backup), "index", user),
    }


def reload_index() -> None:
    """重新加载当前用户的全部索引并刷新 Mods 管理"""
    core.module.mods_index.clear()
    core.module.index_manage.auto_load_all_index_file()
    core.construct.event.set_event(E.MODS_INDEX_UPDATE)


class DetailDialog (object):
    """以表格列出项目, 双击或点击按钮可在资源管理器中定位"""
    def __init__(self, parent, title: str, tips: str, columns: list[tuple[str, str, int]],
                 rows: list[tuple], paths: list[str] | None = None):
        self.paths = paths or []

        self.window = ttkbootstrap.Toplevel(title)
        self.window.withdraw()
        self.window.transient(parent)
        self.window.minsize(dpi.scale(520), dpi.scale(260))
        dialogs._set_icon(self.window)

        ttkbootstrap.Label(self.window, text=tips, anchor="w", justify="left",
                           wraplength=dpi.scale(640)).pack(side="top", fill="x", padx=10, pady=10)

        frame_option = ttkbootstrap.Frame(self.window)
        frame_option.pack(side="bottom", fill="x", padx=10, pady=(0, 10))

        frame_list = ttkbootstrap.Frame(self.window)
        frame_list.pack(side="top", fill="both", expand=True, padx=10, pady=(0, 10))

        keys = [x[0] for x in columns]
        self.treeview = ttkbootstrap.Treeview(frame_list, columns=keys, show="headings", selectmode="browse",
                                              height=min(max(len(rows), 3), 12))
        for key, heading, width in columns:
            self.treeview.heading(key, text=heading, anchor="w")
            self.treeview.column(key, width=dpi.scale(width), anchor="w")

        scrollbar = ttkbootstrap.Scrollbar(frame_list, orient="vertical", command=self.treeview.yview)
        self.treeview.config(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.treeview.pack(side="left", fill="both", expand=True)

        for index, row in enumerate(rows):
            self.treeview.insert("", "end", iid=str(index), values=row)

        if rows: self.treeview.selection_set("0")

        ttkbootstrap.Button(frame_option, text="关闭", width=10, bootstyle="warning-outline", cursor="hand2",
                            command=self.window.destroy).pack(side="right")

        if self.paths:
            self.treeview.bind("<Double-1>", self.bin_open)
            ttkbootstrap.Button(frame_option, text="打开文件所在目录", bootstyle="info-outline", cursor="hand2",
                                command=self.bin_open).pack(side="right", padx=(0, 10))

        dialogs.center_window(self.window, parent)
        self.window.deiconify()
        self.window.focus_set()


    def bin_open(self, *_):
        selection = self.treeview.selection()
        if not selection: return
        index = int(selection[0])
        if index >= len(self.paths): return

        try: open_in_explorer(self.paths[index])
        except Exception as e:
            core.window.messagebox.showerror(title="打开失败", message=f"{e.__class__.__name__}: {e}", parent=self.window)


class IndexCheck (object):
    def __init__(self):
        if not containe.action.acquire(timeout=0.01):
            # 已打开则直接置于最前, 不重复创建也不提示
            if containe.instance is not None: dialogs.bring_to_front(containe.instance.window)
            return

        containe.instance = self
        self.report: index_check.Report | None = None
        self.paths = _user_paths()

        self.window = ttkbootstrap.Toplevel("索引检查与修复")
        self.window.withdraw()
        self.window.transient(core.window.mainwindow)
        self.window.resizable(width=False, height=False)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_close)
        dialogs._set_icon(self.window)

        self.labels_count: dict[str, ttkbootstrap.Label] = {}
        self.buttons_detail: dict[str, ttkbootstrap.Button] = {}
        self.buttons_fix: dict[str, ttkbootstrap.Button] = {}
        wraplength = dpi.scale(420)

        for index, (key, title, description, action, style) in enumerate(LEVELS):
            frame = ttkbootstrap.LabelFrame(self.window, text=title)
            frame.pack(side="top", fill="x", padx=10, pady=(10 if index == 0 else 0, 10))

            button_fix = ttkbootstrap.Button(frame, text=action, width=10, bootstyle=style, cursor="hand2",
                                             command=lambda k=key: self.bin_fix(k))
            button_fix.pack(side="right", padx=(0, 10))

            button_detail = ttkbootstrap.Button(frame, text="详情", width=6, bootstyle="info-outline", cursor="hand2",
                                                command=lambda k=key: self.bin_detail(k))
            button_detail.pack(side="right", padx=10)

            frame_text = ttkbootstrap.Frame(frame)
            frame_text.pack(side="left", fill="x", expand=True)

            ttkbootstrap.Label(frame_text, text=description, anchor="w", justify="left", wraplength=wraplength,
                               foreground=muted_foreground()).pack(side="top", fill="x", padx=10, pady=(10, 0))

            label_count = ttkbootstrap.Label(frame_text, text="-", anchor="w")
            label_count.pack(side="top", fill="x", padx=10, pady=(5, 10))

            self.labels_count[key] = label_count
            self.buttons_detail[key] = button_detail
            self.buttons_fix[key] = button_fix

        self.label_warning = ttkbootstrap.Label(self.window, text="", anchor="w", justify="left",
                                                wraplength=dpi.scale(560), bootstyle="warning")
        self.label_warning.pack(side="top", fill="x", padx=10)

        self.frame_option = ttkbootstrap.Frame(self.window)
        self.frame_option.pack(side="top", fill="x", padx=10, pady=(0, 10))

        self.label_status = ttkbootstrap.Label(self.frame_option, text="", anchor="w")
        self.label_status.pack(side="left", fill="x", expand=True)

        self.button_scan = ttkbootstrap.Button(self.frame_option, text="重新扫描", width=16, bootstyle="info-outline",
                                               cursor="hand2", command=self.bin_scan)
        self.button_scan.pack(side="right")

        dialogs.center_window(self.window)
        self.window.deiconify()

        self.bin_scan()


    # ---------------------------------------------- 界面更新 (统一回到主线程)
    def _ui(self, func, *args):
        try: core.window.mainwindow.after(0, func, *args)
        except Exception as e: core.log.error(f"索引检查界面更新失败 {e.__class__} {e}", L.WINDOW)


    def _alive(self) -> bool:
        try: return bool(self.window.winfo_exists())
        except Exception: return False


    def _busy(self) -> bool:
        if containe.operation.acquire(timeout=0.01): return False
        core.window.messagebox.showerror(title="互斥动作", message="请等待当前操作完成", parent=self.window)
        return True


    def _items(self, key: str) -> list:
        if self.report is None: return []
        return {
            BROKEN: self.report.broken,
            MISSING: self.report.missing,
            ORPHAN: self.report.orphans,
            TEMP: self.report.temp_files,
        }[key]


    def _refresh_view(self, status: str = ""):
        if not self._alive(): return
        idle = not containe.operation.locked()

        for key, *_ in LEVELS:
            items = self._items(key)
            if self.report is None:
                text = "-"
            elif key == ORPHAN and items:
                text = f"{len(items)} 项, 共 {_size_text(sum(x.size for x in items))}"
            else:
                text = f"{len(items)} 项"

            self.labels_count[key].config(text=text)
            state = "normal" if idle and items else "disabled"
            self.buttons_detail[key].config(state=state)
            self.buttons_fix[key].config(state=state)

        warning = ""
        if self.report is not None and self.report.other_broken:
            warning = (f"注意: 其他用户有 {len(self.report.other_broken)} 个索引文件无法解析, "
                       "其中引用的原始文件会被误判为「无索引的原始文件」, 建议先登录对应用户修复。")
        self.label_warning.config(text=warning)
        self.label_warning.pack_configure(pady=(0, 10) if warning else 0)

        self.button_scan.config(state="normal" if idle else "disabled")
        self.label_status.config(text=status)


    # ---------------------------------------------- 扫描
    def bin_scan(self, *_):
        if self._busy(): return
        self.report = None
        self._refresh_view("正在扫描...")
        core.construct.taskpool.newtask(self._task_scan)


    def _scan(self) -> str:
        try:
            self.report = index_check.scan(self.paths["home"], self.paths["user"], self.paths["mods"])

        except Exception as e:
            core.log.error(f"索引扫描失败 {e.__class__} {e}", L.WINDOW)
            self.report = None
            return f"扫描失败: {e.__class__.__name__}: {e}"

        if self.report.is_clean(): return "扫描完成, 未发现问题"
        return "扫描完成"


    def _task_scan(self):
        try: status = self._scan()
        finally: containe.operation.release()
        self._ui(self._refresh_view, status)


    # ---------------------------------------------- 详情
    def bin_detail(self, key: str):
        items = self._items(key)
        if not items: return
        title = TITLES[key]

        if key == BROKEN:
            columns = [("file", "文件", 300), ("reason", "原因", 340)]
            rows = [(os.path.basename(x.path), x.reason) for x in items]
            paths = [x.path for x in items]
        elif key == MISSING:
            columns = [("sha", "SHA", 200), ("object", "对象", 150), ("name", "名称", 150), ("file", "索引文件", 140)]
            rows = [(x.sha, x.object, x.name, os.path.basename(x.index_path)) for x in items]
            paths = [x.index_path for x in items]
        elif key == ORPHAN:
            columns = [("sha", "SHA", 340), ("type", "类型", 100), ("size", "大小", 120)]
            rows = [(x.sha, x.type or "无法识别", _size_text(x.size)) for x in items]
            paths = [x.path for x in items]
        else:
            columns = [("file", "文件", 300), ("dir", "所在目录", 340)]
            rows = [(os.path.basename(x), os.path.dirname(x)) for x in items]
            paths = list(items)

        DetailDialog(self.window, title, f"共 {len(items)} 项, 双击可在资源管理器中定位。", columns, rows, paths)


    # ---------------------------------------------- 修复
    def bin_fix(self, key: str):
        items = list(self._items(key))
        if not items: return
        title = TITLES[key]

        if key == BROKEN:
            message = f"将隔离 {len(items)} 个损坏的索引文件 (重命名后保留, 不再加载)。\n其中的 Mod 信息需要手动从隔离文件中恢复。\n是否继续?"
        elif key == MISSING:
            message = (f"将从索引中移除 {len(items)} 个缺少原始文件的条目。\n"
                       f"修改前会备份索引文件到:\n{self.paths['backup']}\n\n是否继续?")
        elif key == ORPHAN:
            unknown = sum(1 for x in items if not x.type)
            message = (f"将 {len(items) - unknown} 个原始文件恢复到索引 {index_check.RECOVERED_INDEX_NAME}, "
                       f"归入对象「{index_check.RECOVERED_OBJECT}」。")
            if unknown: message += f"\n另有 {unknown} 个文件无法识别类型, 将跳过。"
            message += "\n是否继续?"
        else:
            message = f"将删除 {len(items)} 个残留临时文件。\n是否继续?"

        if not core.window.messagebox.askyesno(title=title, message=message, parent=self.window): return
        if self._busy(): return

        self._refresh_view(f"正在处理{title}...")
        core.construct.taskpool.newtask(self._task_fix, (key, items))


    def _task_fix(self, key: str, items: list):
        title = TITLES[key]
        done, failed = 0, []
        changed_index = False

        try:
            try:
                if key == BROKEN:
                    moved, failed = index_check.quarantine_broken([x.path for x in items])
                    done, changed_index = len(moved), bool(moved)

                elif key == MISSING:
                    done, failed = index_check.remove_missing(items, self.paths["mods"], self.paths["backup"])
                    changed_index = done > 0

                elif key == ORPHAN:
                    done, failed = index_check.recover_orphans(items, self.report.index_dir)
                    changed_index = done > 0

                else:
                    allowed = [self.report.index_dir, self.paths["user_home"], self.paths["mods"]]
                    done, failed = index_check.remove_temp_files(items, allowed)

            except Exception as e:
                core.log.error(f"{title}处理失败 {e.__class__} {e}", L.WINDOW)
                failed.append(("-", f"{e.__class__.__name__}: {e}"))

            # 磁盘上的索引已变化: 重新加载内存中的索引, 避免注销时被旧数据覆盖
            if changed_index:
                try:
                    reload_index()
                except Exception as e:
                    core.log.error(f"修复后重新加载索引失败 {e.__class__} {e}", L.WINDOW)
                    failed.append(("-", f"重新加载索引失败, 请注销后重新登录: {e.__class__.__name__}: {e}"))

            self._scan()

        finally:
            containe.operation.release()

        status = f"已处理{title} {done} 项" + (f", {len(failed)} 项失败" if failed else "")
        core.log.info(f"索引检查与修复: {status}", L.WINDOW)
        self._ui(self._refresh_view, status)
        if failed: self._ui(self._show_failed, title, failed)


    def _show_failed(self, title: str, failed: list[tuple[str, str]]):
        if not self._alive(): return
        # 失败项目均为文件路径时才提供定位 (恢复孤立文件的失败项目为 SHA)
        paths = [x for x, _ in failed]
        locatable = all(os.path.isabs(x) for x in paths)
        DetailDialog(self.window, f"{title}处理失败", f"以下 {len(failed)} 项未能处理:",
                     [("item", "项目", 320), ("reason", "原因", 320)],
                     [(os.path.basename(x) if locatable else x, reason) for x, reason in failed],
                     paths if locatable else None)


    def bin_close(self, *_):
        if containe.operation.locked():
            core.window.messagebox.showwarning(title="请稍候", message="正在执行操作, 请等待完成后再关闭", parent=self.window)
            return

        self.window.destroy()
        containe.action.release()


__all__ = ["IndexCheck", "reload_index"]
