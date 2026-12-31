# -*- coding: utf-8 -*-
"""编辑 Mod 切换键: ini 解析、按键校验与编码保留

additional 包的 __init__ 会导入窗口模块 (创建 Tk 主窗口), 这里单独加载 modify_key_swap.py,
并为其依赖的 additional.modify_item_data 提供桩模块。
"""

import os
import types

import pytest

from conftest import SRC, load_isolated


@pytest.fixture(scope="module")
def key_swap():
    package = types.ModuleType("additional")
    package.__path__ = []
    item_data = types.ModuleType("additional.modify_item_data")
    item_data.get_cache_path = lambda SHA: None
    package.modify_item_data = item_data

    return load_isolated("additional.modify_key_swap", os.path.join(SRC, "additional", "modify_key_swap.py"),
                         {"additional": package, "additional.modify_item_data": item_data})


MERGED_INI = """\
[Constants]
global persist $swapvar = 0
global $other = 1

[KeySwap]
condition = $active == 1
key = VK_UP
back = VK_DOWN
type = cycle
$swapvar = 0,1,2

[TextureOverrideBody]
hash = 12345678
"""


@pytest.mark.parametrize("key, value, expected", [
    ("$swapvar", "0,1,2", True),
    ("$swapvar", "0, 1", True),
    ("$swapvar", "0", False),
    ("$swapvar", "0,01", False),
    ("$swapvar", "0,a", False),
    ("swapvar", "0,1", False),
])
def test_is_swap_key(key_swap, key, value, expected):
    assert key_swap.is_swap_key(key, value) is expected


@pytest.mark.parametrize("text, allow_null, ok", [
    ("VK_UP", False, True),
    ("UP", False, True),
    ("x", False, True),
    ("ctrl alt x", False, True),
    ("no_shift VK_NUMPAD5", False, True),
    ("numpad5", False, True),
    ("VK_F5", False, False),
    ("", True, True),
    ("", False, False),
    ("ctrl ctrl x", False, False),
    ("shift no_shift x", False, False),
    ("super x", False, False),
    ("ctrl NOT_A_KEY", False, False),
])
def test_check_keys(key_swap, text, allow_null, ok):
    message = key_swap.KeySwapLabelFrame.sbin_check_keys(text, allow_null)
    assert (message == "") is ok


def test_read_ini_detects_encoding(key_swap, tmp_path):
    utf8 = tmp_path / "utf8.ini"
    utf8.write_text("[KeySwap]\nkey = 切换\n", encoding="utf-8")
    gbk = tmp_path / "gbk.ini"
    gbk.write_bytes("[KeySwap]\nkey = 切换\n".encode("gbk"))

    assert key_swap.read_ini(str(utf8))[1] == "utf-8"
    content, encoding = key_swap.read_ini(str(gbk))
    assert encoding == "gbk" and "切换" in content


def test_get_sections_data(key_swap, tmp_path, monkeypatch):
    ini = tmp_path / "merged.ini"
    ini.write_text(MERGED_INI, encoding="utf-8")
    monkeypatch.setattr(key_swap, "get_mod_ini_files", lambda SHA: [str(ini)])

    data, origin, encodings = key_swap.get_sections_data("SHA")

    sections = data[str(ini)]
    assert set(sections) == {"Constants", "KeySwap"}
    assert sections["KeySwap"]["key"] == ["VK_UP"]
    assert sections["KeySwap"]["back"] == ["VK_DOWN"]
    assert sections["KeySwap"]["$swapvar"] == "0,1,2"
    assert sections["Constants"]["$swapvar"] == "0"
    assert sections["Constants"]["$other"] == "1"
    assert encodings[str(ini)] == "utf-8"
    # 原始文本可原样拼回, 保存时据此替换
    assert "".join(origin[str(ini)]["KeySwap"]).startswith("[KeySwap]")


def test_hover_text_lists_keys(key_swap, tmp_path, monkeypatch):
    ini = tmp_path / "merged.ini"
    ini.write_text(MERGED_INI, encoding="utf-8")
    monkeypatch.setattr(key_swap, "get_mod_ini_files", lambda SHA: [str(ini)])

    text = key_swap.build_hover_text("SHA")
    assert "KeySwap" in text and "key = VK_UP" in text and "back = VK_DOWN" in text
