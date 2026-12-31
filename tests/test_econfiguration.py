# -*- coding: utf-8 -*-

import os
import json

from libs import atomic
from libs.econfiguration import Configuration


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "configuration"
    configuration = Configuration()
    configuration.GamePath = "E:\\游戏\\YuanShen.exe"
    configuration.pro_object_multi_class = False
    configuration._con_asve_as_json(str(path))

    loaded = Configuration(str(path))
    assert loaded.GamePath == "E:\\游戏\\YuanShen.exe"
    assert loaded.pro_object_multi_class is False
    assert [x for x in os.listdir(tmp_path) if atomic.is_temp_file(x)] == []


def test_saved_file_stays_ascii_json(tmp_path):
    """与原版一致: 非 ASCII 字符以转义形式保存, 原版程序可以直接读取"""
    path = tmp_path / "configuration"
    configuration = Configuration()
    configuration.name = "原神"
    configuration._con_asve_as_json(str(path))

    raw = path.read_bytes()
    assert raw.isascii()
    assert json.loads(raw)["name"] == "原神"
