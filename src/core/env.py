# -*- coding: utf-8 -*-

# std
import os
from os.path import join as __

# self
import libs.econfiguration
from .exceptions import *
from .structure import *


PROJECT = "d3dxSkinManagePro"

VERSION = "1.3.0"

CODE_NAME = "kamisa"


class __base (Directory):
    cwd = os.getcwd()
    home = "home"
    resources = "resources"
    local = "local"

base = __base()



class directory (Directory):
    class __resources (Directory):
        mods = __(base.resources, "mods")
        preview = __(base.resources, "preview")
        thumbnail = __(base.resources, "thumbnail")
        cache = __(base.resources, "cache")
        backup = __(base.resources, "backup")


    class __local (Directory):
        t7zip = __(base.local, "7zip")

    resources = __resources()
    local = __local()



class file (static):
    class local (static):
        t7z = __(base.local, "7zip", "7z.exe")
        iconbitmap = __(base.local, "iconbitmap.ico")
        configuration = __(base.local, "configuration")
        screenshot_tool = __(base.local, "screenshot_tool.json")


class configuration(libs.econfiguration.Configuration):
    log_level: int | str # 日志等级
    annotation_level: int # 描述提示词等级
    style_theme: str # 原版主题风格 (仅用于迁移, 本程序使用 pro_style_theme)
    pro_style_theme: str # 主题风格
    xxmi_launcher_root: str # XXMI Launcher 根目录 (配置文件所在目录)
    show_empty_objects: bool # 对象列表是否显示没有本地 Mod 的对象
    pro_object_multi_class: bool # 是否允许一个对象同时属于多个分类 (与原版一致, 默认开启)
    close_to_tray: bool # 关闭窗口时隐藏到系统托盘 (默认关闭)
    view_explorer_path: str # 打开文件 / 目录所使用的文件管理器
    view_file_rule: str # 打开文件时的参数规则
    view_directory_rule: str # 打开目录时的参数规则
    thumbnail_approximate_algorithm: str # 原版头像匹配算法 (仅用于迁移, 本程序使用 pro_thumbnail_approximate_algorithm)
    pro_thumbnail_approximate_algorithm: str # 头像名称匹配算法 (K.APPROXIMATE)
    fixtool_python: str # 运行 fixtool 修复脚本的 Python 解释器路径


try:
    configuration = libs.econfiguration.Configuration(file.local.configuration)

except Exception:
    configuration = libs.econfiguration.Configuration()


__all__ = [
    "PROJECT",
    "VERSION",
    "CODE_NAME",
    "base",
    "directory",
    "file",
    "configuration"
]
