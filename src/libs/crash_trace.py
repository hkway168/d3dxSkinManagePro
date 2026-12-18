# -*- coding: utf-8 -*-
"""崩溃诊断

将原生崩溃栈 (faulthandler)、未捕获异常与关键操作标记同步写入 logs/crash-trace-<日期>.log,
不经过异步日志线程, 程序闪退时也能保留最后一条记录。
"""

import os
import sys
import faulthandler
import threading
import datetime
import traceback
import platform

_lock = threading.Lock()
_file = None
_path = ""


def _timestamp() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def write(mark: str, message: str = "") -> None:
    """同步写入一条诊断记录"""
    if _file is None: return

    try:
        thread = threading.current_thread()
        line = (f"[{_timestamp()}] [tid={threading.get_native_id()} py={threading.get_ident()} {thread.name}] "
                f"[{mark}] {message}\n")
        with _lock:
            _file.write(line)
            _file.flush()

    except Exception:
        ...


def enable() -> str:
    """启用崩溃诊断, 返回诊断日志路径"""
    global _file, _path
    if _file is not None: return _path

    try:
        log_dir = os.path.join(os.getcwd(), "logs")
        os.makedirs(log_dir, exist_ok=True)
        _path = os.path.join(log_dir, f"crash-trace-{datetime.date.today():%Y-%m-%d}.log")
        _file = open(_path, "a", encoding="utf-8")

    except Exception:
        _file = None
        _path = ""
        return ""

    # 原生崩溃 (SIGSEGV / SIGABRT / 访问冲突等) 时输出所有线程的调用栈
    try:
        faulthandler.enable(file=_file, all_threads=True)

    except Exception:
        ...

    write("trace.initial", f"pid={os.getpid()} python={sys.version.split()[0]} platform={platform.platform()} "
                           f"cwd={os.getcwd()} file={_path}")

    # Python 未捕获异常
    original_excepthook = sys.excepthook

    def _excepthook(exc_type, exc_value, exc_tb):
        write("python.uncaught", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)).rstrip())
        original_excepthook(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook

    # 子线程未捕获异常
    original_threading_excepthook = threading.excepthook

    def _threading_excepthook(args):
        if args.exc_type is not SystemExit:
            text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
            write("thread.uncaught", f"thread={getattr(args.thread, 'name', None)} {text.rstrip()}")
        original_threading_excepthook(args)

    threading.excepthook = _threading_excepthook
    return _path


def install_tk_excepthook(root) -> None:
    """记录 Tk 回调 (按钮 / 事件绑定等) 中未捕获的异常"""
    original = root.report_callback_exception

    def _report(exc_type, exc_value, exc_tb):
        write("tk.callback_exception", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)).rstrip())
        try:
            original(exc_type, exc_value, exc_tb)

        except Exception:
            ...

    root.report_callback_exception = _report
    write("tk.hook", f"report_callback_exception installed on {root}")
