# -*- coding: utf-8 -*-
"""系统托盘

关闭主窗口时可将程序隐藏到系统托盘 (任务栏通知区域),
通过托盘图标恢复主窗口或退出程序。

使用 Win32 API 实现, 不依赖第三方库。
托盘窗口建立在主线程, 窗口消息回调只记录事件,
由 Tk 定时器在主线程中处理, 避免在窗口回调内直接调用 Tcl/Tk。
"""

import ctypes
import os
from ctypes import wintypes

import core
from constant import L


LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


WM_NULL = 0x0000
WM_CLOSE = 0x0010
WM_TRAYICON = 0x8000 + 1  # WM_APP + 1

WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x0000
NIM_DELETE = 0x0002
NIF_MESSAGE = 0x0001
NIF_ICON = 0x0002
NIF_TIP = 0x0004

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
IDI_APPLICATION = 32512
SM_CXSMICON = 49
SM_CYSMICON = 50

MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100

ID_SHOW = 1
ID_EXIT = 2

TRAY_ICON_ID = 1
POLL_INTERVAL = 100  # ms, 托盘消息的处理间隔


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HANDLE),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HANDLE),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HANDLE),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HANDLE),
    ]


kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM

user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
user32.UnregisterClassW.restype = wintypes.BOOL

user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID
]
user32.CreateWindowExW.restype = wintypes.HWND

user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL

user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE

user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
user32.LoadIconW.restype = wintypes.HANDLE

user32.DestroyIcon.argtypes = [wintypes.HANDLE]
user32.DestroyIcon.restype = wintypes.BOOL

user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int

user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = wintypes.HMENU

user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL

user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.DestroyMenu.restype = wintypes.BOOL

user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
user32.TrackPopupMenu.restype = ctypes.c_int

user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL

user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL


class Tray(object):
    """系统托盘图标

    on_show: 恢复主窗口
    on_exit: 退出程序
    回调均在主线程 (Tk 事件循环) 中执行。
    """

    def __init__(self, root, on_show, on_exit, tooltip: str = "", icon_path: str | None = None):
        self.root = root
        self.on_show = on_show
        self.on_exit = on_exit
        self.tooltip = tooltip[:127]
        self.icon_path = icon_path if isinstance(icon_path, str) and os.path.isfile(icon_path) else None

        self._class_name = f"{core.env.PROJECT}.TrayWindow"
        self._wndproc = WNDPROC(self._on_message)

        self._hwnd = None
        self._hicon = None
        self._own_icon = False
        self._icon_added = False
        self._pending = []
        self._poll_id = None

    def add_icon(self) -> bool:
        """显示托盘图标, 失败时返回 False"""
        if self._icon_added:
            return True

        try:
            if self._hwnd is None:
                self._create_window()

            if self._hicon is None:
                self._hicon = self._load_icon()

            nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
            nid.uCallbackMessage = WM_TRAYICON
            nid.hIcon = self._hicon
            nid.szTip = self.tooltip

            if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                raise OSError(f"Shell_NotifyIconW(NIM_ADD) failed: {ctypes.get_last_error()}")

        except Exception as e:
            core.log.error(f"创建托盘图标失败 {e.__class__.__name__}: {e}", L.WINDOW)
            return False

        self._icon_added = True
        self._pending.clear()
        self._schedule_poll()
        return True

    def remove_icon(self) -> None:
        """隐藏托盘图标"""
        if self._icon_added:
            nid = self._make_nid(0)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._icon_added = False

        self._pending.clear()
        self._cancel_poll()

    def destroy(self) -> None:
        """隐藏托盘图标并释放托盘窗口"""
        self.remove_icon()

        if self._hicon is not None:
            if self._own_icon:
                user32.DestroyIcon(self._hicon)
            self._hicon = None
            self._own_icon = False

        if self._hwnd is not None:
            hwnd, self._hwnd = self._hwnd, None
            user32.DestroyWindow(hwnd)
            user32.UnregisterClassW(self._class_name, kernel32.GetModuleHandleW(None))

    def _create_window(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name

        if not user32.RegisterClassExW(ctypes.byref(wc)):
            raise OSError(f"RegisterClassExW failed: {ctypes.get_last_error()}")

        hwnd = user32.CreateWindowExW(
            0, self._class_name, self._class_name, 0,
            0, 0, 0, 0,
            None, None, hinst, None
        )
        if not hwnd:
            error = ctypes.get_last_error()
            user32.UnregisterClassW(self._class_name, hinst)
            raise OSError(f"CreateWindowExW failed: {error}")

        self._hwnd = hwnd

    def _load_icon(self):
        if self.icon_path is not None:
            cx = user32.GetSystemMetrics(SM_CXSMICON)
            cy = user32.GetSystemMetrics(SM_CYSMICON)
            hicon = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if hicon:
                self._own_icon = True
                return hicon

        return user32.LoadIconW(None, IDI_APPLICATION)

    def _make_nid(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = TRAY_ICON_ID
        nid.uFlags = flags
        return nid

    def _on_message(self, hwnd, msg, wparam, lparam):
        # 运行在主线程的窗口回调中, 只记录事件, 不直接调用 Tcl/Tk
        try:
            if msg == WM_TRAYICON:
                event = lparam & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._pending.append("show")
                elif event == WM_RBUTTONUP:
                    self._pending.append("menu")
                return 0

            if msg == WM_CLOSE:
                return 0

            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        except Exception:
            return 0

    def _schedule_poll(self) -> None:
        try:
            self._poll_id = self.root.after(POLL_INTERVAL, self._poll)
        except Exception:
            self._poll_id = None

    def _cancel_poll(self) -> None:
        poll_id, self._poll_id = self._poll_id, None
        if poll_id is None:
            return

        try:
            self.root.after_cancel(poll_id)
        except Exception:
            ...

    def _poll(self) -> None:
        self._poll_id = None
        if not self._icon_added:
            return

        while self._pending:
            action = self._pending.pop(0)

            if action == "show":
                self._invoke(self.on_show)
                if not self._icon_added:
                    return

            elif action == "menu":
                command = self._show_menu()
                if command == ID_SHOW:
                    self._invoke(self.on_show)
                    if not self._icon_added:
                        return
                elif command == ID_EXIT:
                    self._invoke(self.on_exit)
                    return

        if self._icon_added:
            self._schedule_poll()

    def _invoke(self, callback) -> None:
        try:
            callback()
        except Exception as e:
            core.log.error(f"托盘操作执行失败 {e.__class__.__name__}: {e}", L.WINDOW)

    def _show_menu(self) -> int:
        menu = user32.CreatePopupMenu()
        if not menu:
            return 0

        try:
            user32.AppendMenuW(menu, MF_STRING, ID_SHOW, "显示主窗口")
            user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "退出程序")

            point = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(point))

            # 弹出菜单前需要将托盘窗口设为前台, 否则点击菜单外部时菜单不会关闭
            user32.SetForegroundWindow(self._hwnd)
            command = user32.TrackPopupMenu(
                menu,
                TPM_RIGHTBUTTON | TPM_BOTTOMALIGN | TPM_RETURNCMD | TPM_NONOTIFY,
                point.x, point.y, 0, self._hwnd, None
            )
            user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
            return command

        finally:
            user32.DestroyMenu(menu)
