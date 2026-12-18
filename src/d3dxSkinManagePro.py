# -*- coding: utf-8 -*-

import os
import sys
import ctypes

# 无控制台模式 (pythonw / PyInstaller --windowed) 下 stdout/stderr 为 None
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

import libs.crash_trace
libs.crash_trace.enable()

import core


# ! 禁用 Windows 缩放
# * 让程序使用自己的 DPI 适配
try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception: ...


def main():
    try:
        libs.crash_trace.install_tk_excepthook(core.window.mainwindow)

    except Exception as e:
        libs.crash_trace.write("tk.hook_failed", f"{e.__class__.__name__}: {e}")

    libs.crash_trace.write("app.run", "begin")
    core.run()
    libs.crash_trace.write("app.run", "end")


if __name__ == '__main__':
    main()
    sys.exit(0)
