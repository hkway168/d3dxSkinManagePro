# -*- coding: utf-8 -*-

# GIML 原神启动引导: GIML 对接模块
# GIML 为第三方闭源原神启动器 (仅支持 GIMI 模式), 配置 (config/app.dat) 与日志均为加密数据, 无法读取或改写.
# 因此本模块只做引导: 定位目录、读取明文清单、检查运行环境、以管理员权限启动,
# 加载器路径仍需用户在 GIML 的首次配置向导中手动指定.

import os
import json
import ctypes
import subprocess

import win32api

import libs.econfiguration
import core


EXE_NAME = "GIML.exe"
CONFIG_DIR_NAME = "config"
LOG_DIR_NAME = "log"
DATA_DIR_NAME = "data"
DLL_MANIFEST = os.path.join("dll", "manifest.json")
FILES_MANIFEST = "files.manifest"

RELEASES_URL = "https://github.com/CHN-HelloWorld/GIML/releases/latest"

# GIML 仅支持原神 (GIMI 模式)
SUPPORTED_IMPORTER = "GIMI"
SUPPORTED_EXE_NAMES = ("genshinimpact.exe", "yuanshen.exe")

# work 目录中 GIML GIMI 模式所需的加载器内容 (XXMI 部署的 GIMI 目录)
LOADER_DIRECTORYS = ("Core", "Mods", "ShaderFixes")
LOADER_FILES = ("d3dx.ini", "d3d11.dll")


class GimlError (Exception): ...


class configuration (libs.econfiguration.Configuration):
    giml_root: str # GIML.exe 所在目录
    guided: bool # 用户是否已在 GIML 首次配置向导中完成加载器目录设置


__configuration: configuration | None = None


def _file_path() -> str:
    return os.path.join(core.env.base.local, "giml_tool.json")


def load() -> configuration:
    """读取工具自己的配置 (local/giml_tool.json)"""
    global __configuration

    if __configuration is None:
        path = _file_path()
        try: __configuration = configuration(path)
        except Exception: __configuration = configuration()

    return __configuration


def save() -> None:
    if __configuration is None: return
    __configuration._con_asve_as_json(_file_path())


def get_root() -> str | None:
    root = load().giml_root
    if isinstance(root, str) and root and os.path.isdir(root):
        return root
    return None


def set_root(root: str | None) -> None:
    load().giml_root = root
    save()


def is_guided() -> bool:
    return bool(load().guided)


def set_guided(value: bool) -> None:
    load().guided = bool(value)
    save()


# ---------------------------------------------- 定位
def resolve_root(path: str) -> str | None:
    """根据用户选择的目录或文件, 解析出 GIML 根目录 (GIML.exe 所在目录)"""
    if not path: return None
    path = os.path.abspath(path)
    if os.path.isfile(path): path = os.path.dirname(path)

    for candidate in [path, os.path.dirname(path)]:
        if os.path.isfile(os.path.join(candidate, EXE_NAME)):
            return candidate

    return None


def get_exe(root: str | None = None) -> str | None:
    root = root or get_root()
    if root is None: return None

    path = os.path.join(root, EXE_NAME)
    return path if os.path.isfile(path) else None


def is_initialized(root: str | None = None) -> bool:
    """GIML 是否已在当前目录运行过 (生成 config 目录)"""
    root = root or get_root()
    if root is None: return False
    return os.path.isdir(os.path.join(root, CONFIG_DIR_NAME))


def read_dll_versions(root: str | None = None) -> list[str]:
    """读取 dll/manifest.json 中自带的 d3d11.dll 版本列表, 读取失败返回空列表"""
    root = root or get_root()
    if root is None: return []

    path = os.path.join(root, DLL_MANIFEST)
    try:
        with open(path, "r", encoding="utf-8") as fileobject:
            data = json.load(fileobject)

        versions = []
        for item in data.get("files", []):
            version = item.get("version")
            if isinstance(version, str) and version and version not in versions:
                versions.append(version)

        return versions

    except Exception:
        return []


def read_latest_dll_version(root: str | None = None) -> str | None:
    root = root or get_root()
    if root is None: return None

    path = os.path.join(root, DLL_MANIFEST)
    try:
        with open(path, "r", encoding="utf-8") as fileobject:
            data = json.load(fileobject)
        value = data.get("latest_stable")
        return value if isinstance(value, str) and value else None

    except Exception:
        return None


# ---------------------------------------------- 环境检查
def get_filesystem(path: str) -> str | None:
    """获取路径所在卷的文件系统名称 (如 NTFS / exFAT)"""
    try:
        path = os.path.abspath(path)
        drive = os.path.splitdrive(path)[0] + "\\"
        root = ctypes.c_wchar_p(drive)

        volume_name = ctypes.create_unicode_buffer(261)
        fs_name = ctypes.create_unicode_buffer(261)
        serial = ctypes.c_ulong()
        max_length = ctypes.c_ulong()
        flags = ctypes.c_ulong()

        result = ctypes.windll.kernel32.GetVolumeInformationW(
            root, volume_name, 261, ctypes.byref(serial),
            ctypes.byref(max_length), ctypes.byref(flags), fs_name, 261
        )

        return fs_name.value if result else None

    except Exception:
        return None


def check_ntfs(path: str) -> str | None:
    """检查路径是否位于 NTFS 卷, 不符合时返回原因"""
    fs = get_filesystem(path)
    if fs is None: return "无法识别所在磁盘的文件系统"
    if fs.upper() != "NTFS": return f"所在磁盘为 {fs}, GIML 需要 NTFS 文件系统"
    return None


def is_elevated() -> bool:
    try: return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception: return False


def is_running() -> bool:
    try:
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {EXE_NAME}", "/NH", "/FO", "CSV"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW
        )
        # 中文系统下 tasklist 输出为 GBK, 这里只比较 ASCII 映像名, 忽略解码错误
        return EXE_NAME.lower() in result.stdout.decode("mbcs", "ignore").lower()

    except Exception:
        return False


# ---------------------------------------------- 用户判断
def user_environment(user_name: str) -> dict:
    """读取指定用户的工作目录与游戏信息 (未登录用户同样可用, 不创建任何目录)"""
    result = {"work": None, "game_path": None, "importer": None}
    if not user_name: return result

    user_path = os.path.join(core.env.base.home, user_name)
    if not os.path.isdir(user_path): return result

    work = os.path.join(user_path, "work")
    if os.path.isdir(work): result["work"] = os.path.abspath(work)

    try:
        config = libs.econfiguration.Configuration(os.path.join(user_path, "configuration"))
        game_path = config.GamePath
        importer = config.XXMIImporter

        if isinstance(game_path, str) and game_path: result["game_path"] = game_path
        if isinstance(importer, str) and importer: result["importer"] = importer

    except Exception:
        ...

    if result["importer"] is None and result["game_path"]:
        from . import xxmi
        result["importer"] = xxmi.detect_importer(result["game_path"])

    return result


def check_user(game_path: str | None, importer: str | None) -> tuple[bool, str]:
    """
    判断用户是否符合 GIML 使用条件 (GIML 仅支持原神)
        返回 (是否符合, 说明)
    """
    if not game_path:
        return False, "当前用户未设置游戏路径\n请在环境设置中选择游戏主程序"

    name = os.path.basename(game_path).lower()
    if name not in SUPPORTED_EXE_NAMES:
        return False, f"当前用户的游戏为「{os.path.basename(game_path)}」\nGIML 仅支持原神 (GenshinImpact.exe / YuanShen.exe)"

    if importer and importer != SUPPORTED_IMPORTER:
        return False, f"当前用户的模组导入器为 {importer}\nGIML 仅支持原神 (GIMI)"

    return True, ""


def loader_status(work: str) -> tuple[bool, list[str]]:
    """检查 work 目录是否符合 GIML GIMI 模式的加载器目录, 返回 (是否齐全, 缺失项)"""
    missing = [name for name in LOADER_DIRECTORYS if not os.path.isdir(os.path.join(work, name))]
    missing += [name for name in LOADER_FILES if not os.path.isfile(os.path.join(work, name))]
    return not missing, missing


def has_run_trace(work: str) -> bool:
    """work 目录中是否留有 GIML 的运行痕迹 (其运行时数据位于启动器目录, 此处仅作提示)"""
    for name in ("d3dx_user.ini", "ShaderCache"):
        if os.path.exists(os.path.join(work, name)):
            return True
    return False


# ---------------------------------------------- 启动
def _shell_execute(verb: str, path: str, parameters: str | None = None, cwd: str | None = None):
    try:
        win32api.ShellExecute(None, verb, path, parameters, cwd or os.path.dirname(path), 1)

    except Exception as e:
        raise GimlError(f"{e.__class__.__name__}: {e}")


def launch(auto: bool = True, root: str | None = None) -> None:
    """
    以管理员权限启动 GIML
        auto=True 时附加 --auto-launch, 由 GIML 按已保存的配置直接启动游戏
        提权需要用户在 UAC 对话框中确认
    """
    exe = get_exe(root)
    if exe is None:
        raise GimlError("未找到 GIML.exe\n请检查 GIML 目录设置")

    _shell_execute("runas", exe, "--auto-launch" if auto else None)


def open_releases() -> None:
    """在浏览器中打开 GIML 的 Releases 页面"""
    _shell_execute("open", RELEASES_URL)


def open_directory(path: str) -> None:
    path = os.path.abspath(path)
    _shell_execute("open", path, None, path)
