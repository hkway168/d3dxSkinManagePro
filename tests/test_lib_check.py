# -*- coding: utf-8 -*-
"""库依赖检查: 命名空间声明、跨命名空间引用、缺失与重复"""

import os

from module import lib_check


ORFIX = """\
namespace = global\\ORFix

[CommandListORFix]
x = 1
"""

RABBIT = """\
; RabbitFX
namespace = RabbitFx
[CommandListRun]
"""

USER_MOD = """\
[TextureOverrideBody]
hash = 1234
run = CommandList\\global\\ORFix\\ORFix
ps-t0 = Resource\\RabbitFx\\Diffuse
if $\\SlotFix\\active == 1
endif
filename = Textures\\Resource\\a\\b.dds
"""


def _write(path, text, encoding="utf-8"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


def test_parse_ini_namespace_and_references():
    namespace, refs = lib_check.parse_ini(ORFIX)
    assert namespace == "global\\ORFix" and refs == {}

    namespace, refs = lib_check.parse_ini(USER_MOD)
    assert namespace is None
    # 贴图路径不算引用
    assert set(refs) == {"global\\orfix", "rabbitfx", "slotfix"}
    assert refs["global\\orfix"] == "global\\ORFix"


def test_namespace_only_in_header():
    namespace, _ = lib_check.parse_ini("[Constants]\nnamespace = late\n")
    assert namespace is None

    namespace, refs = lib_check.parse_ini("namespace = a\n[X]\nrun = CommandList\\b\\c\n", header_only=True)
    assert namespace == "a" and refs == {}


def test_scan_reports_missing_and_disabled_candidate(tmp_path):
    work = tmp_path / "work"
    _write(work / "Mods" / "_Lib" / "ORFix.ini", ORFIX)
    _write(work / "Mods" / "SHA1" / "mod.ini", USER_MOD)
    # RabbitFX 只存在于已卸载的 Mod 缓存中
    _write(work / "Mods" / "disabled-SHA2" / "RabbitFx.ini", RABBIT)

    report = lib_check.scan(str(work))
    assert report.duplicates == []

    missing = {x.namespace: x for x in report.missing}
    assert set(missing) == {"RabbitFx", "SlotFix"}
    assert missing["RabbitFx"].library == "RabbitFX"
    assert missing["RabbitFx"].disabled == [str(work / "Mods" / "disabled-SHA2" / "RabbitFx.ini")]
    assert missing["SlotFix"].disabled == []
    assert missing["SlotFix"].users == [str(work / "Mods" / "SHA1" / "mod.ini")]
    # 已知库排在前面
    assert [x.namespace for x in report.missing] == ["RabbitFx", "SlotFix"]


def test_scan_reports_duplicates_case_insensitive(tmp_path):
    work = tmp_path / "work"
    _write(work / "Mods" / "ORFix.ini", ORFIX)
    _write(work / "Mods" / "_Lib" / "orfix_copy.ini", ORFIX.replace("global\\ORFix", "Global\\orfix"))
    _write(work / "Mods" / "DISABLED_old" / "ORFix.ini", ORFIX)  # 禁用的不算重复

    report = lib_check.scan(str(work))
    assert len(report.duplicates) == 1
    duplicate = report.duplicates[0]
    assert duplicate.library == "ORFix"
    assert len(duplicate.files) == 2


def test_core_multi_file_libraries_not_duplicates(tmp_path):
    """加载器 Core 中多个文件共用命名空间 (TexFx、GIMIv8) 是正常写法, 不报告"""
    work = tmp_path / "work"
    for name in ("Config.ini", "Main.ini", "hic/a.ini"):
        _write(work / "Core" / "GIMI" / "Libraries" / "TexFx" / name, "namespace = TexFx\n[CommandListX]\n")
    for name in ("main.ini", "API.ini", "KeyBindings.ini"):
        _write(work / "Core" / "GIMI" / name, "namespace = GIMIv8\n[Constants]\n")
    _write(work / "Core" / "GIMI" / "help.ini", "namespace = shaderfixes\\help.ini\n")
    _write(work / "Core" / "GIMI" / "Libraries" / "Help.ini", "namespace = shaderfixes\\help.ini\n")
    _write(work / "Core" / "GIMI" / "Libraries" / "ORFix.ini", ORFIX)
    # Mods 中引用 Core 自带的库不算缺失
    _write(work / "Mods" / "SHA1" / "mod.ini", "[X]\nrun = CommandList\\global\\ORFix\\ORFix\nrun = CommandList\\TexFx\\Y\n")
    # 同一个 Mod 文件夹内的多文件库也不算重复
    _write(work / "Mods" / "_Lib" / "a.ini", RABBIT)
    _write(work / "Mods" / "_Lib" / "sub" / "b.ini", RABBIT)

    report = lib_check.scan(str(work))
    assert report.is_clean(), (report.duplicates, report.missing)


def test_mods_copy_of_builtin_library_reported(tmp_path):
    work = tmp_path / "work"
    core_orfix = _write(work / "Core" / "GIMI" / "Libraries" / "ORFix.ini", ORFIX)
    mods_orfix = _write(work / "Mods" / "_old" / "ORFix.ini", ORFIX)

    report = lib_check.scan(str(work))
    assert len(report.duplicates) == 1
    duplicate = report.duplicates[0]
    assert duplicate.files == [str(mods_orfix)]
    assert duplicate.builtin == [str(core_orfix)]
    assert duplicate.units == 1


def test_install_unit():
    assert lib_check.install_unit("Mods\\SHA1\\a\\b.ini") == "mods\\sha1"
    assert lib_check.install_unit("Mods\\loose.ini") == "mods\\loose.ini"
    assert lib_check.install_unit("Core\\GIMI\\main.ini") is None
    assert lib_check.install_unit("d3dx.ini") is None
    assert lib_check.install_unit("Modsx\\a.ini") is None


def test_references_outside_mods_and_self_namespace_ignored(tmp_path):
    work = tmp_path / "work"
    # work 根目录与 Core 中的 ini 不检查引用, 但其中声明的命名空间有效
    _write(work / "d3dx.ini", "[Present]\nrun = CommandList\\nowhere\\x\n")
    _write(work / "Core" / "GIMI" / "main.ini", "namespace = GIMI\\Core\n[CommandListA]\n")
    _write(work / "Mods" / "A" / "a.ini",
           "namespace = MyMod\n[X]\nrun = CommandList\\MyMod\\Y\nrun = CommandList\\GIMI\\Core\\A\n")

    report = lib_check.scan(str(work))
    assert report.is_clean()
    assert report.scanned == 3


def test_gbk_ini_and_shadercache_skipped(tmp_path):
    work = tmp_path / "work"
    _write(work / "Mods" / "A" / "a.ini", "; 中文\n[X]\nrun = CommandList\\missing\\x\n", encoding="gbk")
    _write(work / "ShaderCache" / "junk.ini", "[X]\nrun = CommandList\\other\\x\n")

    report = lib_check.scan(str(work))
    assert [x.namespace for x in report.missing] == ["missing"]


def test_owner_sha(tmp_path):
    mods = tmp_path / "Mods"
    assert lib_check.owner_sha(str(mods / "SHA1" / "a" / "b.ini"), str(mods)) == "SHA1"
    assert lib_check.owner_sha(str(mods / "disabled-SHA2" / "b.ini"), str(mods)) == "SHA2"
    assert lib_check.owner_sha(str(mods / "loose.ini"), str(mods)) is None
    assert lib_check.owner_sha(str(tmp_path / "other" / "x.ini"), str(mods)) is None


def test_known_library():
    assert lib_check.known_library("global\\ORFix") == "ORFix"
    assert lib_check.known_library("", "RabbitFx.ini") == "RabbitFX"
    assert lib_check.known_library("Something") is None
