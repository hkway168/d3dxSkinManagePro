# -*- coding: utf-8 -*-

import os
import json
import hashlib
import threading

import pytest

from libs import atomic
from module import modpack
from conftest import make_user


CONTENT = b"PK\x03\x04 fake zip content"
SHA = hashlib.sha1(CONTENT).hexdigest().upper()


def build_package(root, mods: list[dict] | None = None, with_preview: bool = True):
    """构造导出包: 角色/胡桃/礼服.zip + 可选预览图"""
    package = root / "package"
    (package / "角色" / "胡桃").mkdir(parents=True)
    (package / "角色" / "胡桃" / "礼服.zip").write_bytes(CONTENT)

    if with_preview:
        (package / "_preview").mkdir()
        (package / "_preview" / f"{SHA}.png").write_bytes(b"\x89PNG fake")

    if mods is None:
        mods = [{
            "sha": SHA, "path": "角色/胡桃/礼服.zip", "class": "角色", "object": "胡桃",
            "type": "zip", "name": "礼服", "author": "作者", "grading": "G",
            "preview": f"_preview/{SHA}.png" if with_preview else None,
        }]

    manifest = {"format": modpack.MANIFEST_FORMAT, "classes": ["角色"], "objects": {"角色": ["胡桃"]},
                "mods": mods, "thumbnails": []}
    (package / modpack.MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return package


def leftovers(directory) -> list[str]:
    return [x for x in os.listdir(directory) if x.endswith(".part") or atomic.is_temp_file(x)]


@pytest.mark.parametrize("relative", ["../evil.zip", "a/../../evil.zip", "/abs/evil.zip"])
def test_safe_join_rejects_escape(tmp_path, relative):
    with pytest.raises(modpack.ModPackError):
        modpack._safe_join(str(tmp_path), relative)


def test_safe_join_allows_inside(tmp_path):
    assert modpack._safe_join(str(tmp_path), "角色/胡桃/a.zip") == os.path.join(str(tmp_path), "角色", "胡桃", "a.zip")


def test_import_package_into_offline_user(layout):
    user = make_user(layout)
    package = build_package(layout.root)

    result = modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name))

    assert result["imported"] == 1 and result["failed"] == [] and not result["cancelled"]
    assert (layout.mods / SHA).read_bytes() == CONTENT

    index = json.loads((user.index_dir / modpack.IMPORT_INDEX_NAME).read_text(encoding="utf-8"))
    assert index["mods"][SHA]["object"] == "胡桃"
    assert index["mods"][SHA]["name"] == "礼服"

    assert (user.classification / "角色").read_text(encoding="utf-8").split() == ["胡桃"]
    assert json.loads((user.home / "classification_order.json").read_text(encoding="utf-8")) == ["角色"]
    assert (layout.resources / "preview" / f"{SHA}.png").exists()
    assert leftovers(layout.mods) == [] and leftovers(user.index_dir) == []


def test_import_twice_skips_existing(layout):
    user = make_user(layout)
    package = build_package(layout.root)
    modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name))

    result = modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name))
    assert result["imported"] == 0 and result["skipped_existing"] == 1


def test_import_rejects_sha_mismatch(layout):
    user = make_user(layout)
    wrong = "F" * 40
    package = build_package(layout.root, mods=[{
        "sha": wrong, "path": "角色/胡桃/礼服.zip", "class": "角色", "object": "胡桃", "type": "zip",
    }], with_preview=False)

    result = modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name))

    assert result["imported"] == 0
    assert len(result["failed"]) == 1 and "SHA" in result["failed"][0][1]
    assert os.listdir(layout.mods) == []
    assert not (user.index_dir / modpack.IMPORT_INDEX_NAME).exists()


def test_import_ignores_path_traversal(layout):
    user = make_user(layout)
    (layout.root / "evil.zip").write_bytes(CONTENT)
    package = build_package(layout.root, mods=[{
        "sha": SHA, "path": "../evil.zip", "class": "角色", "object": "胡桃", "type": "zip",
    }], with_preview=False)

    # 越界路径在识别阶段即被剔除, 计入缺失
    info = modpack.inspect_package(str(package), modpack.OfflineUserTarget(user.name))
    assert info["stats"]["missing"] == 1 and info["entries"] == []

    result = modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name))
    assert result["imported"] == 0 and result["failed"] == []
    assert os.listdir(layout.mods) == []


def test_import_cancel_rolls_back(layout):
    user = make_user(layout)
    package = build_package(layout.root)
    cancel = threading.Event()
    cancel.set()

    result = modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name), cancel=cancel)

    assert result["cancelled"]
    assert os.listdir(layout.mods) == []
    assert os.listdir(user.classification) == []


def test_import_refuses_to_overwrite_corrupt_index(layout):
    """已有 imported-index.json 损坏时取消写入并回滚已复制的文件, 不覆盖原索引"""
    user = make_user(layout)
    corrupt = user.index_dir / modpack.IMPORT_INDEX_NAME
    corrupt.write_text("{corrupt", encoding="utf-8")
    package = build_package(layout.root)

    with pytest.raises(modpack.ModPackError, match="已损坏"):
        modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name))

    assert corrupt.read_text(encoding="utf-8") == "{corrupt"
    assert os.listdir(layout.mods) == []


def test_inspect_package_counts(layout):
    user = make_user(layout)
    package = build_package(layout.root)

    info = modpack.inspect_package(str(package), modpack.OfflineUserTarget(user.name))
    stats = info["stats"]
    assert (stats["total"], stats["new"], stats["existing"], stats["missing"], stats["previews"]) == (1, 1, 0, 0, 1)
    assert not stats["fallback"]


def test_inspect_package_without_manifest(layout):
    user = make_user(layout)
    package = build_package(layout.root, with_preview=False)
    os.remove(package / modpack.MANIFEST_NAME)

    info = modpack.inspect_package(str(package), modpack.OfflineUserTarget(user.name))
    assert info["stats"]["fallback"]
    assert info["objects"] == {"角色": ["胡桃"]}

    result = modpack.import_package_for(str(package), modpack.OfflineUserTarget(user.name))
    assert result["imported"] == 1
    assert (layout.mods / SHA).exists()
