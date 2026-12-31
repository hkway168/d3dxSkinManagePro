# -*- coding: utf-8 -*-

import json

import pytest

from constant import K
from module.mods_index import ModsIndex


def _item(object_: str, name: str = "n") -> dict:
    return {"object": object_, "type": "zip", "name": name, "author": "", "grading": "G", "explain": "", "tags": []}


@pytest.fixture
def index_file(tmp_path, core):
    path = tmp_path / "self-index.json"
    path.write_text(json.dumps({"mods": {"A" * 40: _item("胡桃"), "B" * 40: _item("刻晴")}}, ensure_ascii=False),
                    encoding="utf-8")
    return path


def _load(path) -> ModsIndex:
    index = ModsIndex()
    assert index.load(str(path), "json") is None
    return index


def test_load_and_query(index_file):
    index = _load(index_file)
    assert sorted(index.get_object_list()) == ["刻晴", "胡桃"]
    assert index.get_object_sha_list("胡桃") == ["A" * 40]
    assert index.get_sha_from("B" * 40) == str(index_file)


def test_item_data_update_saves_file(index_file):
    index = _load(index_file)
    index.item_data_update("A" * 40, {"name": "新名称"})

    saved = json.loads(index_file.read_text(encoding="utf-8"))
    assert saved["mods"]["A" * 40]["name"] == "新名称"
    assert saved["mods"]["B" * 40]["object"] == "刻晴"


def test_rename_object(index_file):
    index = _load(index_file)
    changed = index.rename_object("胡桃", "胡桃·新")

    assert changed == ["A" * 40]
    assert index.get_object_sha_list("胡桃·新") == ["A" * 40]
    assert json.loads(index_file.read_text(encoding="utf-8"))["mods"]["A" * 40]["object"] == "胡桃·新"


def test_rename_object_rolls_back_on_write_failure(index_file, monkeypatch):
    from libs import atomic

    index = _load(index_file)
    original = index_file.read_bytes()

    def failing_write_text(*_, **__):
        raise OSError("disk full")

    # 保存走 write_text (失败), 回滚走 write_bytes (保持真实实现)
    monkeypatch.setattr(atomic, "write_text", failing_write_text)
    with pytest.raises(OSError):
        index.rename_object("胡桃", "胡桃·新")

    assert index_file.read_bytes() == original
    assert index.get_object_sha_list("胡桃") == ["A" * 40]
    assert index.get_item("A" * 40)["object"] == "胡桃"


def test_items_data_new_merges_existing_file(tmp_path, core):
    target = tmp_path / "imported-index.json"
    target.write_text(json.dumps({"mods": {"C" * 40: _item("旧")}}), encoding="utf-8")

    index = ModsIndex()
    added = index.items_data_new(str(target), {"D" * 40: _item("新")})

    assert added == 1
    assert set(json.loads(target.read_text(encoding="utf-8"))["mods"]) == {"C" * 40, "D" * 40}


def test_items_data_new_refuses_to_overwrite_corrupt_file(tmp_path, core):
    """已有索引无法解析时不能当作空文件覆盖 (曾经会丢失其中全部条目)"""
    target = tmp_path / "imported-index.json"
    target.write_text("{corrupt", encoding="utf-8")

    index = ModsIndex()
    with pytest.raises(ValueError, match="已损坏"):
        index.items_data_new(str(target), {"D" * 40: _item("新")})

    assert target.read_text(encoding="utf-8") == "{corrupt"
    assert index.get_item("D" * 40) is None
    assert any("无法解析" in x for x in core.log.messages("error"))


def test_load_reports_intersection(index_file, tmp_path):
    index = _load(index_file)
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"mods": {"A" * 40: _item("重复")}}), encoding="utf-8")

    assert index.load(str(other), "json", K.ACTION_VALUE.RAISE) == ["A" * 40]
    assert index.load(str(other), "json", K.ACTION_VALUE.SKIP) is None
    assert index.get_item("A" * 40)["object"] == "胡桃"
