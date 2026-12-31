# -*- coding: utf-8 -*-

import os
import json

import pytest

from libs import atomic


def _leftovers(directory) -> list[str]:
    return [x for x in os.listdir(directory) if atomic.is_temp_file(x)]


def test_write_text_creates_and_replaces(tmp_path):
    path = tmp_path / "a.txt"
    atomic.write_text(path, "第一版\n")
    atomic.write_text(path, "第二版\n")
    assert path.read_text(encoding="utf-8").splitlines() == ["第二版"]
    assert _leftovers(tmp_path) == []


def test_write_text_newline_matches_builtin_open(tmp_path):
    """默认换行转换与内置 open(path, "w") 一致, 避免改变已有文件的格式"""
    expected = tmp_path / "expected.txt"
    with open(expected, "w", encoding="utf-8") as file_object: file_object.write("a\nb\n")

    actual = tmp_path / "actual.txt"
    atomic.write_text(actual, "a\nb\n")
    assert actual.read_bytes() == expected.read_bytes()


def test_write_text_keeps_encoding(tmp_path):
    path = tmp_path / "gbk.ini"
    atomic.write_text(path, "[切换]\n", encoding="gbk")
    assert path.read_bytes().decode("gbk").splitlines() == ["[切换]"]


def test_write_bytes(tmp_path):
    path = tmp_path / "blob"
    atomic.write_bytes(path, b"\x00\x01\x02")
    assert path.read_bytes() == b"\x00\x01\x02"


def test_write_json_failure_keeps_original(tmp_path):
    path = tmp_path / "index.json"
    path.write_text('{"mods": {"A": {}}}', encoding="utf-8")

    with pytest.raises(TypeError):
        atomic.write_json(path, {"bad": object()})

    assert json.loads(path.read_text(encoding="utf-8")) == {"mods": {"A": {}}}
    assert _leftovers(tmp_path) == []


def test_write_failure_during_replace_keeps_original(tmp_path, monkeypatch):
    path = tmp_path / "config"
    path.write_text("old", encoding="utf-8")

    def broken_replace(*_):
        raise OSError("disk error")

    monkeypatch.setattr(atomic.os, "replace", broken_replace)
    with pytest.raises(OSError):
        atomic.write_text(path, "new")

    assert path.read_text(encoding="utf-8") == "old"
    assert _leftovers(tmp_path) == []


def test_replace_retries_on_permission_error(tmp_path, monkeypatch):
    path = tmp_path / "config"
    real_replace = os.replace
    calls = {"count": 0}

    def flaky_replace(source, target):
        calls["count"] += 1
        if calls["count"] < 3: raise PermissionError("locked")
        real_replace(source, target)

    monkeypatch.setattr(atomic.os, "replace", flaky_replace)
    monkeypatch.setattr(atomic, "REPLACE_RETRY_DELAY", 0)
    atomic.write_text(path, "ok")

    assert calls["count"] == 3
    assert path.read_text(encoding="utf-8") == "ok"


def test_replace_gives_up_after_retries(tmp_path, monkeypatch):
    path = tmp_path / "config"

    def locked(*_):
        raise PermissionError("locked")

    monkeypatch.setattr(atomic.os, "replace", locked)
    monkeypatch.setattr(atomic, "REPLACE_RETRY_DELAY", 0)
    with pytest.raises(PermissionError):
        atomic.write_text(path, "x")
    assert _leftovers(tmp_path) == []


@pytest.mark.parametrize("name, expected", [
    (".分类.abc123.atomic-tmp", True),
    ("imported-index.json.tmp-0a1b2c3d", True),
    ("角色.tmp-0A1B2C3D", True),
    ("self-index.json", False),
    ("分类", False),
    ("note.tmp-xyz", False),
])
def test_is_temp_file(name, expected):
    assert atomic.is_temp_file(name) is expected
