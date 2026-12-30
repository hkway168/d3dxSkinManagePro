# -*- coding: utf-8 -*-
"""截图工具 (原 强迫症预览图裁剪工具)

工具窗口本身就是截取框:
- 内容区完全透明 (仅保留不透明的标题栏与描边), 可透过窗口看到下方画面
- 内容区始终鼠标穿透, 可正常点击 / 选中下方的游戏、程序按钮、网页等
- 所有操作都在标题栏上完成, 不需要任何键盘修饰键 (游戏中按住 Alt 呼出鼠标时无法再按 Ctrl 等按键):
  - 双击标题栏: 截取内容区范围内的画面并自动复制到剪贴板,
    可在菜单中开启同时保存到桌面 preview.png (标题栏文字仅用于显示尺寸与状态)
  - 右键标题栏: 弹出工具菜单 (截图、设置分辨率大小、设置呼出快捷键、开关保存到桌面、退出截图工具), 代替系统菜单
  - 拖动标题栏: 移动窗口
  - 拖入完整截图到标题栏: 按当前尺寸居中裁剪
- 无最大化按钮, 双击标题栏也不会最大化
- 拖动窗口边缘/四角可拉伸大小, 截取尺寸随窗口实时变化
- 分辨率大小会被记住, 下次打开工具时沿用上一次的设置, 拖动窗口缩放同样会记录
- 全局快捷键 (默认不设置, 可在右键菜单设置) 可在任意位置呼出工具窗口

实现说明:
Windows 下让顶层窗口部分区域真正透明只能使用 -transparentcolor (色键),
但色键区域会穿透鼠标消息, 内容区正好利用这一点实现鼠标穿透:
- window  主窗口: 内容区为色键透明, 只绘制不透明的描边, 标题栏与系统边框不透明。
  标题栏属于非客户区, Tk 无法绑定其事件, 因此子类化主窗口的窗口过程, 拦截:
  标题栏双击 (WM_NCLBUTTONDBLCLK) 用于截图、标题栏右键 (WM_NCRBUTTONUP) 弹出工具菜单、
  拖放到标题栏的文件 (WM_DROPFILES)、最大化命令 (SC_MAXIMIZE)、
  单独按下松开 Alt 触发的键盘菜单模式 (SC_KEYMENU, 避免游戏中松开 Alt 后工具窗口进入菜单模式干扰后续操作)
- grips   缩放把手: 色键窗口的系统缩放边框无法可靠接收鼠标 (下方是其他程序时点击会穿透),
  因此在可见边框外侧放置 4 个透明把手窗口, 按下时交给系统执行原生缩放
工具设置 (分辨率大小、呼出快捷键) 单独保存在 local/screenshot_tool.json, 不依赖程序配置。
不再依赖游戏运行, 任意画面均可截取。
"""

# std
import io
import os
import re
import json
import time
import ctypes
import tkinter
import threading

# site
import PIL.Image
import PIL.ImageGrab
import ttkbootstrap
import win32clipboard

# libs
import core
from constant import *

# local
from window import dialogs
from window.popup_menu import PopupMenu


DEFAULT_WIDTH = 450
DEFAULT_HEIGHT = 900

MIN_SIZE = 16
MAX_SIZE = 7680

BORDER = 2

# 色键颜色 (主窗口背景), 该颜色区域完全透明
CHROMA = "#ff00fe"

# 缩放把手透明度 (1/255): 视觉上完全透明但可接收鼠标 (alpha 为 0 时会穿透)
GRIP_ALPHA = 1 / 255

# 主循环轮询间隔 (毫秒): 处理标题栏双击 / 右键 / 拖放、同步缩放把手
POLL_INTERVAL = 40

GWL_STYLE = -16
GWLP_WNDPROC = -4
GWLP_HWNDPARENT = -8
WS_MAXIMIZEBOX = 0x00010000
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
DWMWA_TRANSITIONS_FORCEDISABLED = 3

WM_NCDESTROY = 0x0082
WM_SYSCOMMAND = 0x0112
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCRBUTTONDOWN = 0x00A4
WM_NCRBUTTONUP = 0x00A5
WM_DROPFILES = 0x0233
HTCAPTION = 2
HTSYSMENU = 3
SC_MAXIMIZE = 0xF030
SC_KEYMENU = 0xF100

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

SC_SIZE = 0xF000
DWMWA_EXTENDED_FRAME_BOUNDS = 9

# 缩放把手: 方向 -> (WMSZ_* 取值, 鼠标指针)
GRIP_DIRECTIONS = {
    "left": (1, "size_we"), "right": (2, "size_we"),
    "top": (3, "size_ns"), "bottom": (6, "size_ns"),
    "top_left": (4, "size_nw_se"), "bottom_right": (8, "size_nw_se"),
    "top_right": (5, "size_ne_sw"), "bottom_left": (7, "size_ne_sw"),
}
# 无法取得系统缩放边框宽度时使用的把手厚度 (像素)
GRIP_FALLBACK = 8
GRIP_MIN = 4

# 最大化还原后修复标题栏命中的延迟 (毫秒), 等待系统完成还原
REPAIR_DELAY = 30

# 标题栏命中检测: 检测间隔 (毫秒)、每次抽查的点数、修复后仍失效时的冷却时间 (秒)
HIT_CHECK_INTERVAL = 250
HIT_CHECK_POINTS = 7
# 失效区域可能只是标题栏的一部分 (如靠近内容区的下半段), 需从上到下抽查多行
HIT_CHECK_ROWS = 6
REPAIR_COOLDOWN = 3.0

GW_HWNDPREV = 3
GA_ROOT = 2
DWMWA_CAPTION_BUTTON_BOUNDS = 5
SM_CXSIZE = 30

# 独立的 user32 实例, 设置函数原型不影响其他模块
_user32 = ctypes.WinDLL("user32")
_user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
_user32.GetAsyncKeyState.restype = ctypes.c_short
_user32.GetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int)
_user32.GetWindowLongW.restype = ctypes.c_long
_user32.SetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_long)
_user32.SetWindowLongW.restype = ctypes.c_long
_user32.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint)
_user32.SetWindowPos.restype = ctypes.c_int
_user32.GetWindowRect.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
_user32.GetWindowRect.restype = ctypes.c_int
_user32.PostMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
_user32.PostMessageW.restype = ctypes.c_int
_user32.ReleaseCapture.argtypes = ()
_user32.ReleaseCapture.restype = ctypes.c_int


class POINT (ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_user32.WindowFromPoint.argtypes = (POINT,)
_user32.WindowFromPoint.restype = ctypes.c_void_p
_user32.GetAncestor.argtypes = (ctypes.c_void_p, ctypes.c_uint)
_user32.GetAncestor.restype = ctypes.c_void_p
_user32.GetWindow.argtypes = (ctypes.c_void_p, ctypes.c_uint)
_user32.GetWindow.restype = ctypes.c_void_p
_user32.MonitorFromPoint.argtypes = (POINT, ctypes.c_uint)
_user32.MonitorFromPoint.restype = ctypes.c_void_p


def is_above(hwnd: int, other: int) -> bool:
    """other 在 Z 序上是否位于 hwnd 之上"""
    current = _user32.GetWindow(hwnd, GW_HWNDPREV)
    # 置顶窗口位于 Z 序前端, 向上查找的数量有限; 设上限防止异常情况下长时间循环
    for _ in range(4096):
        if not current: return False
        if current == other: return True
        current = _user32.GetWindow(current, GW_HWNDPREV)

    return False

# 64 位下窗口过程需使用 SetWindowLongPtrW, 32 位下该函数不存在 (宏定义为 SetWindowLongW)
_SetWindowLongPtr = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
_GetWindowLongPtr = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
_SetWindowLongPtr.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
_SetWindowLongPtr.restype = ctypes.c_void_p
_GetWindowLongPtr.argtypes = (ctypes.c_void_p, ctypes.c_int)
_GetWindowLongPtr.restype = ctypes.c_void_p
_user32.CallWindowProcW.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
_user32.CallWindowProcW.restype = ctypes.c_ssize_t

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)


def disable_transitions(hwnd: int):
    """关闭窗口最小化 / 还原动画 (DWM), 也避免修复标题栏命中时出现闪烁"""
    try:
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), DWMWA_TRANSITIONS_FORCEDISABLED, ctypes.byref(value), ctypes.sizeof(value))

    except Exception:
        ...


def key_down(vk: int) -> bool:
    return bool(_user32.GetAsyncKeyState(vk) & 0x8000)


def remove_maximize_box(hwnd: int):
    """去掉窗口的最大化按钮 (WS_MAXIMIZEBOX), 已去掉时不做任何事"""
    style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
    if not style & WS_MAXIMIZEBOX: return

    _user32.SetWindowLongW(hwnd, GWL_STYLE, style & ~WS_MAXIMIZEBOX)
    # 通知系统重绘标题栏按钮
    _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                         SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)


_shell32 = ctypes.WinDLL("shell32")
_shell32.DragAcceptFiles.argtypes = (ctypes.c_void_p, ctypes.c_int)
_shell32.DragAcceptFiles.restype = None
_shell32.DragQueryFileW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint)
_shell32.DragQueryFileW.restype = ctypes.c_uint
_shell32.DragFinish.argtypes = (ctypes.c_void_p,)
_shell32.DragFinish.restype = None


def drop_files(hdrop) -> list[str]:
    """读取 WM_DROPFILES 携带的文件路径并释放句柄"""
    files = []
    try:
        count = _shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
        for index in range(count):
            length = _shell32.DragQueryFileW(hdrop, index, None, 0)
            buffer = ctypes.create_unicode_buffer(length + 1)
            _shell32.DragQueryFileW(hdrop, index, buffer, length + 1)
            files.append(buffer.value)

    finally:
        _shell32.DragFinish(hdrop)

    return files


def signed_word(value: int) -> int:
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


class TitleBarHook (object):
    """子类化顶层窗口的窗口过程, 接管标题栏交互 (不依赖任何键盘修饰键):
    - 标题栏双击: 回调 on_double_click()
    - 标题栏右键: 回调 on_context_menu(x, y) (屏幕坐标), 代替系统菜单
    - 文件拖放到标题栏: 回调 on_drop(files)
    - 拦截最大化命令, 以及单独按下松开 Alt 触发的键盘菜单模式

    回调在窗口过程内执行, 不能在其中调用 tkinter, 只应设置标记由主循环轮询处理。
    """
    def __init__(self, hwnd: int, on_double_click, on_context_menu=None, on_drop=None):
        self.hwnd = hwnd
        self.on_double_click = on_double_click
        self.on_context_menu = on_context_menu
        self.on_drop = on_drop
        self.active = False
        # 必须持有回调对象引用, 否则被回收后窗口过程会指向无效地址
        self._proc = WNDPROC(self._wndproc)
        self._proc_address = ctypes.cast(self._proc, ctypes.c_void_p).value
        self.old_proc = _SetWindowLongPtr(hwnd, GWLP_WNDPROC, self._proc_address)
        if not self.old_proc:
            raise OSError("子类化窗口过程失败")
        self.active = True

        if on_drop is not None:
            # 内容区为色键透明会穿透拖放, 只有标题栏 (非客户区) 能接收拖入的文件
            try: _shell32.DragAcceptFiles(hwnd, 1)
            except Exception: ...


    def _wndproc(self, hwnd, msg, wparam, lparam):
        if self.active:
            try:
                if msg == WM_NCLBUTTONDBLCLK and wparam == HTCAPTION:
                    self.on_double_click()
                    return 0

                if self.on_context_menu is not None and wparam in (HTCAPTION, HTSYSMENU):
                    # 吞掉按下与松开, 不再弹出系统菜单 (WM_NCRBUTTONUP 默认会触发 WM_CONTEXTMENU)
                    if msg == WM_NCRBUTTONDOWN:
                        return 0
                    if msg == WM_NCRBUTTONUP:
                        self.on_context_menu(signed_word(lparam), signed_word(lparam >> 16))
                        return 0

                if msg == WM_DROPFILES and self.on_drop is not None:
                    self.on_drop(drop_files(wparam))
                    return 0

                if msg == WM_SYSCOMMAND:
                    command = wparam & 0xFFF0
                    if command == SC_MAXIMIZE:
                        return 0
                    # 单独按下松开 Alt (lparam 为 0) 会让窗口进入键盘菜单模式, 游戏中按 Alt 呼出鼠标时很容易触发;
                    # Alt + 空格 等组合 (lparam 为对应字符) 照常处理
                    if command == SC_KEYMENU and lparam == 0:
                        return 0

                if msg == WM_NCDESTROY:
                    self.remove()

            except Exception:
                ...

        # 停用后 (未能恢复原窗口过程时) 仍需转发给原窗口过程
        return _user32.CallWindowProcW(self.old_proc, hwnd, msg, wparam, lparam)


    def remove(self):
        """停用钩子, 并在当前窗口过程仍是本钩子时恢复原窗口过程"""
        if not self.active: return
        self.active = False
        try:
            if _GetWindowLongPtr(self.hwnd, GWLP_WNDPROC) == self._proc_address:
                _SetWindowLongPtr(self.hwnd, GWLP_WNDPROC, self.old_proc)
                return

        except Exception:
            ...

        # 未能恢复时窗口仍会调用本钩子, 需保持回调对象存活
        _orphan_hooks.append(self)


# 未能恢复原窗口过程的钩子, 防止回调对象被回收
_orphan_hooks: list[TitleBarHook] = []


def frame_hwnd(window) -> int:
    """Tk 顶层窗口的系统窗口 (wrapper) 句柄, 取不到时返回 0"""
    try:
        frame = window.wm_frame()
        return int(frame, 16) if frame else 0

    except Exception:
        return 0


def ensure_owner(window, owner_hwnd: int):
    """将 Tk 顶层窗口设为 owner_hwnd 的附属窗口 (owned window), 系统会使其始终位于所有者上方"""
    try:
        hwnd = frame_hwnd(window)
        if not hwnd or not owner_hwnd: return
        if _GetWindowLongPtr(hwnd, GWLP_HWNDPARENT) != owner_hwnd:
            _SetWindowLongPtr(hwnd, GWLP_HWNDPARENT, owner_hwnd)

    except Exception:
        ...


class RECT (ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def caption_buttons_left(hwnd: int, outer_left: int, outer_right: int) -> int:
    """标题栏按钮区 (最小化 / 最大化 / 关闭) 左边缘的屏幕坐标"""
    try:
        bounds = RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(
                ctypes.c_void_p(hwnd), DWMWA_CAPTION_BUTTON_BOUNDS, ctypes.byref(bounds), ctypes.sizeof(bounds)) == 0:
            # 返回值相对于窗口矩形左上角
            if 0 < bounds.left < outer_right - outer_left:
                return outer_left + bounds.left

    except Exception:
        ...

    # 无法取得时按 3 个系统标题栏按钮的宽度估算
    try:
        return outer_right - ctypes.windll.user32.GetSystemMetrics(SM_CXSIZE) * 3

    except Exception:
        return outer_right - 150


def frame_rects(window) -> tuple[tuple, tuple] | None:
    """返回 (窗口矩形, 可见边框矩形), 均为 (left, top, right, bottom)

    窗口矩形包含系统不可见的缩放边框, 可见边框矩形为屏幕上实际看到的窗口范围
    """
    hwnd = frame_hwnd(window)
    try:
        outer = RECT()
        if not hwnd or not _user32.GetWindowRect(hwnd, ctypes.byref(outer)): return None

    except Exception:
        return None

    outer = (outer.left, outer.top, outer.right, outer.bottom)

    visible = None
    try:
        bounds = RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(
                ctypes.c_void_p(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(bounds), ctypes.sizeof(bounds)) == 0:
            visible = (bounds.left, bounds.top, bounds.right, bounds.bottom)

    except Exception:
        ...

    # DWM 返回物理像素, 跨不同缩放比例的显示器时可能与窗口坐标不一致, 此时退回按固定厚度估算
    if visible is None or not (outer[0] <= visible[0] < visible[2] <= outer[2] and outer[1] <= visible[1] < visible[3] <= outer[3]):
        inset = GRIP_FALLBACK if outer[2] - outer[0] > GRIP_FALLBACK * 4 else 0
        visible = (outer[0] + inset, outer[1], outer[2] - inset, outer[3] - inset)

    return outer, visible


class WINDOWPLACEMENT (ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_uint), ("flags", ctypes.c_uint), ("showCmd", ctypes.c_uint),
        ("min_x", ctypes.c_long), ("min_y", ctypes.c_long),
        ("max_x", ctypes.c_long), ("max_y", ctypes.c_long),
        ("rcNormalPosition", RECT)]


def window_arranged(window) -> bool:
    """窗口是否处于贴边分屏 / 纵向最大化等系统排列状态 (state 仍为 normal)

    排列状态下系统保留排列前的「还原位置」, 其尺寸与当前窗口矩形不同;
    普通状态下还原位置即当前位置。只比较宽高, 避免工作区坐标与屏幕坐标的偏移影响判断。
    """
    hwnd = frame_hwnd(window)
    if not hwnd: return False
    try:
        placement = WINDOWPLACEMENT()
        placement.length = ctypes.sizeof(placement)
        rect = RECT()
        if not ctypes.windll.user32.GetWindowPlacement(ctypes.c_void_p(hwnd), ctypes.byref(placement)): return False
        if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)): return False

    except Exception:
        return False

    normal = placement.rcNormalPosition
    return (normal.right - normal.left, normal.bottom - normal.top) != (rect.right - rect.left, rect.bottom - rect.top)


class ResizeGrips (object):
    """在窗口可见边框外侧放置透明缩放把手

    色键透明 (-transparentcolor) 窗口的系统缩放边框 (不可见边框) 无法可靠接收鼠标,
    下方是其他程序窗口时点击会直接穿透过去, 导致无法拖动边缘缩放。
    因此在原缩放边框位置放置 alpha 为 1/255 的无边框窗口 (视觉上透明但可接收鼠标),
    按下时交给系统执行原生缩放 (WM_SYSCOMMAND SC_SIZE)。
    """
    def __init__(self, window, bg: str):
        self.window = window
        self.visible = False
        self.layout = None
        self.grips = {}

        for side in ("left", "right", "top", "bottom"):
            grip = tkinter.Toplevel(window)
            grip.withdraw()
            grip.overrideredirect(True)
            grip.attributes("-topmost", True)
            grip.attributes("-alpha", GRIP_ALPHA)
            grip.configure(bg=bg, cursor=GRIP_DIRECTIONS[side][1])
            grip.bind("<Motion>", lambda event, side=side: self.bin_motion(event, side))
            grip.bind("<ButtonPress-1>", lambda event, side=side: self.bin_press(event, side))
            self.grips[side] = grip


    def thickness(self, outer, visible) -> int:
        """把手厚度取系统不可见缩放边框的宽度"""
        gap = visible[0] - outer[0]
        return max(GRIP_MIN, gap) if gap > 0 else GRIP_FALLBACK


    def direction(self, event, side: str) -> str:
        """根据指针在把手中的位置判断方向, 靠近两端时视为四角"""
        if self.layout is None: return side
        corner = self.layout["corner"]

        if side in ("left", "right"):
            height = event.widget.winfo_height()
            if event.y < corner: return f"top_{side}"
            if event.y >= height - corner: return f"bottom_{side}"
            return side

        width = event.widget.winfo_width()
        if event.x < corner: return f"{side}_left"
        if event.x >= width - corner: return f"{side}_right"
        return side


    def bin_motion(self, event, side: str):
        cursor = GRIP_DIRECTIONS[self.direction(event, side)][1]
        try:
            if event.widget.cget("cursor") != cursor:
                event.widget.configure(cursor=cursor)
        except Exception:
            ...


    def bin_press(self, event, side: str):
        wmsz = GRIP_DIRECTIONS[self.direction(event, side)][0]
        hwnd = frame_hwnd(self.window)
        if not hwnd: return
        try:
            # 释放 Tk 在把手上的鼠标捕获, 由系统接管缩放 (与拖动系统边框效果一致)
            _user32.ReleaseCapture()
            _user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_SIZE | wmsz, 0)

        except Exception:
            ...


    def ensure_owner(self):
        """把手设为主窗口的附属窗口, 主窗口被激活后也不会盖住把手"""
        owner = frame_hwnd(self.window)
        if not owner: return
        for grip in self.grips.values():
            ensure_owner(grip, owner)


    def sync(self, force: bool = False):
        """按主窗口可见边框重新摆放把手, 位置未变化时不做任何事"""
        if not self.visible: return
        self.ensure_owner()
        rects = frame_rects(self.window)
        if rects is None: return

        outer, visible = rects
        if not force and self.layout is not None and self.layout["visible"] == visible: return

        size = self.thickness(outer, visible)
        left, top, right, bottom = visible
        width, height = right - left, bottom - top
        self.layout = {"visible": visible, "corner": max(size * 2, 16)}

        geometries = {
            "left": (size, height + size * 2, left - size, top - size),
            "right": (size, height + size * 2, right, top - size),
            "top": (width, size, left, top - size),
            "bottom": (width, size, left, bottom),
        }

        for side, (w, h, x, y) in geometries.items():
            try: self.grips[side].geometry(f"{max(1, w)}x{max(1, h)}+{x}+{y}")
            except Exception: ...


    def show(self):
        if not self.visible:
            self.visible = True
            for grip in self.grips.values():
                try: grip.deiconify()
                except Exception: ...

        self.sync(force=True)
        for grip in self.grips.values():
            try: grip.lift()
            except Exception: ...


    def hide(self):
        if not self.visible: return
        self.visible = False
        self.layout = None
        for grip in self.grips.values():
            try: grip.withdraw()
            except Exception: ...


    def destroy(self):
        self.visible = False
        for grip in self.grips.values():
            try: grip.destroy()
            except Exception: ...
        self.grips.clear()

SAVE_SIZE_DEBOUNCE = 600

PREVIEW_NAME = "preview.png"

# 不设默认呼出快捷键, 由用户在右键菜单中自行设置
DEFAULT_HOTKEY = ""
# 旧版本默认快捷键, 未迁移的旧存档中保存的该值视为默认值并清除
LEGACY_DEFAULT_HOTKEY = "<ctrl>+z"
NO_DEFAULT_HOTKEY_FLAG = "no_default_hotkey"

MODIFIER_ALIASES = {
    "ctrl": "<ctrl>", "control": "<ctrl>",
    "alt": "<alt>",
    "shift": "<shift>",
    "win": "<cmd>", "cmd": "<cmd>", "super": "<cmd>",
}

NAMED_KEYS = (
    "space", "enter", "tab", "esc", "backspace", "delete",
    "home", "end", "insert", "up", "down", "left", "right",
)

DISPLAY_NAMES = {
    "<ctrl>": "Ctrl", "<alt>": "Alt", "<shift>": "Shift", "<cmd>": "Win",
    "<space>": "Space", "<enter>": "Enter", "<tab>": "Tab", "<esc>": "Esc",
    "<backspace>": "Backspace", "<delete>": "Delete", "<home>": "Home", "<end>": "End",
    "<insert>": "Insert", "<up>": "Up", "<down>": "Down", "<left>": "Left", "<right>": "Right",
}


def desktop_dir():
    """桌面目录, 兼容被重定向到 OneDrive 等位置的情况"""
    try:
        buffer = ctypes.create_unicode_buffer(260)
        # CSIDL_DESKTOPDIRECTORY = 0x0010
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buffer) == 0 and buffer.value:
            return buffer.value

    except Exception:
        ...

    return os.path.join(os.path.expanduser("~"), "Desktop")


def copy_clipboard(image: PIL.Image.Image):
    """将图片以 CF_DIB 格式写入剪贴板"""
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "BMP")
    # 去掉 BMP 文件头 (14 字节), 剪贴板 CF_DIB 只需要 DIB 数据
    data = buffer.getvalue()[14:]

    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)

    finally:
        win32clipboard.CloseClipboard()


def center_crop(image: PIL.Image.Image, width: int, height: int) -> PIL.Image.Image:
    left = (image.width - width) // 2
    top = (image.height - height) // 2
    return image.crop((left, top, left + width, top + height))


# -------------------------------------------------- 设置存档 (独立文件)

def settings_path() -> str:
    """工具设置文件路径 (local/screenshot_tool.json)"""
    try:
        return core.env.file.local.screenshot_tool

    except Exception:
        return os.path.join("local", "screenshot_tool.json")


def load_settings() -> dict:
    """读取设置, 无效字段回退默认值"""
    data = {"width": DEFAULT_WIDTH, "height": DEFAULT_HEIGHT, "hotkey": DEFAULT_HOTKEY, NO_DEFAULT_HOTKEY_FLAG: True}

    try:
        with open(settings_path(), "r", encoding="utf-8") as fileobject:
            stored = json.load(fileobject)

    except Exception:
        return data

    if not isinstance(stored, dict):
        return data

    width, height = stored.get("width"), stored.get("height")
    if isinstance(width, int) and not isinstance(width, bool) and isinstance(height, int) and not isinstance(height, bool):
        if MIN_SIZE <= width <= MAX_SIZE and MIN_SIZE <= height <= MAX_SIZE:
            data["width"], data["height"] = width, height

    hotkey = stored.get("hotkey")
    # 清除旧版本自动保存的默认快捷键, 用户主动设置过的保留
    if hotkey == LEGACY_DEFAULT_HOTKEY and not stored.get(NO_DEFAULT_HOTKEY_FLAG):
        hotkey = None

    if isinstance(hotkey, str) and hotkey:
        try:
            from pynput import keyboard
            keyboard.HotKey.parse(hotkey)
            data["hotkey"] = hotkey

        except Exception:
            ...

    return data


def save_settings(**changes):
    """更新并写入设置文件"""
    data = load_settings()
    data.update(changes)

    try:
        path = settings_path()
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)

        with open(path, "w", encoding="utf-8") as fileobject:
            json.dump(data, fileobject, ensure_ascii=False, indent=4)

    except Exception as e:
        core.log.error(f"保存截图工具设置失败 {e.__class__.__name__}: {e}", L.WINDOW)


def save_size(width: int, height: int):
    save_settings(width=width, height=height)


# -------------------------------------------------- 快捷键

def normalize_hotkey(text: str) -> str | None:
    """将用户输入的快捷键 (如 Ctrl+Z) 转为 pynput 格式 (<ctrl>+z), 无效返回 None"""
    if not isinstance(text, str): return None

    text = text.strip().lower().replace(" ", "")
    if not text: return None

    modifiers = []
    key = None

    for part in text.split("+"):
        if not part: return None

        if part in MODIFIER_ALIASES:
            modifier = MODIFIER_ALIASES[part]
            if modifier not in modifiers:
                modifiers.append(modifier)
            continue

        if key is not None: return None

        if len(part) == 1 and part.isalnum():
            key = part

        elif re.fullmatch(r"f([1-9]|1[0-2])", part):
            key = f"<{part}>"

        elif part in NAMED_KEYS:
            key = f"<{part}>"

        else:
            return None

    if key is None or not modifiers: return None

    canonical = "+".join(modifiers + [key])

    try:
        from pynput import keyboard
        keyboard.HotKey.parse(canonical)

    except Exception:
        return None

    return canonical


def display_hotkey(canonical: str) -> str:
    """pynput 格式转为显示文本, 如 <ctrl>+z -> Ctrl + Z"""
    if not canonical:
        return "未设置"

    parts = []
    for part in canonical.split("+"):
        if part in DISPLAY_NAMES:
            parts.append(DISPLAY_NAMES[part])

        elif part.startswith("<") and part.endswith(">"):
            parts.append(part[1:-1].capitalize())

        else:
            parts.append(part.upper())

    return " + ".join(parts)


class HotkeyManager (object):
    """全局快捷键监听, 触发时在主线程呼出工具窗口"""
    POLL_INTERVAL = 120

    def __init__(self):
        self.listener = None
        self.hotkey = None
        self._lock = threading.Lock()
        self._pending = False
        self._poll_id = None

    def apply(self, hotkey: str) -> bool:
        # 未设置快捷键: 不注册全局监听
        if not hotkey:
            self.stop()
            self.hotkey = ""
            return True

        if self.listener is not None and self.hotkey == hotkey:
            try:
                if self.listener.running:
                    self.schedule()
                    return True
            except Exception:
                ...

        self.stop()
        self.hotkey = hotkey

        try:
            from pynput import keyboard
            keyboard.HotKey.parse(hotkey)

            self.listener = keyboard.GlobalHotKeys({hotkey: self.on_activate})
            self.listener.daemon = True
            self.listener.start()
            self.schedule()
            return True

        except Exception as e:
            core.log.error(f"注册呼出快捷键失败 {hotkey} {e.__class__.__name__}: {e}", L.WINDOW)
            self.listener = None
            return False

    def stop(self):
        if self.listener is not None:
            try: self.listener.stop()
            except Exception: ...
            self.listener = None

        with self._lock:
            self._pending = False

    def on_activate(self):
        # 监听线程中触发, 仅做标记, 由主线程轮询执行
        with self._lock:
            self._pending = True

    def schedule(self):
        """在主线程登记轮询 (需在 Tk 主线程调用)"""
        if self._poll_id is not None: return

        try:
            window = core.window.mainwindow
            if window is None or not window.winfo_exists(): return
            self._poll_id = window.after(self.POLL_INTERVAL, self.poll)

        except Exception:
            self._poll_id = None

    def poll(self):
        self._poll_id = None
        if self.listener is None: return

        with self._lock:
            pending, self._pending = self._pending, False

        if pending:
            try:
                summon()
            except Exception as e:
                core.log.error(f"呼出截图工具失败 {e.__class__.__name__}: {e}", L.WINDOW)

        self.schedule()


class containe ():
    action = threading.Lock()
    instance = None


_hotkey_manager = HotkeyManager()


def start_hotkey() -> bool:
    """按设置注册全局呼出快捷键 (幂等)"""
    return _hotkey_manager.apply(load_settings()["hotkey"])


def summon():
    """呼出工具窗口: 已打开则置于最前, 否则新开一个"""
    tool = containe.instance
    try:
        if tool is not None and tool.window.winfo_exists():
            tool.window.deiconify()
            tool.window.lift()
            tool.restore_grips()
            tool.window.focus_force()
            return

    except Exception:
        ...

    OCDCrop()


# -------------------------------------------------- 对话框

class SizeDialog (object):
    """设置分辨率大小对话框 (自定义宽高, 无预设)"""
    def __init__(self, parent, width: int, height: int, on_confirm):
        self.on_confirm = on_confirm

        self.window = ttkbootstrap.Toplevel("设置分辨率大小")
        self.window.withdraw()
        self.window.transient(parent)
        self.window.resizable(width=False, height=False)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)
        dialogs._set_icon(self.window)

        self.var_width = tkinter.StringVar(value=str(width))
        self.var_height = tkinter.StringVar(value=str(height))

        frame = ttkbootstrap.Frame(self.window)
        frame.pack(side="top", fill="x", padx=16, pady=(16, 8))

        ttkbootstrap.Label(frame, text="宽度").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        self.entry_width = ttkbootstrap.Entry(frame, textvariable=self.var_width, width=10, justify="center")
        self.entry_width.grid(row=0, column=1, pady=4)

        ttkbootstrap.Label(frame, text="高度").grid(row=0, column=2, sticky="w", padx=(16, 8), pady=4)
        self.entry_height = ttkbootstrap.Entry(frame, textvariable=self.var_height, width=10, justify="center")
        self.entry_height.grid(row=0, column=3, pady=4)

        ttkbootstrap.Label(self.window, text=f"宽度和高度范围 {MIN_SIZE} ~ {MAX_SIZE} 像素",
                           anchor="center").pack(side="top", fill="x", padx=16)

        frame_button = ttkbootstrap.Frame(self.window)
        frame_button.pack(side="top", fill="x", padx=16, pady=16)

        ttkbootstrap.Button(frame_button, text="取消", width=8, bootstyle="secondary-outline", cursor="hand2",
                            command=self.window.destroy).pack(side="right")
        ttkbootstrap.Button(frame_button, text="确定", width=8, bootstyle="info-outline", cursor="hand2",
                            command=self.bin_confirm).pack(side="right", padx=(0, 10))

        self.window.bind("<Return>", self.bin_confirm)
        self.window.bind("<Escape>", lambda *_: self.window.destroy())

        dialogs.center_window(self.window, parent)
        self.window.deiconify()
        self.window.lift()
        self.window.focus_set()
        self.entry_width.focus_set()
        self.entry_width.select_range(0, "end")


    def bin_confirm(self, *_):
        try:
            width = int(self.var_width.get().strip())
            height = int(self.var_height.get().strip())

        except ValueError:
            core.window.messagebox.showerror(title="尺寸无效", message="宽度和高度必须是整数", parent=self.window)
            return

        if not (MIN_SIZE <= width <= MAX_SIZE and MIN_SIZE <= height <= MAX_SIZE):
            core.window.messagebox.showerror(
                title="尺寸无效",
                message=f"宽度和高度必须在 {MIN_SIZE} ~ {MAX_SIZE} 之间",
                parent=self.window)
            return

        self.window.destroy()
        self.on_confirm(width, height)


class HotkeyDialog (object):
    """设置呼出快捷键对话框"""
    def __init__(self, parent, hotkey: str, on_confirm):
        self.on_confirm = on_confirm

        self.window = ttkbootstrap.Toplevel("设置呼出快捷键")
        self.window.withdraw()
        self.window.transient(parent)
        self.window.resizable(width=False, height=False)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)
        dialogs._set_icon(self.window)

        self.var_hotkey = tkinter.StringVar(value=display_hotkey(hotkey))

        ttkbootstrap.Label(self.window, text="呼出快捷键").pack(side="top", anchor="w", padx=16, pady=(16, 4))
        self.entry_hotkey = ttkbootstrap.Entry(self.window, textvariable=self.var_hotkey, width=28, justify="center")
        self.entry_hotkey.pack(side="top", fill="x", padx=16)

        ttkbootstrap.Label(self.window, text="示例: Ctrl+Z、Ctrl+Shift+S、Alt+F9\n需至少包含一个修饰键 (Ctrl / Alt / Shift / Win)",
                           anchor="w", justify="left").pack(side="top", fill="x", padx=16, pady=(8, 0))

        frame_button = ttkbootstrap.Frame(self.window)
        frame_button.pack(side="top", fill="x", padx=16, pady=16)

        ttkbootstrap.Button(frame_button, text="取消", width=8, bootstyle="secondary-outline", cursor="hand2",
                            command=self.window.destroy).pack(side="right")
        ttkbootstrap.Button(frame_button, text="确定", width=8, bootstyle="info-outline", cursor="hand2",
                            command=self.bin_confirm).pack(side="right", padx=(0, 10))

        self.window.bind("<Return>", self.bin_confirm)
        self.window.bind("<Escape>", lambda *_: self.window.destroy())

        dialogs.center_window(self.window, parent)
        self.window.deiconify()
        self.window.lift()
        self.window.focus_set()
        self.entry_hotkey.focus_set()
        self.entry_hotkey.select_range(0, "end")


    def bin_confirm(self, *_):
        canonical = normalize_hotkey(self.var_hotkey.get())

        if canonical is None:
            core.window.messagebox.showerror(
                title="快捷键无效",
                message="无法识别的快捷键\n示例: Ctrl+Z、Ctrl+Shift+S、Alt+F9\n需至少包含一个修饰键 (Ctrl / Alt / Shift / Win)",
                parent=self.window)
            return

        self.window.destroy()
        self.on_confirm(canonical)


class OCDCrop (object):
    def __init__(self):
        result = containe.action.acquire(timeout=0.01)
        if not result:
            # 已打开则直接置于最前, 不重复创建也不提示
            tool = containe.instance
            if tool is not None and dialogs.bring_to_front(tool.window):
                try: tool.restore_grips()
                except Exception: ...
            return

        settings = load_settings()
        self.width, self.height = settings["width"], settings["height"]
        self.hotkey = settings["hotkey"]
        self.save_to_desktop = False
        self.status_after = None
        self.save_after = None
        self.drag_offset = None
        self.poll_after = None
        self.last_state = "normal"
        self.repair_after = None
        self.title_hook = None
        # 以下标记由标题栏窗口过程设置, 在 poll 中处理
        self.capture_pending = False
        self.menu_pending = None
        self.drop_pending = None
        self.hit_check_at = 0.0
        self.last_repair = 0.0

        containe.instance = self

        bg, accent = self.theme_colors()

        # 主窗口: 内容区色键透明, 标题栏与系统边框由系统绘制保持不透明
        self.window = ttkbootstrap.Toplevel()
        self.window.title(self.title_base())
        self.window.resizable(width=True, height=True)
        self.window.minsize(MIN_SIZE, MIN_SIZE)
        self.window.attributes("-topmost", True)
        self.window.protocol("WM_DELETE_WINDOW", self.bin_close)
        dialogs._set_icon(self.window)
        self.window.configure(bg=CHROMA)
        self.window.attributes("-transparentcolor", CHROMA)

        # 不透明描边 (4 条细边框, 中间留空露出透明内容区)
        for options in (
            dict(x=0, y=0, relwidth=1, height=BORDER),
            dict(x=0, rely=1, y=-BORDER, relwidth=1, height=BORDER),
            dict(x=0, y=0, width=BORDER, relheight=1),
            dict(relx=1, x=-BORDER, y=0, width=BORDER, relheight=1),
        ):
            tkinter.Frame(self.window, bg=accent).place(**options)

        # 缩放把手: 代替色键窗口无法可靠接收鼠标的系统缩放边框
        self.grips = ResizeGrips(self.window, bg)

        # 内容区色键透明, 鼠标始终穿透到下方窗口; 只有不透明的描边能收到客户区鼠标事件,
        # 主要交互 (双击截图 / 右键菜单 / 拖放) 由标题栏窗口过程接管, 见 ensure_title_bar
        # 子控件的点击事件会沿 bindtags 传递到窗口
        self.window.bind("<ButtonPress-1>", self.bin_drag_start)
        self.window.bind("<B1-Motion>", self.bin_drag_move)
        self.window.bind("<ButtonRelease-1>", self.bin_drag_end)
        self.window.bind("<Button-3>", self.bin_menu)
        self.window.bind("<Escape>", self.bin_close)

        self.window.bind("<Configure>", self.bin_configure)
        # 主窗口最小化 / 隐藏时缩放把手随之隐藏, 恢复时重新显示
        self.window.bind("<Unmap>", self.bin_unmap, add="+")
        self.window.bind("<Map>", self.bin_map, add="+")

        self.menu = PopupMenu(self.window)

        sw, sh = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        x = max(0, (sw - self.width) // 2)
        y = max(0, (sh - self.height) // 2)
        self.window.geometry(f"{self.width}x{self.height}+{x}+{y}")
        self.window.update_idletasks()
        # 去掉最大化按钮, 并接管标题栏双击 (截图) / 右键 (菜单) / 拖放 (裁剪)
        self.ensure_title_bar()
        self.grips.show()
        self.poll_after = self.window.after(POLL_INTERVAL, self.poll)

        # 确保全局呼出快捷键已注册
        start_hotkey()


    def theme_colors(self):
        try:
            colors = core.window.style.colors
            return colors.bg, colors.info

        except Exception:
            return "#1f1f1f", "#4da6ff"


    def title_size(self) -> str:
        return f"截图工具  {self.width} × {self.height}"


    def title_base(self) -> str:
        return f"{self.title_size()}  |  双击标题栏截图  |  右键标题栏菜单  |  拖入图片到标题栏裁剪"


    def ensure_title_bar(self):
        """确保主窗口无最大化按钮、无最小化 / 还原动画, 且标题栏双击钩子有效 (Tk 重建或修改窗口样式时重新应用)"""
        hwnd = frame_hwnd(self.window)
        if not hwnd: return

        try: remove_maximize_box(hwnd)
        except Exception: ...

        if self.title_hook is not None and self.title_hook.active and self.title_hook.hwnd == hwnd:
            return

        if self.title_hook is not None:
            self.title_hook.remove()
            self.title_hook = None

        # 新窗口 (首次创建或 Tk 重建) 关闭最小化 / 还原动画
        disable_transitions(hwnd)

        try:
            self.title_hook = TitleBarHook(hwnd, self.request_capture, self.request_menu, self.request_drop)

        except Exception as e:
            core.log.error(f"接管截图工具标题栏失败 {e.__class__.__name__}: {e}", L.WINDOW)


    # 以下 request_* 在窗口过程中调用, 不能直接操作 tkinter, 仅做标记由 poll 执行
    def request_capture(self):
        self.capture_pending = True


    def request_menu(self, x: int, y: int):
        self.menu_pending = (x, y)


    def request_drop(self, files: list[str]):
        if files: self.drop_pending = files


    def update_title(self):
        self.window.title(self.title_base())


    def window_visible(self) -> bool:
        """主窗口是否处于可见状态 (非最小化 / 隐藏)"""
        try:
            return self.window.winfo_exists() and self.window.state() in ("normal", "zoomed")

        except Exception:
            return False


    def poll(self):
        """主循环轮询: 处理标题栏窗口过程标记的操作 (截图 / 菜单 / 拖放), 同步缩放把手与标题栏状态"""
        self.poll_after = None
        try:
            if not self.window.winfo_exists(): return
        except Exception:
            return

        self.track_state()

        # 兜底: 主窗口最小化 / 隐藏但缩放把手仍显示时, 隐藏缩放把手
        if not self.window_visible():
            self.grips.hide()

        else:
            self.ensure_title_bar()

            # 缩放把手跟随主窗口 (位置未变化时不做任何事)
            if self.grips.visible:
                self.grips.sync()
            else:
                self.grips.show()

            # 标题栏命中失效 (点击穿透) 时自动修复
            self.check_hit_test()

        self.handle_pending()

        try:
            if self.window.winfo_exists():
                self.poll_after = self.window.after(POLL_INTERVAL, self.poll)
        except Exception:
            ...


    def handle_pending(self):
        """执行标题栏窗口过程标记的操作: 右键菜单、拖放裁剪、双击截图"""
        menu, self.menu_pending = self.menu_pending, None
        files, self.drop_pending = self.drop_pending, None
        capture, self.capture_pending = self.capture_pending, False

        actions = []
        if menu is not None: actions.append(("打开菜单", lambda: self.show_menu(*menu)))
        if files is not None: actions.append(("处理拖入图片", lambda: self.bin_drop(files)))
        if capture: actions.append(("截图", self.bin_capture))

        for name, action in actions:
            # 窗口已最小化 / 隐藏 (如上一个操作关闭了窗口) 时放弃剩余操作
            if not self.window_visible(): return
            try:
                action()
            except Exception as e:
                core.log.error(f"截图工具{name}失败 {e.__class__.__name__}: {e}", L.WINDOW)


    def track_state(self):
        """检测主窗口从最大化还原, 还原后修复标题栏命中

        色键透明 (-transparentcolor) 窗口从最大化还原后, 系统会把整个标题栏当作透明区域,
        鼠标点击直接穿透到下方窗口, 导致工具窗口无法选中、无法关闭。
        最小化再恢复一次可让系统重建命中区域, 因此还原后立即无动画地执行一次。
        """
        try:
            state = self.window.state()
        except Exception:
            return

        previous, self.last_state = self.last_state, state
        if previous == "zoomed" and state == "normal" and self.repair_after is None:
            self.repair_after = self.window.after(REPAIR_DELAY, self.repair_hit_test)


    def title_hit_broken(self) -> bool:
        """抽查标题栏若干点: 点击落到了位于工具窗口下方的其他窗口, 说明标题栏命中已失效

        色键透明窗口在最大化 / 贴边分屏等状态还原后, 系统用于命中判断的窗口画面缓存中,
        标题栏位置会残留色键颜色, 被当作透明区域, 点击直接穿透到下方窗口。
        """
        rects = frame_rects(self.window)
        if rects is None: return False

        hwnd = frame_hwnd(self.window)
        if not hwnd: return False
        own = {hwnd, *(frame_hwnd(grip) for grip in self.grips.grips.values())}

        try:
            client_top = self.window.winfo_rooty()
        except Exception:
            return False

        left, top, right, _ = rects[1]
        if client_top - top < 4 or right - left < 16: return False

        # WindowFromPoint 会向本线程窗口发送 WM_NCHITTEST, 系统据此更新标题栏按钮的悬停状态:
        # 检测点落在按钮上会把按钮点亮, 鼠标悬停在按钮上时检测其他点又会让按钮熄灭,
        # 反复检测会导致按钮不停闪烁。因此:
        # - 只抽查标题栏按钮左侧的区域 (标题文字区), 不碰按钮
        # - 鼠标悬停在按钮上时, 只检测鼠标所在的点 (与真实鼠标位置一致, 不改变悬停状态)
        try:
            px, py = self.window.winfo_pointerxy()
        except Exception:
            return False

        buttons_left = caption_buttons_left(hwnd, rects[0][0], rects[0][2])
        if buttons_left <= px < right and top <= py < client_top:
            points = [(px, py)]

        else:
            right = min(right, buttons_left)
            if right - left < 16: return False

            # 抽查范围: 标题栏上下各留 2 像素, 左右各留 4 像素
            step_y = (client_top - top - 4) / max(1, HIT_CHECK_ROWS - 1)
            step_x = (right - left - 8) / max(1, HIT_CHECK_POINTS - 1)
            points = [(int(left + 4 + step_x * i), int(top + 2 + step_y * j))
                      for j in range(HIT_CHECK_ROWS) for i in range(HIT_CHECK_POINTS)]

        for x, y in points:
            point = POINT(x, y)
            try:
                # 不在任何显示器上的点 (窗口部分移出屏幕) 无法判断, 跳过
                if not _user32.MonitorFromPoint(point, 0): continue
                hit = _user32.WindowFromPoint(point)
                if not hit: continue
                hit = _user32.GetAncestor(hit, GA_ROOT) or hit
                if hit in own: continue
                # 被位于上方的窗口 (其他置顶窗口、菜单等) 遮挡属于正常情况
                if is_above(hwnd, hit): continue
                return True

            except Exception:
                return False

        return False


    def check_hit_test(self):
        """定期检测标题栏命中, 失效时自动修复 (修复后仍失效则冷却一段时间再试)"""
        now = time.monotonic()
        if now < self.hit_check_at: return
        self.hit_check_at = now + HIT_CHECK_INTERVAL / 1000

        # 移动 / 缩放窗口过程中 (按住鼠标) 不检测
        if key_down(VK_LBUTTON) or key_down(VK_RBUTTON): return
        if self.repair_after is not None or now - self.last_repair < REPAIR_COOLDOWN: return

        if self.title_hit_broken():
            self.repair_after = self.window.after(0, self.repair_hit_test)


    def repair_hit_test(self):
        self.repair_after = None
        self.last_repair = time.monotonic()
        try:
            if not self.window.winfo_exists() or self.window.state() != "normal": return
            disable_transitions(frame_hwnd(self.window))
            # 最小化 / 恢复会触发 <Unmap> / <Map>, 缩放把手随之隐藏并重新显示
            self.window.iconify()
            self.window.update_idletasks()
            self.window.deiconify()
            self.window.lift()
            self.last_state = "normal"

        except Exception as e:
            core.log.error(f"修复截图工具窗口失败 {e.__class__.__name__}: {e}", L.WINDOW)


    def bin_unmap(self, event):
        if event.widget is not self.window: return
        self.grips.hide()


    def bin_map(self, event):
        if event.widget is not self.window: return
        self.restore_grips()


    def cancel_after(self, name: str):
        """取消保存在属性 name 中的 after 任务并清空该属性"""
        after_id = getattr(self, name)
        if after_id is None: return
        setattr(self, name, None)
        try: self.window.after_cancel(after_id)
        except Exception: ...


    def show_status(self, text: str, clear: bool = True):
        self.cancel_after("status_after")

        # 状态紧跟在尺寸后面显示 (操作提示较长, 放在后面窄窗口下会被截断)
        self.window.title(f"{self.title_size()}  |  {text}" if text else self.title_base())

        if clear:
            self.status_after = self.window.after(3000, lambda: self.show_status("", False))


    def schedule_save_size(self):
        self.cancel_after("save_after")
        self.save_after = self.window.after(SAVE_SIZE_DEBOUNCE, self.flush_save_size)


    def flush_save_size(self):
        self.save_after = None
        save_size(self.width, self.height)


    def bin_configure(self, event):
        # 窗口移动或拖动边缘/四角缩放后: 同步缩放把手位置, 同步实际客户区尺寸
        if event.widget is not self.window: return
        self.track_state()
        self.grips.sync()

        # 最大化 / 最小化 / 贴边分屏 (含纵向最大化) 不算设置分辨率, 恢复后沿用原尺寸
        try:
            if self.window.state() != "normal": return
        except Exception:
            ...

        if window_arranged(self.window): return

        if event.width <= 1 or event.height <= 1: return
        if (event.width, event.height) == (self.width, self.height): return

        # 拉伸窗口也算设置分辨率
        self.width, self.height = event.width, event.height
        self.update_title()
        self.schedule_save_size()


    def apply_size(self, width: int, height: int):
        old_width, old_height = self.width, self.height
        self.width, self.height = width, height

        # 以窗口中心为基准缩放, 保持对准位置
        x = self.window.winfo_x() + (old_width - width) // 2
        y = self.window.winfo_y() + (old_height - height) // 2
        self.window.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        self.update_title()
        save_size(width, height)


    def bin_open_size(self, *_):
        SizeDialog(self.window, self.width, self.height, self.apply_size)


    def bin_open_hotkey(self, *_):
        HotkeyDialog(self.window, self.hotkey, self.apply_hotkey)


    def apply_hotkey(self, hotkey: str):
        previous = self.hotkey
        self.hotkey = hotkey
        save_settings(hotkey=hotkey)

        if _hotkey_manager.apply(hotkey):
            self.show_status(f"呼出快捷键: {display_hotkey(hotkey)}")
            return

        self.hotkey = previous
        save_settings(hotkey=previous)
        _hotkey_manager.apply(previous)
        core.window.messagebox.showerror(
            title="设置失败",
            message="呼出快捷键注册失败\n可能已被其他程序占用, 请更换快捷键")


    def restore_grips(self):
        try:
            # 主窗口最小化 / 隐藏时不显示缩放把手, 否则会挡住下方窗口
            if not self.window_visible(): return
            self.grips.show()

        except Exception:
            ...


    def bin_toggle_save(self, *_):
        self.save_to_desktop = not self.save_to_desktop
        self.show_status(f"保存到桌面: {'已开启' if self.save_to_desktop else '已关闭'}")


    def show_menu(self, x: int, y: int):
        """工具菜单: 右键标题栏 (或描边) 弹出, 全程只需鼠标, 游戏中按住 Alt 呼出鼠标即可操作"""
        self.menu.clear()
        self.menu.add_command("截图 (同双击标题栏)", self.bin_capture)
        self.menu.add_command(f"保存到桌面: {'已开启' if self.save_to_desktop else '已关闭'}", self.bin_toggle_save)
        self.menu.add_separator()
        self.menu.add_command(f"设置分辨率大小... (当前 {self.width} × {self.height})", self.bin_open_size)
        self.menu.add_command(f"设置呼出快捷键... (当前 {display_hotkey(self.hotkey)})", self.bin_open_hotkey)
        self.menu.add_separator()
        self.menu.add_command("退出截图工具", self.bin_close)
        self.menu.popup(x, y)


    def bin_menu(self, event):
        self.show_menu(event.x_root, event.y_root)


    def bin_drag_start(self, event):
        self.drag_offset = (event.x_root - self.window.winfo_x(), event.y_root - self.window.winfo_y())


    def bin_drag_move(self, event):
        if self.drag_offset is None: return
        x = event.x_root - self.drag_offset[0]
        y = event.y_root - self.drag_offset[1]
        self.window.geometry(f"+{x}+{y}")


    def bin_drag_end(self, *_):
        self.drag_offset = None


    def deliver(self, image: PIL.Image.Image):
        """将截取结果复制到剪贴板, 按需保存到桌面"""
        messages = []

        try:
            copy_clipboard(image)
            messages.append("已复制到剪贴板")

        except Exception as e:
            core.log.error(f"复制到剪贴板失败 {e.__class__.__name__}: {e}", L.WINDOW)
            messages.append(f"复制到剪贴板失败: {e.__class__.__name__} {e}")

        if self.save_to_desktop:
            path = os.path.join(desktop_dir(), PREVIEW_NAME)
            try:
                image.save(path)
                messages.append(f"已保存到桌面 {PREVIEW_NAME}")

            except Exception as e:
                core.log.error(f"保存预览图失败 {path} {e.__class__.__name__}: {e}", L.WINDOW)
                messages.append(f"保存到桌面失败: {e.__class__.__name__} {e}")

        self.show_status("  |  ".join(messages))


    def bin_capture(self, *_):
        self.drag_offset = None
        left = self.window.winfo_rootx()
        top = self.window.winfo_rooty()
        width, height = self.window.winfo_width(), self.window.winfo_height()
        # 贴边分屏时按当前画面截取, 但不改动记录的分辨率
        if not window_arranged(self.window):
            self.width, self.height = width, height

        # 截取前先隐藏工具窗口、菜单与缩放把手, 否则它们会被截进画面
        self.menu.close()
        self.grips.hide()
        self.window.withdraw()
        self.window.update_idletasks()
        time.sleep(0.15)
        try:
            screenshot = PIL.ImageGrab.grab(bbox=(left, top, left + width, top + height), all_screens=True)

        except Exception as e:
            core.log.error(f"截取画面失败 {e.__class__.__name__}: {e}", L.WINDOW)
            core.window.messagebox.showerror(title="截取失败", message=f"截取画面失败\n{e.__class__.__name__}: {e}")
            return

        finally:
            self.window.deiconify()
            self.window.lift()
            self.restore_grips()

        self.deliver(screenshot)


    def bin_drop(self, files: list[str]):
        """拖放到标题栏的完整截图: 按当前尺寸居中裁剪 (多个文件取最后一个)"""
        try:
            image = PIL.Image.open(files[-1])
            self.deliver(center_crop(image, self.width, self.height))

        except Exception as e:
            core.log.error(f"处理拖入图片失败 {e.__class__.__name__}: {e}", L.WINDOW)
            core.window.messagebox.showerror(title="处理失败", message=f"处理拖入的图片失败\n{e.__class__.__name__}: {e}")


    def bin_close(self, *_):
        # 尚未写入的尺寸立即保存
        if self.save_after is not None:
            self.cancel_after("save_after")
            save_size(self.width, self.height)

        for name in ("status_after", "poll_after", "repair_after"):
            self.cancel_after(name)

        self.capture_pending = False
        self.menu_pending = None
        self.drop_pending = None
        if self.title_hook is not None:
            self.title_hook.remove()

        if containe.instance is self:
            containe.instance = None

        containe.action.release()
        self.menu.close()
        self.grips.destroy()
        self.window.destroy()
