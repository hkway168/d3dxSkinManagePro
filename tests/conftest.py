# -*- coding: utf-8 -*-
"""测试公共配置

业务模块都通过 `import core` 访问日志、环境路径与事件, 而真实的 core 包在导入时
会初始化日志并创建 Tk 主窗口。这里在导入任何业务模块之前, 用一个轻量的桩模块
替换 sys.modules["core"], 并按测试需要设置 env / userenv 等属性。
"""

import os
import sys
import types
import importlib.util

import pytest


SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
if SRC not in sys.path: sys.path.insert(0, SRC)


class RecordingLog (object):
    """记录日志调用, 便于断言错误被记录而不是被静默吞掉"""
    def __init__(self):
        self.records: list[tuple[str, str]] = []

    def __getattr__(self, level: str):
        def _log(message="", *_, **__):
            self.records.append((level, str(message)))
        return _log

    def messages(self, *levels: str) -> list[str]:
        return [m for lv, m in self.records if not levels or lv in levels]


class Namespace (types.SimpleNamespace):
    """可任意赋值属性的命名空间, 未设置的属性访问时报错, 便于发现遗漏的桩"""


def _install_stub_core() -> types.ModuleType:
    core = types.ModuleType("core")
    core.__path__ = []  # 视为包, 避免 `import core.xxx` 去加载真实子模块
    core.log = RecordingLog()
    core.construct = Namespace(event=Namespace(set_event=lambda *_, **__: None))
    core.env = Namespace()
    core.userenv = Namespace()
    core.module = Namespace()
    sys.modules["core"] = core
    return core


CORE = _install_stub_core()


@pytest.fixture
def core():
    """每个测试使用全新的日志记录与空的环境命名空间"""
    CORE.log = RecordingLog()
    CORE.env = Namespace()
    CORE.userenv = Namespace()
    CORE.module = Namespace()
    CORE.construct = Namespace(event=Namespace(set_event=lambda *_, **__: None))
    return CORE


@pytest.fixture
def layout(tmp_path, core):
    """搭建与程序一致的目录结构, 并设置 core.env 中的路径

    tmp/home/<user>/{modsIndex, classification, configuration}
    tmp/resources/{mods, preview, thumbnail, backup}
    """
    home = tmp_path / "home"
    resources = tmp_path / "resources"
    for path in (home, resources / "mods", resources / "preview", resources / "thumbnail", resources / "backup"):
        path.mkdir(parents=True)

    core.env.base = Namespace(home=str(home), resources=str(resources), cwd=str(tmp_path))
    core.env.directory = Namespace(resources=Namespace(
        mods=str(resources / "mods"),
        preview=str(resources / "preview"),
        thumbnail=str(resources / "thumbnail"),
        backup=str(resources / "backup"),
        cache=str(resources / "cache"),
    ))
    return Namespace(root=tmp_path, home=home, resources=resources, mods=resources / "mods")


def make_user(layout, name: str = "user"):
    """创建用户目录并返回各路径"""
    user_home = layout.home / name
    for sub in ("modsIndex", "classification", "work/Mods"):
        (user_home / sub).mkdir(parents=True, exist_ok=True)
    return Namespace(
        name=name,
        home=user_home,
        index_dir=user_home / "modsIndex",
        classification=user_home / "classification",
        work_mods=user_home / "work" / "Mods",
    )


def load_isolated(module_name: str, path: str, package_stubs: dict[str, types.ModuleType]):
    """以独立方式加载单个源文件 (用于所在包的 __init__ 依赖 GUI 的模块)

    package_stubs: 需要预先放入 sys.modules 的桩模块, 例如 {"additional": ..., "additional.modify_item_data": ...}
    """
    saved = {name: sys.modules.get(name) for name in [*package_stubs, module_name]}
    sys.modules.update(package_stubs)
    try:
        spec = importlib.util.spec_from_file_location(module_name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    finally:
        for name, value in saved.items():
            if value is None: sys.modules.pop(name, None)
            else: sys.modules[name] = value
