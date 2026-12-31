# -*- coding: utf-8 -*-
"""全局搜索: 查询解析、匹配与组合过滤 (纯逻辑, 不依赖界面与用户环境)

查询语法 (以空白分隔多个条件, 所有条件同时满足):
    关键字            名称 / 对象 / 作者 / 标签 / 分级 / 分类 任一包含即可, 也可按 SHA 前缀匹配
    字段:关键字       只在指定字段中匹配, 字段见 FIELD_ALIASES (如 作者:xxx  tag:泳装  分类:角色)
    !条件             排除满足该条件的 Mod (如 !标签:NSFW  !旧版)
    "带 空格"         引号内的内容视为一个关键字 (如 名称:"Summer Dress")
匹配不区分大小写; 分级按整个值比较, SHA 按前缀比较, 其余字段为包含匹配。
"""

# std
import re
from dataclasses import dataclass, field


FIELD_TEXT = None          # 未限定字段 (在所有字段中匹配)
FIELD_NAME = "name"
FIELD_OBJECT = "object"
FIELD_AUTHOR = "author"
FIELD_TAG = "tag"
FIELD_CLASS = "class"
FIELD_GRADE = "grade"
FIELD_SHA = "sha"

FIELD_ALIASES = {
    FIELD_NAME: ("name", "n", "名称", "名字"),
    FIELD_OBJECT: ("object", "obj", "o", "对象"),
    FIELD_AUTHOR: ("author", "a", "作者"),
    FIELD_TAG: ("tag", "tags", "t", "标签"),
    FIELD_CLASS: ("class", "c", "分类"),
    FIELD_GRADE: ("grade", "grading", "g", "分级"),
    FIELD_SHA: ("sha",),
}

_ALIAS_TABLE = {alias.casefold(): name for name, aliases in FIELD_ALIASES.items() for alias in aliases}

# !? 字段: 值 ; 值可以是引号包裹的文本 (允许缺少右引号) 或任意非空白文本
_TOKEN = re.compile(r'(?P<neg>!?)(?:(?P<field>[^\s:："!]+)[:：])?(?:"(?P<quoted>[^"]*)"?|(?P<plain>\S+))')


@dataclass(frozen=True)
class Term:
    field: str | None
    value: str             # 已 casefold
    negate: bool = False
    raw: str = ""


@dataclass(frozen=True)
class Query:
    terms: tuple[Term, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.terms)


def parse_query(text: str) -> Query:
    """把查询文本解析为条件列表; 未知字段名按普通关键字处理 (如 "http://..." )"""
    terms = []
    if not isinstance(text, str): return Query()

    for match in _TOKEN.finditer(text):
        raw = match.group(0)
        if raw == "!": continue
        negate = bool(match.group("neg"))
        field_ = match.group("field")
        quoted = match.group("quoted")
        value = quoted if quoted is not None else (match.group("plain") or "")

        # 只写了字段名还没写值 (如正在输入 "作者:"), 暂不作为条件
        if not field_ and quoted is None and value[-1:] in (":", "：") and value[:-1].casefold() in _ALIAS_TABLE:
            continue

        name = _ALIAS_TABLE.get(field_.casefold()) if field_ else None
        if field_ and name is None:
            # 未知字段: 冒号也是关键字的一部分
            value = raw[1:] if negate else raw
            if quoted is not None: value = value.replace('"', "")

        value = value.strip().casefold()
        if not value: continue
        terms.append(Term(name, value, negate, raw))

    return Query(tuple(terms))


@dataclass
class ModRecord:
    """搜索用的 Mod 信息快照"""
    sha: str
    name: str = ""
    object: str = ""
    author: str = ""
    tags: tuple[str, ...] = ()
    grading: str = ""
    classes: tuple[str, ...] = ()
    loaded: bool = False
    cached: bool = False
    pinned: bool = False
    _fold: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self):
        self._fold = {
            FIELD_SHA: self.sha.casefold(),
            FIELD_NAME: self.name.casefold(),
            FIELD_OBJECT: self.object.casefold(),
            FIELD_AUTHOR: self.author.casefold(),
            FIELD_TAG: tuple(x.casefold() for x in self.tags),
            FIELD_GRADE: self.grading.casefold(),
            FIELD_CLASS: tuple(x.casefold() for x in self.classes),
        }


def _text(value) -> str:
    if value is None: return ""
    return value if isinstance(value, str) else str(value)


def make_record(SHA: str, item: dict | None, classes=(), loaded: bool = False, cached: bool = False,
                pinned: bool = False) -> ModRecord:
    """由索引条目构造记录, 缺失或类型异常的字段按空值处理"""
    item = item if isinstance(item, dict) else {}
    tags = item.get("tags", ())
    tags = tuple(_text(x) for x in tags if _text(x)) if isinstance(tags, (list, tuple)) else ()
    author = _text(item.get("author")).strip()

    return ModRecord(
        sha=_text(SHA),
        name=_text(item.get("name")),
        object=_text(item.get("object")),
        author="" if author == "-" else author,
        tags=tags,
        grading=_text(item.get("grading")),
        classes=tuple(_text(x) for x in classes if _text(x)),
        loaded=bool(loaded), cached=bool(cached), pinned=bool(pinned),
    )


def _match_field(record: ModRecord, field_: str, value: str) -> bool:
    data = record._fold[field_]
    if field_ == FIELD_SHA: return data.startswith(value)
    if field_ == FIELD_GRADE: return data == value
    if isinstance(data, tuple): return any(value in x for x in data)
    return value in data


_TEXT_FIELDS = (FIELD_NAME, FIELD_OBJECT, FIELD_AUTHOR, FIELD_TAG, FIELD_CLASS, FIELD_GRADE, FIELD_SHA)


def match_term(record: ModRecord, term: Term) -> bool:
    if term.field is None:
        hit = any(_match_field(record, x, term.value) for x in _TEXT_FIELDS)
    else:
        hit = _match_field(record, term.field, term.value)
    return hit != term.negate


def match(record: ModRecord, query: Query) -> bool:
    return all(match_term(record, term) for term in query.terms)


@dataclass(frozen=True)
class Filters:
    class_name: str | None = None      # None = 全部分类; 未归类的 Mod 用 unclassified 指定的名称匹配
    loaded: bool = False               # 只看已加载
    cached: bool = False               # 只看有解压缓存 (含已加载)
    pinned: bool = False               # 只看置顶
    unclassified: str = "未分类"


def pass_filters(record: ModRecord, filters: Filters) -> bool:
    if filters.loaded and not record.loaded: return False
    if filters.cached and not record.cached: return False
    if filters.pinned and not record.pinned: return False

    if filters.class_name is not None:
        if record.classes:
            if filters.class_name not in record.classes: return False
        elif filters.class_name != filters.unclassified:
            return False

    return True


def rank(record: ModRecord, query: Query) -> int:
    """相关度 (越小越靠前): 名称完全相同 0 / 名称开头 1 / 名称包含 2 / 其他字段命中 3"""
    best = 3
    name = record._fold[FIELD_NAME]
    for term in query.terms:
        if term.negate or term.field not in (FIELD_TEXT, FIELD_NAME): continue
        if name == term.value: best = min(best, 0)
        elif name.startswith(term.value): best = min(best, 1)
        elif term.value in name: best = min(best, 2)
    return best


def search(records, query: Query | str, filters: Filters | None = None) -> list[ModRecord]:
    """过滤并排序: 相关度 -> 已加载优先 -> 置顶优先 -> 对象 -> 名称"""
    if isinstance(query, str): query = parse_query(query)
    filters = filters or Filters()

    result = [r for r in records if pass_filters(r, filters) and match(r, query)]
    result.sort(key=lambda r: (rank(r, query) if query else 0, not r.loaded, not r.pinned,
                               r._fold[FIELD_OBJECT], r._fold[FIELD_NAME], r.sha))
    return result


def cached_shas(names, disabled_prefix: str) -> set[str]:
    """由工作目录 Mods 下的文件夹名得到存在解压缓存的 SHA (启用: SHA, 卸载: <prefix>-SHA)"""
    result = set()
    head = f"{disabled_prefix}-"
    for name in names:
        if not isinstance(name, str) or not name: continue
        result.add(name[len(head):] if name.startswith(head) else name)
    result.discard("")
    return result


__all__ = [
    "FIELD_TEXT", "FIELD_NAME", "FIELD_OBJECT", "FIELD_AUTHOR", "FIELD_TAG", "FIELD_CLASS", "FIELD_GRADE",
    "FIELD_SHA", "FIELD_ALIASES", "Term", "Query", "parse_query", "ModRecord", "make_record",
    "match_term", "match", "Filters", "pass_filters", "rank", "search", "cached_shas",
]
