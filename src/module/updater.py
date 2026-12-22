# -*- coding: utf-8 -*-
"""检查更新

仅在用户手动点击「检查更新」时访问 GitHub Releases, 查询最新的正式版本 (不含草稿与预发布版本)。
只负责查询与比较版本号, 不会下载或安装任何文件。
"""

# std
import re
import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass

# local
import core
from constant import L


TIMEOUT = 10  # 秒

_VERSION_PATTERN = re.compile(r"^[vV]?\s*(\d+(?:\.\d+)*)")


class UpdateError (Exception):
    """检查更新失败, 异常信息可直接展示给用户"""


@dataclass
class ReleaseInfo (object):
    tag: str           # 标签名, 如 v1.3.2
    version: str       # 去掉前缀后的版本号, 如 1.3.2
    name: str          # 发布标题
    body: str          # 更新说明 (Markdown 原文)
    url: str           # 发布页面地址
    published_at: str  # 发布时间 (YYYY-MM-DD)


def api_latest_url() -> str:
    return f"https://api.github.com/repos/{core.env.UPDATE_REPOSITORY}/releases/latest"


def releases_page_url() -> str:
    return f"https://github.com/{core.env.UPDATE_REPOSITORY}/releases"


def parse_version(text: str) -> tuple[int, ...] | None:
    """解析版本号, 允许 v 前缀与后缀 (如 v1.3.2-fix), 无法解析时返回 None"""
    if not isinstance(text, str): return None
    match = _VERSION_PATTERN.match(text.strip())
    if match is None: return None
    return tuple(int(x) for x in match.group(1).split("."))


def is_newer(latest: str, current: str) -> bool:
    """latest 是否比 current 新; 任一版本号无法解析时返回 False"""
    a, b = parse_version(latest), parse_version(current)
    if a is None or b is None: return False

    length = max(len(a), len(b))
    a += (0,) * (length - len(a))
    b += (0,) * (length - len(b))
    return a > b


def fetch_latest() -> ReleaseInfo:
    """查询最新正式版本, 失败时抛出 UpdateError"""
    request = urllib.request.Request(api_latest_url(), headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{core.env.PROJECT}/{core.env.VERSION}",
    })

    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))

    except urllib.error.HTTPError as e:
        core.log.warn(f"检查更新请求失败 HTTP {e.code}: {e.reason}", L.MODULE_UPDATER)
        if e.code == 404: raise UpdateError("暂未找到已发布的正式版本") from e
        if e.code in (403, 429): raise UpdateError("请求过于频繁，已被 GitHub 暂时限制，请稍后再试") from e
        raise UpdateError(f"GitHub 返回错误 HTTP {e.code}") from e

    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
        reason = getattr(e, "reason", e)
        core.log.warn(f"检查更新连接失败 {e.__class__.__name__}: {reason}", L.MODULE_UPDATER)
        raise UpdateError(f"无法连接到 GitHub，请检查网络或代理设置\n{reason}") from e

    except ValueError as e:
        core.log.warn(f"检查更新数据解析失败 {e.__class__.__name__}: {e}", L.MODULE_UPDATER)
        raise UpdateError("GitHub 返回的数据无法解析") from e

    tag = data.get("tag_name") if isinstance(data, dict) else None
    version = parse_version(tag)
    if version is None:
        core.log.warn(f"检查更新无法解析版本号 {tag!r}", L.MODULE_UPDATER)
        raise UpdateError(f"无法识别最新版本号：{tag}")

    published_at = data.get("published_at") or ""
    return ReleaseInfo(
        tag = tag,
        version = ".".join(str(x) for x in version),
        name = data.get("name") or tag,
        body = (data.get("body") or "").replace("\r\n", "\n").strip(),
        url = data.get("html_url") or releases_page_url(),
        published_at = published_at[:10],
    )


__all__ = [
    "UpdateError",
    "ReleaseInfo",
    "releases_page_url",
    "parse_version",
    "is_newer",
    "fetch_latest",
]
