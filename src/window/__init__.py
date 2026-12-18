# -*- coding: utf-8 -*-

# std
import os
import threading

# libs
import ttkbootstrap
# import tkinterdnd2

# self
from .messagebox import Messagebox
from .title import Title
from .status import Status
from .login import Login
from .block import Block
from .interface import Interface
from .annotation_toplevel import AnnotationToplevel
from .tray import Tray
from . import dpi

from constant import *

import core


mainwindow = ttkbootstrap.Window()
# mainwindow = tkinterdnd2.TkinterDnD.Tk()
# mainwindow.overrideredirect(True)
dpi.initial(mainwindow)
messagebox = Messagebox(mainwindow)
annotation_toplevel = AnnotationToplevel()

treeview_thumbnail = core.module.image.ImageTkThumbnailGroup(dpi.thumbnail_size(), dpi.thumbnail_size())

frame_title = ttkbootstrap.Frame(mainwindow)
frame_status = ttkbootstrap.Frame(mainwindow)
frame_login = ttkbootstrap.Frame(mainwindow)
frame_block = ttkbootstrap.Frame(mainwindow)
frame_notebook = ttkbootstrap.Frame(mainwindow)


# title = Title(frame_title)
status = Status(frame_status)
login = Login(frame_login)
block = Block(frame_block)
interface = Interface(frame_notebook)

style = ttkbootstrap.Style()
style_theme_names = style.theme_names()

tray_icon = None  # 系统托盘 (首次隐藏到托盘时创建)
_tray_exiting = False

# 选中行背景 = 列表底色向前景色方向提亮 / 压暗的比例 (中性灰高亮, 不带色相)
# 深色主题取 0.18, 与旧版 darkly 的选中色 (#2f2f2f -> #555555) 基本一致
TREEVIEW_SELECT_MIX_DARK = 0.18
TREEVIEW_SELECT_MIX_LIGHT = 0.12


def _mix_color(base: str, overlay: str, ratio: float) -> str:
    """按 ratio 将 overlay 混合到 base 上, 返回 #rrggbb"""
    r1, g1, b1 = (v // 257 for v in mainwindow.winfo_rgb(base))
    r2, g2, b2 = (v // 257 for v in mainwindow.winfo_rgb(overlay))
    mix = lambda a, b: round(a + (b - a) * ratio)
    return f"#{mix(r1, r2):02x}{mix(g1, g2):02x}{mix(b1, b2):02x}"


def apply_treeview_select_style() -> None:
    """
    自定义 Treeview 选中行配色。

    主题默认的选中色在深色主题下是浅灰底 + 黑字, 且 style map 中的选中文字色会覆盖条目标签的文字色,
    导致 "正在使用" 等状态色在选中时丢失。这里改为中性灰高亮背景 (由列表底色向前景色混合得到, 不带色相),
    并移除选中状态的文字色, 让标签色保留。
    """
    try:
        colors = style.colors
        is_light = style.theme.mode == "light"
        ratio = TREEVIEW_SELECT_MIX_LIGHT if is_light else TREEVIEW_SELECT_MIX_DARK
        select_bg = _mix_color(colors.inputbg, colors.fg, ratio)

        foreground = [
            item for item in style.map("Treeview", "foreground")
            if "selected" not in " ".join(map(str, item[:-1])).split()
        ]
        style.map("Treeview", background=[("selected", select_bg)], foreground=foreground)

    except Exception as e:
        core.log.warn(f"Treeview 选中配色应用失败 {e.__class__.__name__}: {e}", L.WINDOW)


def apply_style() -> None:
    """应用主题相关的自定义样式, 切换主题后需要重新调用"""
    dpi.apply_style(style)
    apply_treeview_select_style()


def exec_in_main_thread(callobject, *args, **kwds):
    """
    在主线程中执行 callobject 并返回其结果。

    Tcl/Tk 只允许在创建解释器的线程中调用，
    子线程直接创建控件会抛出 RuntimeError: Calling Tcl from different apartment，
    因此子线程需要将界面操作交由主线程执行并等待其完成。
    """
    if threading.current_thread() is threading.main_thread():
        return callobject(*args, **kwds)

    event = threading.Event()
    box = {}

    def _call():
        try:
            box["result"] = callobject(*args, **kwds)

        except BaseException as e:
            box["exception"] = e

        finally:
            event.set()

    mainwindow.after(0, _call)
    event.wait()

    if "exception" in box:
        raise box["exception"]

    return box.get("result")


def _screen_work_area():
    """主屏可用工作区 (扣除任务栏), 返回 (x, y, width, height); 获取失败返回 None"""
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        # SPI_GETWORKAREA = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            width, height = rect.right - rect.left, rect.bottom - rect.top
            if width > 0 and height > 0:
                return rect.left, rect.top, width, height

    except Exception:
        ...

    return None


def initial():
    core.log.info("初始化主窗口...", L.WINDOW)

    style.theme_use(core.env.configuration.pro_style_theme)
    apply_style()

    mainwindow.title(f"{core.env.PROJECT} v{core.env.VERSION}")
    _sw = mainwindow.winfo_screenwidth()
    _sh = mainwindow.winfo_screenheight()

    # 以扣除任务栏后的工作区为基准计算窗口大小与位置, 避免高缩放下窗口底部被任务栏遮挡
    _wx, _wy, _ww, _wh = _screen_work_area() or (0, 0, _sw, _sh)
    _w = min(dpi.scale(1440), _ww - dpi.scale(40))
    _h = min(dpi.scale(900), _wh - dpi.scale(80))
    _x = _wx + max(0, (_ww - _w) // 2)
    _y = _wy + max(0, (_wh - _h) // 2)
    mainwindow.geometry(f"{_w}x{_h}+{_x}+{_y}")
    # 最小宽度 = Mods 管理三列最小宽度 (150 + 190 + 230) + 预览区最小宽度 420 + 左右边距 20
    mainwindow.minsize(min(dpi.scale(1020), _w), min(dpi.scale(600), _h))
    mainwindow.protocol("WM_DELETE_WINDOW", on_close)

    _icon = core.env.file.local.iconbitmap
    if not os.path.isfile(_icon):
        core.log.warn(f"窗口图标文件 {_icon} 不存在, 使用系统默认图标", L.WINDOW)

    else:
        try:
            # iconbitmap(default=) 同时作为后续子窗口的默认图标
            mainwindow.iconbitmap(default=_icon)
            mainwindow.iconbitmap(bitmap=_icon)

        except Exception as e:
            core.log.error(f"窗口图标设置异常 {e.__class__.__name__}: {e}", L.WINDOW)

    frame_title.pack(side="top", fill="x")
    frame_block.pack(side="top", fill="both", expand=True)
    frame_status.pack(side="bottom", fill="x")

    _alt_set = annotation_toplevel.register
    _alt_set(login.label_description, T.ANNOTATION_USER_DESCRIPTION, 2)
    _alt_set(status.label_logout, T.ANNOTATION_LOGOUT, 1)
    interface.initial()

    if core.env.configuration.close_to_tray:
        tray_apply(True)




def on_close() -> None:
    """主窗口关闭按钮 / Alt+F4"""
    if not _tray_exiting and core.env.configuration.close_to_tray:
        if tray_hide():
            return

    mainwindow.destroy()


def _get_tray() -> Tray:
    global tray_icon
    if tray_icon is None:
        tray_icon = Tray(
            mainwindow,
            on_show=tray_restore,
            on_exit=tray_exit,
            tooltip=core.env.PROJECT,
            icon_path=core.env.file.local.iconbitmap
        )

    return tray_icon


def tray_hide() -> bool:
    """将主窗口隐藏到系统托盘, 托盘图标创建失败时返回 False"""
    if not _get_tray().add_icon():
        core.log.warn("无法创建托盘图标, 将直接关闭窗口", L.WINDOW)
        return False

    mainwindow.withdraw()
    core.log.info("主窗口已隐藏到系统托盘", L.WINDOW)
    return True


def tray_restore() -> None:
    # 托盘图标保持显示, 再次隐藏窗口或右键菜单退出时仍可使用
    mainwindow.deiconify()
    mainwindow.lift()
    mainwindow.focus_force()
    core.log.info("已从系统托盘恢复主窗口", L.WINDOW)


def tray_apply(enabled: bool) -> None:
    """根据设置显示或隐藏托盘图标"""
    global tray_icon

    if enabled:
        if not _get_tray().add_icon():
            core.log.warn("无法创建托盘图标", L.WINDOW)
        return

    if tray_icon is not None:
        tray_icon.destroy()
        tray_icon = None


def tray_exit() -> None:
    global _tray_exiting
    _tray_exiting = True

    shutdown_tray()
    mainwindow.destroy()


def shutdown_tray() -> None:
    global tray_icon
    if tray_icon is not None:
        tray_icon.destroy()
        tray_icon = None


def ready_login():
    core.log.info("就绪", L.WINDOW)
    frame_block.pack_forget()
    frame_block.pack_forget()
    frame_login.pack(side="top", fill="both", expand=True)


def _login(__name):
    core.log.info("登录用户界面...", L.WINDOW)
    frame_login.pack_forget()
    frame_notebook.pack(side='top', fill='both', expand=True)
    interface.notebook.select(0)
    status.set_userName(__name)
    status.set_logout_visible(True)


def _logout():
    core.log.info("退出用户界面...", L.WINDOW)

    # 清空用户相关的列表内容
    for callobject in [
        interface.mods_manage.update_classification_list,
        interface.mods_manage.update_objects_list,
        interface.mods_manage.update_choices_list,
    ]:
        try:
            callobject()

        except Exception:
            ...

    try:
        interface.mods_manage.sbin_update_preview(None)

    except Exception:
        ...

    frame_notebook.pack_forget()
    frame_login.pack(side="top", fill="both", expand=True)

    status.set_logout_visible(False)
    status.set_userName("/")
    status.set_status("-")
    login.label_description["text"] = ""
    login.refresh()
