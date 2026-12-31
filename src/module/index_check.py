# -*- coding: utf-8 -*-
"""索引一致性检查与修复

检查当前用户的 Mod 索引 (home/<用户名>/modsIndex) 与原始文件 (resources/mods) 是否一致:

- 损坏的索引:     JSON 无法解析或结构错误, 登录时会加载失败
- 缺少原始文件:   索引中有记录, 但 resources/mods 中没有对应文件
                  (可能是原版在线仓库中未下载的 Mod, 也可能是文件被误删)
- 孤立的原始文件: resources/mods 中的文件不被任何用户的索引引用
- 残留临时文件:   写入或导入中断时留下的临时文件

修复均为非破坏性或先备份:

- 损坏的索引重命名为 disabled-broken-<时间>-<原名> 隔离保留, 程序不再加载
- 移除缺失条目前先将索引文件备份到 backup_dir
- 孤立文件写入 recovered-index.json 恢复为新条目, 不删除任何文件

本模块不依赖 core, 所有路径由调用方传入, 便于在测试中使用。
调用方修改磁盘后需要重新加载内存中的索引, 否则注销时内存数据会覆盖修复结果。
"""

# std
import os
import re
import json
import time
import shutil
import datetime
from dataclasses import dataclass, field

# local
from libs import atomic


MODS_KEY = "mods"
DISABLED = "disabled"
INDEX_SUFFIX = ".json"
RECOVERED_INDEX_NAME = "recovered-index.json"
RECOVERED_OBJECT = "已恢复的 Mod"
BROKEN_PREFIX = f"{DISABLED}-broken-"

# 原始文件以 SHA 命名; 与导出包导入使用的校验规则一致
SHA_PATTERN = re.compile(r"^[0-9A-Za-z_-]{8,128}$")

# 导入复制中的临时文件
PART_SUFFIX = ".part"

# 临时文件最近修改过时可能正被其他操作使用, 跳过
TEMP_MIN_AGE = 10 * 60

_MAGIC = (
    (b"PK\x03\x04", "zip"),
    (b"PK\x05\x06", "zip"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"Rar!\x1a\x07", "rar"),
)


class IndexFormatError (Exception):
    """索引文件无法解析或结构错误, 异常信息可直接展示给用户"""


@dataclass
class BrokenIndex (object):
    path: str
    reason: str


@dataclass
class MissingEntry (object):
    sha: str
    index_path: str
    name: str
    object: str


@dataclass
class OrphanFile (object):
    sha: str
    path: str
    size: int
    type: str  # 按文件头识别的类型, 无法识别时为空字符串


@dataclass
class Report (object):
    index_dir: str
    mods_dir: str
    index_files: list[str] = field(default_factory=list)
    broken: list[BrokenIndex] = field(default_factory=list)
    missing: list[MissingEntry] = field(default_factory=list)
    orphans: list[OrphanFile] = field(default_factory=list)
    temp_files: list[str] = field(default_factory=list)
    # 其他用户无法解析的索引: 其中引用的文件会被误判为孤立文件
    other_broken: list[BrokenIndex] = field(default_factory=list)

    def is_clean(self) -> bool:
        return not (self.broken or self.missing or self.orphans or self.temp_files)


# ================================================================== 读取
def _is_disabled(name: str) -> bool:
    return name.lower().startswith(DISABLED)


def list_index_files(index_dir: str, include_disabled: bool = False) -> list[str]:
    """列出索引文件, 规则与程序加载索引时一致: 跳过 disabled 开头的文件与文件夹, 只取 .json"""
    result = []
    if not os.path.isdir(index_dir): return result

    for root, dirs, files in os.walk(index_dir):
        if not include_disabled:
            dirs[:] = [x for x in dirs if not _is_disabled(x)]
        dirs.sort()

        for filename in sorted(files):
            if not filename.lower().endswith(INDEX_SUFFIX): continue
            if atomic.is_temp_file(filename): continue
            if not include_disabled and _is_disabled(filename): continue
            result.append(os.path.join(root, filename))

    return result


def read_index(path: str) -> dict:
    """读取索引文件, 返回完整数据; 无法解析或结构错误时抛出 IndexFormatError"""
    try:
        with open(path, "r", encoding="utf-8") as file_object:
            data = json.load(file_object)

    except UnicodeDecodeError as e:
        raise IndexFormatError(f"文件编码错误: {e.reason}") from e

    except json.JSONDecodeError as e:
        raise IndexFormatError(f"JSON 格式错误: 第 {e.lineno} 行第 {e.colno} 列 {e.msg}") from e

    except OSError as e:
        raise IndexFormatError(f"无法读取: {e.__class__.__name__}: {e}") from e

    if not isinstance(data, dict): raise IndexFormatError("顶层结构不是对象")
    if not isinstance(data.get(MODS_KEY), dict): raise IndexFormatError(f"缺少 \"{MODS_KEY}\" 对象")
    return data


def detect_mod_type(path: str) -> str:
    """按文件头识别原始文件类型 (zip / 7z / rar / ini), 无法识别返回空字符串"""
    try:
        with open(path, "rb") as file_object:
            head = file_object.read(4096)

    except OSError:
        return ""

    for magic, type_ in _MAGIC:
        if head.startswith(magic): return type_

    # ini: 可按文本解码且包含节标题
    for encoding in ("utf-8-sig", "gbk"):
        try:
            text = head.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text and re.search(r"^\s*\[[^\]\r\n]+\]", text, re.MULTILINE): return "ini"
        break

    return ""


def _referenced_shas(index_dir: str, broken: list[BrokenIndex] | None) -> set[str]:
    """某个索引目录 (含 disabled 文件) 引用的全部 SHA (大写)"""
    shas = set()
    for path in list_index_files(index_dir, include_disabled=True):
        try:
            data = read_index(path)
        except IndexFormatError as e:
            # disabled 文件 (含已隔离的损坏索引) 本就不会被加载, 不计入损坏
            if broken is not None and not _is_disabled(os.path.basename(path)):
                broken.append(BrokenIndex(path, str(e)))
            continue
        shas.update(str(x).upper() for x in data[MODS_KEY])
    return shas


def _is_old(path: str, now: float) -> bool:
    try: return now - os.path.getmtime(path) >= TEMP_MIN_AGE
    except OSError: return False


def _scan_temp(directory: str | None, now: float, recursive: bool, include_part: bool = False) -> list[str]:
    result = []
    if not directory or not os.path.isdir(directory): return result

    if recursive:
        walker = ((root, files) for root, _, files in os.walk(directory))
    else:
        walker = [(directory, [x for x in os.listdir(directory) if os.path.isfile(os.path.join(directory, x))])]

    for root, files in walker:
        for name in sorted(files):
            if not (atomic.is_temp_file(name) or (include_part and name.lower().endswith(PART_SUFFIX))): continue
            path = os.path.join(root, name)
            if _is_old(path, now): result.append(path)

    return result


# ================================================================== 扫描
def scan(home_dir: str, user_name: str, mods_dir: str, now: float | None = None) -> Report:
    """扫描指定用户的索引一致性 (只读, 不修改任何文件)"""
    now = time.time() if now is None else now
    user_home = os.path.join(home_dir, user_name)
    index_dir = os.path.join(user_home, "modsIndex")
    classification_dir = os.path.join(user_home, "classification")
    report = Report(index_dir=index_dir, mods_dir=mods_dir)

    # 当前用户正在使用的索引
    entries: dict[str, tuple[str, dict]] = {}
    for path in list_index_files(index_dir):
        report.index_files.append(path)
        try:
            data = read_index(path)
        except IndexFormatError as e:
            report.broken.append(BrokenIndex(path, str(e)))
            continue

        for sha, item in data[MODS_KEY].items():
            entries.setdefault(str(sha), (path, item if isinstance(item, dict) else {}))

    # 所有用户 (含 disabled 文件) 引用的 SHA, 用于判断孤立文件
    referenced = {x.upper() for x in entries}
    referenced |= _referenced_shas(index_dir, None)
    if os.path.isdir(home_dir):
        for name in sorted(os.listdir(home_dir)):
            if name == user_name or not os.path.isdir(os.path.join(home_dir, name)): continue
            referenced |= _referenced_shas(os.path.join(home_dir, name, "modsIndex"), report.other_broken)

    # 缺少原始文件
    for sha, (path, item) in entries.items():
        if os.path.isfile(os.path.join(mods_dir, sha)): continue
        report.missing.append(MissingEntry(sha, path, str(item.get("name", "")), str(item.get("object", ""))))

    # 孤立的原始文件
    if os.path.isdir(mods_dir):
        for name in sorted(os.listdir(mods_dir)):
            path = os.path.join(mods_dir, name)
            if not os.path.isfile(path): continue
            if atomic.is_temp_file(name) or name.lower().endswith(PART_SUFFIX): continue
            if not SHA_PATTERN.match(name) or name.upper() in referenced: continue
            try: size = os.path.getsize(path)
            except OSError: size = 0
            report.orphans.append(OrphanFile(name, path, size, detect_mod_type(path)))

    # 残留临时文件
    report.temp_files += _scan_temp(index_dir, now, recursive=True)
    report.temp_files += _scan_temp(classification_dir, now, recursive=False)
    report.temp_files += _scan_temp(user_home, now, recursive=False)
    report.temp_files += _scan_temp(mods_dir, now, recursive=False, include_part=True)

    return report


# ================================================================== 修复
def _timestamp(now: float | None = None) -> str:
    return datetime.datetime.fromtimestamp(time.time() if now is None else now).strftime("%Y%m%d-%H%M%S")


def _unique_path(path: str) -> str:
    if not os.path.exists(path): return path
    stem, suffix = os.path.splitext(path)
    index = 1
    while os.path.exists(f"{stem}-{index}{suffix}"): index += 1
    return f"{stem}-{index}{suffix}"


def quarantine_broken(paths: list[str], now: float | None = None) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """将损坏的索引重命名为 disabled-broken-<时间>-<原名>, 保留文件以便手动恢复

    返回 (成功列表 [(原路径, 新路径)], 失败列表 [(路径, 原因)])
    """
    done, failed = [], []
    stamp = _timestamp(now)

    for path in paths:
        try:
            # 修复前再次确认仍然损坏, 避免误隔离已被手动修好的文件
            try:
                read_index(path)
                failed.append((path, "文件已可以正常解析, 未隔离"))
                continue
            except IndexFormatError:
                ...

            target = _unique_path(os.path.join(os.path.dirname(path), f"{BROKEN_PREFIX}{stamp}-{os.path.basename(path)}"))
            os.rename(path, target)
            done.append((path, target))

        except OSError as e:
            failed.append((path, f"{e.__class__.__name__}: {e}"))

    return done, failed


def backup_file(path: str, backup_dir: str, now: float | None = None) -> str:
    """复制文件到 backup_dir/<时间>/ 下, 返回备份路径"""
    directory = os.path.join(backup_dir, _timestamp(now))
    os.makedirs(directory, exist_ok=True)
    target = _unique_path(os.path.join(directory, os.path.basename(path)))
    shutil.copy2(path, target)
    return target


def remove_missing(entries: list[MissingEntry], mods_dir: str, backup_dir: str,
                   now: float | None = None) -> tuple[int, list[tuple[str, str]]]:
    """从索引中移除缺少原始文件的条目, 每个索引文件先备份再原子写入

    写入前重新读取索引并再次确认原始文件仍不存在, 扫描后补回的文件不会被误删条目
    返回 (移除数量, 失败列表 [(索引文件, 原因)])
    """
    grouped: dict[str, list[str]] = {}
    for entry in entries:
        grouped.setdefault(entry.index_path, []).append(entry.sha)

    removed, failed = 0, []
    for path, shas in grouped.items():
        try:
            data = read_index(path)
            mods = data[MODS_KEY]
            targets = [x for x in shas if x in mods and not os.path.isfile(os.path.join(mods_dir, x))]
            if not targets: continue

            backup_file(path, backup_dir, now)
            for sha in targets: del mods[sha]
            atomic.write_json(path, data, ensure_ascii=False, indent=4)
            removed += len(targets)

        except (IndexFormatError, OSError) as e:
            failed.append((path, f"{e.__class__.__name__}: {e}" if isinstance(e, OSError) else str(e)))

    return removed, failed


def build_recovered_item(orphan: OrphanFile) -> dict | None:
    """为孤立文件生成索引条目, 类型无法识别时返回 None"""
    if not orphan.type: return None
    return {
        "object": RECOVERED_OBJECT,
        "type": orphan.type,
        "name": orphan.sha[:8],
        "author": "",
        "grading": "G",
        "explain": "由「索引检查与修复」恢复, 请修改为正确的对象与名称",
        "tags": [],
    }


def recover_orphans(orphans: list[OrphanFile], index_dir: str) -> tuple[int, list[tuple[str, str]]]:
    """将孤立文件写入 index_dir/recovered-index.json; 已有该文件时合并, 已存在的 SHA 跳过

    返回 (恢复数量, 失败列表 [(SHA, 原因)])
    """
    items, failed = {}, []
    for orphan in orphans:
        if not os.path.isfile(orphan.path):
            failed.append((orphan.sha, "原始文件已不存在"))
            continue
        item = build_recovered_item(orphan)
        if item is None:
            failed.append((orphan.sha, "无法识别文件类型"))
            continue
        items[orphan.sha] = item

    if not items: return 0, failed

    path = os.path.join(index_dir, RECOVERED_INDEX_NAME)
    if os.path.isfile(path):
        # 已有文件损坏时不能覆盖
        try:
            data = read_index(path)
        except IndexFormatError as e:
            return 0, failed + [(sha, f"{RECOVERED_INDEX_NAME} 已损坏: {e}") for sha in items]
    else:
        data = {MODS_KEY: {}}

    added = 0
    for sha, item in items.items():
        if sha in data[MODS_KEY]: continue
        data[MODS_KEY][sha] = item
        added += 1

    if added:
        os.makedirs(index_dir, exist_ok=True)
        atomic.write_json(path, data, ensure_ascii=False, indent=4)

    return added, failed


def remove_temp_files(paths: list[str], allowed_dirs: list[str]) -> tuple[int, list[tuple[str, str]]]:
    """删除残留临时文件; 只处理位于 allowed_dirs (含子目录) 内且符合临时文件命名的文件"""
    allowed = [os.path.normcase(os.path.abspath(x)) for x in allowed_dirs]
    done, failed = 0, []

    for path in paths:
        full = os.path.normcase(os.path.abspath(path))
        name = os.path.basename(path)
        inside = any(os.path.commonpath([full, x]) == x for x in allowed)
        is_temp = atomic.is_temp_file(name) or name.lower().endswith(PART_SUFFIX)
        if not inside or not is_temp:
            failed.append((path, "不在允许的范围内, 已跳过"))
            continue

        try:
            os.remove(path)
            done += 1
        except FileNotFoundError:
            done += 1
        except OSError as e:
            failed.append((path, f"{e.__class__.__name__}: {e}"))

    return done, failed


__all__ = [
    "IndexFormatError",
    "BrokenIndex",
    "MissingEntry",
    "OrphanFile",
    "Report",
    "list_index_files",
    "read_index",
    "detect_mod_type",
    "scan",
    "quarantine_broken",
    "backup_file",
    "remove_missing",
    "build_recovered_item",
    "recover_orphans",
    "remove_temp_files",
]
