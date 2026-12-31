# -*- coding: utf-8 -*-
"""给已加载 Mod 的单个 [Key*] 节补充角色激活条件。预览阶段不写文件。"""

import re
import time
from dataclasses import dataclass
from pathlib import Path

from libs import atomic
from .key_conflict import ACTIVE_VARIABLE, KeyEntry


@dataclass(frozen=True)
class ConditionEdit:
    path: Path
    original: bytes
    updated: bytes
    condition: str
    position: str  # 非空时还需新增激活变量及绘制、复位逻辑


def _decode(data: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8", "gbk"):
        try:
            text = data.decode(encoding)
            if text.encode(encoding) == data and "\0" not in text: return text, encoding
        except UnicodeError:
            continue
    raise ValueError("无法无损读取该 INI 的编码，未修改文件。")


def _sections(lines: list[str]) -> dict[str, list[tuple[int, int]]]:
    """节名映射到 [节标题行, 下一节标题行)；保留重名节以便拒绝歧义。"""
    headers = []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if line.startswith("["):
            if not line.endswith("]"): raise ValueError("INI 节标题格式不明确，请手动检查。")
            headers.append((i, line[1:-1].strip()))
    result = {}
    for index, (start, name) in enumerate(headers):
        end = headers[index + 1][0] if index + 1 < len(headers) else len(lines)
        result.setdefault(name.casefold(), []).append((start, end))
    return result


def _activation(lines: list[str], sections: dict[str, list[tuple[int, int]]],
                newline: str, inserts: dict[int, str]) -> tuple[str, str]:
    """只复用同一文件中有声明、绘制时置 1、每帧复位的变量，不凭名称猜测。"""
    declared, enabled, reset = {}, set(), set()
    positions = []
    for name, spans in sections.items():
        for start, end in spans:
            for i in range(start + 1, end):
                line = lines[i].strip()
                if name == "constants":
                    match = re.fullmatch(rf"global\s+({ACTIVE_VARIABLE})(?:\s*=\s*0)?", line, re.I)
                    if match: declared[match[1].casefold()] = match[1]
                elif name == "present":
                    match = re.fullmatch(rf"post\s+({ACTIVE_VARIABLE})\s*=\s*0", line, re.I)
                    if match: reset.add(match[1].casefold())
                elif name.startswith(("textureoverride", "shaderoverride", "commandlist")):
                    match = re.fullmatch(rf"({ACTIVE_VARIABLE})\s*=\s*1", line, re.I)
                    if match: enabled.add(match[1].casefold())
                    if (re.fullmatch(r"textureoverride.*position[0-9]*", name)
                            and re.fullmatch(r"hash\s*=\s*[0-9a-f]{8}", line, re.I)):
                        positions.append((start, i))

    candidates = declared.keys() & enabled & reset
    if len(candidates) == 1 and len(declared) == 1:
        return declared[candidates.pop()], ""
    if len(declared) > 1:
        raise ValueError("检测到多个角色激活变量，无法确定这个快捷键对应哪一个，请手动设置。")
    if any(re.search(rf"{ACTIVE_VARIABLE}\b", line, re.I) for line in lines if not line.lstrip().startswith(";")):
        raise ValueError("已有激活变量，但无法确认它会在绘制时置 1 并逐帧复位，请手动检查。")

    # 老式合并 Mod 没有激活变量。仅在有唯一明确的 Position 绘制入口时补齐整套逻辑。
    if len(positions) != 1:
        raise ValueError("找不到唯一的角色 Position 绘制节，无法安全添加条件。可改用「编辑切换键」。")
    start, hash_line = positions[0]
    if any(line.strip() and not line.lstrip().startswith(";") for line in lines[start + 1:hash_line]):
        raise ValueError("Position 节的 hash 前有其他指令，请手动检查。")
    first = min(spans[0][0] for spans in sections.values())
    for name, command in (("Constants", "global $active = 0"), ("Present", "post $active = 0")):
        spans = sections.get(name.lower(), [])
        if len(spans) > 1: raise ValueError(f"存在多个 [{name}] 节，请手动检查。")
        if spans:
            inserts[spans[0][0] + 1] = command + newline
        else:
            inserts[first] = inserts.get(first, "") + f"[{name}]{newline}{command}{newline}{newline}"
    inserts[hash_line + 1] = "$active = 1" + newline
    return "$active", lines[start].strip()


def prepare(entry: KeyEntry, work_mods: str) -> ConditionEdit:
    """重新读取并核对选中的节和按键，只允许修改当前加载目录内的 INI。"""
    work = Path(work_mods).resolve()
    root = (work / entry.sha).resolve()
    path = Path(entry.ini).resolve()
    if (root.parent != work or root.name != entry.sha or not path.is_relative_to(root)
            or path.suffix.lower() != ".ini" or any(p.lower().startswith("disabled") for p in path.relative_to(root).parts)):
        raise ValueError("所选文件不在当前 Mod 的启用目录内，请重新扫描。")
    original = path.read_bytes()
    text, encoding = _decode(original)
    lines = text.splitlines(keepends=True)
    sections = _sections(lines)
    spans = sections.get(entry.section.casefold(), [])
    if not entry.section.lower().startswith("key") or len(spans) != 1:
        raise ValueError("快捷键节不存在或重名，请手动检查。")
    start, end = spans[0]
    matched = False
    empty_condition = None
    for i in range(start + 1, end):
        raw = lines[i]
        key, sep, value = raw.partition("=")
        if not sep: continue
        key = key.strip().lower()
        if key == "condition":
            if value.strip() or empty_condition is not None:
                raise ValueError("该节已包含 condition，不会覆盖。")
            empty_condition = i
        if key == entry.kind and value.strip() == entry.text: matched = True
    if entry.condition or not matched: raise ValueError("按键已变化，请重新扫描。")

    newline = lines[start][len(lines[start].rstrip("\r\n")):]
    if not newline: raise ValueError("不支持该 INI 的换行格式。")
    inserts = {}
    variable, position = _activation(lines, sections, newline, inserts)
    condition = f"{variable} == 1"
    if empty_condition is None:
        inserts[start + 1] = f"condition = {condition}{newline}"
    else:
        raw = lines[empty_condition]
        lines[empty_condition] = raw.rstrip() + " " + condition + raw[len(raw.rstrip("\r\n")):]
    for index in sorted(inserts, reverse=True):
        if index > 0 and not lines[index - 1].endswith(("\r", "\n")):
            lines[index - 1] += newline
        lines.insert(index, inserts[index])
    return ConditionEdit(path, original, "".join(lines).encode(encoding), condition, position)


def save(edit: ConditionEdit) -> Path:
    """确认期间若有外部修改则停止；先备份原始字节，再原子替换缓存。"""
    if edit.path.resolve() != edit.path or edit.path.read_bytes() != edit.original:
        raise ValueError("确认期间 INI 已发生变化，请重新扫描后再试。")
    backup = edit.path.with_name(f"{edit.path.name}.{time.time_ns()}.d3dxsm.bak")
    atomic.write_bytes(backup, edit.original)
    atomic.write_bytes(edit.path, edit.updated)
    return backup
