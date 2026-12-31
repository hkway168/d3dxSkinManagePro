# -*- coding: utf-8 -*-
"""快捷键冲突检测: 按键解析、重叠判定、ini 解析与分组"""

import os

import pytest

from conftest import SRC, Namespace, load_isolated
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
    objects = {"A": "甲", "B": "乙"}
    low = kc.find_conflicts([_entry("A", "x", "$active == 1"), _entry("B", "x", "$active == 1")], objects)
    high = kc.find_conflicts([_entry("A", "x", "$active == 1"), _entry("B", "x")], objects)
    assert low[0].level == kc.LEVEL_LOW
    assert kc.conflict_shas(low) == set()
    assert high[0].level == kc.LEVEL_HIGH
    assert kc.conflict_shas(high) == {"B"}

    # 高优先级排在前面
    groups = kc.find_conflicts([
        _entry("A", "a", "c"), _entry("B", "a", "c"),
        _entry("A", "z"), _entry("B", "z"),
    ])
    assert [g.key for g in groups] == ["Z", "A"]


def test_scan_marks_only_unconditional_mod_and_clears_after_unload(core, tmp_path):
    service = load_isolated("additional.key_conflict", os.path.join(SRC, "additional", "key_conflict.py"), {})
    loaded = {"甲": "A", "乙": "B", "丙": "C"}
    core.userenv = Namespace(user_name="test", directory=Namespace(work_mods=str(tmp_path)))
    core.module.mods_manage = Namespace(get_loaded_table=loaded.copy)
    core.module.mods_index = Namespace(get_item=lambda sha: None)
    for sha, text in {
        "A": "key = t\ncondition = $active == 1",
        "B": "key = t",
        "C": "back = t\ncondition = $ActiveCharacter==1",
    }.items():
        (tmp_path / sha).mkdir()
        (tmp_path / sha / "main.ini").write_text("[KeySwap]\n" + text, encoding="utf-8")

    service.schedule_rescan()
    groups, scanned, _ = service.get_result()
    assert scanned == 3
    assert [(e.sha, e.level) for e in groups[0].entries] == [
        ("B", kc.LEVEL_HIGH), ("A", kc.LEVEL_AFFECTED), ("C", kc.LEVEL_AFFECTED),
    ]
    assert service.mark("B") == service.CONFLICT_MARK
    assert "T 与 A、C" in service.hover_text("B")
    assert service.mark("A") == service.hover_text("A") == service.mark("C") == ""

    del loaded["乙"]
    service.schedule_rescan()
    groups, scanned, _ = service.get_result()
    assert scanned == 2 and groups[0].level == kc.LEVEL_LOW
    assert not any(e.needs_attention for e in groups[0].entries)
    assert not service.is_conflict("B")


@pytest.mark.parametrize("objects", [{"A": "甲", "B": "甲"}, {"A": "甲"}, {}])
def test_same_or_unknown_object_needs_review(objects):
    entries = [_entry(sha, "t", "$active == 1") for sha in ("A", "B")]
    groups = kc.find_conflicts(entries, objects)
    assert groups[0].level == kc.LEVEL_REVIEW
    assert kc.conflict_shas(groups) == {"A", "B"}


@pytest.mark.parametrize("condition", [
    "$active0 == 1",
    "$active == 1 && $pneumousia == 0",
    "$active == 1 && $pneumousia == 1",
    "$mode!=0&&$ActiveCharacter12==1",
    "(($mode == 1 && ($ACTIVE2 == 1)) && $toggle)",
])
def test_numbered_and_compound_activation_conditions(condition):
    entries = kc.parse_ini_keys(f"[KeySwap]\nkey = y\ncondition = {condition}", sha="A")
    entries.append(_entry("B", "ctrl y", "$active == 1"))
    groups = kc.find_conflicts(entries, {"A": "甲", "B": "乙"})
    assert [e.level for e in groups[0].entries] == [kc.LEVEL_LOW, kc.LEVEL_LOW]
    assert kc.conflict_shas(groups) == set()
    assert kc.conflicts_of("A", groups) == []

    groups = kc.find_conflicts(entries + [_entry("C", "y")], {"A": "甲", "B": "乙", "C": "丙"})
    assert kc.conflict_shas(groups) == {"C"}
    assert all(e.level == kc.LEVEL_AFFECTED for e in groups[0].entries if e.sha != "C")


@pytest.mark.parametrize("condition", [
    "$enabled == 1", "$active == 0", "$active == 1 || $toggle",
    "$active0 == 10", "$activeMode == 1", "$active1 != 1 && $mode == 1",
    "$active == 1 && $mode == 0 || $toggle", "($toggle || $active0 == 1) && $mode",
    "!($mode && $active == 1)", "($active == 1 && $mode", "$active == 1 &&",
])
def test_unrecognized_condition_is_not_assumed_to_be_role_scoped(condition):
    entries = [_entry("A", "t", condition), _entry("B", "t", "$ACTIVE == 1")]
    groups = kc.find_conflicts(entries, {"A": "甲", "B": "乙"})
    assert groups[0].level == kc.LEVEL_REVIEW
    assert kc.conflict_shas(groups) == {"A"}


def test_risk_and_hover_are_specific_to_overlapping_bindings():
    entries = [
        _entry("A", "ctrl t"), _entry("A", "no_ctrl t", "$active == 1"),
        _entry("B", "ctrl t", "$active == 1"), _entry("C", "no_ctrl t", "$active == 1"),
    ]
    groups = kc.find_conflicts(entries, {"A": "甲", "B": "乙", "C": "丙"})
    assert kc.conflicts_of("A", groups) == [("Ctrl+T", ["B"])]
    assert kc.conflicts_of("C", groups) == []
    assert [e.level for e in groups[0].entries] == [
        kc.LEVEL_HIGH, kc.LEVEL_AFFECTED, kc.LEVEL_LOW, kc.LEVEL_LOW,
    ]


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
