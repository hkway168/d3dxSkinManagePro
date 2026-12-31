# -*- coding: utf-8 -*-
"""库依赖检查

RabbitFX、ORFix、SlotFix 等辅助库是声明了命名空间 (namespace = ...) 的 ini,
Mod 通过 CommandList\\<命名空间>\\<名称>、Resource\\<命名空间>\\<名称>、$\\<命名空间>\\<变量> 等写法引用它们。
扫描工作目录中 3DMigoto 会加载的 ini, 报告:

- 缺失的库: 已加载的 Mod 引用了没有任何已启用 ini 声明的命名空间
            (若该命名空间只在禁用的文件中声明, 一并给出, 通常是库 Mod 未加载)
- 重复的库: 同一命名空间在 Mods 中被不同的安装单元 (Mods 下的第一层文件夹或根目录的单个 ini) 声明,
            或 Mods 中放了加载器 Core 已自带的库 (例如旧版 ORFix)。
            同一单元内多个文件共用一个命名空间是多文件库的正常写法 (如 TexFx), 不算重复;
            Core 等 Mods 之外的目录由加载器 (XXMI) 维护, 其中的声明只作为已提供的依赖, 自身不会被报告为重复。

纯本地扫描, 不联网。本模块不依赖 core, 路径由调用方传入, 便于在测试中使用。
"""

# std
import os
import re
from dataclasses import dataclass, field


ENCODINGS = ("utf-8-sig", "gbk")

# 着色器缓存等目录中没有 ini, 跳过以加快扫描
SKIP_DIRS = {"shadercache"}

# 禁用文件只需读取命名空间声明 (位于第一个节之前), 限制读取量
HEADER_LIMIT = 64 * 1024

NAMESPACE_PATTERN = re.compile(r"^\s*namespace\s*=\s*(.+?)\s*$", re.IGNORECASE)

# 跨命名空间引用: 关键字或 $ 之后紧跟 \命名空间\名称, 命名空间本身可以包含 \ (贪婪匹配到最后一个 \)
# 关键字前不能是字母数字、路径分隔符或点, 避免把贴图路径 (如 Textures\Resource\a\b.dds) 误认为引用
REFERENCE_PATTERN = re.compile(
    r"(?<![\w\\/.$])(?:(?:CommandList|Resource|CustomShader|Preset)|\$)"
    r"\\([^\s=;,()\[\]\"']+)\\([^\\\s=;,()\[\]\"']+)",
    re.IGNORECASE,
)

# 这些键的值是文件路径, 不包含引用
PATH_KEYS = ("filename", "include", "include_recursive", "exclude_recursive")

# 常见辅助库: (命名空间或文件名中的关键字, 显示名称)
KNOWN_LIBRARIES = (
    ("rabbitfx", "RabbitFX"),
    ("orfix", "ORFix"),
    ("nnfix", "ORFix (NNFix)"),
    ("slotfix", "SlotFix"),
    ("texfx", "TexFx"),
    ("offsetfix", "OffsetFix"),
)


@dataclass
class IniFile (object):
    path: str
    rel: str                         # 相对工作目录的路径, 使用 \ 分隔
    active: bool                     # 3DMigoto 是否会加载 (路径中没有 disabled 开头的部分)
    namespace: str | None = None
    references: dict = field(default_factory=dict)  # 小写命名空间 -> 原始写法


@dataclass
class MissingDependency (object):
    namespace: str
    library: str | None
    users: list[str] = field(default_factory=list)      # 引用它的 ini (绝对路径)
    disabled: list[str] = field(default_factory=list)   # 声明了它但处于禁用状态的 ini


@dataclass
class DuplicateLibrary (object):
    namespace: str
    library: str | None
    files: list[str] = field(default_factory=list)      # Mods 中声明它的 ini (可由用户删除)
    builtin: list[str] = field(default_factory=list)    # 加载器自带 (Mods 之外, 如 Core) 的声明
    units: int = 0                                      # Mods 中的安装单元数


@dataclass
class Report (object):
    missing: list[MissingDependency] = field(default_factory=list)
    duplicates: list[DuplicateLibrary] = field(default_factory=list)
    scanned: int = 0
    errors: list[tuple[str, str]] = field(default_factory=list)

    def is_clean(self) -> bool:
        return not self.missing and not self.duplicates


def known_library(*texts: str) -> str | None:
    """根据命名空间或文件名猜测常见库名称"""
    lower = " ".join(x for x in texts if x).lower()
    for keyword, name in KNOWN_LIBRARIES:
        if keyword in lower: return name
    return None


def normalize_namespace(namespace: str) -> str:
    return namespace.strip().strip("\\/").replace("/", "\\").lower()


def is_disabled_name(name: str) -> bool:
    return name.lower().startswith("disabled")


def read_text(path: str, limit: int | None = None) -> str:
    """按 utf-8 (含 BOM) / gbk 读取文本, 都失败时按 utf-8 忽略错误读取"""
    with open(path, "rb") as file_object:
        data = file_object.read() if limit is None else file_object.read(limit)

    for encoding in ENCODINGS:
        try: return data.decode(encoding)
        except UnicodeDecodeError: continue
    return data.decode("utf-8", errors="ignore")


def parse_ini(content: str, header_only: bool = False) -> tuple[str | None, dict[str, str]]:
    """返回 (声明的命名空间, {小写命名空间: 原始写法})

    命名空间只认第一个节之前的声明 (与 3DMigoto 一致); header_only 时不解析引用
    """
    namespace = None
    references: dict[str, str] = {}
    in_header = True

    for raw in content.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"): continue

        if line.startswith("["):
            in_header = False
            if header_only: break
            continue

        if in_header and namespace is None:
            match = NAMESPACE_PATTERN.match(line)
            if match:
                namespace = match.group(1).strip()
                continue

        if header_only: continue
        if "\\" not in line: continue
        if line.split("=", 1)[0].strip().lower() in PATH_KEYS: continue

        for match in REFERENCE_PATTERN.finditer(line):
            ns = match.group(1)
            references.setdefault(normalize_namespace(ns), ns)

    return namespace, references


def collect_ini_files(work_dir: str, errors: list | None = None) -> list[IniFile]:
    """遍历工作目录中的 ini; 禁用的文件只读取命名空间声明"""
    result = []
    work_dir = os.path.abspath(work_dir)

    for root, dirs, files in os.walk(work_dir):
        dirs[:] = [x for x in dirs if x.lower() not in SKIP_DIRS]
        rel_root = os.path.relpath(root, work_dir)
        parts = [] if rel_root == "." else rel_root.split(os.sep)
        root_disabled = any(is_disabled_name(x) for x in parts)

        for name in files:
            if not name.lower().endswith(".ini"): continue
            path = os.path.join(root, name)
            active = not root_disabled and not is_disabled_name(name)
            rel = "\\".join(parts + [name])

            try:
                content = read_text(path, None if active else HEADER_LIMIT)
            except OSError as e:
                if errors is not None: errors.append((path, f"{e.__class__.__name__}: {e}"))
                continue

            namespace, references = parse_ini(content, header_only=not active)
            result.append(IniFile(path, rel, active, namespace, references))

    return result


def install_unit(rel: str, check_root: str = "Mods") -> str | None:
    """ini 所属的安装单元 (小写): Mods 下的第一层文件夹, 或直接放在 Mods 根目录的 ini 本身;
    不在 check_root 下 (加载器自带, 如 Core) 时返回 None"""
    parts = [x for x in normalize_namespace(rel).split("\\") if x]
    root = [x for x in normalize_namespace(check_root).split("\\") if x] if check_root else []
    if not root or len(parts) <= len(root) or parts[:len(root)] != root: return None
    return "\\".join(parts[:len(root) + 1])


def analyze(files: list[IniFile], check_root: str = "Mods") -> Report:
    """根据收集到的 ini 生成报告; 只检查 check_root (相对工作目录) 下已启用 ini 的引用"""
    report = Report(scanned=len(files))
    check_prefix = normalize_namespace(check_root) + "\\" if check_root else ""

    declared: dict[str, list[IniFile]] = {}
    disabled: dict[str, list[IniFile]] = {}
    # 未声明命名空间的 ini 以其相对路径作为隐式命名空间
    implicit: set[str] = set()

    for ini in files:
        if ini.namespace:
            target = declared if ini.active else disabled
            target.setdefault(normalize_namespace(ini.namespace), []).append(ini)
        elif ini.active:
            rel = normalize_namespace(ini.rel)
            implicit.add(rel)
            implicit.add(rel.removesuffix(".ini"))

    for ns, owners in declared.items():
        if len(owners) < 2: continue
        mods = [x for x in owners if install_unit(x.rel, check_root) is not None]
        builtin = [x for x in owners if install_unit(x.rel, check_root) is None]
        units = {install_unit(x.rel, check_root) for x in mods}

        # 只有 Mods 中出现在不同单元, 或 Mods 与加载器自带的库同时声明时才算重复
        if len(units) < 2 and not (units and builtin): continue
        report.duplicates.append(DuplicateLibrary(
            (mods or owners)[0].namespace,
            known_library(owners[0].namespace, *(os.path.basename(x.path) for x in owners)),
            [x.path for x in mods], [x.path for x in builtin], len(units)))

    missing: dict[str, MissingDependency] = {}
    for ini in files:
        if not ini.active: continue
        if check_prefix and not normalize_namespace(ini.rel).startswith(check_prefix): continue

        for ns, original in ini.references.items():
            if ns in declared or ns in implicit: continue
            if ini.namespace and ns == normalize_namespace(ini.namespace): continue

            dependency = missing.get(ns)
            if dependency is None:
                dependency = missing[ns] = MissingDependency(
                    original, known_library(original), [], [x.path for x in disabled.get(ns, [])])
            dependency.users.append(ini.path)

    report.missing = sorted(missing.values(), key=lambda x: (x.library is None, x.namespace.lower()))
    report.duplicates.sort(key=lambda x: (x.library is None, x.namespace.lower()))
    return report


def scan(work_dir: str, check_root: str = "Mods") -> Report:
    errors: list[tuple[str, str]] = []
    files = collect_ini_files(work_dir, errors)
    report = analyze(files, check_root)
    report.errors = errors
    return report


def owner_sha(path: str, mods_dir: str) -> str | None:
    """ini 所在的 Mod 文件夹名 (work\\Mods\\<SHA>\\...); 去掉禁用前缀, 不在 Mod 文件夹中时返回 None"""
    try:
        rel = os.path.relpath(os.path.abspath(path), os.path.abspath(mods_dir))
    except ValueError:
        return None

    parts = rel.split(os.sep)
    if len(parts) < 2 or parts[0] in (os.curdir, os.pardir): return None

    name = parts[0]
    lower = name.lower()
    if lower.startswith("disabled-"): return name[len("disabled-"):]
    if lower.startswith("disabled"): return name[len("disabled"):]
    return name


__all__ = [
    "IniFile", "MissingDependency", "DuplicateLibrary", "Report", "KNOWN_LIBRARIES",
    "known_library", "normalize_namespace", "read_text", "parse_ini", "install_unit",
    "collect_ini_files", "analyze", "scan", "owner_sha",
]
