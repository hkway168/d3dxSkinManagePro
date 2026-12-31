# -*- coding: utf-8 -*-

import sys
import json

import pytest

from conftest import Namespace, make_user
import module  # noqa: F401

# module 包中的 mods_manage 属性是 ModsManage 实例, 子模块需从 sys.modules 获取
mods_manage = sys.modules["module.mods_manage"]


@pytest.mark.parametrize("name, expected", [
    ("*胡桃*", True),
    ("胡?", True),
    ("胡桃", False),
])
def test_is_pattern(name, expected):
    assert mods_manage._is_pattern(name) is expected


def test_match_reference():
    references = ["刻晴", "*胡桃*", "雷电?"]
    assert mods_manage._match_reference("刻晴", references)
    assert mods_manage._match_reference("胡桃 - 礼服", references)
    assert mods_manage._match_reference("雷电将", references)
    assert not mods_manage._match_reference("雷电将军", references)
    assert not mods_manage._match_reference("刻", references)
    # 精确名称不作为通配规则使用
    assert not mods_manage._match_patterns("刻晴", references)


@pytest.fixture
def user_env(layout, core):
    user = make_user(layout)
    order_file = user.home / "classification_order.json"
    core.userenv.directory = Namespace(classification=str(user.classification))
    core.userenv.file = Namespace(classification_order=str(order_file))
    core.userenv.configuration = Namespace(pro_object_multi_class=True)
    return Namespace(user=user, order_file=order_file)


def _write_class(user, name: str, objects: list[str]):
    (user.classification / name).write_text("".join(f"{x}\n" for x in objects), encoding="utf-8")


def _manager() -> "mods_manage.ModsManage":
    manager = mods_manage.ModsManage()
    manager.update_reference_classification()
    return manager


def test_reference_skips_temp_files(user_env):
    _write_class(user_env.user, "角色", ["胡桃"])
    (user_env.user.classification / ".角色.ab12.atomic-tmp").write_text("胡桃\n", encoding="utf-8")
    (user_env.user.classification / "角色.tmp-0a1b2c3d").write_text("胡桃\n", encoding="utf-8")

    assert _manager().get_object_classes("胡桃") == ["角色"]


def test_multi_class_mode_returns_all_matches(user_env):
    _write_class(user_env.user, "火", ["胡桃", "可莉"])
    _write_class(user_env.user, "璃月", ["*胡桃*", "刻晴"])
    user_env.order_file.write_text(json.dumps(["璃月", "火"], ensure_ascii=False), encoding="utf-8")

    manager = _manager()
    assert manager.get_object_classes("胡桃") == ["璃月", "火"]
    assert manager.get_object_class("胡桃") == "璃月"
    assert manager.get_object_classes("可莉") == ["火"]
    assert manager.get_object_classes("温迪") == []


def test_single_class_mode_prefers_exact_name(user_env, core):
    core.userenv.configuration = Namespace(pro_object_multi_class=False)
    _write_class(user_env.user, "火", ["胡桃"])
    _write_class(user_env.user, "璃月", ["*胡桃*", "胡桃"])
    user_env.order_file.write_text(json.dumps(["璃月", "火"], ensure_ascii=False), encoding="utf-8")

    manager = _manager()
    # 单分类模式按顺序去重: 璃月在前, 精确名称归入璃月
    assert manager.get_object_classes("胡桃") == ["璃月"]
    # 去重只发生在内存中, 不会改写分类文件
    assert (user_env.user.classification / "火").read_text(encoding="utf-8") == "胡桃\n"


def test_single_class_mode_falls_back_to_pattern(user_env, core):
    core.userenv.configuration = Namespace(pro_object_multi_class=False)
    _write_class(user_env.user, "璃月", ["*胡桃*"])
    _write_class(user_env.user, "其他", ["*"])
    user_env.order_file.write_text(json.dumps(["璃月", "其他"], ensure_ascii=False), encoding="utf-8")

    assert _manager().get_object_classes("胡桃 - 礼服") == ["璃月"]


def test_write_class_order_is_atomic(user_env):
    mods_manage._write_class_order(["火", "璃月"])
    assert json.loads(user_env.order_file.read_text(encoding="utf-8")) == ["火", "璃月"]
    assert mods_manage._read_class_order() == ["火", "璃月"]


def test_read_class_order_tolerates_corrupt_file(user_env):
    user_env.order_file.write_text("{oops", encoding="utf-8")
    assert mods_manage._read_class_order() == []
