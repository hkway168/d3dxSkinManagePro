# -*- coding: utf-8 -*-

import os
import json
import time

import pytest

from libs import atomic
from module import index_check
from conftest import make_user


ZIP_HEAD = b"PK\x03\x04" + b"\x00" * 32
SEVEN_Z_HEAD = b"7z\xbc\xaf\x27\x1c" + b"\x00" * 32
RAR_HEAD = b"Rar!\x1a\x07\x00" + b"\x00" * 32

SHA_A = "A" * 40
SHA_B = "B" * 40
SHA_C = "C" * 40
SHA_D = "D" * 40


def write_index(path, mods: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mods": mods}, ensure_ascii=False), encoding="utf-8")


def item(object_: str = "胡桃", name: str = "礼服", type_: str = "zip") -> dict:
    return {"object": object_, "type": type_, "name": name, "author": "", "grading": "G", "explain": "", "tags": []}


def make_old(path, seconds: int = index_check.TEMP_MIN_AGE + 60):
    old = time.time() - seconds
    os.utime(path, (old, old))


# ------------------------------------------------------------------ 识别
@pytest.mark.parametrize("content, expected", [
    (ZIP_HEAD, "zip"),
    (SEVEN_Z_HEAD, "7z"),
    (RAR_HEAD, "rar"),
    ("[TextureOverrideHuTao]\nhash = 1234\n".encode("utf-8"), "ini"),
    ("; 注释\n[Constants]\nglobal $swap = 0\n".encode("gbk"), "ini"),
    (b"\x00\x01\x02 random", ""),
    (b"plain text without section", ""),
])
def test_detect_mod_type(tmp_path, content, expected):
    path = tmp_path / "file"
    path.write_bytes(content)
    assert index_check.detect_mod_type(str(path)) == expected


def test_read_index_reports_reason(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text('{"mods": {', encoding="utf-8")
    with pytest.raises(index_check.IndexFormatError, match="JSON"):
        index_check.read_index(str(path))

    path.write_text('["not", "object"]', encoding="utf-8")
    with pytest.raises(index_check.IndexFormatError, match="顶层"):
        index_check.read_index(str(path))

    path.write_text('{"mods": []}', encoding="utf-8")
    with pytest.raises(index_check.IndexFormatError, match="mods"):
        index_check.read_index(str(path))


def test_list_index_files_skips_disabled_and_temp(layout):
    user = make_user(layout)
    write_index(user.index_dir / "self-index.json", {})
    write_index(user.index_dir / "sub" / "more.json", {})
    write_index(user.index_dir / "disabled-old.json", {})
    write_index(user.index_dir / "disabled-dir" / "inner.json", {})
    (user.index_dir / "notes.txt").write_text("x", encoding="utf-8")
    (user.index_dir / ".self-index.json.x1.atomic-tmp").write_text("{}", encoding="utf-8")

    names = [os.path.relpath(x, user.index_dir) for x in index_check.list_index_files(str(user.index_dir))]
    assert names == ["self-index.json", os.path.join("sub", "more.json")]

    all_names = index_check.list_index_files(str(user.index_dir), include_disabled=True)
    assert len(all_names) == 4


# ------------------------------------------------------------------ 扫描
def test_scan_clean(layout):
    user = make_user(layout)
    write_index(user.index_dir / "self-index.json", {SHA_A: item()})
    (layout.mods / SHA_A).write_bytes(ZIP_HEAD)

    report = index_check.scan(str(layout.home), user.name, str(layout.mods))
    assert report.is_clean()
    assert report.index_files == [str(user.index_dir / "self-index.json")]


def test_scan_finds_all_problems(layout):
    user = make_user(layout)
    other = make_user(layout, "other")

    write_index(user.index_dir / "self-index.json", {SHA_A: item(), SHA_B: item("刻晴", "常服")})
    (user.index_dir / "broken.json").write_text("{oops", encoding="utf-8")
    write_index(other.index_dir / "self-index.json", {SHA_C: item()})

    (layout.mods / SHA_A).write_bytes(ZIP_HEAD)       # 正常
    (layout.mods / SHA_C).write_bytes(ZIP_HEAD)       # 被其他用户引用, 不是孤立文件
    (layout.mods / SHA_D).write_bytes(SEVEN_Z_HEAD)   # 孤立文件
    (layout.mods / "readme.txt").write_text("x")      # 不是 SHA 命名, 忽略

    temp_index = user.index_dir / ".self-index.json.ab.atomic-tmp"
    temp_part = layout.mods / f"{SHA_D}.import-1234abcd.part"
    temp_recent = user.classification / ".角色.cd.atomic-tmp"
    for path in (temp_index, temp_part, temp_recent): path.write_text("x", encoding="utf-8")
    make_old(temp_index)
    make_old(temp_part)

    report = index_check.scan(str(layout.home), user.name, str(layout.mods))

    assert [os.path.basename(x.path) for x in report.broken] == ["broken.json"]
    assert [(x.sha, x.object, x.name) for x in report.missing] == [(SHA_B, "刻晴", "常服")]
    assert [(x.sha, x.type) for x in report.orphans] == [(SHA_D, "7z")]
    assert sorted(report.temp_files) == sorted([str(temp_index), str(temp_part)])  # 最近修改的临时文件不计入
    assert report.other_broken == []


def test_scan_counts_disabled_index_as_referenced(layout):
    """disabled 索引不会被加载, 但其中引用的文件不应被判为孤立文件"""
    user = make_user(layout)
    write_index(user.index_dir / "disabled-backup.json", {SHA_A: item()})
    (layout.mods / SHA_A).write_bytes(ZIP_HEAD)

    report = index_check.scan(str(layout.home), user.name, str(layout.mods))
    assert report.orphans == []
    assert report.missing == []


def test_scan_reports_other_users_broken_index(layout):
    user = make_user(layout)
    other = make_user(layout, "other")
    (other.index_dir / "self-index.json").write_text("not json", encoding="utf-8")

    report = index_check.scan(str(layout.home), user.name, str(layout.mods))
    assert [os.path.basename(x.path) for x in report.other_broken] == ["self-index.json"]
    assert report.broken == []


def test_scan_missing_user_directories(layout):
    report = index_check.scan(str(layout.home), "nobody", str(layout.mods))
    assert report.is_clean()


# ------------------------------------------------------------------ 修复
def test_quarantine_broken(layout):
    user = make_user(layout)
    broken = user.index_dir / "broken.json"
    broken.write_text("{oops", encoding="utf-8")
    fixed = user.index_dir / "fixed.json"
    write_index(fixed, {})

    done, failed = index_check.quarantine_broken([str(broken), str(fixed)], now=0)

    assert len(done) == 1 and done[0][0] == str(broken)
    new_name = os.path.basename(done[0][1])
    assert new_name.startswith(index_check.BROKEN_PREFIX) and new_name.endswith("-broken.json")
    assert not broken.exists()
    assert open(done[0][1], encoding="utf-8").read() == "{oops"  # 内容原样保留
    assert [x[0] for x in failed] == [str(fixed)]                # 已可解析的文件不隔离

    # 隔离后不再被加载, 也不再被扫描为损坏
    report = index_check.scan(str(layout.home), user.name, str(layout.mods))
    assert report.broken == []


def test_remove_missing_backs_up_and_rechecks(layout):
    user = make_user(layout)
    index_path = user.index_dir / "self-index.json"
    write_index(index_path, {SHA_A: item(), SHA_B: item(), SHA_C: item()})
    (layout.mods / SHA_A).write_bytes(ZIP_HEAD)

    report = index_check.scan(str(layout.home), user.name, str(layout.mods))
    assert sorted(x.sha for x in report.missing) == [SHA_B, SHA_C]

    # 扫描后补回了 C 的原始文件: 不应移除 C 的条目
    (layout.mods / SHA_C).write_bytes(ZIP_HEAD)
    backup_dir = layout.resources / "backup" / "index" / user.name
    removed, failed = index_check.remove_missing(report.missing, str(layout.mods), str(backup_dir), now=0)

    assert (removed, failed) == (1, [])
    assert set(json.loads(index_path.read_text(encoding="utf-8"))["mods"]) == {SHA_A, SHA_C}

    backups = [os.path.join(r, f) for r, _, fs in os.walk(backup_dir) for f in fs]
    assert len(backups) == 1
    assert set(json.load(open(backups[0], encoding="utf-8"))["mods"]) == {SHA_A, SHA_B, SHA_C}


def test_remove_missing_skips_broken_index(layout):
    user = make_user(layout)
    index_path = user.index_dir / "self-index.json"
    index_path.write_text("{oops", encoding="utf-8")
    entry = index_check.MissingEntry(SHA_A, str(index_path), "", "")

    removed, failed = index_check.remove_missing([entry], str(layout.mods), str(layout.resources / "backup"))
    assert removed == 0 and failed and failed[0][0] == str(index_path)
    assert index_path.read_text(encoding="utf-8") == "{oops"


def test_recover_orphans_merges_and_skips_unknown(layout):
    user = make_user(layout)
    (layout.mods / SHA_A).write_bytes(ZIP_HEAD)
    (layout.mods / SHA_B).write_bytes(b"\x00\x01 unknown")
    write_index(user.index_dir / index_check.RECOVERED_INDEX_NAME, {SHA_C: item("旧对象")})

    report = index_check.scan(str(layout.home), user.name, str(layout.mods))
    added, failed = index_check.recover_orphans(report.orphans, str(user.index_dir))

    assert added == 1
    assert [x[0] for x in failed] == [SHA_B]
    data = json.loads((user.index_dir / index_check.RECOVERED_INDEX_NAME).read_text(encoding="utf-8"))
    assert data["mods"][SHA_C]["object"] == "旧对象"  # 已有条目保留
    assert data["mods"][SHA_A]["object"] == index_check.RECOVERED_OBJECT
    assert data["mods"][SHA_A]["type"] == "zip"

    # 恢复后不再是孤立文件
    report = index_check.scan(str(layout.home), user.name, str(layout.mods))
    assert [x.sha for x in report.orphans] == [SHA_B]


def test_recover_orphans_refuses_to_overwrite_broken_recovered_index(layout):
    user = make_user(layout)
    (layout.mods / SHA_A).write_bytes(ZIP_HEAD)
    recovered = user.index_dir / index_check.RECOVERED_INDEX_NAME
    recovered.write_text("{oops", encoding="utf-8")

    orphan = index_check.OrphanFile(SHA_A, str(layout.mods / SHA_A), 10, "zip")
    added, failed = index_check.recover_orphans([orphan], str(user.index_dir))

    assert added == 0 and failed[0][0] == SHA_A
    assert recovered.read_text(encoding="utf-8") == "{oops"


def test_remove_temp_files_only_inside_allowed_dirs(layout, tmp_path):
    user = make_user(layout)
    inside = user.index_dir / ".a.json.x.atomic-tmp"
    part = layout.mods / f"{SHA_A}.import-1234abcd.part"
    outside = tmp_path / ".outside.x.atomic-tmp"
    not_temp = user.index_dir / "self-index.json"
    for path in (inside, part, outside, not_temp): path.write_text("x", encoding="utf-8")

    done, failed = index_check.remove_temp_files(
        [str(inside), str(part), str(outside), str(not_temp)],
        [str(user.index_dir), str(layout.mods)])

    assert done == 2
    assert not inside.exists() and not part.exists()
    assert outside.exists() and not_temp.exists()
    assert sorted(x[0] for x in failed) == sorted([str(outside), str(not_temp)])


def test_written_index_is_loadable_by_atomic_rules(layout):
    """修复写入的索引文件不应残留临时文件"""
    user = make_user(layout)
    (layout.mods / SHA_A).write_bytes(ZIP_HEAD)
    orphan = index_check.OrphanFile(SHA_A, str(layout.mods / SHA_A), 10, "zip")
    index_check.recover_orphans([orphan], str(user.index_dir))
    assert [x for x in os.listdir(user.index_dir) if atomic.is_temp_file(x)] == []
