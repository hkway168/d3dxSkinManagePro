# -*- coding: utf-8 -*-
"""通用对话框 (移植自原版 widgets.dialogs)

- select_tags: 标签选择器, 从可选标签中勾选, 并允许额外输入
- text_edit:   多行文本编辑器
- center_window: 将窗口居中到父窗口
"""

# std
import tkinter

# site
import ttkbootstrap

# local
import core

# self
from . import dpi


def work_area(window=None) -> tuple[int, int, int, int]:
    """屏幕可用工作区 (扣除任务栏), 返回 (x, y, width, height)"""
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

    if window is not None:
        return 0, 0, window.winfo_screenwidth(), window.winfo_screenheight()
    return 0, 0, 1920, 1080


FRAME_WIDTH_RESERVE = 16   # 左右边框与阴影 (96 DPI 下的像素)
FRAME_HEIGHT_RESERVE = 40  # 标题栏与上下边框 (96 DPI 下的像素)


def max_window_size(window=None) -> tuple[int, int]:
    """客户区在可用工作区内可取的最大尺寸 (预留标题栏、边框与少量边距)"""
    _, _, area_w, area_h = work_area(window)
    margin = dpi.scale(8) * 2
    return (max(dpi.scale(160), area_w - dpi.scale(FRAME_WIDTH_RESERVE) - margin),
            max(dpi.scale(120), area_h - dpi.scale(FRAME_HEIGHT_RESERVE) - margin))


def center_window(window, parent=None, width: int | None = None, height: int | None = None):
    """将 window 居中到 parent (默认主窗口) 上, 并将外框限制在工作区内"""
    parent = parent or core.window.mainwindow
    window.update_idletasks()

    max_w, max_h = max_window_size(window)
    w = min(width or window.winfo_reqwidth(), max_w)
    h = min(height or window.winfo_reqheight(), max_h)
    w, h = max(1, w), max(1, h)

    area_x, area_y, area_w, area_h = work_area(window)
    frame_w = dpi.scale(FRAME_WIDTH_RESERVE)
    frame_h = dpi.scale(FRAME_HEIGHT_RESERVE)

    try:
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        if pw <= 1 or ph <= 1: raise RuntimeError

    except Exception:
        px, py, pw, ph = area_x, area_y, area_w, area_h

    # geometry 的坐标是外框左上角, 宽高是客户区尺寸
    x = px + (pw - w - frame_w) // 2
    y = py + (ph - h - frame_h) // 2
    x = min(max(area_x, x), area_x + max(0, area_w - w - frame_w))
    y = min(max(area_y, y), area_y + max(0, area_h - h - frame_h))

    window.geometry(f"{w}x{h}+{x}+{y}")


def bring_to_front(window) -> bool:
    """若窗口仍存在则还原并置于最前, 返回是否成功 (用于工具窗口防重复打开)"""
    try:
        if window is None or not window.winfo_exists(): return False
        if window.state() == "iconic": window.deiconify()
        window.lift()
        window.focus_force()
        return True

    except Exception:
        return False


def _set_icon(window):
    try:
        window.iconbitmap(default=core.env.file.local.iconbitmap)
        window.iconbitmap(bitmap=core.env.file.local.iconbitmap)

    except Exception:
        ...


def split_rows(content: str | list) -> list[list[str]]:
    """将 "空格分隔 / 换行分行" 的内容解析为二维标签列表"""
    if isinstance(content, str):
        rows = content.split("\n")

    elif isinstance(content, list):
        rows = [x if isinstance(x, str) else " ".join(x) for x in content]

    else:
        raise TypeError("content must be a string, list of strings, or list of lists of strings.")

    result = []
    for row in rows:
        items = [x for x in row.replace("\t", " ").split(" ") if x]
        if items: result.append(items)

    return result


def split_tags(content: str | list) -> list[str]:
    """解析空格分隔的标签, 去重并保持顺序"""
    if isinstance(content, (list, tuple)): content = " ".join(content)
    return list(dict.fromkeys(x for x in str(content).split() if x))


def _blend(widget, color_a: str, color_b: str, ratio: float) -> str:
    """将 color_a 按 ratio 混合到 color_b 上, 返回 #rrggbb"""
    r1, g1, b1 = (v // 257 for v in widget.winfo_rgb(color_a))
    r2, g2, b2 = (v // 257 for v in widget.winfo_rgb(color_b))
    mix = lambda a, b: round(a * ratio + b * (1 - ratio))
    return "#%02x%02x%02x" % (mix(r1, r2), mix(g1, g2), mix(b1, b2))


class _ScrollFrame (ttkbootstrap.Frame):
    """可纵向滚动的容器, 内容放在 self.inner 中

    - 内容不足一屏时自动隐藏滚动条, 内容始终顶部对齐
    - 滚动区域高度至少等于视口高度, 拖动滚动条不会把内容拖到空白区域
    """

    def __init__(self, master, height: int | None = None, autohide: bool = True, **kwds):
        super().__init__(master, **kwds)
        self.autohide = autohide
        self._scrollbar_visible = False
        self._wheel_bound: set[str] = set()

        options = {"highlightthickness": 0, "borderwidth": 0}
        if height: options["height"] = height
        self.canvas = tkinter.Canvas(self, **options)
        self.scrollbar = ttkbootstrap.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttkbootstrap.Frame(self.canvas)

        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")

        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner.bind("<Configure>", self.sync_scrollregion)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.bind_wheel()

        try: self.canvas.configure(background=core.window.style.colors.bg)
        except Exception: ...


    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self._window, width=event.width)
        self.sync_scrollregion()


    def sync_scrollregion(self, *_):
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width <= 1 or height <= 1: return

        content = self.inner.winfo_reqheight()
        overflow = content > height

        if self.autohide:
            if overflow and not self._scrollbar_visible:
                self._scrollbar_visible = True
                self.scrollbar.pack(side="right", fill="y", before=self.canvas)
            elif not overflow and self._scrollbar_visible:
                self._scrollbar_visible = False
                self.scrollbar.pack_forget()
        elif not self._scrollbar_visible:
            self._scrollbar_visible = True
            self.scrollbar.pack(side="right", fill="y", before=self.canvas)

        self.canvas.configure(scrollregion=(0, 0, width, max(content, height)))
        if not overflow: self.canvas.yview_moveto(0)


    def bind_wheel(self, widget=None):
        """在容器及其所有子控件上绑定滚轮滚动 (需在新增子控件后重新调用, 重复调用不会重复绑定)"""
        widget = widget or self
        name = str(widget)
        if name not in self._wheel_bound:
            self._wheel_bound.add(name)
            widget.bind("<MouseWheel>", self._on_wheel, add="+")
        for child in widget.winfo_children():
            self.bind_wheel(child)


    def _on_wheel(self, event):
        if self.canvas.yview() == (0.0, 1.0): return
        step = int(-event.delta / 120)
        if step == 0 and event.delta: step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step, "units")


class SelectTags (object):
    """标签选择器 (模态)"""

    def __init__(self, title: str = "", optional: str | list = "", selected: str | list = "",
                 extracos: bool = True, *, width: int = 500, height: int = 400, parent=None):
        self.parent = parent or core.window.mainwindow
        self.extracos = extracos
        self.lst_optional = split_rows(optional)
        self.lst_selected = split_tags(selected)
        self.result: list[str] = list(self.lst_selected)
        self.vtags: dict[str, ttkbootstrap.BooleanVar] = {}

        self.window = ttkbootstrap.Toplevel(title)
        self.window.withdraw()
        self.window.transient(self.parent)
        _set_icon(self.window)

        self.scroll = _ScrollFrame(self.window)
        self.frame_option = ttkbootstrap.Frame(self.window)
        self.entry_extra = ttkbootstrap.Entry(self.window)
        self.label_extra = ttkbootstrap.Label(self.window, text="额外标签 (空格分隔):", anchor="w")
        self.button_sure = ttkbootstrap.Button(self.frame_option, text="确定", width=10, bootstyle="info-outline", command=self.bin_sure)
        self.button_cancel = ttkbootstrap.Button(self.frame_option, text="取消", width=10, bootstyle="warning-outline", command=self.bin_cancel)

        # 先固定底部按钮与输入区, 内容区弹性收缩, 窗口变小时按钮不会被裁掉
        self.frame_option.pack(side="bottom", fill="x", padx=5, pady=(0, 5))
        if self.extracos:
            self.entry_extra.pack(side="bottom", fill="x", padx=5, pady=(0, 5))
            self.label_extra.pack(side="bottom", fill="x", padx=5)
        self.scroll.pack(side="top", fill="both", expand=True, padx=5, pady=5)
        self.button_sure.pack(side="right")
        self.button_cancel.pack(side="right", padx=(0, 5))

        self._construct()

        self.window.protocol("WM_DELETE_WINDOW", self.bin_cancel)
        self.window.bind("<Escape>", self.bin_cancel)
        center_window(self.window, self.parent, dpi.scale(width), dpi.scale(height))
        self.window.deiconify()
        self.window.grab_set()
        self.window.focus_set()


    def _construct(self):
        if not self.lst_optional:
            ttkbootstrap.Label(self.scroll.inner, text="暂无可选标签\n可在 工具 -> 可选标签编辑 中添加", anchor="center").pack(fill="x", pady=10)

        for row, items in enumerate(self.lst_optional):
            frame = ttkbootstrap.Frame(self.scroll.inner)
            frame.pack(side="top", fill="x", pady=(0 if row == 0 else 5, 0))

            for column, tag in enumerate(items):
                if tag not in self.vtags:
                    self.vtags[tag] = ttkbootstrap.BooleanVar(value=tag in self.lst_selected)

                ttkbootstrap.Checkbutton(
                    frame, text=tag, variable=self.vtags[tag], bootstyle="success-outline-toolbutton"
                ).pack(side="left", padx=(0 if column == 0 else 5, 0))

        self.entry_extra.insert(0, " ".join(x for x in self.lst_selected if x not in self.vtags))
        self.scroll.bind_wheel()


    def bin_sure(self, *_):
        result = [x for x in self.vtags if self.vtags[x].get()]
        if self.extracos: result += split_tags(self.entry_extra.get())
        self.result = list(dict.fromkeys(result))
        self.window.destroy()


    def bin_cancel(self, *_):
        self.result = list(self.lst_selected)
        self.window.destroy()


    def wait(self) -> list[str]:
        self.window.wait_window()
        return self.result


class SelectUsers (object):
    """用户环境多选对话框 (模态), 返回选中的用户名列表"""

    def __init__(self, title: str = "", users: list[str] | None = None, selected: list[str] | None = None,
                 tips: str = "", *, width: int = 420, height: int | None = None, parent=None):
        self.parent = parent or core.window.mainwindow
        self.lst_users = list(dict.fromkeys(x for x in (users or []) if isinstance(x, str) and x))
        self.lst_selected = [x for x in self.lst_users if x in set(selected or [])]
        self.result: list[str] = list(self.lst_selected)
        self.vusers: dict[str, ttkbootstrap.BooleanVar] = {}
        self._rows: dict[str, dict] = {}
        self._hover: str | None = None
        self._width = width
        self._height = height

        self.pad = dpi.scale(14)

        self.window = ttkbootstrap.Toplevel(title)
        self.window.withdraw()
        self.window.transient(self.parent)
        self.window.resizable(True, True)
        _set_icon(self.window)
        self._resolve_colors()

        self.frame_body = ttkbootstrap.Frame(self.window)
        self.frame_body.pack(side="top", fill="both", expand=True, padx=self.pad, pady=self.pad)

        self.label_tips = None
        if tips:
            self.label_tips = ttkbootstrap.Label(
                self.frame_body, text=tips, anchor="w", justify="left", foreground=self.colors["muted"]
            )
            self.label_tips.pack(side="top", fill="x", pady=(0, dpi.scale(10)))
            self.label_tips.bind("<Configure>", self._on_tips_configure)

        self.frame_option = ttkbootstrap.Frame(self.frame_body)
        self.frame_option.pack(side="bottom", fill="x", pady=(dpi.scale(10), 0))
        self.label_count = ttkbootstrap.Label(self.frame_option, text="", anchor="w", foreground=self.colors["muted"])
        self.label_count.pack(side="left")
        self.button_sure = ttkbootstrap.Button(
            self.frame_option, text="确定", width=10, bootstyle="info-outline", cursor="hand2", command=self.bin_sure
        )
        self.button_cancel = ttkbootstrap.Button(
            self.frame_option, text="取消", width=10, bootstyle="warning-outline", cursor="hand2", command=self.bin_cancel
        )
        self.button_sure.pack(side="right")
        self.button_cancel.pack(side="right", padx=(0, dpi.scale(6)))

        self.scroll = _ScrollFrame(self.frame_body)
        self.scroll.pack(side="top", fill="both", expand=True)

        self._construct()
        self.scroll.bind_wheel()
        self._apply_geometry()

        self.window.protocol("WM_DELETE_WINDOW", self.bin_cancel)
        self.window.bind("<Escape>", self.bin_cancel)
        self.window.deiconify()
        self.window.grab_set()
        self.window.focus_set()


    def _resolve_colors(self):
        try:
            style = core.window.style
            colors = style.colors
            bg, fg, border, success = colors.bg, colors.fg, colors.border, colors.success
            light = getattr(getattr(style, "theme", None), "mode", "dark") == "light"

        except Exception:
            bg, fg, border, success, light = "#212529", "#f8f9fa", "#45484b", "#479f76", False

        row = _blend(self.window, fg, bg, 0.04)
        self.colors = {
            "bg": bg,
            "fg": fg,
            "row": row,
            "success": success,
            "muted": _blend(self.window, fg, bg, 0.62),
            "selected": _blend(self.window, success, row, 0.12 if light else 0.16),
            "track_off": _blend(self.window, border, row, 0.9),
            "knob": "#ffffff",
        }


    def _construct(self):
        if not self.lst_users:
            ttkbootstrap.Label(
                self.scroll.inner, text="暂无用户环境", anchor="center", foreground=self.colors["muted"]
            ).pack(fill="x", pady=dpi.scale(18))
            self._update_count()
            return

        try: current = core.userenv.user_name if isinstance(core.userenv.user_name, str) else None
        except Exception: current = None

        for user in self.lst_users:
            self.vusers[user] = ttkbootstrap.BooleanVar(value=user in self.lst_selected)
            self._build_row(user, user == current)

        self._update_count()


    def _build_row(self, user: str, is_current: bool):
        bg = self._row_bg(user)

        frame = tkinter.Frame(self.scroll.inner, bg=bg, cursor="hand2", highlightthickness=0, borderwidth=0)
        frame.pack(side="top", fill="x", pady=(0, dpi.scale(6)))

        name = tkinter.Label(frame, text=user, bg=bg, fg=self.colors["fg"], anchor="w", cursor="hand2")
        name.pack(side="left", padx=(dpi.scale(12), 0), pady=dpi.scale(9))

        badge = None
        if is_current:
            badge = tkinter.Label(
                frame, text="当前", bg=bg, fg=_blend(self.window, self.colors["success"], bg, 0.95),
                anchor="w", cursor="hand2"
            )
            badge.pack(side="left", padx=(dpi.scale(6), 0))

        toggle = tkinter.Canvas(
            frame, width=dpi.scale(40), height=dpi.scale(22), bg=bg,
            highlightthickness=0, borderwidth=0, cursor="hand2"
        )
        toggle.pack(side="right", padx=(dpi.scale(8), dpi.scale(12)))

        self._rows[user] = {"frame": frame, "name": name, "badge": badge, "toggle": toggle}
        self._refresh_row(user)

        for widget in (frame, name, badge, toggle):
            if widget is None: continue
            widget.bind("<ButtonRelease-1>", lambda e, u=user: self._on_click(u, e))
            widget.bind("<Enter>", lambda *_, u=user: self._set_hover(u))
            widget.bind("<Leave>", lambda *_, u=user: self._clear_hover(u))


    def _row_bg(self, user: str) -> str:
        return self.colors["selected"] if self.vusers[user].get() else self.colors["row"]


    def _pointer_in_row(self, user: str) -> bool:
        try:
            frame = self._rows[user]["frame"]
            x, y = frame.winfo_pointerxy()
            fx, fy = frame.winfo_rootx(), frame.winfo_rooty()
            return fx <= x < fx + frame.winfo_width() and fy <= y < fy + frame.winfo_height()

        except Exception:
            return False


    def _set_hover(self, user: str):
        if self._hover == user: return
        previous, self._hover = self._hover, user
        if previous: self._refresh_row(previous)
        self._refresh_row(user)


    def _clear_hover(self, user: str):
        if self._hover != user: return
        if self._pointer_in_row(user): return
        self._hover = None
        self._refresh_row(user)


    def _on_click(self, user: str, event=None):
        if not self._pointer_in_row(user): return
        self._toggle(user)


    def _toggle(self, user: str):
        var = self.vusers[user]
        var.set(not var.get())
        self._refresh_row(user)
        self._update_count()


    def _refresh_row(self, user: str):
        row = self._rows[user]
        bg = self._row_bg(user)
        if self._hover == user: bg = _blend(self.window, self.colors["fg"], bg, 0.06)

        row["frame"].configure(bg=bg)
        row["name"].configure(bg=bg)
        if row["badge"] is not None:
            row["badge"].configure(bg=bg, fg=_blend(self.window, self.colors["success"], bg, 0.95))
        row["toggle"].configure(bg=bg)
        self._draw_toggle(user)


    def _draw_toggle(self, user: str):
        canvas = self._rows[user]["toggle"]
        canvas.delete("all")

        width = int(canvas.cget("width"))
        height = int(canvas.cget("height"))
        radius = height / 2
        on = bool(self.vusers[user].get())
        track = self.colors["success"] if on else self.colors["track_off"]
        knob = self.colors["knob"]

        canvas.create_oval(0, 0, height, height, fill=track, outline=track)
        canvas.create_oval(width - height, 0, width, height, fill=track, outline=track)
        canvas.create_rectangle(radius, 0, width - radius, height, fill=track, outline=track)

        inset = max(dpi.scale(2), round(height * 0.14))
        knob_radius = radius - inset
        center_x = width - radius if on else radius
        center_y = height / 2
        canvas.create_oval(
            center_x - knob_radius, center_y - knob_radius, center_x + knob_radius, center_y + knob_radius,
            fill=knob, outline=knob
        )


    def _update_count(self):
        total = len(self.lst_users)
        if not total:
            self.label_count.configure(text="")
            return

        count = sum(1 for x in self.lst_users if self.vusers[x].get())
        self.label_count.configure(text=f"已选择 {count} / {total} 个环境")


    def _on_tips_configure(self, event):
        wrap = max(dpi.scale(80), event.width - dpi.scale(2))
        if wrap != int(self.label_tips.cget("wraplength") or 0):
            self.label_tips.configure(wraplength=wrap)


    def _set_tips_wrap(self, width: int):
        if self.label_tips is None: return
        self.label_tips.configure(wraplength=max(dpi.scale(80), width - self.pad * 2 - dpi.scale(2)))


    def _apply_geometry(self):
        """按内容自适应窗口大小: 列表不足一屏时贴合内容, 超出时限制高度并滚动"""
        self.window.update_idletasks()
        screen_w, screen_h = self.window.winfo_screenwidth(), self.window.winfo_screenheight()

        base_w = min(dpi.scale(self._width), int(screen_w * 0.9))
        self._set_tips_wrap(base_w)
        self.window.update_idletasks()
        width = min(max(base_w, self.window.winfo_reqwidth()), int(screen_w * 0.9))
        self._set_tips_wrap(width)
        self.window.update_idletasks()

        canvas = self.scroll.canvas
        content_h = self.scroll.inner.winfo_reqheight()
        list_max = dpi.scale(self._height) if self._height else dpi.scale(320)
        list_min = dpi.scale(96)

        canvas.configure(height=max(1, min(content_h, list_max)))
        self.window.update_idletasks()

        max_h = int(screen_h * 0.82)
        if self.window.winfo_reqheight() > max_h:
            current_list = int(canvas.cget("height"))
            new_list = max(list_min, current_list - (self.window.winfo_reqheight() - max_h))
            canvas.configure(height=new_list)
            self.window.update_idletasks()

        height = min(self.window.winfo_reqheight(), max_h)

        center_window(self.window, self.parent, width, height)
        self.window.minsize(min(width, dpi.scale(320)), min(height, max(dpi.scale(140), height - int(canvas.cget("height")) + list_min)))


    def bin_sure(self, *_):
        self.result = [x for x in self.lst_users if self.vusers[x].get()]
        self.window.destroy()


    def bin_cancel(self, *_):
        self.result = list(self.lst_selected)
        self.window.destroy()


    def wait(self) -> list[str]:
        self.window.wait_window()
        return self.result


def select_users(title: str = "", users: list[str] | None = None, selected: list[str] | None = None,
                 tips: str = "", *, width: int = 420, height: int | None = None, parent=None) -> list[str]:
    """用户环境多选对话框, 返回选中的用户名列表; 取消时返回原选中项"""
    return SelectUsers(title, users, selected, tips, width=width, height=height, parent=parent).wait()


class TextEdit (object):
    """多行文本编辑器 (模态), 取消时返回 None"""

    def __init__(self, title: str = "", content: str = "", tips: str = "", *,
                 width: int = 500, height: int = 400, parent=None):
        self.parent = parent or core.window.mainwindow
        self.content = content
        self.result: str | None = None

        self.pad = dpi.scale(8)

        self.window = ttkbootstrap.Toplevel(title)
        self.window.withdraw()
        self.window.transient(self.parent)
        _set_icon(self.window)

        self.label_tips = ttkbootstrap.Label(self.window, text=tips, anchor="w", justify="left",
                                             wraplength=dpi.scale(max(160, width - 32)))
        self.text = ttkbootstrap.Text(self.window, width=0, height=0, undo=True)
        self.frame_option = ttkbootstrap.Frame(self.window)
        self.button_sure = ttkbootstrap.Button(self.frame_option, text="保存", width=10, bootstyle="info-outline", command=self.bin_sure)
        self.button_cancel = ttkbootstrap.Button(self.frame_option, text="取消", width=10, bootstyle="warning-outline", command=self.bin_cancel)

        self.frame_option.pack(side="bottom", fill="x", padx=self.pad, pady=(0, self.pad))
        if tips:
            self.label_tips.pack(side="top", fill="x", padx=self.pad, pady=(self.pad, 0))
            self.label_tips.bind("<Configure>", self._on_tips_configure)
        self.text.pack(side="top", fill="both", expand=True, padx=self.pad, pady=self.pad)
        self.button_sure.pack(side="right")
        self.button_cancel.pack(side="right", padx=(0, dpi.scale(5)))

        self.text.insert("1.0", content)
        self.text.edit_reset()

        self.window.protocol("WM_DELETE_WINDOW", self.bin_cancel)
        desired_w, desired_h = dpi.scale(width), dpi.scale(height)
        center_window(self.window, self.parent, desired_w, desired_h)
        self.window.minsize(min(desired_w, dpi.scale(280)), min(desired_h, dpi.scale(180)))
        self.window.deiconify()
        self.window.grab_set()
        self.text.focus_set()


    def _on_tips_configure(self, event):
        wrap = max(dpi.scale(120), event.width - dpi.scale(2))
        if int(self.label_tips.cget("wraplength") or 0) != wrap:
            self.label_tips.configure(wraplength=wrap)


    def bin_sure(self, *_):
        self.result = self.text.get("1.0", "end-1c")
        self.window.destroy()


    def bin_cancel(self, *_):
        self.result = None
        self.window.destroy()


    def wait(self) -> str | None:
        self.window.wait_window()
        return self.result


def select_tags(title: str = "", optional: str | list = "", selected: str | list = "",
                extracos: bool = True, *, width: int = 500, height: int = 400, parent=None) -> list[str]:
    """标签选择器, 返回选中的标签列表; 取消时返回原选中项"""
    return SelectTags(title, optional, selected, extracos, width=width, height=height, parent=parent).wait()


def text_edit(title: str = "", content: str = "", tips: str = "", *,
              width: int = 500, height: int = 400, parent=None) -> str | None:
    """文本编辑器, 返回编辑后的内容; 取消时返回 None"""
    return TextEdit(title, content, tips, width=width, height=height, parent=parent).wait()


__all__ = ["center_window", "split_rows", "split_tags", "select_tags", "select_users", "text_edit", "SelectTags", "SelectUsers", "TextEdit"]
