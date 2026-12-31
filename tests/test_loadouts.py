# -*- coding: utf-8 -*-
"""组合预设: 名称校验、文件读写、编辑与应用计划"""

import json

import pytest

from module import loadouts


def _entries(*pairs):
    return [{"sha": sha, "object": obj, "name": f"{obj}-{sha}"} for obj, sha in pairs]


def test_check_name():
    lst = [{"name": "日常", "created": 0, "updated": 0, "mods": []}]
    assert loadouts.check_name("深渊", lst) is None
    assert loadouts.check_name("", lst) is not None
    assert loadouts.check_name("  ", lst) is not None
    assert loadouts.check_name(" 深渊", lst) is not None
    assert loadouts.check_name("x" * (loadouts.NAME_MAX_LENGTH + 1), lst) is not None
    assert loadouts.check_name("a\tb", lst) is not None
    assert "已存在" in loadouts.check_name("日常", lst)
    # 重命名时允许保持原名或只改大小写
    lst2 = [{"name": "Daily", "created": 0, "updated": 0, "mods": []}]
    assert "已存在" in loadouts.check_name("daily", lst2)
    assert loadouts.check_name("daily", lst2, exclude="Daily") is None


def test_suggest_name_skips_used():
    lst = [{"name": "预设 2", "mods": []}]
    assert loadouts.suggest_name(lst) == "预设 3"
    assert loadouts.suggest_name([]) == "预设 1"


def test_read_missing_file_returns_empty(tmp_path):
    assert loadouts.read(str(tmp_path / "loadouts.json")) == []


def test_write_then_read_roundtrip(tmp_path):
    path = str(tmp_path / "loadouts.json")
    lst = []
    loadouts.create(lst, "日常", _entries(("胡桃", "A"), ("刻晴", "B")), now=100.0)
    loadouts.write(path, lst)

    data = json.loads((tmp_path / "loadouts.json").read_text(encoding="utf-8"))
    assert data["version"] == loadouts.FILE_VERSION
    assert loadouts.read(path) == lst


def test_read_corrupt_file_raises(tmp_path):
    path = tmp_path / "loadouts.json"
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(loadouts.LoadoutFileError):
        loadouts.read(str(path))

    path.write_text(json.dumps({"loadouts": "nope"}), encoding="utf-8")
    with pytest.raises(loadouts.LoadoutFileError):
        loadouts.read(str(path))


def test_normalize_drops_invalid_entries():
    data = {"loadouts": [
        {"name": "A", "mods": [{"sha": "1", "object": "x"}, {"sha": ""}, "bad", {"sha": "1"}], "created": True},
        {"name": "a", "mods": []},  # 与 A 仅大小写不同, 视为重名
        {"name": "", "mods": []},
        "bad",
    ]}
    result = loadouts.normalize(data)
    assert [x["name"] for x in result] == ["A"]
    assert result[0]["mods"] == [{"sha": "1", "object": "x", "name": ""}]
    assert result[0]["created"] == 0.0


def test_make_entries_uses_index_info():
    index = {"A": {"object": "胡桃", "name": "礼服"}}
    entries = loadouts.make_entries({"刻晴": "B", "胡桃": "A"}, index.get)
    assert entries == [
        {"sha": "B", "object": "刻晴", "name": ""},
        {"sha": "A", "object": "胡桃", "name": "礼服"},
    ]


def test_create_overwrite_rename_remove_move():
    lst = []
    loadouts.create(lst, "一", [], now=1.0)
    loadouts.create(lst, "二", [], now=2.0)
    with pytest.raises(ValueError):
        loadouts.create(lst, "一", [])

    loadouts.overwrite(lst, "一", _entries(("胡桃", "A")), now=5.0)
    assert lst[0]["updated"] == 5.0 and lst[0]["created"] == 1.0
    assert lst[0]["mods"][0]["sha"] == "A"

    with pytest.raises(ValueError):
        loadouts.rename(lst, "一", "二")
    loadouts.rename(lst, "一", "三")
    assert [x["name"] for x in lst] == ["三", "二"]

    assert loadouts.move(lst, "二", -1) is True
    assert [x["name"] for x in lst] == ["二", "三"]
    assert loadouts.move(lst, "二", -1) is False

    assert loadouts.remove(lst, "三") is True
    assert loadouts.remove(lst, "三") is False
    with pytest.raises(KeyError):
        loadouts.overwrite(lst, "三", [])


def test_migrate_sha():
    lst = [
        {"name": "1", "mods": _entries(("胡桃", "OLD"), ("刻晴", "B"))},
        {"name": "2", "mods": _entries(("胡桃", "OLD"), ("胡桃", "NEW"))},
        {"name": "3", "mods": _entries(("刻晴", "B"))},
    ]
    assert loadouts.migrate_sha(lst, "OLD", "NEW") is True
    assert [x["sha"] for x in lst[0]["mods"]] == ["NEW", "B"]
    # 新 SHA 已在预设中时去掉旧条目, 不产生重复
    assert [x["sha"] for x in lst[1]["mods"]] == ["NEW"]
    assert loadouts.migrate_sha(lst, "OLD", "NEW") is False


def _resolver(mapping):
    return lambda sha: mapping.get(sha)


def test_plan_apply_replace():
    loadout = {"mods": _entries(("胡桃", "A"), ("刻晴", "B"), ("温迪", "GONE"))}
    loaded = {"胡桃": "A", "刻晴": "OLD_B", "可莉": "K"}
    resolve = _resolver({"A": "胡桃", "B": "刻晴"})

    plan = loadouts.plan_apply(loadout, loaded, resolve, replace=True)
    assert plan.unchanged == ["A"]
    assert plan.to_load == ["B"]          # 同对象的旧 Mod 由加载时自动替换
    assert plan.to_unload == ["可莉"]      # 预设之外的对象被卸载
    assert [x["sha"] for x in plan.missing] == ["GONE"]
    assert not plan.is_noop()


def test_plan_apply_keep_others():
    loadout = {"mods": _entries(("胡桃", "A"))}
    plan = loadouts.plan_apply(loadout, {"可莉": "K"}, _resolver({"A": "胡桃"}), replace=False)
    assert plan.to_load == ["A"] and plan.to_unload == []


def test_plan_apply_follows_current_object_and_skips_duplicates():
    # A 与 B 现在都属于对象 "胡桃" (例如修改过 Mod 的作用对象), 只加载第一个
    loadout = {"mods": _entries(("旧名", "A"), ("胡桃", "B"))}
    plan = loadouts.plan_apply(loadout, {}, _resolver({"A": "胡桃", "B": "胡桃"}))
    assert plan.to_load == ["A"]
    assert [x["sha"] for x in plan.duplicated] == ["B"]


def test_plan_apply_noop_and_empty_loadout():
    loadout = {"mods": _entries(("胡桃", "A"))}
    assert loadouts.plan_apply(loadout, {"胡桃": "A"}, _resolver({"A": "胡桃"})).is_noop()

    # 空预设 = 卸载全部
    plan = loadouts.plan_apply({"mods": []}, {"胡桃": "A"}, _resolver({}))
    assert plan.to_unload == ["胡桃"]


def test_entry_state():
    resolve = _resolver({"A": "胡桃", "B": "刻晴"})
    loaded = {"胡桃": "A"}
    assert loadouts.entry_state({"sha": "A"}, loaded, resolve) == "loaded"
    assert loadouts.entry_state({"sha": "B"}, loaded, resolve) == "pending"
    assert loadouts.entry_state({"sha": "C"}, loaded, resolve) == "missing"
