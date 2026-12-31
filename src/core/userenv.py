# -*- coding: utf-8 -*-

# std
import os
from os.path import join as __

# n
import libs.econfiguration
from . import env
from .exceptions import *
from .structure import *
import core

# libs
from constant import *

user_name: str = ...
class configuration(libs.econfiguration.Configuration):
    GamePath: str
    XXMIImporter: str # XXMI Launcher 使用的模组导入器 (GIMI / SRMI / ZZMI ...)
    show_empty_objects: bool # 对象列表是否显示没有本地 Mod 的对象 (默认关闭)
    pro_object_multi_class: bool # 是否允许一个对象同时属于多个分类 (与原版一致, 默认开启)
    pro_unload_delete_cache: bool # 卸载 Mod 时是否自动删除该用户的解压缓存 (默认关闭)


class __directory (Directory):
    mods_index: str = ...
    classification: str = ...
    work: str = ...
    work_mods: str = ...


class file (static):
    configuration: str = ...
    classification_order: str = ...
    choices_sort: str = ...
    loadouts: str = ...
    # 当前用户的缩略图目录 resources/thumbnail/<用户名>
    # 放在 file 中而非 directory 中, 避免访问时自动创建空目录
    thumbnail: str = ...
    # 旧的用户级缩略图目录 home/<用户名>/thumbnail, 不再读取, 登录时将其中的图片移动到 thumbnail
    legacy_thumbnail: str = ...


directory = __directory()


def login(__username: str):
    core.log.info("登录用户环境...", L.CORE_USERENV)
    global user_name
    global configuration

    if user_name is not Ellipsis:
        core.log.error("用户已登录", L.CORE_USERENV)
        raise UserLoggedIn("用户已登录")

    if not os.path.isdir(__(env.base.home, __username)):
        core.log.error(f"登录用户名 \"{__username}\" 不存在", L.CORE_USERENV)
        raise UserDoesNotExist(f"登录用户名 \"{__username}\" 不存在")

    user_name = __username
    directory.mods_index = __(env.base.home, __username, "modsIndex")
    directory.classification = __(env.base.home, __username, "classification")
    directory.work = __(env.base.home, __username, "work")
    directory.work_mods = __(directory.work, "Mods")

    file.configuration = __(env.base.home, __username, "configuration")
    file.classification_order = __(env.base.home, __username, "classification_order.json")
    file.choices_sort = __(env.base.home, __username, "choices_sort.json")
    file.loadouts = __(env.base.home, __username, "loadouts.json")
    file.thumbnail = __(env.directory.resources.thumbnail, __username)
    file.legacy_thumbnail = __(env.base.home, __username, "thumbnail")

    try: configuration = libs.econfiguration.Configuration(file.configuration)
    except Exception: configuration = libs.econfiguration.Configuration()

    try: core.amend.userenv_config_amend()
    except Exception as e: core.log.error(f"用户配置数据修正错误 {e.__class__.__name__}: {e}", L.CORE_USERENV)


def set_configuration_value(name: str, value) -> bool:
    """修改当前用户配置中的一项并立即写入配置文件, 未登录或写入失败时恢复原值并返回 False"""
    if user_name is Ellipsis:
        return False

    old = configuration[name]
    try:
        configuration[name] = value
        configuration._con_asve_as_json(file.configuration)
        return True

    except Exception as e:
        try: configuration[name] = old
        except Exception: ...
        core.log.error(f"保存用户配置失败 {name} {e.__class__}: {e}", L.CORE_USERENV)
        return False


def logout():
    core.log.info("注销用户环境...", L.CORE_USERENV)
    global user_name
    global configuration

    user_name = ...
    configuration = ...

    directory.mods_index = ...
    directory.classification = ...
    directory.work = ...
    directory.work_mods = ...

    file.configuration = ...
    file.classification_order = ...
    file.choices_sort = ...
    file.loadouts = ...
    file.thumbnail = ...
    file.legacy_thumbnail = ...
