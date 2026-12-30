# -*- coding: utf-8 -*-
"""Mod 批量导出 / 导入工具窗口

导出: 按 分类/对象 目录结构复制原始 Mod 文件 (使用索引中的 name + type 命名),
      可选附带预览图与缩略图; 不解压缓存, 可随时取消
导入: 识别导出包 (清单或目录结构), 复制回 resources/mods 并恢复索引、分类、预览图与缩略图
"""

# std
import os
import time
import threading
import tkinter
import tkinter.filedialog

# site
import ttkbootstrap

# local
import core
from window import dialogs, dpi
from constant import *


class container ():
    action = threading.Lock()
    instance = None


class _ScrollFrame (ttkbootstrap.Frame):
    """可纵向滚动的容器, 内容放在 self.inner 中"""
    def __init__(self, master, height: int, **kwds):
        super().__init__(master, **kwds)

        self.canvas = tkinter.Canvas(self, highlightthickness=0, borderwidth=0, height=height)
        self.scrollbar = ttkbootstrap.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttkbootstrap.Frame(self.canvas)

        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.inner.bind("<Configure>", lambda *_: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._window, width=e.width))

        self.canvas.bind("<Enter>", lambda *_: self.canvas.bind_all("<MouseWheel>", self._on_wheel))
        self.canvas.bind("<Leave>", lambda *_: self.canvas.unbind_all("<MouseWheel>"))
        try: self.canvas.configure(background=core.window.style.colors.bg)
        except Exception: ...


    def _on_wheel(self, event):
        if self.canvas.yview() == (0.0, 1.0): return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")


def _muted_foreground(ratio: float = 0.68) -> str:
    try:
        colors = ttkbootstrap.Style().colors
        fg, bg = colors.fg.lstrip("#"), colors.bg.lstrip("#")
        mix = [round(int(fg[i:i + 2], 16) * ratio + int(bg[i:i + 2], 16) * (1 - ratio)) for i in (0, 2, 4)]
        return "#%02x%02x%02x" % tuple(mix)
    except Exception:
        return "gray"


def _size_text(size: int) -> str:
    if size >= 1024 * 1024 * 1024: return f"{size / 1024 / 1024 / 1024:.2f} GiB"
    return f"{size / 1024 / 1024:.2f} MiB"


def _bind_wrap(label, container, reserved=lambda: 0, minimum: int = 80, margin: int = 0):
    """按容器宽度为 label 设置自动换行宽度, reserved 为同行其他控件占用的宽度"""
    def on_configure(event):
        try: extra = reserved() if callable(reserved) else reserved
        except Exception: extra = 0
        width = max(dpi.scale(minimum), event.width - extra - margin)
        if int(label.cget("wraplength") or 0) != width:
            label.configure(wraplength=width)

    container.bind("<Configure>", on_configure, add="+")


def default_new_user_name(source_user: str) -> str:
    """根据导出包来源用户名生成可用的新用户名"""
    verify = core.module.user_manage.verify_user_name
    base = (source_user or "").strip() or "导入用户"

    error = verify(base)
    if not error: return base

    if "已存在" in error:
        for index in range(2, 100):
            candidate = f"{base}_{index}"
            if not verify(candidate): return candidate

    base = "导入用户"
    if not verify(base): return base
    for index in range(2, 100):
        candidate = f"{base}_{index}"
        if not verify(candidate): return candidate
    return base


class TargetUserDialog (object):
    """未登录导入时选择目标用户 (已有用户或新建用户)"""
    def __init__(self, parent, info: dict):
        self.result: dict | None = None
        self.parent = parent
        self.info = info
        self.users = list(core.module.user_manage.get_user_list())
        stats = info.get("stats") or {}

        self.window = ttkbootstrap.Toplevel("选择导入目标用户")
        self.window.withdraw()
        self.window.transient(parent)
        self.window.resizable(False, False)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_cancel)
        dialogs._set_icon(self.window)

        pad = dpi.scale(6)
        muted = _muted_foreground()

        frame = ttkbootstrap.Frame(self.window, padding=12)
        frame.pack(side="top", fill="both", expand=True)

        self.var_mode = tkinter.StringVar(value="existing" if self.users else "new")
        self.var_existing = tkinter.StringVar(value=self.users[0] if self.users else "")
        self.var_new = tkinter.StringVar(value=default_new_user_name(stats.get("source_user", "")))
        self.var_auto = tkinter.BooleanVar(value=False)

        source_user = (stats.get("source_user") or "").strip()
        ttkbootstrap.Label(frame, text=f"导出包来源用户: {source_user or '未知'}", foreground=muted).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, pad))

        if self.users:
            ttkbootstrap.Radiobutton(frame, text="导入到已有用户", variable=self.var_mode, value="existing",
                                     cursor="hand2").grid(row=1, column=0, sticky="w", pady=pad)
            ttkbootstrap.Combobox(frame, textvariable=self.var_existing, values=self.users, state="readonly",
                                  width=30).grid(row=1, column=1, sticky="ew", padx=(pad, 0), pady=pad)
            ttkbootstrap.Radiobutton(frame, text="新建用户", variable=self.var_mode, value="new",
                                     cursor="hand2").grid(row=2, column=0, sticky="w", pady=pad)
        else:
            ttkbootstrap.Label(frame, text="当前没有任何用户, 将自动创建新用户", foreground=muted).grid(
                row=1, column=0, columnspan=2, sticky="w", pady=(0, pad))

        entry_new = ttkbootstrap.Entry(frame, textvariable=self.var_new, width=32)
        if self.users: entry_new.grid(row=2, column=1, sticky="ew", padx=(pad, 0), pady=pad)
        else: entry_new.grid(row=2, column=0, columnspan=2, sticky="ew", pady=pad)

        row = 3
        extras = []
        if stats.get("description"): extras.append("描述")
        if stats.get("picture"): extras.append("头像")
        if extras:
            ttkbootstrap.Label(frame, text=f"新建用户时将使用导出包中的{'与'.join(extras)}", foreground=muted).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(0, pad))
            row += 1

        ttkbootstrap.Checkbutton(frame, text="导入完成后自动登录该用户", variable=self.var_auto,
                                 cursor="hand2").grid(row=row, column=0, columnspan=2, sticky="w", pady=pad)
        row += 1

        self.label_error = ttkbootstrap.Label(frame, text="", bootstyle="danger")
        self.label_error.grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, pad))
        row += 1

        frame_buttons = ttkbootstrap.Frame(frame)
        frame_buttons.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(pad, 0))
        ttkbootstrap.Button(frame_buttons, text="开始导入", width=12, bootstyle="success", cursor="hand2",
                            command=self.bin_ok).pack(side="right")
        ttkbootstrap.Button(frame_buttons, text="取消", width=10, bootstyle="warning-outline", cursor="hand2",
                            command=self.bin_cancel).pack(side="right", padx=(0, pad))

        dialogs.center_window(self.window, parent)
        self.window.deiconify()
        self.window.grab_set()
        self.window.focus_set()
        parent.wait_window(self.window)


    def bin_ok(self, *_):
        mode = "new" if not self.users else self.var_mode.get()
        if mode == "existing":
            name = self.var_existing.get().strip()
            if name not in self.users:
                self.label_error.config(text="请选择要导入的已有用户")
                return
        else:
            name = self.var_new.get().strip()
            error = core.module.user_manage.verify_user_name(name)
            if error:
                self.label_error.config(text=error.replace("\n", " "))
                return

        self.result = {"mode": mode, "name": name, "auto_login": bool(self.var_auto.get())}
        self.window.destroy()


    def bin_cancel(self, *_):
        self.result = None
        try: self.window.destroy()
        except Exception: ...


class ModPackTool (object):
    def __init__(self):
        if not container.action.acquire(blocking=False):
            # 已打开则直接置于最前, 不重复创建也不提示
            if container.instance is not None: dialogs.bring_to_front(container.instance.window)
            return

        container.instance = self

        self.busy = False
        self.mode = ""
        self.cancel_event: threading.Event | None = None
        self.export_result_path: str | None = None
        self.inspect_info: dict | None = None
        self.inspect_path: str | None = None
        self.class_vars: dict[str, tkinter.BooleanVar] = {}
        self.offline = core.userenv.user_name is Ellipsis
        self.pending_auto_login = False
        self.pending_target_user: str | None = None

        self.window = ttkbootstrap.Toplevel("Mod 批量导入" if self.offline else "Mod 批量导出 / 导入")
        self.window.withdraw()
        self.window.transient(core.window.mainwindow)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_close)
        dialogs._set_icon(self.window)

        self.notebook = ttkbootstrap.Notebook(self.window)
        self.notebook.pack(side="top", fill="both", expand=True, padx=10, pady=10)

        if not self.offline:
            self.tab_export = ttkbootstrap.Frame(self.notebook, padding=10)
            self.notebook.add(self.tab_export, text=" 导出 ")

        self.tab_import = ttkbootstrap.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab_import, text=" 导入 ")

        if not self.offline: self._build_export(self.tab_export)
        self._build_import(self.tab_import)

        self._apply_geometry()
        self.window.deiconify()
        self.window.focus_set()


    def _compact_layout(self):
        """工作区高度非常紧张时收紧各处内边距, 为中间内容腾出空间"""
        if getattr(self, "_compact", False): return
        self._compact = True
        self.notebook.pack_configure(pady=4)
        for name in ("tab_export", "tab_import"):
            tab = getattr(self, name, None)
            if tab is None: continue
            tab.configure(padding=5)
            for child in tab.winfo_children():
                if isinstance(child, ttkbootstrap.LabelFrame):
                    child.configure(padding=5)


    def _apply_geometry(self):
        """按内容和屏幕可用区域自适应窗口大小; 空间不足时压缩分类列表并允许滚动"""
        self.window.update_idletasks()
        max_w, max_h = dialogs.max_window_size(self.window)

        list_min = dpi.scale(48)
        has_list = hasattr(self, "scroll_classes")
        if has_list:
            canvas = self.scroll_classes.canvas
            natural_list = int(canvas.cget("height"))
            fixed_h = self.window.winfo_reqheight() - natural_list
            if fixed_h + list_min > max_h:
                self._compact_layout()
                self.window.update_idletasks()
                fixed_h = self.window.winfo_reqheight() - natural_list
            available = max(list_min, max_h - fixed_h)
            new_list = max(list_min, min(natural_list, available))
            if new_list != natural_list:
                canvas.configure(height=new_list)
                self.window.update_idletasks()

        width = min(self.window.winfo_reqwidth(), max_w)
        height = min(self.window.winfo_reqheight(), max_h)
        dialogs.center_window(self.window, width=width, height=height)

        # 宽度最小值按不可换行的控件估算, 再小会导致按钮/勾选项被裁掉
        content_w = getattr(self, "_min_abs_w", 0)
        for part in getattr(self, "_min_width_parts", []):
            content_w = max(content_w, part.winfo_reqwidth())
        min_w = min(width, max(dpi.scale(360), content_w + dpi.scale(56)))
        if has_list:
            fixed_h = self.window.winfo_reqheight() - int(canvas.cget("height"))
            min_h = min(height, fixed_h + list_min)
        else:
            min_h = min(height, dpi.scale(320))
        self.window.minsize(min_w, max(dpi.scale(120), min_h))


    # ================================================================ 导出页
    def _build_export(self, master):
        pad = dpi.scale(6)
        muted = _muted_foreground()

        frame_dest = ttkbootstrap.LabelFrame(master, text="导出位置", padding=10)

        frame_dest.columnconfigure(1, weight=1)

        label_dest = ttkbootstrap.Label(frame_dest, text="导出到文件夹")
        label_dest.grid(row=0, column=0, sticky="w", pady=(0, pad))
        self.var_export_dest = tkinter.StringVar()
        default_dest = os.path.join(os.path.expanduser("~"), "Desktop")
        if os.path.isdir(default_dest): self.var_export_dest.set(default_dest)
        self.entry_export_dest = ttkbootstrap.Entry(frame_dest, textvariable=self.var_export_dest, width=52)
        self.entry_export_dest.grid(row=0, column=1, sticky="ew", padx=(0, pad), pady=(0, pad))
        self.button_export_dest = ttkbootstrap.Button(frame_dest, text="浏览...", width=9, bootstyle="info-outline",
                                                      cursor="hand2", command=self.bin_browse_export_dest)
        self.button_export_dest.grid(row=0, column=2, pady=(0, pad))

        ttkbootstrap.Label(frame_dest, text="导出包名称").grid(row=1, column=0, sticky="w")
        user_name = core.userenv.user_name
        prefix = core.module.modpack.safe_component(user_name, "") if isinstance(user_name, str) else ""
        default_name = f"{prefix + '_' if prefix else ''}ModPack_{time.strftime('%Y%m%d_%H%M%S')}"
        self.var_export_name = tkinter.StringVar(value=default_name)
        self.entry_export_name = ttkbootstrap.Entry(frame_dest, textvariable=self.var_export_name)
        self.entry_export_name.grid(row=1, column=1, sticky="ew", padx=(0, pad))
        label_layout = ttkbootstrap.Label(frame_dest, text="包内为 分类/对象/文件", foreground=muted, justify="left")
        label_layout.grid(row=2, column=1, columnspan=2, sticky="w", pady=(pad, 0))
        _bind_wrap(label_layout, frame_dest,
                   reserved=lambda: label_dest.winfo_reqwidth() + dpi.scale(20),
                   minimum=90, margin=dpi.scale(34))

        frame_range = ttkbootstrap.LabelFrame(master, text="导出范围 (对象归入其第一个分类)", padding=10)

        frame_range_top = ttkbootstrap.Frame(frame_range)
        frame_range_top.pack(side="top", fill="x", pady=(0, pad))
        ttkbootstrap.Label(frame_range_top, text="勾选要导出的分类", foreground=muted).pack(side="left")
        ttkbootstrap.Button(frame_range_top, text="全不选", width=7, bootstyle="secondary-outline", cursor="hand2",
                            command=lambda: self._toggle_classes(False)).pack(side="right")
        ttkbootstrap.Button(frame_range_top, text="全选", width=7, bootstyle="secondary-outline", cursor="hand2",
                            command=lambda: self._toggle_classes(True)).pack(side="right", padx=(0, pad))

        self.scroll_classes = _ScrollFrame(frame_range, height=dpi.scale(110))
        self.scroll_classes.pack(side="top", fill="both", expand=True)

        try: classes = core.module.mods_manage.get_class_list()
        except Exception: classes = []

        if not classes:
            ttkbootstrap.Label(self.scroll_classes.inner, text="当前用户没有可导出的分类", foreground=muted).pack(
                side="top", anchor="w", padx=4, pady=4)
        for class_ in classes:
            var = tkinter.BooleanVar(value=True)
            self.class_vars[class_] = var
            ttkbootstrap.Checkbutton(self.scroll_classes.inner, text=class_, variable=var, cursor="hand2").pack(
                side="top", anchor="w", padx=4)

        frame_extra = ttkbootstrap.LabelFrame(master, text="附加内容", padding=10)

        self.var_export_preview = tkinter.BooleanVar(value=True)
        self.var_export_thumbnail = tkinter.BooleanVar(value=True)
        frame_export_checks = ttkbootstrap.Frame(frame_extra)
        frame_export_checks.pack(side="top", fill="x")
        check_preview = ttkbootstrap.Checkbutton(frame_export_checks, text="包含预览图 (_preview)",
                                                 variable=self.var_export_preview, cursor="hand2")
        check_preview.pack(side="left", padx=(0, dpi.scale(18)))
        check_thumbnail = ttkbootstrap.Checkbutton(frame_export_checks, text="包含缩略图 (_thumbnail)",
                                                   variable=self.var_export_thumbnail, cursor="hand2")
        check_thumbnail.pack(side="left")
        label_export_hint = ttkbootstrap.Label(frame_extra, text="直接复制原始 Mod 文件, 不解压缓存", foreground=muted,
                                               justify="left")
        label_export_hint.pack(side="top", anchor="w", pady=(pad, 0))
        _bind_wrap(label_export_hint, frame_extra, minimum=90, margin=dpi.scale(24))

        frame_action = ttkbootstrap.Frame(master)

        # 先固定底部操作区与附加内容, 中间的分类列表占据剩余空间; 窗口缩小时按钮与进度条不会被裁掉
        frame_action.pack(side="bottom", fill="x", pady=(dpi.scale(10), 0))
        frame_extra.pack(side="bottom", fill="x", pady=(dpi.scale(10), 0))
        frame_dest.pack(side="top", fill="x")
        frame_range.pack(side="top", fill="both", expand=True, pady=(dpi.scale(10), 0))

        self.progress_export = ttkbootstrap.Progressbar(frame_action, maximum=100, value=0)
        self.progress_export.pack(side="top", fill="x", pady=(0, pad))
        self.label_export_status = ttkbootstrap.Label(frame_action, text="就绪", anchor="w")
        self.label_export_status.pack(side="top", fill="x", pady=(0, pad))

        frame_buttons = ttkbootstrap.Frame(frame_action)
        frame_buttons.pack(side="top", fill="x")
        self.button_export_start = ttkbootstrap.Button(frame_buttons, text="开始导出", width=12, bootstyle="success",
                                                       cursor="hand2", command=self.bin_export_start)
        self.button_export_start.pack(side="left")
        self.button_export_cancel = ttkbootstrap.Button(frame_buttons, text="取消", width=8, bootstyle="danger-outline",
                                                        cursor="hand2", command=self.bin_cancel, state="disabled")
        self.button_export_cancel.pack(side="left", padx=(pad, 0))
        self.button_export_open = ttkbootstrap.Button(frame_buttons, text="打开导出目录", width=14,
                                                      bootstyle="info-outline", cursor="hand2", state="disabled",
                                                      command=self.bin_open_export_dir)
        self.button_export_open.pack(side="right")

        # 供自适应最小宽度参考: 同行并排且不能换行的控件
        self._min_width_parts = list(getattr(self, "_min_width_parts", [])) + [
            frame_buttons, frame_range_top, frame_export_checks]
        self._min_abs_w = max(getattr(self, "_min_abs_w", 0),
                              label_dest.winfo_reqwidth() + self.button_export_dest.winfo_reqwidth() + dpi.scale(160))


    def _ensure_import_fits(self):
        """包内容说明变长时适当增高窗口, 避免底部选项与按钮被挤出"""
        if not self._alive() or self.window.winfo_width() <= 1: return
        try:
            self.window.update_idletasks()
            max_w, max_h = dialogs.max_window_size(self.window)
            w, h = self.window.winfo_width(), self.window.winfo_height()
            need_h = min(self.window.winfo_reqheight(), max_h)
            if need_h <= h: return

            area_x, area_y, area_w, area_h = dialogs.work_area(self.window)
            frame_h = dpi.scale(dialogs.FRAME_HEIGHT_RESERVE)
            x = min(max(area_x, self.window.winfo_x()), area_x + max(0, area_w - w - dpi.scale(dialogs.FRAME_WIDTH_RESERVE)))
            y = self.window.winfo_y()
            y = min(max(area_y, y), area_y + max(0, area_h - need_h - frame_h))
            self.window.geometry(f"{w}x{need_h}+{x}+{y}")
        except Exception:
            ...


    def _toggle_classes(self, value: bool):
        for var in self.class_vars.values(): var.set(value)


    def bin_browse_export_dest(self, *_):
        current = self.var_export_dest.get().strip()
        initial = current if os.path.isdir(current) else None
        path = tkinter.filedialog.askdirectory(title="选择导出位置", initialdir=initial, parent=self.window)
        if path: self.var_export_dest.set(os.path.normpath(path))


    def bin_open_export_dir(self, *_):
        path = self.export_result_path
        if not path or not os.path.isdir(path): return
        try: os.startfile(path)
        except Exception as e: core.window.messagebox.showerror(title="打开失败", message=f"{e.__class__.__name__}: {e}", parent=self.window)


    def bin_export_start(self, *_):
        if self.busy: return
        modpack = core.module.modpack

        dest = self.var_export_dest.get().strip()
        if not dest:
            core.window.messagebox.showwarning(title="缺少导出位置", message="请选择导出到的文件夹", parent=self.window)
            return

        package_name = modpack.safe_component(self.var_export_name.get().strip(), "")
        if not package_name:
            core.window.messagebox.showwarning(title="包名无效", message="请输入有效的导出包名称", parent=self.window)
            return
        if package_name != self.var_export_name.get().strip():
            self.var_export_name.set(package_name)

        selected = [c for c, var in self.class_vars.items() if var.get()]
        if not selected:
            core.window.messagebox.showwarning(title="未选择分类", message="请至少勾选一个要导出的分类", parent=self.window)
            return

        overwrite = False
        target = os.path.join(os.path.abspath(dest), package_name)
        if os.path.lexists(target):
            if not core.window.messagebox.askyesno(title="导出包已存在",
                                                   message=f"目标文件夹已存在:\n{target}\n\n是否覆盖原有内容?",
                                                   parent=self.window):
                return
            overwrite = True

        self._begin("export")
        self.progress_export.configure(value=0)
        self.export_result_path = None
        self.button_export_open.configure(state="disabled")
        self.label_export_status.config(text="正在准备导出...")

        core.construct.taskpool.newtask(self._task_export, (dest, package_name, selected,
                                                            self.var_export_preview.get(), self.var_export_thumbnail.get(),
                                                            overwrite, self.cancel_event))


    def _task_export(self, dest, package_name, selected, include_preview, include_thumbnail, overwrite, cancel):
        try:
            result = core.module.modpack.export_package(dest, package_name, selected, include_preview, include_thumbnail,
                                                        overwrite, progress=self._export_progress, cancel=cancel)
        except Exception as e:
            core.log.error(f"导出失败 {e.__class__.__name__}: {e}", L.WINDOW)
            self._ui(self._export_done, None, e)
        else:
            self._ui(self._export_done, result, None)


    def _export_progress(self, done_bytes, total_bytes, done_files, total_files, current):
        self._ui(self._update_export_progress, done_bytes, total_bytes, done_files, total_files, current)


    def _update_export_progress(self, done_bytes, total_bytes, done_files, total_files, current):
        if not self._alive() or not self.busy: return
        percent = (done_bytes / total_bytes * 100) if total_bytes else 100
        self.progress_export.configure(value=min(100, percent))
        text = f"正在导出 {done_files}/{total_files} 个文件  {_size_text(done_bytes)} / {_size_text(total_bytes)} ({percent:.1f}%)"
        self.label_export_status.config(text=text)


    def _export_done(self, result, error):
        if not self._alive(): return
        self._end()

        if error is not None:
            message = str(error) if isinstance(error, core.module.modpack.ModPackError) else f"{error.__class__.__name__}: {error}"
            self.label_export_status.config(text=f"导出失败: {message}")
            self.progress_export.configure(value=0)
            core.window.messagebox.showerror(title="导出失败", message=message, parent=self.window)
            return

        if result["cancelled"]:
            self.progress_export.configure(value=0)
            self.label_export_status.config(text="已取消导出")
            core.window.messagebox.showinfo(title="导出已取消", message="已取消导出, 未生成导出包", parent=self.window)
            return

        path = result["package_path"]
        self.export_result_path = path
        self.button_export_open.configure(state="normal")
        self.progress_export.configure(value=100)

        status = f"导出完成: {result['exported']} 个 Mod"
        if result["previews"]: status += f", {result['previews']} 张预览图"
        if result["thumbnails"]: status += f", {result['thumbnails']} 张缩略图"
        if result["failed"]: status += f", {len(result['failed'])} 个文件失败"
        self.label_export_status.config(text=status)

        message = f"导出完成, 共 {result['exported']} 个 Mod\n位置: {path}"
        if result["previews"] or result["thumbnails"]:
            message += f"\n附带: 预览图 {result['previews']} 张, 缩略图 {result['thumbnails']} 张"

        if result["failed"]:
            message += f"\n\n以下 {len(result['failed'])} 个文件复制失败:\n"
            message += "\n".join(f"{rel}: {reason}" for rel, reason in result["failed"][:10])
            if len(result["failed"]) > 10: message += "\n..."
            core.window.messagebox.showwarning(title="导出完成 (部分失败)", message=message, parent=self.window)
        else:
            core.window.messagebox.showinfo(title="导出完成", message=message, parent=self.window)


    # ================================================================ 导入页
    def _build_import(self, master):
        pad = dpi.scale(6)
        muted = _muted_foreground()

        frame_package = ttkbootstrap.LabelFrame(master, text="导出包", padding=10)
        frame_package.columnconfigure(1, weight=1)

        label_path = ttkbootstrap.Label(frame_package, text="导出包文件夹")
        label_path.grid(row=0, column=0, sticky="w")
        self.var_import_path = tkinter.StringVar()
        self.entry_import_path = ttkbootstrap.Entry(frame_package, textvariable=self.var_import_path, width=52)
        self.entry_import_path.grid(row=0, column=1, sticky="ew", padx=(0, pad))
        self.button_import_browse = ttkbootstrap.Button(frame_package, text="浏览...", width=9, bootstyle="info-outline",
                                                        cursor="hand2", command=self.bin_browse_import_path)
        self.button_import_browse.grid(row=0, column=2, padx=(0, pad))
        self.button_import_inspect = ttkbootstrap.Button(frame_package, text="识别", width=9, bootstyle="secondary-outline",
                                                         cursor="hand2", command=self.bin_inspect)
        self.button_import_inspect.grid(row=0, column=3)

        label_path_hint = ttkbootstrap.Label(frame_package, text="选择包含 _manifest.json 的导出包文件夹",
                                             foreground=muted, justify="left")
        label_path_hint.grid(row=1, column=1, columnspan=3, sticky="w", pady=(pad, 0))
        _bind_wrap(label_path_hint, frame_package,
                   reserved=lambda: label_path.winfo_reqwidth() + dpi.scale(20),
                   minimum=90, margin=dpi.scale(34))

        frame_summary = ttkbootstrap.LabelFrame(master, text="包内容", padding=10)

        self.var_import_summary = tkinter.StringVar(value="尚未选择导出包")
        label_summary = ttkbootstrap.Label(frame_summary, textvariable=self.var_import_summary, justify="left", anchor="w",
                                           wraplength=dpi.scale(620))
        self.label_summary = label_summary
        label_summary.pack(side="top", fill="x")
        _bind_wrap(label_summary, frame_summary, minimum=120, margin=dpi.scale(24))
        self.var_import_summary.trace_add("write", lambda *_: self._ui(self._ensure_import_fits))

        frame_extra = ttkbootstrap.LabelFrame(master, text="导入选项", padding=10)

        self.var_import_preview = tkinter.BooleanVar(value=True)
        self.var_import_thumbnail = tkinter.BooleanVar(value=True)
        frame_import_checks = ttkbootstrap.Frame(frame_extra)
        frame_import_checks.pack(side="top", fill="x")
        check_import_preview = ttkbootstrap.Checkbutton(frame_import_checks, text="还原预览图",
                                                        variable=self.var_import_preview, cursor="hand2")
        check_import_preview.pack(side="left", padx=(0, dpi.scale(18)))
        check_import_thumbnail = ttkbootstrap.Checkbutton(frame_import_checks, text="还原缩略图",
                                                          variable=self.var_import_thumbnail, cursor="hand2")
        check_import_thumbnail.pack(side="left")
        label_import_hint = ttkbootstrap.Label(frame_extra, text="已存在的 Mod / 预览图 / 缩略图不会被覆盖, 仅追加缺失内容",
                                               foreground=muted, justify="left")
        label_import_hint.pack(side="top", anchor="w", pady=(pad, 0))
        _bind_wrap(label_import_hint, frame_extra, minimum=90, margin=dpi.scale(24))

        frame_action = ttkbootstrap.Frame(master)

        # 先固定底部操作区与导入选项, 窗口较矮时优先保证按钮与选项可见
        frame_action.pack(side="bottom", fill="x", pady=(dpi.scale(10), 0))
        frame_extra.pack(side="bottom", fill="x", pady=(dpi.scale(10), 0))
        frame_package.pack(side="top", fill="x")
        frame_summary.pack(side="top", fill="x", pady=(dpi.scale(10), 0))

        self.progress_import = ttkbootstrap.Progressbar(frame_action, maximum=100, value=0)
        self.progress_import.pack(side="top", fill="x", pady=(0, pad))
        self.label_import_status = ttkbootstrap.Label(frame_action, text="就绪", anchor="w")
        self.label_import_status.pack(side="top", fill="x", pady=(0, pad))

        frame_buttons = ttkbootstrap.Frame(frame_action)
        frame_buttons.pack(side="top", fill="x")
        self.button_import_start = ttkbootstrap.Button(frame_buttons, text="开始导入", width=12, bootstyle="success",
                                                       cursor="hand2", command=self.bin_import_start)
        self.button_import_start.pack(side="left")
        self.button_import_cancel = ttkbootstrap.Button(frame_buttons, text="取消", width=8, bootstyle="danger-outline",
                                                        cursor="hand2", command=self.bin_cancel, state="disabled")
        self.button_import_cancel.pack(side="left", padx=(pad, 0))

        # 供自适应最小宽度参考: 同行并排且不能换行的控件
        self._min_width_parts = list(getattr(self, "_min_width_parts", [])) + [
            frame_buttons, frame_import_checks]
        self._min_abs_w = max(getattr(self, "_min_abs_w", 0),
                              label_path.winfo_reqwidth() + self.button_import_browse.winfo_reqwidth()
                              + self.button_import_inspect.winfo_reqwidth() + dpi.scale(160))


    def bin_browse_import_path(self, *_):
        current = self.var_import_path.get().strip()
        fallback_dir = self.var_export_dest.get().strip() if hasattr(self, "var_export_dest") else ""
        initial = current if os.path.isdir(current) else fallback_dir
        path = tkinter.filedialog.askdirectory(title="选择导出包文件夹", initialdir=initial if os.path.isdir(initial) else None,
                                                parent=self.window)
        if not path: return
        self.var_import_path.set(os.path.normpath(path))
        self.bin_inspect()


    def bin_inspect(self, *_):
        if self.busy: return
        path = self.var_import_path.get().strip()
        if not path:
            core.window.messagebox.showwarning(title="缺少导出包", message="请选择导出包文件夹", parent=self.window)
            return

        self.inspect_info = None
        self.inspect_path = None
        self.var_import_summary.set("正在识别导出包...")
        self.label_import_status.config(text="正在识别...")
        core.construct.taskpool.newtask(self._task_inspect, (path,))


    def _task_inspect(self, path):
        try:
            info = core.module.modpack.inspect_package(path)
        except Exception as e:
            self._ui(self._inspect_done, path, None, e)
        else:
            self._ui(self._inspect_done, path, info, None)


    def _inspect_done(self, path, info, error):
        if not self._alive(): return
        if error is not None:
            message = str(error) if isinstance(error, core.module.modpack.ModPackError) else f"{error.__class__.__name__}: {error}"
            self.var_import_summary.set(f"无法识别: {message}")
            self.label_import_status.config(text="识别失败")
            return

        self.inspect_info = info
        self.inspect_path = os.path.abspath(path)
        stats = info["stats"]
        self.var_import_summary.set(self._format_inspect(info))
        self.label_import_status.config(text="识别完成")


    @staticmethod
    def _format_inspect(info: dict) -> str:
        stats = info["stats"]
        lines = []
        if stats["fallback"]:
            lines.append("未找到 _manifest.json, 将按 分类/对象/文件 目录结构识别")
            if stats["total"] == 0: lines.append("未识别到任何可导入的文件")
        else:
            source = stats["source_user"] or "-"
            created = stats["created"] or "-"
            lines.append(f"来源用户: {source}    创建时间: {created}")
            extras = []
            if stats.get("description"): extras.append("描述")
            if stats.get("picture"): extras.append("头像")
            if extras: lines.append(f"附带用户资料: {'、'.join(extras)} (新建用户时使用)")

        if stats["total"] > 0:
            if stats["fallback"]:
                lines.append(f"文件: {stats['total']} 个 (存在 {stats['exists']}, 缺失 {stats['missing']})")
            else:
                line = f"Mod: {stats['total']} 个 (新增 {stats['new']}, 已存在 {stats['existing']}, 缺失 {stats['missing']}"
                if stats["duplicates"]: line += f", 重复 {stats['duplicates']}"
                lines.append(line + ")")
            lines.append(f"分类: {stats['classes']} 个, 对象: {stats['objects']} 个, 共 {_size_text(stats['size'])}")
            if not stats["fallback"]:
                lines.append(f"预览图: {stats['previews']} 张, 缩略图: {stats['thumbnails']} 张")

        return "\n".join(lines)


    def bin_import_start(self, *_):
        if self.busy: return
        modpack = core.module.modpack

        path = self.var_import_path.get().strip()
        if not path:
            core.window.messagebox.showwarning(title="缺少导出包", message="请选择导出包文件夹", parent=self.window)
            return
        if not os.path.isdir(path):
            core.window.messagebox.showwarning(title="导出包不存在", message="选择的导出包文件夹不存在", parent=self.window)
            return

        # 尚未识别或路径已变更时先识别一次
        if self.inspect_info is None or self.inspect_path != os.path.abspath(path):
            try:
                info = modpack.inspect_package(path)
            except Exception as e:
                message = str(e) if isinstance(e, modpack.ModPackError) else f"{e.__class__.__name__}: {e}"
                core.window.messagebox.showerror(title="无法识别导出包", message=message, parent=self.window)
                return
            self.inspect_info = info
            self.inspect_path = os.path.abspath(path)
            self.var_import_summary.set(self._format_inspect(info))

        if self.inspect_info["stats"]["total"] == 0:
            core.window.messagebox.showwarning(title="没有可导入的内容", message="导出包中没有识别到 Mod 文件", parent=self.window)
            return

        target = None
        auto_login = False
        target_user = ""
        target_mode = ""
        if self.offline:
            dialog = TargetUserDialog(self.window, self.inspect_info)
            if dialog.result is None: return

            target_mode = dialog.result["mode"]
            target_user = dialog.result["name"]
            auto_login = dialog.result["auto_login"]
            confirm_text = f"将把导出包中的 Mod 导入到用户 \"{target_user}\"\n已存在的 Mod 会被跳过, 不会覆盖该用户已有数据\n\n是否继续?"
        else:
            confirm_text = "将把导出包中的 Mod 导入到当前用户环境\n已存在的 Mod 会被跳过, 不会覆盖本机数据\n\n是否继续?"

        if not core.window.messagebox.askyesno(title="开始导入", message=confirm_text, parent=self.window):
            return

        if self.offline:
            if target_mode == "new":
                profile = modpack.load_user_profile(self.inspect_info["package_dir"], self.inspect_info)
                try:
                    core.module.user_manage.create_user(
                        target_user, description=profile["description"], picture_path=profile["picture"])
                except Exception as e:
                    message = str(e) if isinstance(e, ValueError) else f"{e.__class__.__name__}: {e}"
                    core.window.messagebox.showerror(title="创建用户失败", message=message, parent=self.window)
                    return

                try: core.window.login.refresh()
                except Exception: ...

                self.label_import_status.config(text=f"已创建用户 {target_user}")

            target = modpack.OfflineUserTarget(target_user)

        self.pending_auto_login = auto_login
        self.pending_target_user = target_user or None

        self._begin("import")
        self.progress_import.configure(value=0)
        self.label_import_status.config(text="正在准备导入...")
        core.construct.taskpool.newtask(self._task_import, (path, self.var_import_preview.get(),
                                                            self.var_import_thumbnail.get(), self.cancel_event, target))


    def _task_import(self, path, include_preview, include_thumbnail, cancel, target=None):
        try:
            if target is not None:
                result = core.module.modpack.import_package_for(path, target, include_preview, include_thumbnail,
                                                                progress=self._import_progress, cancel=cancel)
            else:
                result = core.module.modpack.import_package(path, include_preview, include_thumbnail,
                                                            progress=self._import_progress, cancel=cancel)
        except Exception as e:
            core.log.error(f"导入失败 {e.__class__.__name__}: {e}", L.WINDOW)
            self._ui(self._import_done, None, e)
        else:
            self._ui(self._import_done, result, None)


    def _import_progress(self, done_bytes, total_bytes, done_files, total_files, current):
        self._ui(self._update_import_progress, done_bytes, total_bytes, done_files, total_files, current)


    def _update_import_progress(self, done_bytes, total_bytes, done_files, total_files, current):
        if not self._alive() or not self.busy: return
        percent = (done_bytes / total_bytes * 100) if total_bytes else 100
        self.progress_import.configure(value=min(100, percent))
        text = f"正在导入 {done_files}/{total_files} 个文件  {_size_text(done_bytes)} / {_size_text(total_bytes)} ({percent:.1f}%)"
        self.label_import_status.config(text=text)


    def _import_done(self, result, error):
        if not self._alive(): return
        self._end()

        if error is not None:
            message = str(error) if isinstance(error, core.module.modpack.ModPackError) else f"{error.__class__.__name__}: {error}"
            self.label_import_status.config(text=f"导入失败: {message}")
            self.progress_import.configure(value=0)
            core.window.messagebox.showerror(title="导入失败", message=message, parent=self.window)
            return

        if result["cancelled"]:
            self.progress_import.configure(value=0)
            self.label_import_status.config(text="已取消导入")
            core.window.messagebox.showinfo(title="导入已取消", message="已取消导入, 本次操作的改动已回滚", parent=self.window)
            return

        auto_login = self.pending_auto_login
        target_user = self.pending_target_user
        self.pending_auto_login = False

        self.progress_import.configure(value=100)
        status = f"导入完成: 新增 {result['imported']} 个"
        if result["skipped_existing"]: status += f", 已存在跳过 {result['skipped_existing']} 个"
        if result["failed"]: status += f", 失败 {len(result['failed'])} 个"
        self.label_import_status.config(text=status)

        lines = [f"新增 Mod: {result['imported']} 个"]
        if target_user: lines.insert(0, f"目标用户: {target_user}")
        if result["repaired"]: lines.append(f"补全索引: {result['repaired']} 个")
        if result["skipped_existing"]: lines.append(f"已存在跳过: {result['skipped_existing']} 个")
        if result["skipped_duplicate"]: lines.append(f"包内重复跳过: {result['skipped_duplicate']} 个")
        if result["previews"]: lines.append(f"还原预览图: {result['previews']} 张")
        if result["thumbnails"]: lines.append(f"还原缩略图: {result['thumbnails']} 张")

        message = "\n".join(lines)
        if result["failed"]:
            message += f"\n\n以下 {len(result['failed'])} 个文件失败:\n"
            message += "\n".join(f"{rel}: {reason}" for rel, reason in result["failed"][:10])
            if len(result["failed"]) > 10: message += "\n..."
            core.window.messagebox.showwarning(title="导入完成 (部分失败)", message=message, parent=self.window)
        else:
            core.window.messagebox.showinfo(title="导入完成", message=message, parent=self.window)

        # 未登录导入: 刷新登录页用户列表; 勾选自动登录时登录目标用户
        if self.offline:
            try: core.window.login.refresh()
            except Exception: ...

            if auto_login and target_user:
                try: core.login(target_user)
                except Exception as e:
                    core.window.messagebox.showerror(title="自动登录失败", message=f"{e.__class__.__name__}: {e}", parent=self.window)
                else:
                    try: self.bin_close()
                    except Exception: ...
                    return

        # 数据已变化, 重新识别一次以更新统计
        self.bin_inspect()


    # ================================================================ 通用
    def _begin(self, mode: str):
        self.busy = True
        self.mode = mode
        self.cancel_event = threading.Event()
        self._set_controls_state("disabled")
        if hasattr(self, "button_export_start"): self.button_export_start.configure(state="disabled")
        self.button_import_start.configure(state="disabled")
        if mode == "export" and hasattr(self, "button_export_cancel"): self.button_export_cancel.configure(state="normal")
        else: self.button_import_cancel.configure(state="normal")


    def _end(self):
        self.busy = False
        self.mode = ""
        self.cancel_event = None
        self._set_controls_state("normal")
        if hasattr(self, "button_export_start"): self.button_export_start.configure(state="normal")
        self.button_import_start.configure(state="normal")
        if hasattr(self, "button_export_cancel"): self.button_export_cancel.configure(state="disabled")
        self.button_import_cancel.configure(state="disabled")


    def _set_controls_state(self, state: str):
        widgets = [self.entry_import_path, self.button_import_browse, self.button_import_inspect]
        if hasattr(self, "entry_export_dest"):
            widgets += [self.entry_export_dest, self.button_export_dest, self.entry_export_name]
        for widget in widgets:
            try: widget.configure(state=state)
            except Exception: ...

        if hasattr(self, "scroll_classes"):
            for child in self.scroll_classes.inner.winfo_children():
                if isinstance(child, ttkbootstrap.Checkbutton):
                    try: child.configure(state=state)
                    except Exception: ...


    def bin_cancel(self, *_):
        if not self.busy or self.cancel_event is None: return
        self.cancel_event.set()
        if self.mode == "export" and hasattr(self, "label_export_status"):
            self.label_export_status.config(text="正在取消导出...")
        elif self.mode == "import": self.label_import_status.config(text="正在取消导入...")
        if hasattr(self, "button_export_cancel"): self.button_export_cancel.configure(state="disabled")
        self.button_import_cancel.configure(state="disabled")


    def bin_close(self, *_):
        if self.busy:
            core.window.messagebox.showwarning(title="请稍候", message="正在执行操作, 请完成或取消后再关闭", parent=self.window)
            return

        try: self.window.destroy()
        finally: container.action.release()


    def _ui(self, func, *args):
        try: core.window.mainwindow.after(0, func, *args)
        except Exception: ...


    def _alive(self) -> bool:
        try: return bool(self.window.winfo_exists())
        except Exception: return False


def open_window():
    return ModPackTool()
