# -*- coding: utf-8 -*-
"""快捷键一键加条件：预览、缓存写入与冲突复扫。"""

import pytest

from module import key_condition as edit
from module import key_conflict as kc


KEY = "[KeySwap]\nkey = t\nback = y\n"
POSITION = "[TextureOverrideHeroPosition]\nhash = 1234abcd\nvb0 = ResourcePosition\n"
ACTIVE = ("[Constants]\nglobal $ActiveCharacter2 = 0\n[Present]\npost $activecharacter2 = 0\n"
          "[TextureOverrideHead]\n$ActiveCharacter2 = 1\n")


def _make(tmp_path, content, encoding="utf-8"):
    path = tmp_path / "A" / "main.ini"
    path.parent.mkdir()
    path.write_bytes(content.encode(encoding))
    entry = kc.scan_mod_dir(str(path.parent), "A")[0]
    return path, entry


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "gbk"])
def test_reuse_active_and_preserve_other_sections(tmp_path, encoding):
    text = ("; 中文注释\n" + ACTIVE + KEY + "[KeyOther]\nkey = t").replace("\n", "\r\n")
    path, entry = _make(tmp_path, text, encoding)
    patch = edit.prepare(entry, tmp_path)
    assert patch.condition == "$ActiveCharacter2 == 1" and not patch.position
    assert path.read_bytes() == text.encode(encoding)
    backup = edit.save(patch)
    assert backup.read_bytes() == text.encode(encoding)
    expected = text.replace("[KeySwap]\r\n", "[KeySwap]\r\ncondition = $ActiveCharacter2 == 1\r\n")
    assert path.read_bytes() == expected.encode(encoding)
    entries = kc.scan_mod_dir(str(path.parent), "A")
    assert [e.condition for e in entries] == [patch.condition, patch.condition, ""]
    with pytest.raises(ValueError, match="不会覆盖"): edit.prepare(entry, tmp_path)


def test_fill_empty_condition_on_back_without_adding_duplicate(tmp_path):
    _, entry = _make(tmp_path, ACTIVE + "[KeyPrev]\nback = y\n  Condition = ")
    patch = edit.prepare(entry, tmp_path)
    assert patch.updated.decode() == ACTIVE + "[KeyPrev]\nback = y\n  Condition = $ActiveCharacter2 == 1"


@pytest.mark.parametrize("prefix", ["", "[Constants]\nglobal persist $swap = 0\n[Present]\nrun = CommandListTest\n"])
def test_create_activation_and_rescan(tmp_path, prefix):
    path, entry = _make(tmp_path, "namespace = hero\n" + prefix + KEY + POSITION)
    cache = kc.IniCache()
    other = kc.parse_ini_keys("[KeyHair]\nkey = t\ncondition = $active == 1", sha="B")

    def warnings():
        entries = cache.entries(str(path), "A") + other
        return kc.conflict_shas(kc.find_conflicts(entries, {"A": "甲", "B": "乙"}))

    assert warnings() == {"A"}
    patch = edit.prepare(entry, tmp_path)
    assert patch.position == "[TextureOverrideHeroPosition]"
    edit.save(patch)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("namespace = hero\n")
    assert text.count("[Constants]") == text.count("[Present]") == 1
    assert "[Constants]\nglobal $active = 0\n" in text
    assert "[Present]\npost $active = 0\n" in text
    assert "hash = 1234abcd\n$active = 1\nvb0" in text
    assert "[KeySwap]\ncondition = $active == 1\nkey = t" in text
    assert not warnings()


@pytest.mark.parametrize("text", [
    KEY, KEY + KEY + POSITION, KEY + "condition = $mode\n" + POSITION,
    KEY + POSITION + POSITION.replace("Hero", "Other"), KEY + "; " + POSITION,
    KEY + "[Constants]\nglobal $active = 0\n" + POSITION,
    KEY + ACTIVE + ACTIVE.replace("2", "3"),
])
def test_reject_ambiguous_or_existing_condition(tmp_path, text):
    path, entry = _make(tmp_path, text)
    with pytest.raises(ValueError): edit.prepare(entry, tmp_path)
    assert path.read_bytes() == text.encode()
    assert list(path.parent.iterdir()) == [path]


def test_reject_stale_selection_and_external_changes(tmp_path):
    path, entry = _make(tmp_path, KEY + POSITION)
    patch = edit.prepare(entry, tmp_path)
    changed = (KEY.replace("key = t", "key = v") + POSITION).encode()
    path.write_bytes(changed)
    with pytest.raises(ValueError, match="按键已变化"): edit.prepare(entry, tmp_path)
    with pytest.raises(ValueError, match="已发生变化"): edit.save(patch)
    assert path.read_bytes() == changed
    entry.sha = "B"
    with pytest.raises(ValueError, match="启用目录"): edit.prepare(entry, tmp_path)


def test_backup_failure_does_not_touch_ini(tmp_path, monkeypatch):
    path, entry = _make(tmp_path, KEY + POSITION)
    patch = edit.prepare(entry, tmp_path)

    def fail_backup(target, data):
        assert target != path
        raise OSError("backup failed")

    monkeypatch.setattr(edit.atomic, "write_bytes", fail_backup)
    with pytest.raises(OSError, match="backup failed"): edit.save(patch)
    assert path.read_bytes() == patch.original
