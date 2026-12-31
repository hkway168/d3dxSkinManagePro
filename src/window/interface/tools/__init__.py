# -*- coding: utf-8 -*-

import tkinter
import tkinter.font

import ttkbootstrap

import core

from constant import *
from window import dpi
from . import ocd_crop
from . import cache_cleanup
from . import modpack
from . import index_check
from . import loadouts
from . import key_conflict
from . import lib_check
from . import mod_search

TEXT = """
截图工具

透明窗口即为截取框, 双击标题栏截取并复制到剪贴板
拖动边缘可调整大小, 右键标题栏可设置分辨率、呼出快捷键、保存到桌面
全程只需鼠标, 游戏中按住 Alt 呼出鼠标即可操作
"""

TEXT_CACHE_CLEANUP = """
缓存清理工具

卸载 Mod 时解压缓存会被保留以加快再次加载
但这些缓存不会因为 Mod 的删除而删除
可以通过此工具扫描并清理这些无用的缓存文件
以及操作中断时残留的临时文件, 释放硬盘空间
"""

TEXT_MODPACK = """
Mod 批量导出 / 导入

按 分类 / 对象 目录结构批量导出 Mod 原始文件, 使用 Mod 名称命名
不解压缓存, 可选包含预览图与缩略图
导出包可在其他电脑上完整导入到用户环境
"""

TEXT_TAGS_EDIT = """
可选标签编辑工具

你可以在此编辑 Mod 标签的可选内容和顺序
使用空格和换行来分隔多个标签
已出现过的标签会被追加到可选内容中
在 Mod 信息窗口点击 "+" 即可选择
"""

TEXT_GIML = """
GIML 原神启动引导

GIML 是第三方原神启动器, 用于缓解模组导致的报错与断线问题, 仅支持原神 (GIMI 模式)
加载器仍由 XXMI Launcher 下载与维护, 本工具检查环境并引导完成 GIML 配置
配置完成后以管理员权限启动 GIML 并自动进入游戏
"""

TEXT_INDEX_CHECK = """
索引检查与修复

检查 Mod 索引与原始文件是否一致
隔离损坏的索引、移除缺少原始文件的条目、恢复无索引的原始文件
修改索引前会先备份, 不会删除任何 Mod 原始文件
"""

TEXT_MOD_SEARCH = """
全局搜索

跨分类、跨对象搜索本地全部 Mod, 支持按名称 / 作者 / 标签 / 对象 / 分类限定字段
可组合过滤 只看已加载 / 只看有缓存 / 只看置顶, 结果可定位或直接加载
主界面按 Ctrl+F 也可打开
"""

TEXT_LOADOUTS = """
组合预设

把当前已加载的全部 Mod 保存为命名预设, 之后一键切换整套搭配
应用时缺失的 Mod 会被跳过, 也可在分类右键菜单中快速保存与应用
"""

TEXT_KEY_CONFLICT = """
快捷键冲突检测

扫描已加载 Mod 的切换键 (key / back), 找出同一次按键会同时触发的绑定
冲突的 Mod 在选择列表中显示 ⚠, 可定位、改键或卸载其中一个
"""

TEXT_LIB_CHECK = """
库依赖检查

扫描工作目录中的 RabbitFx、ORFix、SlotFix 等库与 Mod 的命名空间引用
列出缺失的库与重复安装的库, 只做本地扫描, 不联网
"""

TAGS_EDIT_TIPS = "空格分隔标签, 换行分行; 每一行在标签选择器中显示为一行。\n末尾自动追加的是 Mod 中已出现过的标签, 保存后会一并记录为可选标签。"


def parse_card_text(text: str) -> tuple[str, str]:
    """拆分卡片文本为标题与描述 (第一行非空文本为标题, 其余为描述)"""
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    if not lines: return "", ""
    return lines[0], "\n".join(lines[1:])


def muted_foreground(ratio: float = 0.72) -> str:
    """按当前主题生成比正文略淡的文字颜色 (前景色向背景色混合)"""
    try:
        colors = ttkbootstrap.Style().colors
        fg, bg = colors.fg.lstrip("#"), colors.bg.lstrip("#")
        mix = [round(int(fg[i:i + 2], 16) * ratio + int(bg[i:i + 2], 16) * (1 - ratio)) for i in (0, 2, 4)]
        return "#%02x%02x%02x" % tuple(mix)

    except Exception:
        return "gray"


class ToolCard (tkinter.Frame):
    """可点击的工具卡片: 描边 + 标题与描述左对齐, 悬停时边框高亮"""
    def __init__(self, master, title: str, description: str, command):
        super().__init__(master, bd=0, highlightthickness=1, cursor="hand2")
        self._command = command
        self._hover = False
        self.title_font = self._make_title_font()
        self.padx, self.pady = dpi.scale(14), dpi.scale(10)

        self.label_title = tkinter.Label(self, text=title, anchor="w", justify="left",
                                         font=self.title_font, cursor="hand2")
        self.label_title.pack(side="top", fill="x", padx=self.padx, pady=(self.pady, 0))

        self.label_description = tkinter.Label(self, text=description, anchor="w", justify="left",
                                               cursor="hand2", wraplength=dpi.scale(300))
        self.label_description.pack(side="top", fill="x", padx=self.padx, pady=(dpi.scale(4), self.pady))

        for widget in (self, self.label_title, self.label_description):
            widget.bind("<Button-1>", self._on_click)
            widget.bind("<Enter>", self._on_enter)
            widget.bind("<Leave>", self._on_leave)
        self.bind("<Map>", self.refresh_theme)
        self.bind("<Configure>", self._on_configure)

        self.refresh_theme()


    def _make_title_font(self):
        try:
            base = tkinter.font.Font(root=self, name="TkDefaultFont", exists=True)
            font = base.copy()
            font.configure(size=base.actual("size") + 1, weight="bold")
            return font

        except Exception:
            return ("TkDefaultFont", 10, "bold")


    def refresh_theme(self, *_):
        try:
            colors = ttkbootstrap.Style().colors
            background = colors.bg
            border = colors.primary if self._hover else colors.border
            self.configure(background=background, highlightbackground=border, highlightcolor=border)
            self.label_title.configure(background=background, foreground=colors.fg)
            self.label_description.configure(background=background, foreground=muted_foreground())

        except Exception:
            ...


    def _on_configure(self, event):
        # 描述文本按卡片宽度自动换行, 避免窄窗口下文字被截断
        wraplength = max(dpi.scale(120), event.width - self.padx * 2 - 2)
        if int(self.label_description.cget("wraplength")) != wraplength:
            self.label_description.configure(wraplength=wraplength)


    def _on_click(self, *_):
        self._command()


    def _on_enter(self, *_):
        if not self._hover:
            self._hover = True
            self.refresh_theme()


    def _on_leave(self, *_):
        # 鼠标在卡片内部控件之间移动也会触发 Leave, 延迟后再按实际指针位置判断
        self.after_idle(self._check_hover)


    def _check_hover(self):
        if not self.winfo_exists(): return
        x, y = self.winfo_pointerxy()
        inside = (0 <= x - self.winfo_rootx() < self.winfo_width()
                  and 0 <= y - self.winfo_rooty() < self.winfo_height())
        if inside != self._hover:
            self._hover = inside
            self.refresh_theme()


class Tools (object):
    def __init__(self, master, *_):
        self.master = master
        self.install()


    def install(self):
        self.frame = ttkbootstrap.Frame(self.master)
        gap = dpi.scale(10)
        half = gap // 2
        self.frame.pack(side="top", fill="x", padx=max(0, dpi.scale(10) - half), pady=max(0, dpi.scale(10) - half))

        self.card_ocd_crop = ToolCard(self.frame, *parse_card_text(TEXT), command=self.bin_open_ocd_crop)
        self.card_cache_cleanup = ToolCard(self.frame, *parse_card_text(TEXT_CACHE_CLEANUP), command=self.bin_open_cache_cleanup)
        self.card_tags_edit = ToolCard(self.frame, *parse_card_text(TEXT_TAGS_EDIT), command=self.bin_open_tags_edit)
        self.card_modpack = ToolCard(self.frame, *parse_card_text(TEXT_MODPACK), command=self.bin_open_modpack)
        self.card_giml = ToolCard(self.frame, *parse_card_text(TEXT_GIML), command=self.bin_open_giml)
        self.card_index_check = ToolCard(self.frame, *parse_card_text(TEXT_INDEX_CHECK), command=self.bin_open_index_check)
        self.card_mod_search = ToolCard(self.frame, *parse_card_text(TEXT_MOD_SEARCH), command=self.bin_open_mod_search)
        self.card_loadouts = ToolCard(self.frame, *parse_card_text(TEXT_LOADOUTS), command=self.bin_open_loadouts)
        self.card_key_conflict = ToolCard(self.frame, *parse_card_text(TEXT_KEY_CONFLICT), command=self.bin_open_key_conflict)
        self.card_lib_check = ToolCard(self.frame, *parse_card_text(TEXT_LIB_CHECK), command=self.bin_open_lib_check)

        # 每行三列排列, 列宽统一, 同行行高自动一致, 保证各卡片大小一致
        # 所有卡片使用相同的单元格内边距, 避免边缘间距占用卡片自身尺寸导致大小不一
        cards = (self.card_ocd_crop, self.card_cache_cleanup, self.card_tags_edit, self.card_modpack, self.card_giml,
                 self.card_index_check, self.card_mod_search, self.card_loadouts, self.card_key_conflict,
                 self.card_lib_check)
        for index, card in enumerate(cards):
            card.grid(row=index // 3, column=index % 3, sticky="nsew", padx=half, pady=half)

        for column in range(3):
            self.frame.columnconfigure(column, weight=1, uniform="tool")


    def initial(self):
        ocd_crop.start_hotkey()


    def bin_open_ocd_crop(self, *_):
        ocd_crop.summon()


    def bin_open_cache_cleanup(self, *_):
        cache_cleanup.CacheCleanup()


    def bin_open_tags_edit(self, *_):
        from window import dialogs

        tags_manage = core.module.tags_manage
        if not tags_manage.is_ready():
            core.window.messagebox.showerror(title="无法编辑", message="请先登录用户环境")
            return

        result = dialogs.text_edit("可选标签编辑", tags_manage.get_tags_content(), TAGS_EDIT_TIPS, width=600, height=450)
        if result is None: return

        try:
            tags_manage.update_content(result, True)
            core.window.status.set_status("可选标签已保存")

        except Exception as e:
            core.log.error(f"保存可选标签失败 {e.__class__} {e}", L.WINDOW)
            core.window.messagebox.showerror(title="保存失败", message=f"{e.__class__.__name__}: {e}")


    def bin_open_modpack(self, *_):
        if core.userenv.user_name is Ellipsis:
            core.window.messagebox.showerror(title="无法打开", message="请先登录用户环境")
            return

        modpack.open_window()


    def bin_open_index_check(self, *_):
        if core.userenv.user_name is Ellipsis:
            core.window.messagebox.showerror(title="无法打开", message="请先登录用户环境")
            return

        index_check.IndexCheck()


    def bin_open_mod_search(self, *_):
        mod_search.open_window()


    def bin_open_loadouts(self, *_):
        loadouts.open_window()


    def bin_open_key_conflict(self, *_):
        key_conflict.open_window()


    def bin_open_lib_check(self, *_):
        lib_check.open_window()


    def bin_open_giml(self, *_):
        from giml_tool import open_window as open_giml_tool
        open_giml_tool()
