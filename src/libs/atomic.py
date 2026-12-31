# -*- coding: utf-8 -*-
"""原子写入

先写入同目录下的临时文件并落盘, 再用 os.replace 一次性替换目标文件:
写入过程中崩溃、断电或序列化失败时, 原文件保持不变, 不会留下半截内容。

临时文件名形如 ".<文件名>.<随机>.atomic-tmp", 异常中断时可能残留,
可通过 is_temp_file 识别并跳过 / 清理 (例如分类目录会把每个文件都视为一个分类)。

本模块不依赖 core, 可在任意位置与测试中使用。
"""

# std
import os
import re
import json
import time
import tempfile


TEMP_SUFFIX = ".atomic-tmp"

# 早期版本 (导出包导入) 使用的临时文件名 "<文件名>.tmp-<8 位十六进制>", 一并识别以便跳过与清理
_LEGACY_TEMP_PATTERN = re.compile(r"\.tmp-[0-9a-f]{8}$", re.IGNORECASE)

# os.replace 在 Windows 上可能因杀毒软件 / 索引服务短暂占用目标文件而失败, 稍后重试
REPLACE_RETRIES = 5
REPLACE_RETRY_DELAY = 0.05


def is_temp_file(name: str) -> bool:
    """文件名 (或路径) 是否为原子写入产生的临时文件 (含早期版本的命名)"""
    base = os.path.basename(name)
    return base.endswith(TEMP_SUFFIX) or _LEGACY_TEMP_PATTERN.search(base) is not None


def _replace(source: str, target: str) -> None:
    for attempt in range(REPLACE_RETRIES):
        try:
            os.replace(source, target)
            return

        except PermissionError:
            if attempt == REPLACE_RETRIES - 1: raise
            time.sleep(REPLACE_RETRY_DELAY * (attempt + 1))


def _write(path: str, mode: str, data, encoding: str | None = None, newline: str | None = None) -> None:
    path = os.fspath(path)
    directory = os.path.dirname(os.path.abspath(path))
    fd, temp = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.", suffix=TEMP_SUFFIX, dir=directory)

    try:
        with os.fdopen(fd, mode, encoding=encoding, newline=newline) as file_object:
            file_object.write(data)
            file_object.flush()
            os.fsync(file_object.fileno())

        _replace(temp, path)

    except BaseException:
        try: os.remove(temp)
        except OSError: ...
        raise


def write_bytes(path: str, data: bytes) -> None:
    """原子写入二进制内容"""
    _write(path, "wb", data)


def write_text(path: str, text: str, encoding: str = "utf-8", newline: str | None = None) -> None:
    """原子写入文本内容

    newline 与内置 open 一致: 默认 None 时 "\\n" 按平台转换 (Windows 下为 "\\r\\n"),
    与直接 open(path, "w") 写入的结果相同
    """
    _write(path, "w", text, encoding=encoding, newline=newline)


def write_json(path: str, data, encoding: str = "utf-8", **dump_kwargs) -> None:
    """原子写入 JSON; 先完成序列化再写入, 序列化失败不会触碰目标文件"""
    write_text(path, json.dumps(data, **dump_kwargs), encoding=encoding)


__all__ = [
    "TEMP_SUFFIX",
    "is_temp_file",
    "write_bytes",
    "write_text",
    "write_json",
]
