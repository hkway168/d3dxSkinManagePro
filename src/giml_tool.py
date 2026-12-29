# -*- coding: utf-8 -*-

# GIML 原神启动引导
# GIML 是第三方闭源启动器, 只支持原神 (GIMI 模式), 其配置与日志均为加密数据, 无法读取或改写.
# 本工具只负责引导: 提供下载入口、定位 GIML 目录、检查运行环境与加载器文件, 指引在 GIML 中完成配置, 再以管理员权限启动并自动进入游戏.
# 也可脱离主程序直接运行: python ./src/giml_tool.py

# std
import os
import sys
import ctypes
import tkinter
import traceback

# 直接运行本文件时 (python ./src/giml_tool.py) 将 src 加入导入路径
_SRC = os.path.dirname(os.path.abspath(__file__))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import ttkbootstrap

import core
import module

from constant import L
from window import dialogs, dpi


# 窗口内容宽度 (96 DPI 基准, 实际按系统缩放换算)
WINDOW_WIDTH = 660


def _bind_wrap(label, container, margin: int = 24, initial: int = 0):
    """按容器实际宽度为 label 设置换行宽度, 窗口缩放时文字自动重新换行 (参考 Mod 批量导出 / 导入窗口)"""
    if initial > 0:
        label.configure(wraplength=initial)

    def on_configure(event):
        try:
            width = max(dpi.scale(120), event.width - dpi.scale(margin))
            if int(label.cget("wraplength") or 0) != width:
                label.configure(wraplength=width)

        except Exception:
            ...

    container.bind("<Configure>", on_configure, add="+")


class _ScrollArea (ttkbootstrap.Frame):
    """可纵向滚动的容器, 内容放在 self.inner 中; 内容高度不足时自动贴合内容, 仅在超出可用高度时显示滚动条"""
    def __init__(self, master, **kwds):
        super().__init__(master, **kwds)

        self._scrollbar_visible = True
        self.canvas = tkinter.Canvas(self, highlightthickness=0, borderwidth=0)
        self.scrollbar = ttkbootstrap.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttkbootstrap.Frame(self.canvas)

        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        try:
            colors = ttkbootstrap.Style().colors
            self.canvas.configure(background=colors.bg)
            self.inner.configure(background=colors.bg)

        except Exception:
            ...

    def _on_inner_configure(self, *_):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._window, width=event.width)

    def _set_scrollbar(self, visible: bool):
        if visible == self._scrollbar_visible: return
        self._scrollbar_visible = visible

        if visible: self.scrollbar.pack(side="right", fill="y", before=self.canvas)
        else: self.scrollbar.pack_forget()
        self.update_idletasks()

    def fit(self, max_height: int) -> int:
        """按内容实际高度贴合容器高度, 最多为 max_height; 仅在内容超出时显示滚动条"""
        # 先隐藏滚动条, 让内容在完整宽度下换行后测量高度
        self._set_scrollbar(False)
        content = self.inner.winfo_reqheight()

        if content > max_height:
            # 内容超出可用高度: 显示滚动条, 宽度变窄后重新换行, 再按最终宽度刷新滚动区域
            self._set_scrollbar(True)
            content = self.inner.winfo_reqheight()

        height = min(content, max_height)
        self.canvas.configure(height=height)
        self.update_idletasks()
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        return height

    def scroll_wheel(self, event):
        if self.canvas.yview() == (0.0, 1.0): return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")


class GimlGuide (object):
    def __init__(self, master=None):
        self.standalone = master is None
        self.master = master

        if self.standalone:
            # 独立运行时复用 core.window.mainwindow (导入 core 时已创建), 避免重复创建 Tk 根窗口
            self.window = core.window.mainwindow
        else:
            self.window = ttkbootstrap.Toplevel(master=master)

        self.window.title("GIML 原神启动引导")
        self.window.withdraw()
        if not self.standalone:
            self.window.transient(master)
        self.window.resizable(width=False, height=False)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_close)

        try: dialogs._set_icon(self.window)
        except Exception: ...

        self.var_guided = tkinter.BooleanVar(value=module.giml_guide.is_guided())
        self.var_user = tkinter.StringVar()

        self._build()
        self._select_user()
        self.refresh()

        if self.standalone:
            self.window.attributes("-topmost", True)
            self.window.after(600, lambda: self.window.attributes("-topmost", False))

        # 鼠标滚轮滚动内容 (绑定在窗口上, 子控件获得焦点时同样生效)
        self.window.bind("<MouseWheel>", self._on_mousewheel)

        self._apply_geometry()

    def _on_mousewheel(self, event):
        self.scroll_area.scroll_wheel(event)

    def _apply_geometry(self):
        """按内容给定合适的固定窗口大小 (不超过屏幕可用工作区), 空间不足时内容可滚动查看"""
        self.window.update_idletasks()
        max_w, max_h = dialogs.max_window_size(self.window)

        width = min(dpi.scale(WINDOW_WIDTH), max_w)

        # 窗口未映射时 geometry 不会生效: 先以透明状态按设计宽度显示, 让文字在正确宽度下换行后再测量内容高度
        try: self.window.attributes("-alpha", 0.0)
        except Exception: ...
        dialogs.center_window(self.window, self.master, width=width, height=min(dpi.scale(200), max_h))
        self.window.deiconify()
        self.window.update()

        self._fit_height(max_h)
        self.window.update_idletasks()
        self._geometry_ready = True

        try: self.window.attributes("-alpha", 1.0)
        except Exception: ...
        self.window.focus_set()

    def _fit_height(self, max_h: int | None = None):
        """按内容高度贴合窗口高度, 不超过屏幕可用高度; 超出时由滚动条查看"""
        max_w, max_h_limit = dialogs.max_window_size(self.window)
        if max_h is None: max_h = max_h_limit
        self.scroll_area.update_idletasks()
        height = self.scroll_area.fit(max_h)
        width = min(dpi.scale(WINDOW_WIDTH), max_w)
        dialogs.center_window(self.window, self.master, width=width, height=height)
        self.window.update_idletasks()

    def _refit(self):
        """状态文字变化后重新贴合窗口高度, 保持宽度与位置不变"""
        if not getattr(self, "_geometry_ready", False): return
        try:
            _, max_h = dialogs.max_window_size(self.window)
            height = self.scroll_area.fit(max_h)
            self.window.geometry(f"{self.window.winfo_width()}x{height}")

        except Exception:
            ...

    # ---------------------------------------------- 界面
    def _build(self):
        # 内容全部放在可滚动容器中, 窗口较矮时底部内容可通过滚动条 / 滚轮查看
        self.scroll_area = _ScrollArea(self.window)
        self.scroll_area.pack(side="top", fill="both", expand=True)
        container = self.scroll_area.inner

        initial_wrap = dpi.scale(WINDOW_WIDTH) - dpi.scale(44)

        frame = ttkbootstrap.LabelFrame(container, text="GIML 原神启动引导")
        frame.pack(side="top", fill="x", padx=10, pady=10)

        label_intro = ttkbootstrap.Label(
            frame, justify="left", anchor="w",
            text="GIML 是第三方原神启动器, 用于缓解模组导致的报错与断线问题, 仅支持原神 (GIMI 模式)。\n"
                 "加载器仍由 XXMI Launcher 下载与维护; GIML 的配置为加密数据, 无法代为写入, 第 2 步需在 GIML 中手动设置一次。"
        )
        label_intro.pack(side="top", fill="x", padx=10, pady=(8, 0))
        _bind_wrap(label_intro, frame, margin=44, initial=initial_wrap)

        # 独立运行时可选用户 (主程序内固定为已登录用户)
        if self.standalone:
            frame_user = ttkbootstrap.Frame(frame)
            frame_user.pack(side="top", fill="x", padx=10, pady=(8, 0))

            ttkbootstrap.Label(frame_user, text="用户").pack(side="left")
            self.combobox_user = ttkbootstrap.Combobox(
                frame_user, state="readonly", width=20, textvariable=self.var_user,
                values=module.user_manage.get_user_list()
            )
            self.combobox_user.pack(side="left", padx=(8, 0))
            self.combobox_user.bind("<<ComboboxSelected>>", lambda *_: self.refresh())

        self.label_user = ttkbootstrap.Label(frame, justify="left", anchor="w")
        self.label_user.pack(side="top", fill="x", padx=10, pady=(8, 8))
        _bind_wrap(self.label_user, frame, margin=44, initial=initial_wrap)

        # ---------------------------------------- 1. 下载并定位 GIML
        frame_download = ttkbootstrap.LabelFrame(container, text="1. 下载并定位 GIML")
        frame_download.pack(side="top", fill="x", padx=10)

        self.entry_giml = ttkbootstrap.Entry(frame_download, state="readonly")
        self.entry_giml.pack(side="top", fill="x", padx=10, pady=10)
        _entry_set(self.entry_giml, module.giml_guide.get_root() or "< 未设置 >")

        self.label_giml = ttkbootstrap.Label(frame_download, justify="left", anchor="w")
        self.label_giml.pack(side="top", fill="x", padx=10)
        _bind_wrap(self.label_giml, frame_download, margin=44, initial=initial_wrap)

        frame_download_button = ttkbootstrap.Frame(frame_download)
        frame_download_button.pack(side="top", fill="x", padx=10, pady=10)

        ttkbootstrap.Button(frame_download_button, text="打开下载页面", width=14, bootstyle="outline",
                            command=self.bin_open_releases).pack(side="left", padx=(0, 8))
        ttkbootstrap.Button(frame_download_button, text="选择 GIML 目录", width=14, bootstyle="outline",
                            command=self.bin_choice_giml).pack(side="left", padx=(0, 8))
        ttkbootstrap.Button(frame_download_button, text="打开目录", width=10, bootstyle="outline",
                            command=self.bin_open_giml_directory).pack(side="left")

        # ---------------------------------------- 2. 让 GIML 指向加载器
        frame_loader = ttkbootstrap.LabelFrame(container, text="2. 让 GIML 指向加载器目录")
        frame_loader.pack(side="top", fill="x", padx=10, pady=(10, 0))

        self.entry_work = ttkbootstrap.Entry(frame_loader, state="readonly")
        self.entry_work.pack(side="top", fill="x", padx=10, pady=10)

        self.label_loader = ttkbootstrap.Label(frame_loader, justify="left", anchor="w")
        self.label_loader.pack(side="top", fill="x", padx=10)
        _bind_wrap(self.label_loader, frame_loader, margin=44, initial=initial_wrap)

        label_wizard = ttkbootstrap.Label(
            frame_loader, justify="left", anchor="w", bootstyle="secondary",
            text="在 GIML 首次配置向导中: 加载器选择「GIMI 模式」, 目录粘贴上面的路径, "
                 "选择游戏主程序后完成向导。"
        )
        label_wizard.pack(side="top", fill="x", padx=10, pady=(6, 0))
        _bind_wrap(label_wizard, frame_loader, margin=44, initial=initial_wrap)

        frame_loader_button = ttkbootstrap.Frame(frame_loader)
        frame_loader_button.pack(side="top", fill="x", padx=10, pady=10)

        ttkbootstrap.Button(frame_loader_button, text="复制路径", width=10, bootstyle="outline",
                            command=self.bin_copy_work).pack(side="left", padx=(0, 8))
        self.button_open_xxmi = ttkbootstrap.Button(frame_loader_button, text="打开 XXMI Launcher", width=18,
                                                    bootstyle="outline", command=self.bin_open_xxmi)
        self.button_open_xxmi.pack(side="left", padx=(0, 8))
        ttkbootstrap.Button(frame_loader_button, text="打开 GIML 设置", width=14, bootstyle="outline",
                            command=self.bin_open_giml).pack(side="left")

        self.check_guided = ttkbootstrap.Checkbutton(
            frame_loader, text="我已在 GIML 中完成上述配置", variable=self.var_guided,
            bootstyle="success-round-toggle", command=self.bin_guided
        )
        self.check_guided.pack(side="top", anchor="w", padx=10, pady=(0, 10))

        # ---------------------------------------- 3. 启动游戏
        frame_launch = ttkbootstrap.LabelFrame(container, text="3. 启动游戏")
        frame_launch.pack(side="top", fill="x", padx=10, pady=10)

        self.label_launch = ttkbootstrap.Label(frame_launch, justify="left", anchor="w")
        self.label_launch.pack(side="top", fill="x", padx=10, pady=(10, 0))
        _bind_wrap(self.label_launch, frame_launch, margin=44, initial=initial_wrap)

        frame_launch_button = ttkbootstrap.Frame(frame_launch)
        frame_launch_button.pack(side="top", fill="x", padx=10, pady=10)

        self.button_launch = ttkbootstrap.Button(frame_launch_button, text="以管理员启动游戏", width=16,
                                                 bootstyle="success-outline", command=self.bin_launch)
        self.button_launch.pack(side="left", padx=(0, 8))
        ttkbootstrap.Button(frame_launch_button, text="仅打开 GIML 界面", width=14, bootstyle="outline",
                            command=self.bin_open_giml).pack(side="left", padx=(0, 8))
        ttkbootstrap.Button(frame_launch_button, text="打开日志目录", width=12, bootstyle="outline",
                            command=self.bin_open_log).pack(side="left")

    # ---------------------------------------------- 用户
    def _select_user(self) -> None:
        """确定要判断的用户: 主程序内为已登录用户, 独立运行时优先选择原神用户"""
        if not self.standalone:
            self.var_user.set(str(core.userenv.user_name))
            return

        users = module.user_manage.get_user_list()
        if not users:
            self.var_user.set("")
            return

        for name in users:
            info = module.giml_guide.user_environment(name)
            ok, _ = module.giml_guide.check_user(info["game_path"], info["importer"])
            if ok:
                self.var_user.set(name)
                return

        self.var_user.set(users[0])

    def _user_name(self) -> str:
        if not self.standalone:
            name = core.userenv.user_name
            return "" if name is Ellipsis else str(name)

        return self.var_user.get().strip()

    # ---------------------------------------------- 状态
    def _status(self, label, text: str, style: str):
        try: label.config(text=f"● {text}", bootstyle=style)
        except Exception: ...

    def refresh(self):
        guide = module.giml_guide
        name = self._user_name()
        env = guide.user_environment(name)
        work, game_path, importer = env["work"], env["game_path"], env["importer"]

        # 用户信息与 GIML 支持范围
        ok, reason = guide.check_user(game_path, importer)
        if not name:
            self._status(self.label_user, "未找到可用的用户, 请先创建用户并设置游戏路径", "danger")
            ok = False
        elif ok:
            self._status(self.label_user, f"当前用户「{name}」符合 GIML 使用条件", "success")
        else:
            self._status(self.label_user, f"用户「{name}」不符合 GIML 使用条件\n{reason}", "danger")

        # 1. GIML 目录
        root = guide.get_root()
        if root is None:
            self._status(self.label_giml, "未设置 GIML 目录, 请先下载并解压, 再选择 GIML.exe 所在目录", "danger")
        else:
            messages = []
            style = "success"

            ntfs = guide.check_ntfs(root)
            if ntfs:
                messages.append(ntfs)
                style = "danger"
            else:
                messages.append("所在磁盘为 NTFS")

            versions = guide.read_dll_versions(root)
            if versions:
                latest = guide.read_latest_dll_version(root)
                text = " / ".join(versions)
                messages.append(f"自带 d3d11.dll: {text}" + (f" (最新稳定 {latest})" if latest else ""))
            else:
                messages.append("未读取到 dll/manifest.json")

            messages.append("已初始化" if guide.is_initialized(root) else "尚未初始化, 首次启动会进入配置向导")

            self._status(self.label_giml, "\n".join(messages), style)

        # 2. 加载器目录
        missing = []
        if work is None:
            _entry_set(self.entry_work, "< 该用户没有工作目录 >")
            self._status(self.label_loader, "未获取到该用户的工作目录\n请先登录该用户进入一次 Mods 管理", "danger")
            complete = False
        else:
            _entry_set(self.entry_work, work)
            complete, missing = guide.loader_status(work)

            if complete:
                text = "工作目录中已存在 3DMigoto 加载器文件"
                if guide.has_run_trace(work): text += ", 并检测到 GIML 运行痕迹"
                self._status(self.label_loader, text, "success")
            else:
                self._status(self.label_loader,
                             f"工作目录中缺少加载器文件: {', '.join(missing)}\n"
                             "请先在 XXMI Launcher 中安装 GIMI, 并启动一次游戏完成初始化", "warning")

        xxmi_root = core.env.configuration.xxmi_launcher_root
        xxmi_ready = isinstance(xxmi_root, str) and bool(xxmi_root) and os.path.isdir(xxmi_root)
        self.button_open_xxmi.config(state="normal" if xxmi_ready else "disabled")

        # 3. 启动
        problems = []
        if not ok:
            problems.append("当前用户不符合 GIML 使用条件")
        if root is None:
            problems.append("未设置 GIML 目录")
        elif guide.get_exe(root) is None:
            problems.append("未找到 GIML.exe")
        elif guide.check_ntfs(root):
            problems.append(guide.check_ntfs(root))
        if work is None or missing:
            problems.append("工作目录缺少 3DMigoto 加载器文件")
        if not self.var_guided.get():
            problems.append("尚未确认已在 GIML 中完成加载器目录配置")

        if problems:
            self._status(self.label_launch, "启动前还需处理:\n" + "\n".join(f"- {x}" for x in problems), "warning")
            self.button_launch.config(state="disabled")
        else:
            self._status(self.label_launch, "准备就绪, 将以管理员权限启动 GIML 并自动进入游戏\n"
                                            "UAC 提示需要确认, GIML 完成注入后会自动关闭", "success")
            self.button_launch.config(state="normal")

        self._refit()

    # ---------------------------------------------- 动作
    def bin_open_releases(self, *_):
        try: module.giml_guide.open_releases()
        except Exception as e: self._error("无法打开下载页面", e)

    def bin_choice_giml(self, *_):
        initialdir = module.giml_guide.get_root() or os.path.abspath(".")
        path = tkinter.filedialog.askdirectory(title="选择 GIML.exe 所在目录", initialdir=initialdir)
        if not path: return

        root = module.giml_guide.resolve_root(path)
        if root is None:
            _showerror(self.window, "GIML",
                       f"所选目录中未找到 {module.giml_guide.EXE_NAME}\n\n请选择解压后包含 GIML.exe 的目录")
            return

        module.giml_guide.set_root(root)
        _entry_set(self.entry_giml, root)
        self.refresh()

    def bin_open_giml_directory(self, *_):
        root = module.giml_guide.get_root()
        if root is None: return
        try: module.giml_guide.open_directory(root)
        except Exception as e: self._error("无法打开目录", e)

    def bin_open_xxmi(self, *_):
        importer = module.giml_guide.user_environment(self._user_name())["importer"]
        try: module.xxmi.launch(importer or module.giml_guide.SUPPORTED_IMPORTER)
        except Exception as e: self._error("无法启动 XXMI Launcher", e)

    def bin_copy_work(self, *_):
        work = module.giml_guide.user_environment(self._user_name())["work"]
        if work is None: return

        try:
            self.window.clipboard_clear()
            self.window.clipboard_append(work)
            if not self.standalone: core.window.status.set_status("已复制工作目录路径")

        except Exception as e:
            self._error("复制失败", e)

    def bin_open_giml(self, *_):
        try: module.giml_guide.launch(auto=False)

        except module.giml_guide.GimlError as e:
            _showerror(self.window, "GIML", str(e))

        except Exception as e:
            self._error("无法启动 GIML", e)

    def bin_open_log(self, *_):
        root = module.giml_guide.get_root()
        if root is None: return

        path = os.path.join(root, module.giml_guide.LOG_DIR_NAME)
        if not os.path.isdir(path):
            _showinfo(self.window, "GIML", "日志目录不存在\nGIML 尚未运行过")
            return

        try: module.giml_guide.open_directory(path)
        except Exception as e: self._error("无法打开日志目录", e)

    def bin_guided(self, *_):
        module.giml_guide.set_guided(self.var_guided.get())
        self.refresh()

    def bin_launch(self, *_):
        if not module.giml_guide.is_elevated():
            if not _askyesno(self.window, "以管理员启动",
                             "将以管理员权限运行 GIML\n\n"
                             "Windows 会弹出 UAC 授权提示, 需要确认后才能启动游戏。\n\n是否继续?"):
                return

        try:
            module.giml_guide.launch(auto=True)

        except module.giml_guide.GimlError as e:
            _showerror(self.window, "GIML", str(e))

        except Exception as e:
            self._error("无法启动 GIML", e)

        else:
            self.window.iconify()

    def bin_close(self, *_):
        try: self.window.destroy()
        except Exception: ...

    # ---------------------------------------------- 辅助
    def _error(self, title: str, error: Exception):
        core.log.error(f"GIML 原神启动引导 {title} {error.__class__.__name__}: {error}\n{traceback.format_exc()}", L.WINDOW)
        _showerror(self.window, title, f"{error.__class__.__name__}: {error}")


def _messagebox():
    """主程序内使用统一的异步消息框, 独立运行时消息框实例尚未创建, 回退到 tkinter"""
    try:
        box = core.window.messagebox
        if box is not None: return box

    except Exception:
        ...

    return None


def _showerror(parent, title: str, message: str):
    box = _messagebox()
    if box is not None:
        box.showerror(title=title, message=message, parent=parent)
        return

    tkinter.messagebox.showerror(title=title, message=message, parent=parent)


def _showinfo(parent, title: str, message: str):
    box = _messagebox()
    if box is not None:
        box.showinfo(title=title, message=message, parent=parent)
        return

    tkinter.messagebox.showinfo(title=title, message=message, parent=parent)


def _askyesno(parent, title: str, message: str) -> bool:
    box = _messagebox()
    if box is not None:
        return bool(box.askyesno(title=title, message=message, parent=parent))

    return bool(tkinter.messagebox.askyesno(title=title, message=message, parent=parent))


def _entry_set(entry, text: str):
    entry.config(state="normal")
    entry.delete(0, "end")
    entry.insert(0, text)
    entry.config(state="readonly")


def open_window(*_):
    """主程序内打开 GIML 原神启动引导窗口"""
    if core.userenv.user_name is Ellipsis:
        core.window.messagebox.showerror(title="无法打开", message="请先登录用户环境")
        return

    GimlGuide(master=core.window.mainwindow)


def main():
    """独立运行 GIML 原神启动引导"""
    try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception: ...

    try:
        style = ttkbootstrap.Style()
        theme = core.env.configuration.pro_style_theme
        if isinstance(theme, str) and theme in style.theme_names():
            style.theme_use(theme)

    except Exception: ...

    GimlGuide(master=None).window.mainloop()


if __name__ == "__main__":
    main()
