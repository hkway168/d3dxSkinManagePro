# -*- coding: utf-8 -*-
"""Mod 批量导出 / 导入

导出包目录结构 (按分类 / 对象摆放, Mod 文件使用索引中的 name + type 命名):

    <包名>/
    ├── _manifest.json          清单: 分类顺序、对象、Mod 元数据、预览图与缩略图位置
    ├── _preview/<SHA>.png      可选: 预览图
    ├── _thumbnail/<名称>.png   可选: 分类 / 对象缩略图
    ├── <分类>/<对象>/<name>.<type>
    └── 未分类/<对象>/...

导出直接复制 resources/mods 中的原始文件, 不解压也不读取 work/Mods 中的缓存;
导入按清单把文件放回 resources/mods/<SHA>, 写入 imported-index.json 并合并分类。
多分类模式下的对象只导出到它的第一个分类。
"""

# std
import os
import re
import json
import time
import uuid
import shutil
import hashlib
import datetime

# self
import core
from constant import *


MANIFEST_NAME = "_manifest.json"
MANIFEST_FORMAT = 1
PREVIEW_DIR = "_preview"
THUMBNAIL_DIR = "_thumbnail"
USER_DIR = "_user"
USER_DESCRIPTION = "description.txt"
IMPORT_INDEX_NAME = "imported-index.json"
UNCLASSIFIED = "未分类"

COPY_CHUNK = 1024 * 1024
SPACE_MARGIN = 32 * 1024 * 1024
MAX_NAME_LENGTH = 100

ILLEGAL_CHARS = '\\/:*?"<>|'
THUMBNAIL_SUFFIXES = ('.png', '.jpg', '.jpeg', '.bmp', '.gif', '.webp')
PREVIEW_SUFFIXES = ('.png', '.jpg')
SHA_PATTERN = re.compile(r"[0-9A-Za-z_-]{8,128}")


class ModPackError(Exception):
    """导出 / 导入过程中面向用户的错误"""


class _Cancelled(Exception):
    """操作被用户取消"""


# ================================================================== 通用工具
def _log(level: str, message: str) -> None:
    try: getattr(core.log, level)(f"[ModPack] {message}", L.WINDOW)
    except Exception: ...


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()


def _text(value) -> str:
    if value is None: return ""
    return str(value).strip()


def safe_component(name, default: str = "", max_length: int = MAX_NAME_LENGTH) -> str:
    """将任意文本转换为安全的文件 / 文件夹名称 (不含路径分隔符与非法字符)"""
    text = "".join("_" if c in ILLEGAL_CHARS or ord(c) < 32 else c for c in str(name))
    text = text.strip(" .")
    text = text[:max_length].rstrip(" .")
    return text or default


def _is_valid_component(name: str) -> bool:
    """名称能否直接作为 Windows 文件名 / 文件夹名"""
    if not isinstance(name, str) or not name: return False
    if name in (".", ".."): return False
    if any(c in ILLEGAL_CHARS or ord(c) < 32 for c in name): return False
    if name != name.strip() or name.endswith("."): return False
    if len(name) > 255: return False

    upper = name.split(".")[0].upper()
    if upper in ("CON", "PRN", "AUX", "NUL") or re.fullmatch(r"(COM|LPT)[1-9]", upper): return False
    return True


def _unique_name(base: str, used: set, suffix: str = "") -> str:
    """在 used (小写名称集合) 中生成不重复的名称, 重名时追加 " (2)" 等序号"""
    candidate = base + suffix
    index = 2
    while candidate.lower() in used:
        candidate = f"{base} ({index}){suffix}"
        index += 1
    used.add(candidate.lower())
    return candidate


def _normalize_type(value) -> str:
    text = _text(value).lower().lstrip(".")
    return re.sub(r"[^a-z0-9]", "", text)


def _valid_sha(sha) -> bool:
    return isinstance(sha, str) and bool(SHA_PATTERN.fullmatch(sha))


def _describe_error(e: Exception) -> str:
    if isinstance(e, PermissionError): return "权限不足或被占用"
    if isinstance(e, FileNotFoundError): return "文件不存在"
    return f"{e.__class__.__name__}: {e}"


def _size_text(size: int) -> str:
    if size >= 1024 * 1024 * 1024: return f"{size / 1024 / 1024 / 1024:.2f} GiB"
    return f"{size / 1024 / 1024:.2f} MiB"


def _safe_join(root: str, relative: str) -> str:
    """将清单中的相对路径拼接到 root 下, 拒绝绝对路径与越界路径 (例如 ..)"""
    if not isinstance(relative, str) or not relative: raise ModPackError("路径为空")
    text = relative.replace("\\", "/")
    if text.startswith("/") or os.path.isabs(text): raise ModPackError(f"不允许的绝对路径: {relative}")

    parts = text.split("/")
    if any(p == ".." for p in parts): raise ModPackError(f"不允许的越界路径: {relative}")
    if ":" in parts[0]: raise ModPackError(f"不允许的路径: {relative}")

    parts = [p for p in parts if p not in ("", ".")]
    if not parts: raise ModPackError("路径为空")

    root_abs = os.path.abspath(root)
    full = os.path.abspath(os.path.join(root_abs, *parts))
    if os.path.commonpath([root_abs, full]) != root_abs: raise ModPackError(f"不允许的越界路径: {relative}")
    return full


def _fs_path(path: str) -> str:
    """Windows 下为超过 MAX_PATH 的绝对路径添加扩展前缀, 其余情况原样返回"""
    if os.name != "nt": return path
    path = os.path.abspath(path)
    if len(path) < 240 or path.startswith("\\\\?\\"): return path
    if path.startswith("\\\\"): return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def _copy_stream(src: str, dst: str, on_bytes=None, cancel=None, hasher=None) -> None:
    """分块复制文件; 支持取消检查与进度回调 / 同时计算哈希"""
    with open(_fs_path(src), "rb") as file_src:
        with open(_fs_path(dst), "wb") as file_dst:
            while True:
                if cancel is not None and cancel.is_set(): raise _Cancelled
                chunk = file_src.read(COPY_CHUNK)
                if not chunk: break
                file_dst.write(chunk)
                if hasher is not None: hasher.update(chunk)
                if on_bytes is not None: on_bytes(len(chunk))


def compute_file_sha1(filepath: str, cancel=None) -> str:
    """分块计算文件 SHA (大写十六进制)"""
    digest = hashlib.sha1()
    with open(_fs_path(filepath), "rb") as file_object:
        while True:
            if cancel is not None and cancel.is_set(): raise _Cancelled
            chunk = file_object.read(COPY_CHUNK)
            if not chunk: break
            digest.update(chunk)
    return digest.hexdigest().upper()


def scan_thumbnails(directory: str) -> dict[str, str]:
    """扫描目录及子目录下的缩略图, 返回 {名称: 文件路径}

    与 module.image.ImageTkThumbnailGroup.scan_dirs 规则一致:
    文件名去掉后缀即名称, 层级越浅越优先, 同层按相对路径字母序
    """
    if not isinstance(directory, str) or not os.path.isdir(directory): return {}

    candidates = []
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = sorted(x for x in dirnames if not x.startswith("."))
        relative_dir = os.path.relpath(dirpath, directory)
        depth = 0 if relative_dir == os.curdir else relative_dir.count(os.sep) + 1

        for filename in filenames:
            stem, suffix = os.path.splitext(filename)
            if not stem or suffix.lower() not in THUMBNAIL_SUFFIXES: continue
            filepath = os.path.join(dirpath, filename)
            candidates.append((depth, os.path.relpath(filepath, directory).lower(), stem, filepath))

    selected = {}
    for _, _, stem, filepath in sorted(candidates):
        selected.setdefault(stem, filepath)
    return selected


# ================================================================== 导出
def collect_export_plan(selected_classes: list[str] | None = None) -> list[dict]:
    """按分类顺序收集本地已有的 Mod 条目

    每个对象只归入它的第一个分类 (get_object_classes 的首项), 无分类归入 "未分类"
    """
    mm = core.module.mods_manage
    mi = core.module.mods_index
    mods_dir = core.env.directory.resources.mods

    selected = set(selected_classes) if selected_classes is not None else None
    entries = []

    for class_ in mm.get_class_list():
        if selected is not None and class_ not in selected: continue

        for object_ in mm.get_object_list(class_):
            first = mm.get_object_class(object_)
            if class_ == UNCLASSIFIED:
                if first is not None: continue
            elif first != class_: continue

            for SHA in mm.get_object_sha_list(object_):
                path = os.path.join(mods_dir, SHA)
                if not os.path.isfile(path): continue
                item = mi.get_item(SHA)
                if not isinstance(item, dict): continue
                entries.append({"sha": SHA, "class": class_, "object": object_, "item": item, "src": path})

    return entries


def _build_layout(entries: list[dict], preview_root: str | None, thumbnail_root: str | None,
                  include_preview: bool, include_thumbnail: bool) -> dict:
    """为导出条目分配目录 / 文件名, 生成清单与待复制操作列表"""
    used_classes: set = set()
    class_dirs: dict[str, str] = {}
    used_objects: dict[str, set] = {}
    object_dirs: dict[tuple[str, str], str] = {}
    used_files: dict[tuple[str, str], set] = {}

    manifest_mods = []
    mod_ops = []

    for entry in entries:
        class_, object_, SHA, item = entry["class"], entry["object"], entry["sha"], entry["item"]

        if class_ not in class_dirs:
            class_dirs[class_] = _unique_name(safe_component(class_, UNCLASSIFIED), used_classes)

        object_key = (class_, object_)
        if object_key not in object_dirs:
            used = used_objects.setdefault(class_, set())
            object_dirs[object_key] = _unique_name(safe_component(object_, SHA), used)
            used_files[object_key] = set()

        name = _text(item.get(K.INDEX.NAME))
        base = safe_component(name or object_ or SHA, SHA)
        mod_type = _normalize_type(item.get(K.INDEX.TYPE))
        filename = _unique_name(base, used_files[object_key], f".{mod_type}" if mod_type else "")

        rel_path = f"{class_dirs[class_]}/{object_dirs[object_key]}/{filename}"
        tags = item.get(K.INDEX.TAGS)
        tags = [str(x) for x in tags if str(x).strip()] if isinstance(tags, list) else []

        record = {
            "sha": SHA,
            "path": rel_path,
            "class": class_,
            "object": object_,
            "type": mod_type,
            "name": name,
            "author": _text(item.get(K.INDEX.AUTHOR)),
            "grading": _text(item.get(K.INDEX.GRADING)) or "G",
            "explain": _text(item.get(K.INDEX.EXPLAIN)),
            "tags": tags,
        }
        manifest_mods.append(record)
        mod_ops.append((entry["src"], rel_path, record))

    # 预览图与缩略图
    preview_ops = []
    thumbnails = []
    thumb_ops = []

    if include_preview and isinstance(preview_root, str) and os.path.isdir(preview_root):
        for record in manifest_mods:
            for suffix in PREVIEW_SUFFIXES:
                src = os.path.join(preview_root, f"{record['sha']}{suffix}")
                if not os.path.isfile(src): continue
                rel = f"{PREVIEW_DIR}/{record['sha']}{suffix.lower()}"
                record["preview"] = rel
                preview_ops.append((src, rel))
                break

    if include_thumbnail and isinstance(thumbnail_root, str) and os.path.isdir(thumbnail_root):
        names = set(class_dirs) | {key[1] for key in object_dirs}
        mapping = scan_thumbnails(thumbnail_root)
        used_thumbs: set = set()
        for name in sorted(set(mapping) & names):
            src = mapping[name]
            suffix = os.path.splitext(src)[1].lower()
            filename = _unique_name(safe_component(name, "thumbnail"), used_thumbs, suffix)
            rel = f"{THUMBNAIL_DIR}/{filename}"
            thumbnails.append({"name": name, "path": rel})
            thumb_ops.append((src, rel))

    return {
        "mods": manifest_mods,
        "mod_ops": mod_ops,
        "preview_ops": preview_ops,
        "thumbnails": thumbnails,
        "thumb_ops": thumb_ops,
        "class_dirs": class_dirs,
    }


def export_package(dest_root: str, package_name: str, selected_classes: list[str] | None = None,
                   include_preview: bool = True, include_thumbnail: bool = True,
                   overwrite: bool = False, progress=None, cancel=None) -> dict:
    """将 Mod 批量导出到 dest_root/package_name

    progress(done_bytes, total_bytes, done_files, total_files, current_name)
    cancel 为 threading.Event, 取消时清理未完成的临时目录
    """
    if not isinstance(dest_root, str) or not dest_root.strip(): raise ModPackError("请选择导出位置")
    dest_root = os.path.abspath(dest_root)
    package_name = safe_component(package_name, "")
    if not package_name: raise ModPackError("包名不能为空, 且不能只包含非法字符")

    try: os.makedirs(dest_root, exist_ok=True)
    except Exception as e: raise ModPackError(f"无法创建导出位置: {_describe_error(e)}")

    final_dir = os.path.join(dest_root, package_name)
    if os.path.lexists(final_dir) and not overwrite:
        raise ModPackError(f"目标已存在: {final_dir}")

    entries = collect_export_plan(selected_classes)
    if not entries: raise ModPackError("所选范围内没有可导出的 Mod")

    preview_root = core.env.directory.resources.preview
    thumbnail_root = core.userenv.file.thumbnail
    if not isinstance(thumbnail_root, str): thumbnail_root = None

    layout = _build_layout(entries, preview_root, thumbnail_root, include_preview, include_thumbnail)

    # 来源用户资料: 描述与头像
    user_ops = []
    user_manifest = {}
    user_home = os.path.join(core.env.base.home, core.userenv.user_name) if isinstance(core.userenv.user_name, str) else ""
    if user_home and os.path.isdir(user_home):
        description_path = os.path.join(user_home, "description.txt")
        if os.path.isfile(description_path):
            user_ops.append((description_path, f"{USER_DIR}/{USER_DESCRIPTION}", "user"))
            user_manifest["description"] = f"{USER_DIR}/{USER_DESCRIPTION}"

        for picture_name in ("picture.png", "picture.jpg"):
            picture_path = os.path.join(user_home, picture_name)
            if os.path.isfile(picture_path):
                user_ops.append((picture_path, f"{USER_DIR}/{picture_name}", "user"))
                user_manifest["picture"] = f"{USER_DIR}/{picture_name}"
                break

    ops = []
    for src, rel, _ in layout["mod_ops"]: ops.append((src, rel, "mod"))
    for src, rel in layout["preview_ops"]: ops.append((src, rel, "preview"))
    for src, rel in layout["thumb_ops"]: ops.append((src, rel, "thumbnail"))
    ops.extend(user_ops)

    sizes = []
    for src, _, _ in ops:
        try: sizes.append(os.path.getsize(src))
        except OSError: sizes.append(0)
    total_bytes = sum(sizes)
    total_files = len(ops)

    try:
        free = shutil.disk_usage(dest_root).free
        if free < total_bytes + SPACE_MARGIN:
            raise ModPackError(f"目标磁盘剩余空间不足: 需要约 {_size_text(total_bytes)}, 可用 {_size_text(free)}")

    except ModPackError: raise
    except OSError: ...

    temp_dir = os.path.join(dest_root, f".{package_name}.tmp-{uuid.uuid4().hex[:8]}")
    done_bytes = 0
    done_files = 0
    failed: list[tuple[str, str]] = []
    last_report = 0.0
    cancelled = False

    def report(current: str, force: bool = False):
        nonlocal last_report
        if progress is None: return
        now = time.perf_counter()
        if not force and now - last_report < 0.08: return
        last_report = now
        try: progress(done_bytes, total_bytes, done_files, total_files, current)
        except Exception: ...

    def on_bytes(count: int):
        nonlocal done_bytes
        done_bytes += count
        report("")

    try:
        os.makedirs(temp_dir, exist_ok=False)
        report("", True)

        success_rel: set[str] = set()
        for (src, rel, kind), size in zip(ops, sizes):
            if cancel is not None and cancel.is_set(): raise _Cancelled
            target = os.path.join(temp_dir, *rel.split("/"))

            try:
                os.makedirs(_fs_path(os.path.dirname(target)), exist_ok=True)
                _copy_stream(src, target, on_bytes=on_bytes, cancel=cancel)
                success_rel.add(rel)

            except _Cancelled:
                raise
            except Exception as e:
                failed.append((rel, _describe_error(e)))
                _log("error", f"导出失败 {src} -> {rel}: {e.__class__.__name__}: {e}")
                # 失败的文件不计入已完成进度
                done_bytes += size
            finally:
                done_files += 1
                report(rel, True)

        # 只把成功复制的文件写入清单
        manifest_mods = []
        for record in layout["mods"]:
            if record["path"] not in success_rel: continue
            record = dict(record)
            if "preview" in record and record["preview"] not in success_rel: del record["preview"]
            manifest_mods.append(record)

        if not manifest_mods:
            detail = f" ({failed[0][1]})" if failed else ""
            raise ModPackError(f"没有任何 Mod 导出成功{detail}")

        classes = []
        objects: dict[str, list[str]] = {}
        for record in manifest_mods:
            class_ = record["class"]
            object_ = record["object"]
            if class_ not in classes: classes.append(class_)
            lst = objects.setdefault(class_, [])
            if object_ not in lst: lst.append(object_)

        manifest = {
            "format": MANIFEST_FORMAT,
            "app": "d3dxSkinManagePro",
            "created": _now_iso(),
            "source_user": _text(core.userenv.user_name),
            "classes": classes,
            "objects": objects,
            "mods": manifest_mods,
            "thumbnails": [x for x in layout["thumbnails"] if x["path"] in success_rel],
            "user": {k: v for k, v in user_manifest.items() if v in success_rel},
        }

        with open(os.path.join(temp_dir, MANIFEST_NAME), "w", encoding="utf-8") as file_object:
            json.dump(manifest, file_object, ensure_ascii=False, indent=2)

        if os.path.isdir(final_dir): shutil.rmtree(final_dir)
        elif os.path.lexists(final_dir): os.remove(final_dir)
        os.rename(temp_dir, final_dir)

    except _Cancelled:
        cancelled = True
        shutil.rmtree(temp_dir, ignore_errors=True)

    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    exported = sum(1 for x in layout["mods"] if x["path"] in success_rel) if not cancelled else 0
    result = {
        "cancelled": cancelled,
        "package_path": final_dir if not cancelled else None,
        "exported": exported,
        "failed": failed,
        "bytes": sum(sizes),
        "previews": 0 if cancelled else sum(1 for x in layout["preview_ops"] if x[1] in success_rel),
        "thumbnails": 0 if cancelled else sum(1 for x in layout["thumb_ops"] if x[1] in success_rel),
    }

    if not cancelled:
        _log("info", f"导出完成: {exported} 个 Mod, {len(failed)} 个失败 -> {final_dir}")
        report("", True)

    return result


# ================================================================== 导入: 识别与校验
def _load_manifest(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as file_object: data = json.load(file_object)
    except Exception as e:
        raise ModPackError(f"无法读取清单文件: {_describe_error(e)}")

    if not isinstance(data, dict): raise ModPackError("清单文件格式错误")
    if data.get("format") != MANIFEST_FORMAT:
        raise ModPackError(f"不支持的导出包格式: {data.get('format')!r}")

    raw_mods = data.get("mods")
    if not isinstance(raw_mods, list): raise ModPackError("清单文件缺少 mods 列表")

    mods = []
    for raw in raw_mods:
        if not isinstance(raw, dict): continue
        sha = raw.get("sha")
        rel_path = raw.get("path")
        object_ = raw.get("object")
        class_ = raw.get("class")
        if not _valid_sha(sha) or not isinstance(rel_path, str) or not rel_path: continue
        if not isinstance(object_, str) or not object_.strip(): continue
        if not isinstance(class_, str) or not class_.strip(): continue

        stem, suffix = os.path.splitext(rel_path)
        mod_type = _normalize_type(raw.get("type")) or _normalize_type(suffix)
        name = _text(raw.get("name")) or os.path.basename(stem) or object_
        tags = raw.get("tags")
        tags = [str(x) for x in tags if str(x).strip()] if isinstance(tags, list) else []
        grading = _text(raw.get("grading"))
        if grading not in ("G", "P", "R"): grading = "G"

        preview = raw.get("preview")
        mods.append({
            "sha": sha,
            "path": rel_path,
            "class": class_,
            "object": object_,
            "type": mod_type,
            "name": name,
            "author": _text(raw.get("author")),
            "grading": grading,
            "explain": _text(raw.get("explain")),
            "tags": tags,
            "preview": preview if isinstance(preview, str) and preview else None,
        })

    raw_objects = data.get("objects")
    objects: dict[str, list[str]] = {}
    if isinstance(raw_objects, dict):
        for class_, lst in raw_objects.items():
            if not isinstance(class_, str) or not isinstance(lst, list): continue
            cleaned = []
            for object_ in lst:
                if isinstance(object_, str) and object_.strip() and object_ not in cleaned:
                    cleaned.append(object_)
            if cleaned: objects[class_] = cleaned

    raw_classes = data.get("classes")
    classes = [x for x in raw_classes if isinstance(x, str)] if isinstance(raw_classes, list) else []

    raw_thumbs = data.get("thumbnails")
    thumbnails = []
    if isinstance(raw_thumbs, list):
        for item in raw_thumbs:
            if not isinstance(item, dict): continue
            name, path_ = item.get("name"), item.get("path")
            if isinstance(name, str) and name and isinstance(path_, str) and path_:
                thumbnails.append({"name": name, "path": path_})

    raw_user = data.get("user")
    user = {}
    if isinstance(raw_user, dict):
        if isinstance(raw_user.get("description"), str) and raw_user["description"]:
            user["description"] = raw_user["description"]
        if isinstance(raw_user.get("picture"), str) and raw_user["picture"]:
            user["picture"] = raw_user["picture"]

    return {
        "format": MANIFEST_FORMAT,
        "app": data.get("app") if isinstance(data.get("app"), str) else "",
        "created": data.get("created") if isinstance(data.get("created"), str) else "",
        "source_user": data.get("source_user") if isinstance(data.get("source_user"), str) else "",
        "classes": classes,
        "objects": objects,
        "mods": mods,
        "thumbnails": thumbnails,
        "user": user,
    }


def _scan_fallback(package_dir: str) -> dict:
    """没有清单时按 <分类>/<对象>/<文件> 结构识别导出包内容"""
    mods = []
    objects: dict[str, list[str]] = {}
    classes = []

    try: top_names = sorted(os.listdir(package_dir))
    except OSError as e: raise ModPackError(f"无法读取导出包: {_describe_error(e)}")

    for class_name in top_names:
        if class_name.startswith("_") or class_name.startswith("."): continue
        class_path = os.path.join(package_dir, class_name)
        if not os.path.isdir(class_path): continue

        for object_name in sorted(os.listdir(class_path)):
            object_path = os.path.join(class_path, object_name)
            if not os.path.isdir(object_path): continue

            for filename in sorted(os.listdir(object_path)):
                file_path = os.path.join(object_path, filename)
                if not os.path.isfile(file_path): continue
                stem, suffix = os.path.splitext(filename)
                if not stem: continue

                rel_path = f"{class_name}/{object_name}/{filename}"
                mod_type = _normalize_type(suffix)
                mods.append({
                    "sha": None,
                    "path": rel_path,
                    "class": class_name,
                    "object": object_name,
                    "type": mod_type,
                    "name": stem,
                    "author": "",
                    "grading": "G",
                    "explain": "",
                    "tags": [],
                    "preview": None,
                })
                if class_name not in classes: classes.append(class_name)
                lst = objects.setdefault(class_name, [])
                if object_name not in lst: lst.append(object_name)

    return {
        "format": 0,
        "app": "",
        "created": "",
        "source_user": "",
        "classes": classes,
        "objects": objects,
        "mods": mods,
        "thumbnails": [],
        "user": {},
    }


def _sha_known(SHA: str, target=None) -> bool:
    if target is not None:
        try:
            if target.is_known_sha(SHA): return True
        except Exception: ...
        return os.path.isfile(os.path.join(target.mods_dir, SHA))

    try:
        if core.module.mods_index.get_item(SHA) is not None: return True
    except Exception: ...
    return os.path.isfile(os.path.join(core.env.directory.resources.mods, SHA))


def inspect_package(package_dir: str, target=None) -> dict:
    """识别导出包并统计导入影响 (不修改任何文件)"""
    if not isinstance(package_dir, str) or not package_dir.strip(): raise ModPackError("请选择导出包文件夹")
    package_dir = os.path.abspath(package_dir)
    if not os.path.isdir(package_dir): raise ModPackError("导出包文件夹不存在")

    manifest_path = os.path.join(package_dir, MANIFEST_NAME)
    fallback = not os.path.isfile(manifest_path)
    manifest = _scan_fallback(package_dir) if fallback else _load_manifest(manifest_path)

    entries = []
    seen_sha = set()
    missing = existing = new = duplicates = 0
    present_objects = set()
    previews = thumbnails = 0

    for mod in manifest["mods"]:
        try: src = _safe_join(package_dir, mod["path"])
        except ModPackError:
            missing += 1
            continue
        exists = os.path.isfile(src)
        entry = dict(mod)
        entry["src"] = src
        entry["exists"] = exists
        entries.append(entry)
        if not exists:
            missing += 1
            continue

        present_objects.add((mod["class"], mod["object"]))

        if mod.get("preview"):
            try:
                if os.path.isfile(_safe_join(package_dir, mod["preview"])): previews += 1
            except ModPackError: ...

        if entry["sha"] is None: continue
        if entry["sha"] in seen_sha:
            duplicates += 1
            continue
        seen_sha.add(entry["sha"])
        if _sha_known(entry["sha"], target): existing += 1
        else: new += 1

    for thumb in manifest["thumbnails"]:
        try:
            if os.path.isfile(_safe_join(package_dir, thumb["path"])): thumbnails += 1
        except ModPackError: ...

    objects: dict[str, list[str]] = {}
    for class_, lst in manifest["objects"].items():
        kept = [o for o in lst if (class_, o) in present_objects]
        if kept: objects[class_] = kept

    user_info = manifest.get("user") or {}
    has_description = False
    if user_info.get("description"):
        try: has_description = os.path.isfile(_safe_join(package_dir, user_info["description"]))
        except ModPackError: ...
    has_picture = False
    if user_info.get("picture"):
        try:
            picture_path = _safe_join(package_dir, user_info["picture"])
            has_picture = os.path.isfile(picture_path) and os.path.splitext(picture_path)[1].lower() in (".png", ".jpg", ".jpeg")
        except ModPackError: ...

    stats = {
        "total": len(entries),
        "exists": sum(1 for e in entries if e["exists"]),
        "missing": missing,
        "existing": existing,
        "new": new,
        "duplicates": duplicates,
        "objects": sum(len(v) for v in objects.values()),
        "classes": len(objects),
        "previews": previews,
        "thumbnails": thumbnails,
        "description": has_description,
        "picture": has_picture,
        "size": sum(os.path.getsize(e["src"]) for e in entries if e["exists"]),
        "source_user": manifest.get("source_user", ""),
        "created": manifest.get("created", ""),
        "fallback": fallback,
    }

    return {"package_dir": package_dir, "manifest": manifest, "objects": objects, "entries": entries, "stats": stats}


def load_user_profile(package_dir: str, info: dict) -> dict:
    """读取导出包中附带的新用户资料 (描述文本与头像文件路径)"""
    manifest = info.get("manifest") or {}
    user = manifest.get("user") or {}
    result = {"description": "", "picture": ""}

    if user.get("description"):
        try:
            path = _safe_join(package_dir, user["description"])
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as file_object:
                    result["description"] = file_object.read()
        except Exception as e:
            _log("warning", f"读取来源用户描述失败: {e.__class__.__name__}: {e}")

    if user.get("picture"):
        try:
            path = _safe_join(package_dir, user["picture"])
            if os.path.isfile(path) and os.path.splitext(path)[1].lower() in (".png", ".jpg", ".jpeg"):
                result["picture"] = path
        except Exception as e:
            _log("warning", f"读取来源用户头像失败: {e.__class__.__name__}: {e}")

    return result


# ================================================================== 导入: 写入
def _read_order_file(path: str) -> list[str]:
    try:
        with open(path, "r", encoding="utf-8") as file_object: order = json.load(file_object)
    except Exception: return []
    if not isinstance(order, list): return []
    return [x for x in order if isinstance(x, str)]


class CurrentUserTarget (object):
    """导入目标: 当前已登录用户, 通过现有模块读写并触发界面刷新"""
    def __init__(self):
        self.user_name = _text(core.userenv.user_name)
        self.mods_dir = core.env.directory.resources.mods
        self.preview_dir = core.env.directory.resources.preview
        self.index_dir = core.userenv.directory.mods_index
        self.thumbnail_dir = core.userenv.file.thumbnail if isinstance(core.userenv.file.thumbnail, str) else ""
        self.class_order_file = core.userenv.file.classification_order

    def is_known_sha(self, SHA: str) -> bool:
        return core.module.mods_index.get_item(SHA) is not None

    def allow_multi_class(self) -> bool:
        return core.module.mods_manage.allow_multi_class()

    def object_class(self, object_: str):
        return core.module.mods_manage.get_object_class(object_)

    def read_classification(self, class_: str) -> list[str]:
        return core.module.mods_manage.get_reference_object_list(class_)

    def write_classification(self, class_: str, objects: list[str]) -> None:
        core.module.mods_manage.set_reference_object_list(class_, objects)

    def read_class_order(self) -> list[str]:
        return _read_order_file(self.class_order_file)

    def write_class_order(self, order: list[str]) -> None:
        core.module.mods_manage.set_class_order(order)

    def add_items(self, index_path: str, items: dict) -> int:
        return core.module.mods_index.items_data_new(index_path, items)

    def after_commit(self, thumbnails: int) -> None:
        if thumbnails:
            try: core.construct.taskpool.newtask(core.basic_event.reload_thumbnail)
            except Exception: ...


class OfflineUserTarget (object):
    """导入目标: 未登录时直接读写指定用户的文件, 不依赖当前登录状态与内存索引"""
    def __init__(self, user_name: str):
        self.user_name = user_name
        self.home = os.path.join(core.env.base.home, user_name)
        resources = core.env.directory.resources
        self.mods_dir = resources.mods
        self.preview_dir = resources.preview
        self.index_dir = os.path.join(self.home, "modsIndex")
        self.classification_dir = os.path.join(self.home, "classification")
        self.thumbnail_dir = os.path.join(resources.thumbnail, user_name)
        self.class_order_file = os.path.join(self.home, "classification_order.json")
        self._index_shas: set | None = None
        self._multi: bool | None = None
        self._classification_cache: dict[str, list[str]] = {}

    # ---------------------------------------------- 索引
    def _load_index_shas(self) -> set:
        shas: set = set()
        if os.path.isdir(self.index_dir):
            for root, dirs, files in os.walk(self.index_dir):
                dirs[:] = [d for d in dirs if not d.lower().startswith(K.DISABLED)]
                for filename in files:
                    if filename.lower().startswith(K.DISABLED): continue
                    if not filename.lower().endswith(K.SUFFIX_JSON): continue
                    path = os.path.join(root, filename)
                    try:
                        with open(path, "r", encoding="utf-8") as file_object: data = json.load(file_object)
                        mods = data.get(K.INDEX.MODS) if isinstance(data, dict) else None
                        if isinstance(mods, dict): shas.update(x for x in mods if isinstance(x, str))
                    except Exception as e:
                        _log("warning", f"读取用户索引失败 {path}: {e.__class__.__name__}: {e}")

        return shas

    def is_known_sha(self, SHA: str) -> bool:
        if self._index_shas is None: self._index_shas = self._load_index_shas()
        return SHA in self._index_shas

    def add_items(self, index_path: str, items: dict) -> int:
        data = {K.INDEX.MODS: {}}
        if os.path.isfile(index_path):
            try:
                with open(index_path, "r", encoding="utf-8") as file_object: loaded = json.load(file_object)
                if isinstance(loaded, dict):
                    data = loaded
            except Exception:
                ...
        if not isinstance(data.get(K.INDEX.MODS), dict): data[K.INDEX.MODS] = {}

        original = data[K.INDEX.MODS]
        known = self.is_known_sha_set()
        added = 0
        for SHA, item in items.items():
            if SHA in original or SHA in known: continue
            original[SHA] = item
            added += 1
        if not added: return 0

        os.makedirs(os.path.dirname(index_path) or ".", exist_ok=True)
        temp_path = f"{index_path}.tmp-{uuid.uuid4().hex[:8]}"
        try:
            with open(temp_path, "w", encoding="utf-8") as file_object:
                json.dump(data, file_object, ensure_ascii=False, indent=4)
            os.replace(temp_path, index_path)
        except Exception:
            try: os.remove(temp_path)
            except OSError: ...
            raise

        if self._index_shas is None: self._index_shas = self._load_index_shas()
        self._index_shas.update(items.keys())
        return added

    def is_known_sha_set(self) -> set:
        if self._index_shas is None: self._index_shas = self._load_index_shas()
        return self._index_shas

    # ---------------------------------------------- 分类
    def allow_multi_class(self) -> bool:
        if self._multi is not None: return self._multi
        value = None
        try:
            with open(os.path.join(self.home, "configuration"), "r", encoding="utf-8") as file_object:
                data = json.load(file_object)
            if isinstance(data, dict): value = data.get("pro_object_multi_class")
        except Exception:
            ...
        self._multi = value is not False
        return self._multi

    def _classification_files(self) -> list[tuple[str, str]]:
        result = []
        if os.path.isdir(self.classification_dir):
            for name in sorted(os.listdir(self.classification_dir)):
                path = os.path.join(self.classification_dir, name)
                if os.path.isfile(path): result.append((name, path))
        return result

    def _read_class_file(self, path: str) -> list[str]:
        try:
            with open(path, "r", encoding="utf-8") as file_object:
                return list(dict.fromkeys(x.strip() for x in file_object.readlines() if x.strip()))
        except Exception:
            return []

    def read_classification(self, class_: str) -> list[str]:
        if class_ in self._classification_cache: return list(self._classification_cache[class_])
        path = os.path.join(self.classification_dir, class_)
        objects = self._read_class_file(path) if os.path.isfile(path) else []
        self._classification_cache[class_] = objects
        return list(objects)

    def write_classification(self, class_: str, objects: list[str]) -> None:
        os.makedirs(self.classification_dir, exist_ok=True)
        path = os.path.join(self.classification_dir, class_)
        temp_path = f"{path}.tmp-{uuid.uuid4().hex[:8]}"
        try:
            with open(temp_path, "w", encoding="utf-8") as file_object:
                file_object.write("".join(f"{x}\n" for x in objects))
            os.replace(temp_path, path)
        except Exception:
            try: os.remove(temp_path)
            except OSError: ...
            raise
        self._classification_cache[class_] = list(objects)

    def object_class(self, object_: str):
        """单分类模式: 返回对象所属的分类名称 (精确名称优先, 其次通配规则)"""
        files = self._classification_files()
        for name, path in files:
            if object_ in self._read_class_file(path): return name
        import fnmatch
        for name, path in files:
            for rule in self._read_class_file(path):
                if ("*" in rule or "?" in rule) and fnmatch.fnmatch(object_, rule): return name
        return None

    def read_class_order(self) -> list[str]:
        return _read_order_file(self.class_order_file)

    def write_class_order(self, order: list[str]) -> None:
        os.makedirs(self.home, exist_ok=True)
        with open(self.class_order_file, "w", encoding="utf-8") as file_object:
            json.dump(order, file_object, ensure_ascii=False, indent=4)

    def after_commit(self, thumbnails: int) -> None:
        ...


def _make_item(entry: dict) -> dict:
    return {
        "object": entry["object"],
        "type": entry["type"],
        "name": entry["name"],
        "author": entry["author"],
        "grading": entry["grading"],
        "explain": entry["explain"],
        "tags": list(entry["tags"]),
    }


def _merge_classification(target, objects: dict[str, list[str]]) -> list[str]:
    """将导出包中的分类 / 对象合并进目标用户, 只追加不删除, 返回发生的分类列表

    - 分类不存在时新建
    - 单分类模式下对象已属于其他分类时保持原分类不变
    """
    touched = []

    for class_, object_list in objects.items():
        if class_ == UNCLASSIFIED: continue
        if not _is_valid_component(class_):
            _log("warning", f"跳过无法作为分类名称的项: {class_!r}")
            continue

        current = target.read_classification(class_)
        single = not target.allow_multi_class()
        added = []

        for object_ in object_list:
            if not object_ or object_ in current: continue
            if single and target.object_class(object_) is not None: continue
            added.append(object_)

        if added:
            target.write_classification(class_, current + added)
            touched.append(class_)

    return touched


def _merge_class_order(target, classes: list[str]) -> None:
    order = target.read_class_order()
    appended = [x for x in dict.fromkeys(classes) if x and x != UNCLASSIFIED and x not in order]
    if not appended: return
    try: target.write_class_order(order + appended)
    except Exception as e: _log("warning", f"保存分类顺序失败: {e.__class__.__name__}: {e}")


def _merge_thumbnails(thumbnail_root: str, package_dir: str, manifest: dict) -> tuple[int, int, list[tuple[str, str]]]:
    """还原缩略图到 resources/thumbnail/<用户名>, 目标已存在时不覆盖"""
    if not isinstance(thumbnail_root, str) or not thumbnail_root: return 0, 0, []
    os.makedirs(thumbnail_root, exist_ok=True)

    copied = skipped = 0
    failed = []
    for thumb in manifest.get("thumbnails", []):
        name = thumb["name"]
        if not _is_valid_component(name): continue
        try:
            src = _safe_join(package_dir, thumb["path"])
            if not os.path.isfile(src): continue
            suffix = os.path.splitext(src)[1].lower()
            if suffix not in THUMBNAIL_SUFFIXES: continue
            target = os.path.join(thumbnail_root, f"{name}{suffix}")
            if os.path.isfile(target):
                skipped += 1
                continue
            shutil.copyfile(src, target)
            copied += 1
        except Exception as e:
            failed.append((f"{THUMBNAIL_DIR}/{name}", _describe_error(e)))
            _log("error", f"还原缩略图失败 {name}: {e.__class__.__name__}: {e}")

    return copied, skipped, failed


def import_package(package_dir: str, include_preview: bool = True, include_thumbnail: bool = True,
                   progress=None, cancel=None) -> dict:
    """将导出包导入当前登录用户环境"""
    return import_package_for(package_dir, CurrentUserTarget(), include_preview, include_thumbnail, progress, cancel)


def import_package_for(package_dir: str, target, include_preview: bool = True, include_thumbnail: bool = True,
                       progress=None, cancel=None) -> dict:
    """将导出包导入指定目标 (CurrentUserTarget 或 OfflineUserTarget)

    - 已存在的 SHA (索引中已有或原始文件已存在) 跳过, 不覆盖本机数据
    - 复制时同时计算 SHA1 并校验清单中的 SHA, 不一致视为失败
    - 取消或异常时删除本次新复制的原始文件, 不写入索引与分类
    """
    info = inspect_package(package_dir, target)
    manifest = info["manifest"]
    entries = info["entries"]
    objects = info["objects"]

    mods_dir = target.mods_dir
    index_dir = target.index_dir
    preview_dir = target.preview_dir
    os.makedirs(mods_dir, exist_ok=True)

    mod_entries = [e for e in entries if e["exists"]]
    total_bytes = sum(os.path.getsize(e["src"]) for e in mod_entries)
    total_files = len(mod_entries)
    done_bytes = 0
    done_files = 0
    last_report = 0.0

    def report(current: str, force: bool = False):
        nonlocal last_report
        if progress is None: return
        now = time.perf_counter()
        if not force and now - last_report < 0.08: return
        last_report = now
        try: progress(done_bytes, total_bytes, done_files, total_files, current)
        except Exception: ...

    new_items: dict[str, dict] = {}
    copied_new: list[str] = []
    seen_sha: set = set()
    kept_objects: set = set()
    failed: list[tuple[str, str]] = []
    skipped_existing = skipped_duplicate = missing = 0
    cancelled = False

    def make_progress(current_size: int):
        def on_bytes(count: int):
            nonlocal done_bytes
            done_bytes += count
            report("")
        return on_bytes

    try:
        report("", True)
        for entry in entries:
            if cancel is not None and cancel.is_set(): raise _Cancelled

            if not entry["exists"]:
                missing += 1
                continue

            rel = entry["path"]
            src = entry["src"]
            sha = entry["sha"]

            if sha is None:
                # 无清单: 需先计算 SHA 才能知道对应哪个 Mod
                try:
                    sha = compute_file_sha1(src, cancel)
                except _Cancelled:
                    raise
                except Exception as e:
                    failed.append((rel, _describe_error(e)))
                    done_files += 1
                    report(rel, True)
                    continue
                if not _valid_sha(sha):
                    failed.append((rel, "无法计算 SHA"))
                    done_files += 1
                    report(rel, True)
                    continue
                entry = dict(entry, sha=sha)

            if sha in seen_sha:
                skipped_duplicate += 1
                done_files += 1
                report(rel, True)
                continue
            seen_sha.add(sha)

            if target.is_known_sha(sha):
                skipped_existing += 1
                kept_objects.add((entry["class"], entry["object"]))
                done_files += 1
                report(rel, True)
                continue

            destination = os.path.join(mods_dir, sha)

            # 原始文件已存在但索引缺失: 不复制, 只补回索引与分类
            if os.path.isfile(destination):
                new_items[sha] = _make_item(entry)
                kept_objects.add((entry["class"], entry["object"]))
                done_files += 1
                report(rel, True)
                continue

            size = os.path.getsize(src)
            temp_path = os.path.join(mods_dir, f"{sha}.import-{uuid.uuid4().hex[:8]}.part")
            hasher = hashlib.sha1()

            try:
                _copy_stream(src, temp_path, on_bytes=make_progress(size), cancel=cancel, hasher=hasher)
                actual = hasher.hexdigest().upper()
                if entry["sha"] is not None and actual != entry["sha"].upper():
                    raise ModPackError("SHA 校验不一致, 文件可能已损坏")
                os.replace(temp_path, destination)
                copied_new.append(destination)
                new_items[sha] = _make_item(entry)
                kept_objects.add((entry["class"], entry["object"]))

            except _Cancelled:
                try: os.remove(temp_path)
                except OSError: ...
                raise
            except Exception as e:
                try: os.remove(temp_path)
                except OSError: ...
                failed.append((rel, _describe_error(e)))
                _log("error", f"导入失败 {rel}: {e.__class__.__name__}: {e}")

            finally:
                done_bytes += size
                done_files += 1
                report(rel, True)

    except _Cancelled:
        cancelled = True

    except Exception:
        for path in copied_new:
            try: os.remove(path)
            except OSError: ...
        raise

    if cancelled:
        # 尚未写入索引与分类, 删除本次新复制的文件即可恢复原状
        for path in copied_new:
            try: os.remove(path)
            except OSError: ...
        return {
            "cancelled": True, "imported": 0, "skipped_existing": 0, "failed": [],
            "missing": missing, "previews": 0, "thumbnails": 0, "repaired": 0,
            "objects": 0, "classes": [], "user": target.user_name,
        }

    # 只为实际存在 (已存在或本次导入成功) 的 Mod 合并分类
    final_objects: dict[str, list[str]] = {}
    for class_, lst in objects.items():
        kept = [o for o in lst if (class_, o) in kept_objects]
        if kept: final_objects[class_] = kept

    # 写入索引 (一次性批量写入 imported-index.json)
    indexed = 0
    if new_items:
        os.makedirs(index_dir, exist_ok=True)
        index_path = os.path.join(index_dir, IMPORT_INDEX_NAME)
        try:
            indexed = target.add_items(index_path, new_items)
        except Exception:
            for path in copied_new:
                try: os.remove(path)
                except OSError: ...
            raise

    # 合并分类与顺序
    touched_classes = _merge_classification(target, final_objects)
    _merge_class_order(target, [c for c in manifest.get("classes", []) if c in final_objects] + list(final_objects))

    # 还原预览图 (目标已存在时不覆盖)
    previews = 0
    if include_preview:
        preview_sources = {}
        for entry in entries:
            sha = entry.get("sha")
            if sha and entry.get("preview") and sha not in preview_sources:
                preview_sources[sha] = entry["preview"]

        for sha in seen_sha:
            preview_rel = preview_sources.get(sha)
            if not preview_rel: continue
            try:
                src = _safe_join(package_dir, preview_rel)
                suffix = os.path.splitext(src)[1].lower()
                if suffix not in PREVIEW_SUFFIXES or not os.path.isfile(src): continue
                # 本机已有任意格式的预览图时不再覆盖
                if any(os.path.isfile(os.path.join(preview_dir, f"{sha}{x}")) for x in PREVIEW_SUFFIXES): continue
                os.makedirs(preview_dir, exist_ok=True)
                shutil.copyfile(src, os.path.join(preview_dir, f"{sha}{suffix}"))
                previews += 1
            except Exception as e:
                failed.append((f"{PREVIEW_DIR}/{sha}", _describe_error(e)))
                _log("error", f"还原预览图失败 {sha}: {e.__class__.__name__}: {e}")

    # 还原缩略图
    thumbnails = 0
    if include_thumbnail:
        copied, skipped_t, thumb_failed = _merge_thumbnails(target.thumbnail_dir, info["package_dir"], manifest)
        thumbnails = copied
        failed.extend(thumb_failed)

    target.after_commit(thumbnails)

    result = {
        "cancelled": False,
        "user": target.user_name,
        "imported": indexed,
        "repaired": len(new_items) - indexed,
        "skipped_existing": skipped_existing,
        "skipped_duplicate": skipped_duplicate,
        "missing": missing,
        "failed": failed,
        "previews": previews,
        "thumbnails": thumbnails,
        "objects": sum(len(v) for v in final_objects.values()),
        "classes": touched_classes,
    }
    _log("info", f"导入完成: 新增 {result['imported']} 个, 已存在跳过 {skipped_existing} 个, 失败 {len(failed)} 个")
    report("", True)
    return result


__all__ = [
    "MANIFEST_NAME",
    "MANIFEST_FORMAT",
    "UNCLASSIFIED",
    "ModPackError",
    "safe_component",
    "compute_file_sha1",
    "scan_thumbnails",
    "collect_export_plan",
    "export_package",
    "inspect_package",
    "load_user_profile",
    "CurrentUserTarget",
    "OfflineUserTarget",
    "import_package",
    "import_package_for",
]
