# -*- coding: utf-8 -*-

# std
import traceback

# self
from . import env
from . import userenv
from . import basic_event
from . import external
from . import amend

# libs
import libs.logop
import libs.crash_trace
from constant import *

import module

log = libs.logop.logging.Logging(stdout=False, asynchronous=True)
log.set_format("[$(.date) $(.time).$(.moment)] [$(.levelname)] [$(.thread)] $(.message) ($(.mark))")
log.add_op(libs.logop.logoutput.LogopStandardPlus())
log.add_op(libs.logop.logoutput.LogopFile())

log.info("initial...", L.CORE)

construct = module.construct.Structural(20, [getattr(E, x) for x in E.__all__])
sync = module.synchronization.SynchronizationTask()


import window
import additional


def run():
    try:
        amend.env_config_amend()

    except Exception as e:
        log.error(f"配置文件数据修正错误 {e.__class__.__name__}: {e}\n{traceback.format_exc()}", L.CORE)

    try:
        log.set_level(env.configuration.log_level)

    except Exception as e:
        env.configuration.log_level = libs.logop.level.INFO


    sync.start()
    window.initial()
    basic_event.initial()
    additional.initial()

    log.info("进入主循环", L.WINDOW)
    construct.event.set_event(E.ENTER_MAINPOOL)

    try:
        window.mainwindow.mainloop()

    except Exception as e:
        exc = traceback.format_exc()
        log.error(f"{e.__class__}: {e}\n{exc}", L.WINDOW)

    _exit()


def login(name):
    libs.crash_trace.write("app.login", f"user={name!r}")
    log.info(f"登录用户名 \"{name}\"", L.CORE_LOGIN)
    userenv.login(name)
    window._login(name)
    libs.crash_trace.write("app.login_done", f"user={name!r}")

    construct.event.set_event(E.USER_LOGGED_IN)


def logout():
    if userenv.user_name is Ellipsis:
        log.warn("没有已登录的用户", L.CORE_LOGOUT)
        return

    libs.crash_trace.write("app.logout", f"user={userenv.user_name!r}")
    log.info(f"注销登录 \"{userenv.user_name}\"", L.CORE_LOGOUT)

    # 保存当前用户数据
    save_task_list = [
        (module.index_manage.save_all_index_file, ()),
        (userenv.configuration._con_asve_as_json, (userenv.file.configuration, ))
    ]

    for task in save_task_list:
        try:
            task[0](*task[1])

        except Exception as e:
            log.error(f"保存用户数据失败 {e.__class__}: {e}", L.CORE_LOGOUT)

    # 清除用户相关的缓存数据
    for callobject in [module.mods_manage.clear, module.mods_index.clear]:
        try:
            callobject()

        except Exception as e:
            log.error(f"清除缓存数据失败 {e.__class__}: {e}", L.CORE_LOGOUT)

    userenv.logout()
    window._logout()

    construct.event.set_event(E.USER_LOGGED_OUT)


def _exit():
    log.info("程序请求退出", L.CORE_EXIT)

    try:
        window.shutdown_tray()

    except Exception as e:
        log.error(f"清理系统托盘失败 {e.__class__}: {e}", L.CORE_EXIT)

    task_list = [
        (env.configuration._con_asve_as_json, (env.file.local.configuration, )),
        (log.close, ())
    ]

    # 已登录时一并保存用户配置 (index 等用户数据在每次修改时已即时写入)
    if userenv.user_name is not Ellipsis:
        task_list.insert(0, (userenv.configuration._con_asve_as_json, (userenv.file.configuration, )))

    log.info("正在回收资源...", L.CORE_EXIT)
    for task in task_list:
        try:
            task[0](*task[1])

        except Exception as e:
            # 日志可能已经关闭, 记录失败时同样忽略
            try: log.error(f"回收资源失败 {getattr(task[0], '__qualname__', task[0])} {e.__class__}: {e}", L.CORE_EXIT)
            except Exception: ...


__all__ = [
    "env"
    "structure"
]
