# -*- coding: utf-8 -*-
"""快捷键冲突检测

解析 Mod ini 中 [Key*] 节的 key / back 按键, 找出不同 Mod 之间会被同一次按键同时触发的绑定。

3DMigoto 的按键写法: 最后一个词为按键, 其前为修饰键, 例如
    key = VK_UP
    key = ctrl alt x
    key = no_shift VK_NUMPAD5
未写出的修饰键不作要求 (按下与否都会触发), no_xxx 表示必须未按下, no_modifiers 表示四个修饰键都不能按下。
因此两个绑定会被同时触发的条件是: 主按键相同, 且一方要求按下的修饰键不在另一方的禁止列表中。

带 condition 的 [Key*] 节 (例如 condition = $active == 1) 通常只在对应角色出场时生效,
不同角色之间同键往往可以共存, 因此冲突按 "双方都带生效条件" 与否区分严重程度。

本模块不依赖 core, 文件路径由调用方传入, 便于在测试中使用。
"""

# std
import os
from dataclasses import dataclass, field


MODIFIERS = ("ctrl", "alt", "shift", "win")

# 修饰键别名 (左右键不区分, 按更宽松的方式判断, 宁可多报)
MODIFIER_ALIASES = {
    "ctrl": "ctrl", "control": "ctrl", "lctrl": "ctrl", "rctrl": "ctrl",
    "alt": "alt", "menu": "alt", "lalt": "alt", "ralt": "alt",
    "shift": "shift", "lshift": "shift", "rshift": "shift",
    "win": "win", "windows": "win", "lwin": "win", "rwin": "win",
}

NO_MODIFIERS = "no_modifiers"

LEVEL_HIGH = "high"
LEVEL_LOW = "low"

KIND_SAME = "same"        # 修饰键完全相同
KIND_OVERLAP = "overlap"  # 修饰键不同, 但存在同时满足双方的按法 (例如 x 与 ctrl x)

ENCODINGS = ("utf-8-sig", "gbk")


@dataclass(frozen=True)
class Binding (object):
    """归一化后的按键绑定"""
    key: str                      # 主按键, 大写且去掉 VK_ 前缀, 例如 "UP" / "X"
    required: frozenset = frozenset()
    forbidden: frozenset = frozenset()

    def display(self) -> str:
        parts = [x.capitalize() for x in MODIFIERS if x in self.required]
        return "+".join(parts + [self.key])


@dataclass
class KeyEntry (object):
    """某个 Mod 中的一条 key / back 绑定"""
    sha: str
    ini: str
    section: str
    kind: str          # "key" / "back"
    text: str          # ini 中的原始写法
    binding: Binding
    condition: str = ""


@dataclass
class ConflictGroup (object):
    key: str                                   # 主按键
    entries: list[KeyEntry] = field(default_factory=list)
    level: str = LEVEL_LOW
    kinds: set = field(default_factory=set)

    def shas(self) -> list[str]:
        return list(dict.fromkeys(x.sha for x in self.entries))


# -------------------------------------------------- 解析

def normalize_key(name: str) -> str:
    key = name.strip().upper()
    if key.startswith("VK_") and len(key) > 3: key = key[3:]
    return key


def parse_binding(text: str) -> Binding | None:
    """解析一条按键写法, 无法识别 (为空) 时返回 None"""
    tokens = [x for x in str(text).replace("\t", " ").split(" ") if x]
    if not tokens: return None

    required, forbidden = set(), set()
    for token in tokens[:-1]:
        lower = token.lower()
        if lower == NO_MODIFIERS:
            forbidden.update(MODIFIERS)
        elif lower.startswith("no_") and lower[3:] in MODIFIER_ALIASES:
            forbidden.add(MODIFIER_ALIASES[lower[3:]])
        elif lower in MODIFIER_ALIASES:
            required.add(MODIFIER_ALIASES[lower])
        # 其他无法识别的词忽略 (3DMigoto 同样会忽略或报错)

    return Binding(normalize_key(tokens[-1]), frozenset(required), frozenset(forbidden - required))


def overlap(a: Binding, b: Binding) -> str | None:
    """两个绑定能否被同一次按键同时触发, 能则返回 KIND_SAME / KIND_OVERLAP"""
    if a.key != b.key: return None
    if a.required & b.forbidden or b.required & a.forbidden: return None
    return KIND_SAME if a.required == b.required else KIND_OVERLAP


def parse_ini_keys(content: str, ini: str = "", sha: str = "") -> list[KeyEntry]:
    """解析 ini 文本中所有 [Key*] 节的 key / back 绑定"""
    result = []
    section = None
    pending: list[KeyEntry] = []
    condition = ""

    def flush():
        for entry in pending: entry.condition = condition
        result.extend(pending)

    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"): continue

        if line.startswith("[") and line.endswith("]"):
            flush()
            pending, condition = [], ""
            name = line[1:-1].strip()
            section = name if name.lower().startswith("key") else None
            continue

        if section is None or "=" not in line: continue

        name, value = line.split("=", 1)
        name, value = name.strip().lower(), value.strip()

        if name == "condition":
            condition = value

        elif name in ("key", "back"):
            binding = parse_binding(value)
            if binding is not None:
                pending.append(KeyEntry(sha, ini, section, name, value, binding))

    flush()
    return result


def read_text(path: str) -> str | None:
    """按 utf-8 (含 BOM) / gbk 读取文本, 失败返回 None"""
    for encoding in ENCODINGS:
        try:
            with open(path, "r", encoding=encoding) as file_object:
                return file_object.read()
        except UnicodeDecodeError:
            continue
        except OSError:
            return None
    return None


def iter_ini_files(directory: str):
    """目录中 3DMigoto 会加载的 ini 文件 (跳过 disabled 开头的文件与文件夹)"""
    for root, dirs, files in os.walk(directory):
        dirs[:] = [x for x in dirs if not x.lower().startswith("disabled")]
        for name in files:
            lower = name.lower()
            if lower.endswith(".ini") and not lower.startswith("disabled"):
                yield os.path.join(root, name)


class IniCache (object):
    """按 (修改时间, 大小) 缓存 ini 的解析结果, 避免频繁重新扫描时重复读取未变化的文件"""
    def __init__(self):
        self._data: dict[str, tuple[int, int, list[KeyEntry]]] = {}

    def entries(self, path: str, sha: str) -> list[KeyEntry]:
        try:
            st = os.stat(path)
        except OSError:
            self._data.pop(path, None)
            return []

        cached = self._data.get(path)
        if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            entries = cached[2]
        else:
            content = read_text(path)
            entries = parse_ini_keys(content, path, sha) if content is not None else []
            self._data[path] = (st.st_mtime_ns, st.st_size, entries)

        return [KeyEntry(sha, e.ini, e.section, e.kind, e.text, e.binding, e.condition) for e in entries]

    def clear(self):
        self._data.clear()


def scan_mod_dir(directory: str, sha: str, cache: IniCache | None = None) -> list[KeyEntry]:
    cache = cache or IniCache()
    result = []
    for path in iter_ini_files(directory):
        result += cache.entries(path, sha)
    return result


# -------------------------------------------------- 冲突

def find_conflicts(entries: list[KeyEntry]) -> list[ConflictGroup]:
    """找出不同 Mod 之间的冲突, 按主按键分组

    同一 Mod 内部的同键绑定 (例如一个键同时切换多个部件) 是作者有意为之, 不算冲突。
    组内只包含至少与另一个 Mod 的绑定重叠的条目。
    严重程度: 存在一对重叠的绑定中至少一方没有生效条件时为 high, 否则为 low。
    """
    by_key: dict[str, list[KeyEntry]] = {}
    for entry in entries:
        by_key.setdefault(entry.binding.key, []).append(entry)

    groups = []
    for key, items in by_key.items():
        involved: set[int] = set()
        kinds, level = set(), LEVEL_LOW

        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a.sha == b.sha: continue
                kind = overlap(a.binding, b.binding)
                if kind is None: continue
                involved.update((i, j))
                kinds.add(kind)
                if not a.condition or not b.condition: level = LEVEL_HIGH

        if not involved: continue
        groups.append(ConflictGroup(key, [items[x] for x in sorted(involved)], level, kinds))

    groups.sort(key=lambda g: (g.level != LEVEL_HIGH, g.key))
    return groups


def conflict_shas(groups: list[ConflictGroup]) -> set[str]:
    return {sha for group in groups for sha in group.shas()}


def conflicts_of(sha: str, groups: list[ConflictGroup]) -> list[tuple[str, list[str]]]:
    """某个 Mod 涉及的冲突: [(按键显示文本, 其他 Mod 的 SHA 列表), ...]"""
    result = []
    for group in groups:
        mine = [x for x in group.entries if x.sha == sha]
        if not mine: continue
        others = [x.sha for x in group.entries
                  if x.sha != sha and any(overlap(m.binding, x.binding) for m in mine)]
        if others: result.append((mine[0].binding.display(), list(dict.fromkeys(others))))
    return result


__all__ = [
    "Binding", "KeyEntry", "ConflictGroup", "IniCache",
    "LEVEL_HIGH", "LEVEL_LOW", "KIND_SAME", "KIND_OVERLAP",
    "normalize_key", "parse_binding", "overlap", "parse_ini_keys", "read_text",
    "iter_ini_files", "scan_mod_dir", "find_conflicts", "conflict_shas", "conflicts_of",
]
