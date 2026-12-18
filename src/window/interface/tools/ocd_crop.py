# -*- coding: utf-8 -*-
"""截图工具 (原 强迫症预览图裁剪工具)

工具窗口本身就是截取框:
- 内容区完全透明 (仅保留不透明的标题栏与描边), 可透过窗口看到下方画面
- 按住窗口内部拖动可移动窗口, 拖动窗口边缘/四角可拉伸大小, 截取尺寸随窗口实时变化
- 双击窗口内容区: 截取窗口范围内的画面并自动复制到剪贴板,
  可在右键菜单开启同时保存到桌面 preview.png (标题栏文字仅用于显示尺寸与状态)
- 右键菜单: 设置分辨率大小 (无预设, 自定义宽高)、设置呼出快捷键、开关保存到桌面
- 分辨率大小会被记住, 下次打开工具时沿用上一次的设置, 拖动窗口缩放同样会记录
- 全局快捷键 (默认不设置, 可在右键菜单设置) 可在任意位置呼出工具窗口
- 也可将完整截图拖入窗口, 按当前尺寸居中裁剪

实现说明:
Windows 下让顶层窗口部分区域真正透明只能使用 -transparentcolor (色键),
但色键区域会穿透鼠标消息。因此采用双窗口:
- window  主窗口: 内容区为色键透明, 只绘制不透明的描边, 标题栏与系统边框不透明
- overlay 覆盖层: 位于内容区上方的无边框置顶窗口, alpha 取 1/255 (视觉上完全透明,
  但 alpha 为 0 时同样会穿透鼠标), 负责接收双击、拖动、右键等鼠标事件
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
import windnd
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

# 覆盖层透明度 (1/255): 视觉上完全透明, 但 alpha 为 0 时会穿透鼠标消息
OVERLAY_ALPHA = 1 / 255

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
            tool.restore_overlay()
            tool.window.focus_force()
            return

    except Exception:
        ...

    OCDCrop()


# -------------------------------------------------- 对话框

class SizeDialog (object):
    """设置分辨率大小对话框 (自定义宽高, 无预设)"""
    def __init__(self, parent, width: int, height: int, on_confirm, on_close=None):
        self.on_confirm = on_confirm
        self.on_close = on_close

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
        self.window.bind("<Destroy>", self.bin_destroy, add="+")

        dialogs.center_window(self.window, parent)
        self.window.deiconify()
        self.window.lift()
        self.window.focus_set()
        self.entry_width.focus_set()
        self.entry_width.select_range(0, "end")


    def bin_destroy(self, event):
        # 无论确定 / 取消 / 关闭, 对话框销毁后都通知调用方 (恢复覆盖层)
        if event.widget is not self.window: return
        if self.on_close is not None:
            self.on_close()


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
    def __init__(self, parent, hotkey: str, on_confirm, on_close=None):
        self.on_confirm = on_confirm
        self.on_close = on_close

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
        self.window.bind("<Destroy>", self.bin_destroy, add="+")

        dialogs.center_window(self.window, parent)
        self.window.deiconify()
        self.window.lift()
        self.window.focus_set()
        self.entry_hotkey.focus_set()
        self.entry_hotkey.select_range(0, "end")


    def bin_destroy(self, event):
        if event.widget is not self.window: return
        if self.on_close is not None:
            self.on_close()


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
            core.window.messagebox.showerror(title="操作已被阻止", message="请勿重复启动该工具")
            return

        settings = load_settings()
        self.width, self.height = settings["width"], settings["height"]
        self.hotkey = settings["hotkey"]
        self.save_to_desktop = False
        self.status_after = None
        self.save_after = None
        self.drag_offset = None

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

        # 覆盖层: 无边框置顶透明窗口, 覆盖在内容区上方接收鼠标事件
        self.overlay = tkinter.Toplevel()
        self.overlay.withdraw()
        self.overlay.overrideredirect(True)
        self.overlay.attributes("-topmost", True)
        self.overlay.configure(bg=bg)
        self.overlay.attributes("-alpha", OVERLAY_ALPHA)

        for widget in (self.window, self.overlay):
            # 子控件的点击事件会沿 bindtags 传递到窗口
            widget.bind("<Double-1>", self.bin_capture)
            widget.bind("<ButtonPress-1>", self.bin_drag_start)
            widget.bind("<B1-Motion>", self.bin_drag_move)
            widget.bind("<ButtonRelease-1>", self.bin_drag_end)
            widget.bind("<Button-3>", self.bin_menu)
            widget.bind("<Escape>", self.bin_close)

        self.window.bind("<Configure>", self.bin_configure)

        # 拖放回调中不能直接调用 tkinter, 否则会闪退, 需经子线程投递回主循环
        windnd.hook_dropfiles(self.overlay, func=lambda items: threading.Thread(
            None, lambda: self.window.after(0, self.bin_drop, list(items)), daemon=True).start())

        self.menu = PopupMenu(self.window)

        sw, sh = self.window.winfo_screenwidth(), self.window.winfo_screenheight()
        x = max(0, (sw - self.width) // 2)
        y = max(0, (sh - self.height) // 2)
        self.window.geometry(f"{self.width}x{self.height}+{x}+{y}")
        self.window.update_idletasks()
        self.overlay.deiconify()
        self.sync_overlay()

        # 确保全局呼出快捷键已注册
        start_hotkey()


    def theme_colors(self):
        try:
            colors = core.window.style.colors
            return colors.bg, colors.info

        except Exception:
            return "#1f1f1f", "#4da6ff"


    def title_base(self) -> str:
        return f"截图工具  {self.width} × {self.height}  |  双击截图"


    def update_title(self):
        self.window.title(self.title_base())


    def sync_overlay(self):
        """让覆盖层与主窗口内容区 (去掉描边) 重合"""
        try:
            if self.overlay.state() == "withdrawn": return
            self.overlay.geometry(
                f"{max(1, self.window.winfo_width() - BORDER * 2)}x{max(1, self.window.winfo_height() - BORDER * 2)}"
                f"+{self.window.winfo_rootx() + BORDER}+{self.window.winfo_rooty() + BORDER}")
            self.overlay.lift()

        except Exception:
            ...


    def show_status(self, text: str, clear: bool = True):
        if self.status_after is not None:
            try: self.window.after_cancel(self.status_after)
            except Exception: ...
            self.status_after = None

        self.window.title(f"{self.title_base()}  |  {text}" if text else self.title_base())

        if clear:
            self.status_after = self.window.after(3000, lambda: self.show_status("", False))


    def schedule_save_size(self):
        if self.save_after is not None:
            try: self.window.after_cancel(self.save_after)
            except Exception: ...
            self.save_after = None

        self.save_after = self.window.after(SAVE_SIZE_DEBOUNCE, self.flush_save_size)


    def flush_save_size(self):
        self.save_after = None
        save_size(self.width, self.height)


    def bin_configure(self, event):
        # 窗口移动或拖动边缘/四角缩放后: 同步覆盖层位置, 同步实际客户区尺寸
        if event.widget is not self.window: return
        self.sync_overlay()

        # 标题栏双击最大化 / 最小化不算设置分辨率, 恢复后沿用原尺寸
        try:
            if self.window.state() != "normal": return
        except Exception:
            ...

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
        # 覆盖层是置顶窗口且盖在内容区上, 会挡住对话框的点击与拖动, 打开期间先隐藏
        self.overlay.withdraw()
        SizeDialog(self.window, self.width, self.height, self.apply_size, on_close=self.restore_overlay)


    def bin_open_hotkey(self, *_):
        self.overlay.withdraw()
        HotkeyDialog(self.window, self.hotkey, self.apply_hotkey, on_close=self.restore_overlay)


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


    def restore_overlay(self):
        try:
            if not self.overlay.winfo_exists(): return
            self.overlay.deiconify()
            self.sync_overlay()

        except Exception:
            ...


    def bin_toggle_save(self, *_):
        self.save_to_desktop = not self.save_to_desktop
        self.show_status(f"保存到桌面: {'已开启' if self.save_to_desktop else '已关闭'}")


    def bin_menu(self, event):
        self.menu.clear()
        self.menu.add_command(f"设置分辨率大小... (当前 {self.width} × {self.height})", self.bin_open_size)
        self.menu.add_command(f"设置呼出快捷键... (当前 {display_hotkey(self.hotkey)})", self.bin_open_hotkey)
        self.menu.add_command(f"保存到桌面: {'已开启' if self.save_to_desktop else '已关闭'}", self.bin_toggle_save)
        self.menu.add_separator()
        self.menu.add_command("关闭", self.bin_close)
        self.menu.popup(event.x_root, event.y_root)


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
        left = self.window.winfo_rootx()
        top = self.window.winfo_rooty()
        width, height = self.window.winfo_width(), self.window.winfo_height()
        self.width, self.height = width, height

        # 截取前先隐藏工具窗口与覆盖层, 否则窗口本身会被截进画面
        self.overlay.withdraw()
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
            self.overlay.deiconify()
            self.window.lift()
            self.sync_overlay()

        self.deliver(screenshot)


    def bin_drop(self, items):
        try:
            item = items.pop()
            content = item.decode("gb18030")

            image = PIL.Image.open(content)
            self.deliver(center_crop(image, self.width, self.height))

        except Exception as e:
            core.log.error(f"处理拖入图片失败 {e.__class__.__name__}: {e}", L.WINDOW)
            core.window.messagebox.showerror(title="处理失败", message=f"处理拖入的图片失败\n{e.__class__.__name__}: {e}")


    def bin_close(self, *_):
        if self.save_after is not None:
            try: self.window.after_cancel(self.save_after)
            except Exception: ...
            self.save_after = None
            save_size(self.width, self.height)

        if self.status_after is not None:
            try: self.window.after_cancel(self.status_after)
            except Exception: ...
            self.status_after = None

        if containe.instance is self:
            containe.instance = None

        containe.action.release()
        try: self.overlay.destroy()
        except Exception: ...
        self.window.destroy()
