# -*- coding: utf-8 -*-

import os
import shutil

import libs.econfiguration

import core
from constant import L


# Windows 文件名非法字符
INVALID_CHARS = '\\/:*?"<>|'

# Windows 保留设备名
RESERVED_NAMES = [
    "CON", "PRN", "AUX", "NUL",
    *[f"COM{x}" for x in range(1, 10)],
    *[f"LPT{x}" for x in range(1, 10)]
]

NAME_MAX_LENGTH = 32

# 用户目录下需要初始化的子目录
SUB_DIRECTORYS = [
    "modsIndex",
    "classification",
    "work",
    os.path.join("work", "Mods")
]


def get_user_path(user_name: str) -> str:
    """获取用户目录路径"""
    return os.path.abspath(os.path.join(core.env.base.home, user_name))


def get_thumbnail_path(user_name: str) -> str:
    """获取用户缩略图目录路径 resources/thumbnail/<用户名>"""
    return os.path.abspath(os.path.join(core.env.directory.resources.thumbnail, user_name))


def get_user_list() -> list:
    """获取现有用户名列表"""
    home = core.env.base.home
    try:
        return [x for x in os.listdir(home) if os.path.isdir(os.path.join(home, x))]

    except Exception:
        return []


def verify_user_name(user_name: str, exclude: str | None = None) -> str:
    """校验用户名, 合法返回空字符串, 否则返回错误描述

    exclude: 不视为重名的用户名 (编辑用户时排除自身)
    """
    if not isinstance(user_name, str) or not user_name.strip():
        return "用户名不能为空"

    if user_name != user_name.strip():
        return "用户名首尾不能包含空格"

    if len(user_name) > NAME_MAX_LENGTH:
        return f"用户名长度不能超过 {NAME_MAX_LENGTH} 个字符"

    for char in INVALID_CHARS:
        if char in user_name:
            return f"用户名不能包含以下字符\n{INVALID_CHARS}"

    if user_name.endswith("."):
        return "用户名不能以 . 结尾"

    if user_name.upper() in RESERVED_NAMES:
        return f"\"{user_name}\" 是系统保留名称"

    if user_name in get_user_list() and user_name != exclude:
        return f"用户 \"{user_name}\" 已存在"

    return ""


def __read_description(user_path: str) -> str:
    path = os.path.join(user_path, "description.txt")
    if not os.path.isfile(path):
        return ""

    for encoding in ["utf-8", "gb18030"]:
        try:
            with open(path, "r", encoding=encoding) as fileobject:
                return fileobject.read()

        except Exception:
            ...

    return ""


def __get_picture_path(user_path: str) -> str:
    for suffix in [".png", ".jpg"]:
        path = os.path.join(user_path, f"picture{suffix}")
        if os.path.isfile(path):
            return path

    return ""


def load_user_info(user_name: str) -> dict:
    """读取用户信息, 返回 {name, description, picture, game_path}"""
    user_path = get_user_path(user_name)
    if not os.path.isdir(user_path):
        raise ValueError(f"用户 \"{user_name}\" 不存在")

    game_path = ""
    try:
        configuration = libs.econfiguration.Configuration(os.path.join(user_path, "configuration"))
        value = configuration.GamePath
        if isinstance(value, str):
            game_path = value

    except Exception:
        ...

    return {
        "name": user_name,
        "description": __read_description(user_path),
        "picture": __get_picture_path(user_path),
        "game_path": game_path,
    }


def update_user(user_name: str, new_name: str | None = None, description: str | None = None,
                picture_path: str | None = None, remove_picture: bool = False,
                game_path: str | None = None) -> str:
    """更新用户信息, 返回更新后的用户目录路径

    user_name: 原用户名
    new_name: 新用户名, None 或与原用户名相同表示不修改 (会重命名用户目录及缩略图目录)
    description: 新描述, None 表示不修改, 空字符串表示清除描述
    picture_path: 新头像图片路径, None 表示不修改
    remove_picture: 是否删除现有头像 (picture_path 不为空时以新头像为准)
    game_path: 游戏启动程序路径, None 表示不修改, 空字符串表示清除
    """
    user_path = get_user_path(user_name)
    if not os.path.isdir(user_path):
        raise ValueError(f"用户 \"{user_name}\" 不存在")

    if new_name is None:
        new_name = user_name

    if new_name != user_name:
        error = verify_user_name(new_name)
        if error:
            core.log.error(f"修改用户失败: {error}", L.MODULE_USER_MANAGE)
            raise ValueError(error)

        old_thumbnail = get_thumbnail_path(user_name)
        new_thumbnail = get_thumbnail_path(new_name)
        if os.path.isdir(old_thumbnail) and os.path.exists(new_thumbnail):
            raise ValueError(f"缩略图目录 \"{new_thumbnail}\" 已存在, 无法重命名用户")

    if picture_path and not os.path.isfile(picture_path):
        raise ValueError("头像图片文件不存在")

    if game_path and not os.path.isfile(game_path):
        raise ValueError("游戏启动程序文件不存在")

    core.log.info(f"修改用户 \"{user_name}\" 信息", L.MODULE_USER_MANAGE)

    if description is not None:
        description_file = os.path.join(user_path, "description.txt")
        if description.strip():
            with open(description_file, "w", encoding="utf-8") as fileobject:
                fileobject.write(description)
        elif os.path.isfile(description_file):
            os.remove(description_file)

    if picture_path:
        # 选择的仍是当前用户已有头像时无需删除重写 (旧文件可能被直接引用)
        picture_abs = os.path.normcase(os.path.abspath(picture_path))
        existing = [os.path.normcase(os.path.abspath(os.path.join(user_path, f"picture{suffix}")))
                    for suffix in [".png", ".jpg"]]

        if picture_abs not in existing:
            for suffix in [".png", ".jpg"]:
                old_picture = os.path.join(user_path, f"picture{suffix}")
                if os.path.isfile(old_picture):
                    os.remove(old_picture)
            __set_picture(user_path, picture_path)

    elif remove_picture:
        for suffix in [".png", ".jpg"]:
            old_picture = os.path.join(user_path, f"picture{suffix}")
            if os.path.isfile(old_picture):
                os.remove(old_picture)

    if game_path is not None:
        configuration_file = os.path.join(user_path, "configuration")
        try:
            configuration = libs.econfiguration.Configuration(configuration_file)
        except Exception:
            configuration = libs.econfiguration.Configuration()

        if game_path:
            configuration.GamePath = game_path.replace("/", "\\")

            from . import xxmi
            importer = xxmi.detect_importer(game_path)
            if importer is not None:
                configuration.XXMIImporter = importer

        else:
            configuration.GamePath = None

        configuration._con_asve_as_json(configuration_file)

    if new_name != user_name:
        new_user_path = get_user_path(new_name)
        os.rename(user_path, new_user_path)
        user_path = new_user_path

        old_thumbnail = get_thumbnail_path(user_name)
        if os.path.isdir(old_thumbnail):
            os.rename(old_thumbnail, get_thumbnail_path(new_name))

    core.log.info(f"用户 \"{new_name}\" 信息修改完成", L.MODULE_USER_MANAGE)
    return user_path


def __set_picture(user_path: str, picture_path: str) -> None:
    """设置用户头像, 非 png/jpg 格式将转换为 png"""
    suffix = os.path.splitext(picture_path)[1].lower()

    if suffix == ".png":
        shutil.copyfile(picture_path, os.path.join(user_path, "picture.png"))

    elif suffix in [".jpg", ".jpeg"]:
        shutil.copyfile(picture_path, os.path.join(user_path, "picture.jpg"))

    else:
        import PIL.Image
        with PIL.Image.open(picture_path) as image:
            image.convert("RGBA").save(os.path.join(user_path, "picture.png"))


def __copy_classification(user_path: str, source_name: str) -> None:
    """从其它用户复制分类配置"""
    source = os.path.join(core.env.base.home, source_name, "classification")
    if not os.path.isdir(source):
        return

    target = os.path.join(user_path, "classification")
    for name in os.listdir(source):
        filepath = os.path.join(source, name)
        if not os.path.isfile(filepath):
            continue

        shutil.copyfile(filepath, os.path.join(target, name))


def create_user(user_name: str, description: str = "", game_path: str = "",
                picture_path: str = "", classification_from: str = "") -> str:
    """创建用户环境

    user_name: 用户名 (同时作为用户目录名)
    description: 用户描述, 写入 description.txt
    game_path: 游戏启动程序路径, 写入用户配置的 GamePath
    picture_path: 用户头像图片路径
    classification_from: 从该用户复制分类配置

    返回创建的用户目录路径, 参数非法或创建失败时抛出异常
    """
    error = verify_user_name(user_name)
    if error:
        core.log.error(f"创建用户失败: {error}", L.MODULE_USER_MANAGE)
        raise ValueError(error)

    if picture_path and not os.path.isfile(picture_path):
        raise ValueError("头像图片文件不存在")

    if game_path and not os.path.isfile(game_path):
        raise ValueError("游戏启动程序文件不存在")

    core.log.info(f"创建用户 \"{user_name}\"", L.MODULE_USER_MANAGE)
    user_path = os.path.join(core.env.base.home, user_name)

    try:
        os.makedirs(user_path)

        for name in SUB_DIRECTORYS:
            os.makedirs(os.path.join(user_path, name), exist_ok=True)

        configuration = libs.econfiguration.Configuration()
        if game_path:
            configuration.GamePath = game_path.replace("/", "\\")

            from . import xxmi
            importer = xxmi.detect_importer(game_path)
            if importer is not None:
                configuration.XXMIImporter = importer

        configuration._con_asve_as_json(os.path.join(user_path, "configuration"))

        if description.strip():
            with open(os.path.join(user_path, "description.txt"), "w", encoding="utf-8") as fileobject:
                fileobject.write(description)

        if picture_path:
            __set_picture(user_path, picture_path)

        if classification_from:
            __copy_classification(user_path, classification_from)

    except Exception as e:
        core.log.error(f"创建用户 \"{user_name}\" 失败: {e}", L.MODULE_USER_MANAGE)
        shutil.rmtree(user_path, ignore_errors=True)
        raise

    core.log.info(f"用户 \"{user_name}\" 创建完成", L.MODULE_USER_MANAGE)
    return user_path
