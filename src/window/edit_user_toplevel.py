# -*- coding: utf-8 -*-

import os
import tkinter.filedialog

import ttkbootstrap

import core
import module
import window

from . import dpi
from constant import L


class EditUserToplevel (object):
    """编辑用户信息二级页面"""
    def __init__(self):
        self.windows = None
        self.user_name = None
        self._preview_photo = None
        self._original_picture = ""

    def open(self, user_name: str, *args):
        if self.windows is not None:
            try:
                if self.user_name == user_name:
                    self.windows.deiconify()
                    self.windows.lift()
                    self.windows.focus_force()
                    return

            except Exception:
                ...

            self.close()

        core.log.info(f"打开编辑用户页面 \"{user_name}\"", L.WINDOW_LOGIN)
        self.user_name = user_name
        self.build()


    def build(self):
        info = module.user_manage.load_user_info(self.user_name)
        self._original_picture = info["picture"]

        self.value_name = ttkbootstrap.StringVar(value=info["name"])
        self.value_picture = ttkbootstrap.StringVar(value=info["picture"])
        self.value_game_path = ttkbootstrap.StringVar(value=info["game_path"])

        self.windows = ttkbootstrap.Toplevel("编辑用户")
        self.windows.withdraw()
        self.windows.transient(core.window.mainwindow)

        try:
            self.windows.iconbitmap(default=core.env.file.local.iconbitmap)
            self.windows.iconbitmap(bitmap=core.env.file.local.iconbitmap)

        except Exception:
            ...

        frame_form = ttkbootstrap.Frame(self.windows)
        frame_form.pack(side="top", fill="x", padx=15, pady=(15, 0))
        frame_form.columnconfigure(1, weight=1)

        ttkbootstrap.Label(frame_form, text="用户名").grid(row=0, column=0, sticky="w", pady=6)
        self.entry_name = ttkbootstrap.Entry(frame_form, width=45, textvariable=self.value_name)
        self.entry_name.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=6)

        ttkbootstrap.Label(frame_form, text="头像").grid(row=1, column=0, sticky="w", pady=6)
        self.frame_picture = ttkbootstrap.Frame(frame_form)
        self.frame_picture.grid(row=1, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=6)
        self.frame_picture.columnconfigure(1, weight=1)

        self.label_preview = ttkbootstrap.Label(self.frame_picture, text="无头像", anchor="center", width=8)
        self.label_preview.grid(row=0, column=0, rowspan=2, sticky="nsw", padx=(0, 10))

        self.entry_picture = ttkbootstrap.Entry(self.frame_picture, textvariable=self.value_picture)
        self.entry_picture.grid(row=0, column=1, sticky="ew", pady=(0, 4))
        self.entry_picture.bind("<FocusOut>", self.bin_picture_changed)
        self.entry_picture.bind("<Return>", self.bin_picture_changed)

        frame_picture_button = ttkbootstrap.Frame(self.frame_picture)
        frame_picture_button.grid(row=1, column=1, sticky="w")
        self.button_picture = ttkbootstrap.Button(frame_picture_button, text="浏览", width=6, cursor="hand2",
                                                  bootstyle="outline", command=self.bin_choice_picture)
        self.button_picture.pack(side="left")
        self.button_remove_picture = ttkbootstrap.Button(frame_picture_button, text="清除头像", width=8, cursor="hand2",
                                                         bootstyle="outline", command=self.bin_remove_picture)
        self.button_remove_picture.pack(side="left", padx=(6, 0))

        ttkbootstrap.Label(frame_form, text="游戏程序").grid(row=2, column=0, sticky="w", pady=6)
        self.entry_game_path = ttkbootstrap.Entry(frame_form, textvariable=self.value_game_path)
        self.entry_game_path.grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=6)
        self.button_game_path = ttkbootstrap.Button(frame_form, text="浏览", width=6, cursor="hand2",
                                                    bootstyle="outline", command=self.bin_choice_game_path)
        self.button_game_path.grid(row=2, column=2, padx=(6, 0), pady=6)

        frame_description = ttkbootstrap.Frame(self.windows)
        frame_description.pack(side="top", fill="both", expand=True, padx=15, pady=(6, 0))

        ttkbootstrap.Label(frame_description, text="描述").pack(side="top", anchor="w")
        self.text_description = ttkbootstrap.Text(frame_description, height=5)
        self.text_description.pack(side="top", fill="both", expand=True, pady=(6, 0))
        self.text_description.insert("0.0", info["description"])

        frame_action = ttkbootstrap.Frame(self.windows)
        frame_action.pack(side="top", fill="x", padx=15, pady=15)

        self.button_ok = ttkbootstrap.Button(frame_action, text="保存", width=10, cursor="hand2",
                                             bootstyle="success-outline", command=self.bin_ok)
        self.button_ok.pack(side="right")

        self.button_cancel = ttkbootstrap.Button(frame_action, text="取消", width=10, cursor="hand2",
                                                 bootstyle="warning-outline", command=self.bin_cancel)
        self.button_cancel.pack(side="right", padx=(0, 5))

        self.label_errormsg = ttkbootstrap.Label(frame_action, text="", bootstyle="danger")
        self.label_errormsg.pack(side="left")

        self.windows.protocol("WM_DELETE_WINDOW", self.bin_cancel)
        self.windows.bind("<Escape>", self.bin_cancel)
        self.entry_name.focus_set()

        self.update_preview(info["picture"])
        self.correction()


    def correction(self):
        """使窗口相对主窗口居中"""
        self.windows.update_idletasks()

        width = self.windows.winfo_reqwidth()
        height = self.windows.winfo_reqheight()

        try:
            main = core.window.mainwindow
            x = main.winfo_rootx() + (main.winfo_width() - width) // 2
            y = main.winfo_rooty() + (main.winfo_height() - height) // 2 - 40

        except Exception:
            x = (self.windows.winfo_screenwidth() - width) // 2
            y = (self.windows.winfo_screenheight() - height) // 2

        if x < 0: x = 0
        if y < 0: y = 0

        self.windows.geometry(f"+{x}+{y}")
        self.windows.minsize(width, height)
        self.windows.deiconify()


    def update_preview(self, picture_path: str):
        size = dpi.scale(64)
        photo = None

        if picture_path and os.path.isfile(picture_path):
            try:
                photo = module.image.image_canvas(picture_path, size, size, tkimg=True)

            except Exception as e:
                core.log.warn(f"加载头像预览失败 {e.__class__}: {e}", L.WINDOW_LOGIN)

        self._preview_photo = photo
        if photo is None:
            self.label_preview.config(image="", text="无头像")

        else:
            self.label_preview.config(image=photo, text="")


    def bin_picture_changed(self, *args):
        self.update_preview(self.value_picture.get().strip())


    def bin_choice_picture(self, *args):
        path = tkinter.filedialog.askopenfilename(
            parent = self.windows,
            title = "选择头像图片",
            filetypes = [("图片文件", "*.png *.jpg *.jpeg *.bmp *.webp"), ("All Files", "*")])

        if not path: return None
        path = path.replace("/", "\\")
        self.value_picture.set(path)
        self.update_preview(path)


    def bin_remove_picture(self, *args):
        self.value_picture.set("")
        self.update_preview("")


    def bin_choice_game_path(self, *args):
        path = tkinter.filedialog.askopenfilename(
            parent = self.windows,
            title = "选择游戏启动程序",
            filetypes = [("应用程序", "*.exe"), ("All Files", "*")])

        if not path: return None
        self.value_game_path.set(path.replace("/", "\\"))


    def bin_ok(self, *args):
        name = self.value_name.get().strip()
        if not name:
            self.label_errormsg.config(text="用户名不能为空")
            return None

        if name != self.user_name:
            error = module.user_manage.verify_user_name(name)
            if error:
                self.label_errormsg.config(text=error.replace("\n", " "))
                return None

        picture_path = self.value_picture.get().strip()
        if picture_path and not os.path.isfile(picture_path):
            self.label_errormsg.config(text="头像图片文件不存在")
            return None

        game_path = self.value_game_path.get().strip()
        if game_path and not os.path.isfile(game_path):
            self.label_errormsg.config(text="游戏启动程序文件不存在")
            return None

        if name != self.user_name:
            confirm_text = f"确定要保存对用户 \"{self.user_name}\" 的修改吗?\n用户名将改为 \"{name}\""
        else:
            confirm_text = f"确定要保存对用户 \"{self.user_name}\" 的修改吗?"
        if not window.messagebox.askyesno(title="确认保存", message=confirm_text, parent=self.windows):
            return None

        try:
            module.user_manage.update_user(
                user_name = self.user_name,
                new_name = name,
                description = self.text_description.get("0.0", "end").strip(),
                picture_path = picture_path or None,
                remove_picture = not picture_path and bool(self._original_picture),
                game_path = game_path,
            )

        except Exception as e:
            self.label_errormsg.config(text=f"{e}".replace("\n", " "))
            return None

        self.close()

        window.login.refresh()
        window.login.select_user(name)
        window.messagebox.showinfo(title="保存成功", message=f"用户 \"{name}\" 的信息已保存")


    def bin_cancel(self, *args):
        self.close()


    def close(self):
        if self.windows is None: return

        try:
            self.windows.destroy()

        except Exception:
            ...

        self.windows = None
        self.user_name = None
        self._preview_photo = None
        self._original_picture = ""
