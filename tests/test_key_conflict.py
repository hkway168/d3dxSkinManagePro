# -*- coding: utf-8 -*-
"""快捷键冲突检测: 按键解析、重叠判定、ini 解析与分组"""

import os

import pytest

from module import key_conflict as kc


@pytest.mark.parametrize("text, key, required, forbidden", [
    ("VK_UP", "UP", set(), set()),
    ("up", "UP", set(), set()),
    ("x", "X", set(), set()),
    ("ctrl alt x", "X", {"ctrl", "alt"}, set()),
    ("LCTRL x", "X", {"ctrl"}, set()),
    ("no_shift VK_NUMPAD5", "NUMPAD5", set(), {"shift"}),
    ("no_modifiers x", "X", set(), {"ctrl", "alt", "shift", "win"}),
    ("ctrl no_modifiers x", "X", {"ctrl"}, {"alt", "shift", "win"}),
])
def test_parse_binding(text, key, required, forbidden):
    binding = kc.parse_binding(text)
    assert binding.key == key
    assert binding.required == frozenset(required)
    assert binding.forbidden == frozenset(forbidden)


def test_parse_binding_empty():
    assert kc.parse_binding("") is None
    assert kc.parse_binding("   ") is None


@pytest.mark.parametrize("a, b, expected", [
    ("VK_UP", "up", kc.KIND_SAME),
    ("x", "X", kc.KIND_SAME),
    ("x", "ctrl x", kc.KIND_OVERLAP),          # 按 ctrl+x 时两者同时触发
    ("no_ctrl x", "ctrl x", None),             # 一方要求未按 ctrl, 另一方要求按下
    ("no_modifiers x", "alt x", None),
    ("no_shift x", "x", kc.KIND_SAME),         # 只按 x 时两者都会触发
    ("ctrl x", "alt x", kc.KIND_OVERLAP),      # 按 ctrl+alt+x 时同时触发
    ("x", "y", None),
])
def test_overlap(a, b, expected):
    assert kc.overlap(kc.parse_binding(a), kc.parse_binding(b)) == expected


def test_display():
    assert kc.parse_binding("alt ctrl VK_UP").display() == "Ctrl+Alt+UP"


INI = """\
[Constants]
global persist $swap = 0

; 注释中的 key = z 不应被解析
[KeySwap]
condition = $active == 1
key = VK_UP
back = VK_DOWN
$swap = 0,1

[keyHide]
key = ctrl h

[TextureOverrideBody]
key = q
"""


def test_parse_ini_keys():
    entries = kc.parse_ini_keys(INI, "a.ini", "SHA")
    got = [(e.section, e.kind, e.binding.key, e.condition) for e in entries]
    assert got == [
        ("KeySwap", "key", "UP", "$active == 1"),
        ("KeySwap", "back", "DOWN", "$active == 1"),
        ("keyHide", "key", "H", ""),
    ]
    assert all(e.sha == "SHA" and e.ini == "a.ini" for e in entries)


def _entry(sha, text, condition=""):
    return kc.KeyEntry(sha, f"{sha}.ini", "KeySwap", "key", text, kc.parse_binding(text), condition)


def test_find_conflicts_between_mods_only():
    entries = [
        _entry("A", "VK_UP"), _entry("A", "up"),       # 同一 Mod 内重复不算冲突
        _entry("B", "x"), _entry("C", "ctrl x"),
        _entry("D", "no_ctrl y"), _entry("E", "ctrl y"),
    ]
    groups = kc.find_conflicts(entries)
    assert [g.key for g in groups] == ["X"]
    assert groups[0].shas() == ["B", "C"]
    assert groups[0].kinds == {kc.KIND_OVERLAP}
    assert kc.conflict_shas(groups) == {"B", "C"}


def test_conflict_level_depends_on_conditions():
    low = kc.find_conflicts([_entry("A", "x", "$active == 1"), _entry("B", "x", "$active == 1")])
    high = kc.find_conflicts([_entry("A", "x", "$active == 1"), _entry("B", "x")])
    assert low[0].level == kc.LEVEL_LOW
    assert high[0].level == kc.LEVEL_HIGH

    # 高优先级排在前面
    groups = kc.find_conflicts([
        _entry("A", "a", "c"), _entry("B", "a", "c"),
        _entry("A", "z"), _entry("B", "z"),
    ])
    assert [g.key for g in groups] == ["Z", "A"]


def test_conflicts_of_lists_only_overlapping_mods():
    entries = [_entry("A", "x"), _entry("B", "ctrl x"), _entry("C", "no_ctrl x")]
    groups = kc.find_conflicts(entries)
    # B 与 C 互不冲突, 但都与 A 冲突
    assert kc.conflicts_of("B", groups) == [("Ctrl+X", ["A"])]
    assert kc.conflicts_of("A", groups) == [("X", ["B", "C"])]
    assert kc.conflicts_of("Z", groups) == []


def test_scan_mod_dir_skips_disabled_and_reads_gbk(tmp_path):
    mod = tmp_path / "SHA"
    (mod / "sub").mkdir(parents=True)
    (mod / "DISABLED_old").mkdir()
    (mod / "main.ini").write_text("\ufeff[KeyA]\nkey = a\n", encoding="utf-8")
    (mod / "sub" / "gbk.ini").write_bytes("[KeyB]\n; 中文注释\nkey = b\n".encode("gbk"))
    (mod / "disabled_main.ini").write_text("[KeyC]\nkey = c\n", encoding="utf-8")
    (mod / "DISABLED_old" / "x.ini").write_text("[KeyD]\nkey = d\n", encoding="utf-8")

    keys = sorted(e.binding.key for e in kc.scan_mod_dir(str(mod), "SHA"))
    assert keys == ["A", "B"]


def test_ini_cache_reuses_until_file_changes(tmp_path):
    ini = tmp_path / "a.ini"
    ini.write_text("[KeyA]\nkey = a\n", encoding="utf-8")
    cache = kc.IniCache()

    assert [e.binding.key for e in cache.entries(str(ini), "S")] == ["A"]

    ini.write_text("[KeyA]\nkey = bb\n", encoding="utf-8")
    os.utime(ini, ns=(1, 1))  # 修改时间与大小都变化
    assert [e.binding.key for e in cache.entries(str(ini), "S")] == ["BB"]

    ini.unlink()
    assert cache.entries(str(ini), "S") == []
