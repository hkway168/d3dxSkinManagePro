# -*- coding: utf-8 -*-
"""全局搜索: 查询解析、字段匹配、组合过滤与排序"""

from module import mod_search as ms


def rec(sha, name, object_="Keqing", author="", tags=(), grading="G", classes=("角色",), **flags):
    item = {"name": name, "object": object_, "author": author, "tags": list(tags), "grading": grading}
    return ms.make_record(sha, item, classes, **flags)


RECORDS = [
    rec("aaa111", "Summer Dress", author="Alice", tags=("泳装", "夏日"), loaded=True, cached=True),
    rec("bbb222", "Dress", author="Bob", tags=("礼服",), grading="R", pinned=True),
    rec("ccc333", "Night Suit", object_="Raiden", author="alice", tags=("夜间",), cached=True),
    rec("ddd444", "Bow", object_="Weapon", author="-", classes=()),
]


def shas(result):
    return [r.sha for r in result]


def test_parse_fields_negate_and_quotes():
    q = ms.parse_query('作者:Alice !tag:泳装 名称:"Summer Dress" plain')
    assert [(t.field, t.value, t.negate) for t in q.terms] == [
        (ms.FIELD_AUTHOR, "alice", False),
        (ms.FIELD_TAG, "泳装", True),
        (ms.FIELD_NAME, "summer dress", False),
        (None, "plain", False),
    ]


def test_parse_unknown_field_and_empty():
    q = ms.parse_query("http://x  foo：bar  !  ")
    assert [(t.field, t.value) for t in q.terms] == [(None, "http://x"), (None, "foo：bar")]
    assert not ms.parse_query("   ")
    assert not ms.parse_query(None)


def test_parse_fullwidth_colon_and_unclosed_quote():
    q = ms.parse_query('分类：角色 name:"open quote')
    assert [(t.field, t.value) for t in q.terms] == [(ms.FIELD_CLASS, "角色"), (ms.FIELD_NAME, "open quote")]


def test_plain_text_matches_any_field_case_insensitive():
    assert shas(ms.search(RECORDS, "alice")) == ["aaa111", "ccc333"]
    assert shas(ms.search(RECORDS, "raiden")) == ["ccc333"]
    assert shas(ms.search(RECORDS, "夏日")) == ["aaa111"]
    assert shas(ms.search(RECORDS, "bbb")) == ["bbb222"]          # SHA 前缀
    assert shas(ms.search(RECORDS, "b222")) == []                 # SHA 只按前缀


def test_field_limits():
    assert shas(ms.search(RECORDS, "作者:bob")) == ["bbb222"]
    assert shas(ms.search(RECORDS, "name:alice")) == []
    assert shas(ms.search(RECORDS, "分级:r")) == ["bbb222"]
    assert shas(ms.search(RECORDS, "分级:")) != []                # 空值忽略后不限制


def test_negate_and_multiple_terms():
    assert shas(ms.search(RECORDS, "dress !泳装")) == ["bbb222"]
    assert shas(ms.search(RECORDS, "!作者:alice !对象:weapon")) == ["bbb222"]


def test_author_dash_treated_as_empty():
    r = RECORDS[3]
    assert r.author == ""
    assert not ms.match(r, ms.parse_query("作者:-"))


def test_filters():
    assert shas(ms.search(RECORDS, "", ms.Filters(loaded=True))) == ["aaa111"]
    assert set(shas(ms.search(RECORDS, "", ms.Filters(cached=True)))) == {"aaa111", "ccc333"}
    assert shas(ms.search(RECORDS, "", ms.Filters(pinned=True))) == ["bbb222"]
    assert shas(ms.search(RECORDS, "", ms.Filters(class_name="未分类"))) == ["ddd444"]
    assert "ddd444" not in shas(ms.search(RECORDS, "", ms.Filters(class_name="角色")))
    assert shas(ms.search(RECORDS, "alice", ms.Filters(cached=True, loaded=True))) == ["aaa111"]


def test_rank_orders_by_name_relevance():
    result = ms.search(RECORDS, "dress")
    assert shas(result) == ["bbb222", "aaa111"]                   # 名称完全相同排在包含之前


def test_default_order_loaded_then_pinned():
    assert shas(ms.search(RECORDS, ""))[:2] == ["aaa111", "bbb222"]


def test_make_record_tolerates_bad_item():
    r = ms.make_record("x", {"name": None, "tags": "notalist", "author": 3}, None or ())
    assert (r.name, r.tags, r.author) == ("", (), "3")
    assert ms.make_record("y", None).name == ""


def test_cached_shas():
    names = ["abc", "DISABLED-def", "_RabbitFx", "", None, "DISABLED-"]
    assert ms.cached_shas(names, "DISABLED") == {"abc", "def", "_RabbitFx"}
