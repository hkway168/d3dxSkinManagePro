# -*- coding: utf-8 -*-
"""检查更新结果窗口: 显示新版本信息与更新说明 (Markdown 原文), 仅提供「前往下载」与「关闭」"""

# std
import webbrowser

# site
import ttkbootstrap

# local
import core
from constant import *

# self
from . import dpi
from . import dialogs


class UpdateDialog (object):
    def __init__(self, release, current: str, parent=None):
        self.release = release
        self.parent = parent or core.window.mainwindow
        pad = dpi.scale(10)

        self.window = ttkbootstrap.Toplevel("检查更新")
        self.window.withdraw()
        self.window.transient(self.parent)
        dialogs._set_icon(self.window)

        title = f"发现新版本 v{release.version}（当前版本 v{current}）"
        info = f"发布于 {release.published_at}" if release.published_at else ""

        ttkbootstrap.Label(self.window, text=title, anchor="w", bootstyle="success").pack(side="top", fill="x", padx=pad, pady=(pad, 0))
        if info:
            ttkbootstrap.Label(self.window, text=info, anchor="w").pack(side="top", fill="x", padx=pad, pady=(dpi.scale(4), 0))

        frame_option = ttkbootstrap.Frame(self.window)
        frame_option.pack(side="bottom", fill="x", padx=pad, pady=(0, pad))

        frame_text = ttkbootstrap.Frame(self.window)
        frame_text.pack(side="top", fill="both", expand=True, padx=pad, pady=pad)

        scrollbar = ttkbootstrap.Scrollbar(frame_text, orient="vertical")
        self.text = ttkbootstrap.Text(frame_text, wrap="word", width=0, height=0, yscrollcommand=scrollbar.set)
        scrollbar.config(command=self.text.yview)
        scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        # 更新说明按 Release 正文原文显示, 不做 Markdown 格式化
        body = (release.body or "").replace("\r\n", "\n").replace("\r", "\n")
        self.text.insert("1.0", body if body.strip() else "（该版本没有填写更新说明）")
        self.text.config(state="disabled")

        ttkbootstrap.Button(frame_option, text="关闭", width=10, bootstyle="warning-outline", cursor="hand2",
                            command=self.window.destroy).pack(side="right")
        ttkbootstrap.Button(frame_option, text="前往下载", width=10, bootstyle="info-outline", cursor="hand2",
                            command=self.bin_open_download).pack(side="right", padx=(0, dpi.scale(5)))

        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)
        self.window.bind("<Escape>", lambda *_: self.window.destroy())

        width, height = dpi.scale(560), dpi.scale(420)
        dialogs.center_window(self.window, self.parent, width, height)
        self.window.minsize(min(width, dpi.scale(360)), min(height, dpi.scale(240)))
        self.window.deiconify()
        self.window.grab_set()
        self.window.focus_set()


    def bin_open_download(self, *_):
        url = self.release.url or core.module.updater.releases_page_url()
        try:
            webbrowser.open(url)
            core.log.info(f"打开下载页面 {url}", L.MODULE_UPDATER)

        except Exception as e:
            core.log.error(f"打开下载页面失败 {e.__class__.__name__}: {e}", L.MODULE_UPDATER)
            core.window.messagebox.showerror(title="打开失败", message=f"无法打开浏览器，请手动访问：\n{url}", parent=self.window)


__all__ = ["UpdateDialog"]
