# -*- coding: utf-8 -*-

import ttkbootstrap

import core
from constant import *

from .. import dpi

CMD_UNLOAD = "--X--"
UNCLASSIFIED = "未分类"

# 选择列表的状态着色标签
TAG_LOADED = "--state-loaded--"
TAG_CACHED = "--state-cached--"

# 状态配色 (绿色 = 正在使用, 黄色 = 已解压缓存)
# 深色与浅色主题分别取值, 以保证在两种背景下都有足够对比度
COLOR_STATE_DARK = {TAG_LOADED: "#4ade80", TAG_CACHED: "#fbbf24"}
COLOR_STATE_LIGHT = {TAG_LOADED: "#15803d", TAG_CACHED: "#a16207"}

# 滚动条滑块的边距 (96 DPI 像素)
SCROLLBAR_PADX = (2, 5)


class ModsManage(object):
    def install(self, *args, **kwds):
        S = dpi.scale
        titles = (("#0", "对象", S(125)), ("enabled", "启用 Mod", S(135)))

        self.FC_WIDTH = S(200)
        self._preview_resize_job = None
        self._pending_select_sha = None
        self._pending_select_class = None
        self._applying_select = False

        self.value_entry_search = ttkbootstrap.StringVar()

        # 各管理区域使用固定宽度 (按 DPI 换算), 剩余空间全部留给预览区
        self.frame_body = ttkbootstrap.Frame(self.master)
        self.frame_body.pack(side="top", fill="both", expand=True, padx=S(10), pady=S(10))

        # 三列的基准宽度与最小宽度 (96 DPI 像素):
        # 窗口变窄或高缩放比例下可用宽度不足时按比例压缩三列, 优先保证预览区不小于 420
        self._column_bases = [S(220), S(280), S(340)]
        self._column_mins = [S(150), S(190), S(230)]
        self._preview_min_width = S(420)
        self._column_widths = list(self._column_bases)
        self._column_frame_width = 0

        self.frame_classification = ttkbootstrap.Frame(self.frame_body, width=self._column_widths[0])
        self.frame_objects = ttkbootstrap.Frame(self.frame_body, width=self._column_widths[1])
        self.frame_choice = ttkbootstrap.Frame(self.frame_body, width=self._column_widths[2])
        self.frame_preview = ttkbootstrap.Frame(self.frame_body)

        self._column_frames = (self.frame_classification, self.frame_objects, self.frame_choice)
        for frame in self._column_frames:
            frame.pack_propagate(False)
            frame.pack(side="left", fill="y")

        self.frame_preview.pack(side="left", fill="both", expand=True)
        self.frame_body.bind("<Configure>", self._on_body_configure)

        self.treeview_classification = ttkbootstrap.Treeview(self.frame_classification, show="tree headings", selectmode="extended")
        self.treeview_objects = ttkbootstrap.Treeview(self.frame_objects, show="tree headings", selectmode="extended", columns=("enabled",))
        self.treeview_choices = ttkbootstrap.Treeview(self.frame_choice, selectmode="extended", show="tree headings")

        self.scrollbar_classification = ttkbootstrap.Scrollbar(self.frame_classification, command=self.treeview_classification.yview)
        self.scrollbar_objects = ttkbootstrap.Scrollbar(self.frame_objects, command=self.treeview_objects.yview)
        self.scrollbar_choices = ttkbootstrap.Scrollbar(self.frame_choice, command=self.treeview_choices.yview)

        self._scrollbars = (
            (self.treeview_classification, self.scrollbar_classification),
            (self.treeview_objects, self.scrollbar_objects),
            (self.treeview_choices, self.scrollbar_choices),
        )
        self._scrollbar_visible = {}

        self.entry_search = ttkbootstrap.Entry(self.frame_choice, textvariable=self.value_entry_search)

        # self.label_explain = ttkbootstrap.Label(self.master, anchor="center", text="无附加描述")
        self.label_SHA = ttkbootstrap.Label(self.frame_preview, anchor="center", text="SHA")
        self.label_preview = ttkbootstrap.Label(self.frame_preview, anchor="center", text="无预览图", cursor="plus")

        for tree, scrollbar in self._scrollbars:
            tree.configure(yscrollcommand=self._make_yscrollcommand(scrollbar))
            # 视口尺寸变化不会触发 yscrollcommand, 需单独重新判断是否需要滚动条
            tree.bind("<Configure>", lambda *_, t=tree: self._sync_scrollbar(t), add="+")

        self.treeview_classification.column("#0", width=S(200), minwidth=S(60), stretch=True, anchor="w")
        self.treeview_choices.column("#0", width=S(300), minwidth=S(60), stretch=True, anchor="w")
        self.treeview_classification.heading("#0", text="分类")
        self.treeview_choices.heading("#0", text="选择")

        for tree, text, width in titles:
            self.treeview_objects.column(tree, width=width, minwidth=S(60), stretch=True, anchor="w")
            self.treeview_objects.heading(tree, text=text)


        # 滚动条由 _sync_scrollbar 按需显示, 不在这里固定 pack
        self.treeview_classification.pack(side="left", fill="both", expand=True)
        self.treeview_objects.pack(side="left", fill="both", expand=True)
        self.entry_search.pack(side="bottom", fill="x", padx=(0, S(5)), pady=(S(5), 0))
        self.treeview_choices.pack(side="left", fill="both", expand=True)
        self.label_SHA.pack(side="bottom", fill="x", padx=(S(5), 0), pady=(S(10), S(5)))
        self.label_preview.pack(side="top", fill="both", padx=(S(5), 0), expand=1)
        self.label_preview.bind("<Configure>", self.bin_preview_configure)
        # self.label_explain.pack(side="bottom", fill="x", padx=(0, 10), pady=(5, 10))
        # self.Button_refresh.pack(side="top", fill="x", padx=(0, 10), pady=(0, 10))


        self.treeview_classification.bind("<<TreeviewSelect>>", lambda *_: core.construct.event.set_event(E.WINDOW_MODS_MANAGE_TS_CLASS))
        self.treeview_objects.bind("<<TreeviewSelect>>", lambda *_: core.construct.event.set_event(E.WINDOW_MODS_MANAGE_TS_OBJECT))
        self.treeview_choices.bind("<<TreeviewSelect>>", lambda *_: core.construct.event.set_event(E.WINDOW_MODS_MANAGE_TS_CHOICE))

        self.treeview_choices.bind("<Double-1>", self.bin_load_mod)
        # self.entry_search.bind("<Return>", self.update_choices_list)
        self.value_entry_search.trace("w", self.update_choices_list)

        # self.treeview_choices.bind("<Motion>", self.bin_treeview_choices_motion)
        self.treeview_choices.bind("<Motion>", self.bin_treeview_choices_motion)
        self.treeview_choices.bind("<Leave>", self.bin_treeview_choices_leave)

        # self.label_preview.bind("<Motion>", lambda *_: core.window.annotation_toplevel.update_position())
        # self.label_preview.bind("<Enter>", lambda *_: self.bin_update_explain())
        # self.label_preview.bind("<Leave>", lambda *_: core.window.annotation_toplevel.withdraw())

        # self.label_explain.bind("<Double-Button-3>",  lambda *_: self.refresh_classification())
        # self.label_explain.bind("<Button-1>",  lambda *_: core.module.mods_manage.refresh())


    def _make_yscrollcommand(self, scrollbar):
        def yscrollcommand(first, last):
            scrollbar.set(first, last)
            try: self._sync_scrollbar(scrollbar)
            except Exception: ...
        return yscrollcommand


    def _sync_scrollbar(self, target):
        """内容不足一屏时隐藏滚动条, 需要滚动时才显示

        target 可以是 Treeview 或它对应的 Scrollbar
        """
        tree, scrollbar = target, None
        for t, s in self._scrollbars:
            if target is t or target is s:
                tree, scrollbar = t, s
                break
        if scrollbar is None: return

        try:
            if not tree.winfo_exists() or not scrollbar.winfo_exists(): return
            # 滑块占满整条轨道 (且存在内容) 时不需要滚动条;
            # 不能用 first == 0.0 and last == 1.0 判断: 视口比内容还矮时 Tk 会返回 (0.0, 0.0), 此时仍需要滚动
            first, last = tree.yview()
            # 有内容且滑块未占满整条轨道 -> 需要滚动条; 空列表直接隐藏
            visible = bool(tree.get_children() and (last - first) < 1.0)
        except Exception:
            return

        if self._scrollbar_visible.get(scrollbar, False) == visible: return
        self._scrollbar_visible[scrollbar] = visible

        if visible:
            scrollbar.pack(side="right", fill="y", padx=(dpi.scale(SCROLLBAR_PADX[0]), dpi.scale(SCROLLBAR_PADX[1])), before=tree)
        else:
            scrollbar.pack_forget()


    def _on_body_configure(self, event):
        """主体区域宽度变化时重新分配三列宽度, 保证预览区不被挤没"""
        if event.width == self._column_frame_width: return
        self._column_frame_width = event.width

        widths = dpi.fit_columns(event.width, self._column_bases, self._column_mins, self._preview_min_width)
        if widths == self._column_widths: return
        self._column_widths = widths

        for frame, width in zip(self._column_frames, widths):
            frame.configure(width=width)


    def initial(self):
        _alt_set = core.window.annotation_toplevel.register

        _alt_set(self.treeview_classification, T.ANNOTATION_MANAGE_CLASSIFICATION)
        _alt_set(self.treeview_objects, T.ANNOTATION_MANAGE_OBJECTS)
        # _alt_set(interface.mods_manage.treeview_choices, T.ANNOTATION_MANAGE_CHOICES)
        _alt_set(self.entry_search, T.ANNOTATION_MANAGE_SEARCH, 1)

        # Ctrl+F 打开全局搜索 (跨分类 / 对象), 并带入当前搜索框的内容
        for sequence in ("<Control-f>", "<Control-F>"):
            core.window.mainwindow.bind(sequence, self.bin_open_global_search, add="+")

        # 此时主题已经应用完成, 可以取到主题明暗类型
        self.apply_choices_tag_style()


    def __init__(self, master):
        self.master = master
        self.install(master)


    def sbin_clear_treeview_classification(self):
        self.treeview_classification.delete(*self.treeview_classification.get_children())


    def sbin_clear_treeview_objects(self):
        self.treeview_objects.delete(*self.treeview_objects.get_children())


    def sbin_clear_treeview_choices(self):
        self.treeview_choices.delete(*self.treeview_choices.get_children())


    def apply_choices_tag_style(self):
        """应用选择列表的状态配色, 跟随当前主题明暗 (切换主题后需要重新调用)"""
        try: theme_type = core.window.style.theme.mode
        except Exception: theme_type = "dark"

        table = COLOR_STATE_LIGHT if theme_type == "light" else COLOR_STATE_DARK

        try:
            for tag, color in table.items():
                self.treeview_choices.tag_configure(tag, foreground=color)

        except Exception:
            core.log.warn("选择列表状态配色应用失败", L.WINDOS_MODS_MANAGE)


    def sbin_get_choices_state_tag(self, SHA: str) -> str | None:
        """获取 Mod 的状态标签

        正在使用 (已加载且启用) -> TAG_LOADED
        仅存在解压缓存 (已卸载但未清理) -> TAG_CACHED
        """
        if core.module.mods_manage.is_loaded_sha(SHA): return TAG_LOADED
        if core.module.mods_manage.is_cached_sha(SHA): return TAG_CACHED
        return None


    def sbin_update_preview(self, SHA: str | None = ...) -> None:
        core.log.debug(f"更新预览图 {SHA}", L.WINDOS_MODS_MANAGE)

        if SHA is Ellipsis:
            SHA = self.sbin_get_select_choices()
            SHA = Ellipsis if SHA is None else SHA

        if SHA is Ellipsis:
            object_ = self.sbin_get_select_objects()
            SHA = core.module.mods_manage.get_load_object_sha(object_)

        if SHA is None:
            self.label_preview.config(image="")
            self.label_preview.config(text="无预览图")
            self.label_SHA.config(text="SHA")
            # self.label_explain.config(text="无附加描述")
            return

        width = self.label_preview.winfo_width()
        height = self.label_preview.winfo_height()
        self.__image = core.module.image.get_preview_image(SHA, width, height)

        if self.__image is None:
            self.label_preview.config(image="")
            self.label_preview.config(text="无预览图")

        else:
            self.label_preview.config(image=self.__image)

        self.label_SHA.config(text=SHA)
        # item = core.module.mods_index.get_item(SHA)
        # if isinstance(item, dict): text = item.get("explain", "")
        # else: text = "无附加描述"
        # self.label_explain.config(text=text if text else "无附加描述")


    def bin_preview_configure(self, *_):
        """预览区域尺寸变化 (拖动分隔条 / 缩放窗口) 后按新尺寸重新生成预览图"""
        if self._preview_resize_job is not None:
            try: self.label_preview.after_cancel(self._preview_resize_job)
            except Exception: ...

        self._preview_resize_job = self.label_preview.after(150, self._refresh_preview_size)


    def _refresh_preview_size(self):
        self._preview_resize_job = None
        SHA = str(self.label_SHA["text"])
        if not SHA or SHA == "SHA": return

        try: self.sbin_update_preview(SHA)
        except Exception: ...


    def bin_treeview_choices_motion(self, event):
        core.window.annotation_toplevel.update_position()
        iid = self.treeview_choices.identify("item", event.x, event.y)
        if iid == "":
            core.window.annotation_toplevel.withdraw()
            core.window.annotation_toplevel.deiconify_content(T.ANNOTATION_MANAGE_CHOICES, 3)
            return

        if iid == CMD_UNLOAD:
            core.window.annotation_toplevel.deiconify_content("卸载", 1)
            return

        item = core.module.mods_index.get_item(iid)
        if isinstance(item, dict):
            text = ""

            name = item.get(K.INDEX.NAME)
            author = item.get(K.INDEX.AUTHOR, "<未知>")
            author = "<未知>" if author == "" else author
            atags = " ".join(item.get(K.INDEX.TAGS, []))
            explath = item.get(K.INDEX.EXPLAIN, "<无附加描述>")
            explath = "<无附加描述>" if explath == "" else explath

            text += f"名称：{name}\n"
            text += f"作者：{author}\n\n{explath}"
            if atags: text += f"\n\n{atags}"

            # 合并 Mod 追加显示切换键 (仅有解压缓存的 Mod)
            try:
                from additional import modify_key_swap
                text += modify_key_swap.get_hover_text(iid)
            except Exception: ...

            # 与其他已加载 Mod 的快捷键冲突
            try:
                from additional import key_conflict
                text += key_conflict.hover_text(iid)
            except Exception: ...

            core.window.annotation_toplevel.deiconify_content(text, 1)


    def bin_treeview_choices_leave(self, *_):
        core.window.annotation_toplevel.withdraw()

        # 离开列表后清空切换键缓存, 下次悬浮时重新读取 ini (文件可能已被修改)
        try:
            from additional import modify_key_swap
            modify_key_swap.clear_hover_cache()
        except Exception: ...


    def bin_update_explain(self):
        SHA = self.label_SHA["text"]
        item = core.module.mods_index.get_item(SHA)
        if isinstance(item, dict):
            text = ""

            name = item.get(K.INDEX.NAME)
            author = item.get(K.INDEX.AUTHOR, "<未知>")
            author = "<未知>" if author == "" else author
            atags = " ".join(item.get(K.INDEX.TAGS, []))
            explath = item.get(K.INDEX.EXPLAIN, "<无附加描述>")
            explath = "<无附加描述>" if explath == "" else explath

            text += f"名称：{name}\n"
            text += f"作者：{author}\n\n{explath}"
            if atags: text += f"\n\n{atags}"

            core.window.annotation_toplevel.deiconify_content(text, 1)

        else:
            # text = "无附加描述"
            ...
        # self.label_explain.config(text=text if text else "无附加描述")


    def update_classification_list(self):
        core.log.debug("更新分类列表", L.WINDOS_MODS_MANAGE)

        tree = self.treeview_classification
        class_list = core.module.mods_manage.get_class_list()
        exist_class_list = tree.get_children()

        # 剔除已经不存在的分类
        nonexistent = set(exist_class_list) - set(class_list)
        tree.delete(*nonexistent)

        for index, class_ in enumerate(class_list):
            amount = len(core.module.mods_manage.get_object_list(class_))

            if class_ in exist_class_list:
                tree.item(
                    class_,
                    text=f"{class_}\n[{amount}]",
                    image=core.window.treeview_thumbnail.get(class_)
                )
                tree.move(class_, "", index)

            else:
                tree.insert(
                    "", index, class_,
                    text=f"{class_}\n[{amount}]",
                    tags=(class_, ),
                    image=core.window.treeview_thumbnail.get(class_)
                )

        self._apply_pending_select_class()
        self._apply_pending_select()


    def update_objects_list(self, *agrs):
        core.log.debug("更新对象列表", L.WINDOS_MODS_MANAGE)

        class_ = self.sbin_get_select_classification()
        if class_ is None: return

        object_list = core.module.mods_manage.get_object_list(class_)
        exist_object_list = self.treeview_objects.get_children()

        # 剔除已经不存在的对象
        nonexistent = set(exist_object_list) - set(object_list)
        self.treeview_objects.delete(*nonexistent)

        for index, object_name in enumerate(object_list):
            local_ = len(core.module.mods_manage.get_object_sha_list(object_name))
            all_ = len(core.module.mods_index.get_object_sha_list(object_name))

            SHA = core.module.mods_manage.get_load_object_sha(object_name)

            if SHA is None:
                value = ()

            else:
                data = core.module.mods_index.get_item(SHA)
                n = data["name"]
                g = data["grading"]
                a = data.get(K.INDEX.AUTHOR, "-")
                a = "-" if not a else a
                atags = " ".join(data.get("tags", []))
                value = (f"[{g}] {n}\n{a} {atags}",)

            if object_name in exist_object_list:
                self.treeview_objects.item(
                    object_name,
                    text=f"{object_name}\n[{local_}/{all_}]",
                    values=value,
                    tags=(object_name, ),
                    image=core.window.treeview_thumbnail.get(object_name)
                )
                self.treeview_objects.move(object_name, "", index)

            else:
                self.treeview_objects.insert(
                    "", index, object_name,
                    text=f"{object_name}\n[{local_}/{all_}]",
                    values=value,
                    tags=(object_name, ),
                    image=core.window.treeview_thumbnail.get(object_name)
                )


    def update_choices_list(self, *args):
        core.log.debug("更新选择列表", L.WINDOS_MODS_MANAGE)

        object_ = self.sbin_get_select_objects()
        if object_ is None:
            self.sbin_clear_treeview_choices()
            return

        all_mods_list = core.module.mods_manage.get_object_sha_list(object_)
        exist_mods_list = self.treeview_choices.get_children()
        search = self.value_entry_search.get()

        to_list = []
        to_data = {}

        for SHA in all_mods_list:
            item = core.module.mods_index.get_item(SHA)
            if not core.module.extension.item_dict_conform(SHA, item, search): continue
            to_list.append(SHA)
            to_data[SHA] = item

        # 按右键菜单中选择的排序规则排序 (失败时保持默认顺序)
        from additional import choices_sort
        try: to_list = choices_sort.sort_sha_list(to_list)
        except Exception as e: core.log.error(f"选择列表排序失败 {e.__class__} {e}", L.WINDOS_MODS_MANAGE)

        # 剔除已经不存在的 Mod
        nonexistent = set(exist_mods_list) - set(to_data)
        self.treeview_choices.delete(*nonexistent)

        for index, SHA in enumerate(to_list):
            item = to_data[SHA]
            name = item["name"]
            grading = item["grading"]
            a = item.get(K.INDEX.AUTHOR, "-")
            a = "-" if not a else a
            atags = " ".join(item.get("tags", []))
            prefix = choices_sort.display_prefix(SHA)

            # 状态标签决定名称的显示颜色
            state = self.sbin_get_choices_state_tag(SHA)
            item_tags = (SHA, ) if state is None else (SHA, state)

            if SHA in exist_mods_list:
                self.treeview_choices.item(
                    SHA,
                    text=f"{prefix}[{grading}] {name}\n{a} {atags}", 
                    tags=item_tags
                )
                # 已存在的项也要移动到新位置, 否则切换排序后顺序不会变化
                self.treeview_choices.move(SHA, "", index)

            else:
                self.treeview_choices.insert(
                    "", index, SHA,
                    text=f"{prefix}[{grading}] {name}\n{a} {atags}", 
                    tags=item_tags
                )

        self.treeview_choices.insert(
            "", 0, CMD_UNLOAD,
            text=f"- [X] 卸载该对象 -",
            tags=(CMD_UNLOAD, )
        )

        # SHA = core.module.mods_manage.get_load_object_sha(object_)
        # if SHA is None: self.sbin_update_preview(None)
        # else: self.sbin_update_preview(SHA)


    def bin_load_mod(self, *args):
        SHA = self.sbin_get_select_choices()

        if SHA is None: return

        name = self.treeview_choices.item(self.treeview_choices.focus())["text"]

        if SHA == CMD_UNLOAD:
            # 对象列表的 iid 就是对象名称, 不能用 tags 取值:
            # tags 传入的是裸字符串, 含空格的对象名会被 Tcl 拆分成多个 tag
            object_ = self.treeview_objects.focus()
            if not object_: return None
            self.treeview_objects.item(object_, value=())
            core.module.mods_manage.unload(object_)
            if core.module.mods_manage.get_unload_cache_deleted() is False:
                try: core.window.status.set_status("Mod 已卸载, 但缓存删除失败（可能被游戏占用）", 2)
                except Exception: ...

        else:
            from additional import choices_sort
            name = choices_sort.strip_prefix(name)
            self.treeview_objects.item(self.treeview_objects.focus(), value=(name, ))
            core.module.mods_manage.load(SHA, delete_old_cache=True)
            choices_sort.record_recent(SHA)
            if core.module.mods_manage.get_switch_cache_deleted() is False:
                try: core.window.status.set_status("Mod 已切换, 但旧缓存删除失败（可能被游戏占用）", 2)
                except Exception: ...


    def bin_open_global_search(self, *_):
        from window.interface.tools import mod_search
        mod_search.open_window(self.value_entry_search.get().strip())
        return "break"


    def bin_refresh(self, *args):
        self.sbin_clear_treeview_classification()
        self.sbin_clear_treeview_objects()
        self.sbin_clear_treeview_choices()
        self.sbin_update_preview(None)
        self.update_classification_list()


    def sbin_get_select_classification(self):
        answer = self.treeview_classification.focus()
        return answer if answer else None


    def sbin_get_select_objects(self):
        answer = self.treeview_objects.focus()
        return answer if answer else None


    def sbin_get_select_choices(self):
        answer = self.treeview_choices.focus()
        return answer if answer else None


    def _select_tree_item(self, tree, iid):
        tree.selection_set(iid)
        tree.focus(iid)
        tree.see(iid)


    def sbin_select_classification(self, classname: str) -> None:
        """请求在主界面选中指定分类

        分类列表尚未刷新到包含该分类时先记录请求, 待刷新完成后选中
        """
        if not classname: return
        self._pending_select_class = classname
        self._apply_pending_select_class()


    def _apply_pending_select_class(self) -> None:
        """执行待选中的分类请求, 并刷新该分类下的对象列表"""
        if self._applying_select: return

        classname = self._pending_select_class
        if not classname: return

        if not self.treeview_classification.exists(classname): return

        self._applying_select = True
        try:
            self._select_tree_item(self.treeview_classification, classname)
            self._pending_select_class = None
            self.update_objects_list()

        finally:
            self._applying_select = False


    def sbin_select_object(self, object_: str) -> None:
        """在当前选中的分类下选中指定对象 (添加对象后调用)

        添加对象只能在已选中的分类上进行, 且调用前分类参照缓存已同步更新,
        因此刷新一次对象列表即可选中; 对象被过滤 (未开启 "显示没有 Mod 的对象"
        且没有本地 Mod) 时不在列表中, 不做处理.
        选中后由 <<TreeviewSelect>> 事件刷新选择列表与预览图
        """
        if not object_: return

        self.update_objects_list()
        if not self.treeview_objects.exists(object_): return

        self._select_tree_item(self.treeview_objects, object_)


    def sbin_select_mod(self, SHA: str) -> None:
        """请求在主界面选中指定 SHA 的 Mod

        分类 / 对象 / Mod 列表尚未刷新完成时先记录请求, 待刷新完成后选中
        """
        if not SHA: return
        self._pending_select_sha = SHA
        self._apply_pending_select()


    def _apply_pending_select(self) -> None:
        """执行待选中的 Mod 请求: 依次选中所属分类、对象与该 Mod"""
        if self._applying_select: return

        SHA = self._pending_select_sha
        if not SHA: return

        item = core.module.mods_index.get_item(SHA)
        if not isinstance(item, dict):
            self._pending_select_sha = None
            return

        object_ = item.get(K.INDEX.OBJECT)
        if not object_: return

        # 缓存尚未刷新到包含该 Mod 时, 等待刷新完成后的列表更新再选中
        if SHA not in core.module.mods_manage.get_object_sha_list(object_):
            return

        classes = core.module.mods_manage.get_object_classes(object_) or [UNCLASSIFIED]
        class_ = self.sbin_get_select_classification()
        if class_ not in classes:
            class_ = classes[0]

        self._applying_select = True
        try:
            if not self.treeview_classification.exists(class_):
                self.update_classification_list()
            if not self.treeview_classification.exists(class_): return

            if self.sbin_get_select_classification() != class_:
                self._select_tree_item(self.treeview_classification, class_)
                self.update_objects_list()

            if not self.treeview_objects.exists(object_):
                self.update_objects_list()
            if not self.treeview_objects.exists(object_): return

            if self.sbin_get_select_objects() != object_:
                self._select_tree_item(self.treeview_objects, object_)

            self.update_choices_list()

            # 搜索条件将刚添加的 Mod 过滤掉时清空搜索
            if not self.treeview_choices.exists(SHA) and self.value_entry_search.get():
                self.value_entry_search.set("")
                self.update_choices_list()

            if not self.treeview_choices.exists(SHA): return

            self._select_tree_item(self.treeview_choices, SHA)
            self._pending_select_sha = None
            self.sbin_update_preview(SHA)

        finally:
            self._applying_select = False


    def on_mouse_move(self, event):
        core.window.annotation_toplevel.update_position()
