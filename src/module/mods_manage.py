# -*- coding: utf-8 -*-

# std
import os
import json
import shutil
import fnmatch
import threading

import core
from constant import *
from libs import atomic


UNCLASSIFIED = "未分类"


def _is_pattern(name: str) -> bool:
    """是否为分类参照中的通配规则 (原版 1.6 起支持, 例如 "*胡桃*")"""
    return "*" in name or "?" in name


def _match_patterns(object_: str, references: list[str]) -> bool:
    """对象名称是否匹配参照列表中的任一通配规则"""
    return any(_is_pattern(x) and fnmatch.fnmatch(object_, x) for x in references)


def _match_reference(object_: str, references: list[str]) -> bool:
    """对象名称是否属于参照列表 (精确名称或通配规则)"""
    return object_ in references or _match_patterns(object_, references)


def _user_setting_bool(name: str, default: bool) -> bool:
    """读取当前用户配置中的布尔设置, 未登录或未设置时返回默认值"""
    try:
        value = getattr(core.userenv.configuration, name)
        return value if isinstance(value, bool) else default

    except Exception:
        return default


def allow_multi_class() -> bool:
    """当前用户是否允许一个对象同时属于多个分类 (与原版行为一致, 默认开启)"""
    return _user_setting_bool("pro_object_multi_class", True)


def show_empty_objects() -> bool:
    """当前用户的对象列表是否显示没有本地 Mod 的对象 (默认关闭)"""
    return _user_setting_bool("show_empty_objects", False)


def is_unload_delete_cache_enabled() -> bool:
    """当前用户卸载 Mod 时是否自动删除解压缓存 (保存在当前用户的配置中, 默认关闭)"""
    try:
        return core.userenv.configuration.pro_unload_delete_cache is True

    except Exception:
        return False


def set_unload_delete_cache_enabled(enabled: bool) -> bool:
    """设置当前用户的卸载删除缓存开关并立即写入用户配置文件, 写入失败时恢复原值并返回 False"""
    return core.userenv.set_configuration_value("pro_unload_delete_cache", bool(enabled))


class ModsManage (object):
    def __init__(self):
        # 分类参照
        self.__reference_classification = {}
        # dict :: 分类名称 : 对象名称[]
        # 储存完整的分类作为参照体

        # 已加载 Mods
        self.__table_loads = {}
        # dict :: 对象名称 : SHA
        # 记录已加载 Mod 的 SHA

        # 本地 SHA 列表
        self.__local_sha_lst = []
        # 记录已下载的 SHA 列表

        # 本地 对象 列表
        self.__local_object_lst = []
        # 仅记录已下载 SHA 的对象名称列表

        # 本地 对象: SHA 列表
        self.__local_object_sha_lst = {}
        # dict :: 对象名称 : SHA
        # 仅记录本地已有对象的 SHA 列表

        # 本地 分类: 对象 列表
        self.__classification = {}
        # dict :: 分类名称 : 对象名称[]
        # 仅记录本地已有的分类及其对象名称列表

        # 本地 分类 列表
        self.__classification_lst = []
        # 仅记录本地已有的分类列表

        # 操作锁
        self.__call_lock = threading.RLock()

        # 最近一次卸载自动删除缓存的结果: None 未删除, True 已删除, False 删除失败
        self.__unload_cache_deleted: bool | None = None
        # 最近一次切换 Mod (load 时卸载旧版本) 自动删除缓存的结果: None 未删除, True 已删除, False 删除失败
        self.__switch_cache_deleted: bool | None = None


    def clear(self):
        core.log.debug("清除缓存索引数据...", L.MODULE_MODS_MANAGE)
        with self.__call_lock:
            self.__reference_classification = {}
            self.__table_loads = {}
            self.__local_sha_lst = []
            self.__local_object_lst = []
            self.__local_object_sha_lst = {}
            self.__classification = {}
            self.__classification_lst = []


    def update_reference_classification(self):
        core.log.debug("更新分类参照...", L.MODULE_MODS_MANAGE)
        with self.__call_lock:
            for class_ in os.listdir(core.userenv.directory.classification):
                path = os.path.join(core.userenv.directory.classification, class_)
                if not os.path.isfile(path): continue
                # 写入中断残留的临时文件不是分类
                if atomic.is_temp_file(class_): continue

                with open(path, "r", encoding="utf-8") as file_object:
                    file_content = file_object.readlines()

                object_list = [x.strip() for x in file_content if x.strip()]

                self.__reference_classification[class_] = list(dict.fromkeys(object_list))

            if not allow_multi_class():
                self.__dedupe_reference_classification()


    def __ordered_reference_classes(self) -> list[str]:
        """分类参照按用户自定义顺序排列 (不含 "未分类")"""
        index = {name: i for i, name in enumerate(_read_class_order())}
        lst = [x for x in self.__reference_classification if x != UNCLASSIFIED]
        lst.sort(key=lambda x: (index.get(x, len(index)), _list_sort_for_class_name(x)))
        return lst


    def __dedupe_reference_classification(self):
        """单分类模式: 按分类顺序保留首次出现, 其余分类中的重复项仅在内存中忽略

        不会写回分类文件, 原版 (或多分类模式下) 的数据保持不变;
        只有用户在单分类模式下编辑某个分类时, 该分类文件才会按去重后的结果保存
        """
        with self.__call_lock:
            seen = set()
            for class_ in self.__ordered_reference_classes():
                objects = self.__reference_classification[class_]
                unique = [x for x in objects if x not in seen]
                seen.update(unique)
                if len(unique) == len(objects): continue

                core.log.info(f"单分类模式: 分类 \"{class_}\" 中已存在于其他分类的对象被忽略: {[x for x in objects if x not in unique]}", L.MODULE_MODS_MANAGE)
                self.__reference_classification[class_] = unique


    def __write_reference_file(self, class_: str, objects: list[str]) -> None:
        path = os.path.join(core.userenv.directory.classification, class_)
        atomic.write_text(path, "".join(f"{x}\n" for x in objects), encoding="utf-8")


    def get_object_classes(self, object_: str) -> list[str]:
        """返回对象所属的全部分类 (按分类顺序), 未归类返回空列表

        多分类模式: 精确名称或通配规则匹配的分类均返回 (与原版一致);
        单分类模式: 最多返回一个, 精确名称优先, 其次匹配通配规则
        """
        with self.__call_lock:
            classes = self.__ordered_reference_classes()

            if allow_multi_class():
                return [x for x in classes if _match_reference(object_, self.__reference_classification[x])]

            for class_ in classes:
                if object_ in self.__reference_classification[class_]: return [class_]

            for class_ in classes:
                if _match_patterns(object_, self.__reference_classification[class_]): return [class_]

        return []


    def get_object_class(self, object_: str) -> str | None:
        """返回对象所属的 (第一个) 分类, 未归类返回 None"""
        classes = self.get_object_classes(object_)
        return classes[0] if classes else None


    def allow_multi_class(self) -> bool:
        return allow_multi_class()


    def show_empty_objects(self) -> bool:
        return show_empty_objects()


    def is_unload_delete_cache_enabled(self) -> bool:
        return is_unload_delete_cache_enabled()


    def set_unload_delete_cache_enabled(self, enabled: bool) -> bool:
        return set_unload_delete_cache_enabled(enabled)


    def update_local_sha_list(self):
        core.log.debug("更新本地 SHA...", L.MODULE_MODS_MANAGE)
        with self.__call_lock:
            SHA_lst = core.module.mods_index.get_all_sha_list()
            for SHA in os.listdir(core.env.directory.resources.mods):
                path = os.path.join(core.env.directory.resources.mods, SHA)
                if not os.path.isfile(path): continue
                if SHA not in SHA_lst: continue
                self.__local_sha_lst.append(SHA)


    def update_local_object_list(self):
        core.log.debug("构建本地对象列表...", L.MODULE_MODS_MANAGE)
        with self.__call_lock:
            self.__local_object_lst = []
            for SHA in self.__local_sha_lst:
                item = core.module.mods_index.get_item(SHA)
                if item is None:
                    continue

                object_name = item["object"]
                if object_name in self.__local_object_lst:
                    continue

                self.__local_object_lst.append(object_name)


    def update_local_object_sha_list(self):
        core.log.debug("构建本地对象 SHA 列表...", L.MODULE_MODS_MANAGE)
        with self.__call_lock:
            _local_SHA_set = set(self.__local_sha_lst)
            for object_ in self.__local_object_lst:
                SHA_list = core.module.mods_index.get_object_sha_list(object_)
                intersection = set(SHA_list) & _local_SHA_set
                self.__local_object_sha_lst[object_] = list(intersection)


    def update_local_classification(self):
        core.log.debug("构建本地分类...", L.MODULE_MODS_MANAGE)
        with self.__call_lock:
            # 多分类模式下对象可出现在多个分类中; 单分类模式下精确名称优先, 其次匹配通配规则
            for object_ in self.__local_object_lst:
                for class_ in self.get_object_classes(object_) or [UNCLASSIFIED]:
                    self.__classification.setdefault(class_, []).append(object_)

        # 对 Mod 列表排序 (依据 Mod 名称)
        for _, lst in self.__local_object_sha_lst.items(): lst.sort(key=_list_sort_for_item_name)

        # 对 Mod 列表排序 (依据 Mod 分级)
        for _, lst in self.__local_object_sha_lst.items(): lst.sort(key=_list_sort_for_item_grading)

        # 对分类的每个列表进行排序
        for _, lst in self.__classification.items(): lst.sort()

        # ! 本地分类列表
        # self.__classification_lst = [x for x in self.__classification if x != '未分类']

        # ! 参照分类列表
        self.__sort_class_list()


    def __sort_class_list(self):
        """按用户自定义顺序排列分类, 未记录顺序的分类按默认规则排在其后, "未分类" 固定在最后"""
        with self.__call_lock:
            self.__classification_lst = self.__ordered_reference_classes() + [UNCLASSIFIED]


    def set_class_order(self, order: list[str]) -> None:
        """保存分类的自定义顺序并立即应用到分类列表"""
        with self.__call_lock:
            _write_class_order([x for x in order if x and x != UNCLASSIFIED])
            self.__sort_class_list()

        core.construct.event.set_event(E.MODS_MANAGE_CACHE_REFRESHED)


    def update_loaded_mods(self):
        core.log.debug("更新加载模组...", L.MODULE_MODS_MANAGE)
        with self.__call_lock:
            _accident = []
            _conflict = []
            all_sha_list = core.module.mods_index.get_all_sha_list()
            for SHA in os.listdir(core.userenv.directory.work_mods):
                # 排除禁用字段开头的名称
                if SHA.lower().startswith(K.DISABLED): continue

                # 排除 _ 字段开头的名称
                if SHA.startswith("_"): continue

                # 排除不是文件夹的名称
                path = os.path.join(core.userenv.directory.work_mods, SHA)
                if not os.path.isdir(path): continue

                # 检查 SHA 是否在 all_sha_list 中
                if SHA not in all_sha_list:
                    _accident.append(SHA)
                    continue # ! 检查到意外的 SHA

                # 检查是否有相同的 object 被加载
                object_ = core.module.mods_index.get_item(SHA)['object']
                if object_ in self.__table_loads:
                    _conflict.append(SHA)
                    continue
                else:
                    self.__table_loads[object_] = SHA

            # 移除意外的和冲突的 SHA
            if len(_accident) >= 1:
                core.log.warn(f"检查到意外的 SHA: {_accident}", L.MODULE_MODS_MANAGE)

            if len(_conflict) >= 1:
                core.log.warn(f"检查到冲突的 SHA: {_conflict}", L.MODULE_MODS_MANAGE)

            for SHA in _accident + _conflict:
                self.remove(SHA)


    def get_class_list(self) -> list[str]:
        # return [x for x in self.__reference_classification] + ["未分类"]
        return self.__classification_lst.copy()


    def get_reference_object_list(self, class_: str) -> list[str]:
        return self.__reference_classification.get(class_, []).copy()


    def get_object_list(self, class_: str) -> list[str]:
        """返回分类下的对象列表

        顺序与分类参照文件一致 (可在 "管理子对象" 中调整),
        "未分类" 按名称排序;
        未开启 "显示没有 Mod 的对象" 时, 仅返回本地已有 Mod 的对象
        """
        local = self.__classification.get(class_, [])
        if class_ == UNCLASSIFIED:
            return sorted(local)

        result = [x for x in dict.fromkeys(self.__reference_classification.get(class_, [])) if not _is_pattern(x)]
        result += sorted(set(local) - set(result))

        if not show_empty_objects():
            result = [x for x in result if self.__local_object_sha_lst.get(x)]

        return result


    def set_reference_object_list(self, class_: str, objects: list[str]) -> None:
        """保存分类参照中的对象列表 (仅调整顺序时无需完整刷新)

        单分类模式下一个对象只能属于一个分类, 列表中的对象会从其他分类中移除;
        多分类模式下 (与原版一致) 不影响其他分类
        """
        if not class_ or class_ == UNCLASSIFIED: return

        objects = [x for x in dict.fromkeys(x.strip() for x in objects) if x]
        with self.__call_lock:
            _objects = set(objects)
            for other, other_objects in self.__reference_classification.items():
                if allow_multi_class(): break
                if other == class_ or not (_objects & set(other_objects)): continue
                remain = [x for x in other_objects if x not in _objects]
                self.__write_reference_file(other, remain)
                self.__reference_classification[other] = remain

            self.__write_reference_file(class_, objects)
            self.__reference_classification[class_] = objects

        core.construct.event.set_event(E.MODS_MANAGE_CACHE_REFRESHED)


    def rename_reference_object(self, old: str, new: str) -> list[str]:
        """将分类参照中的精确对象名称 old 改为 new (通配规则不变), 返回有改动的分类列表

        保持对象在分类中的原有位置; 写入失败时恢复已写入的文件与内存数据
        """
        if not old or not new or old == new: return []

        with self.__call_lock:
            old_reference = {c: list(v) for c, v in self.__reference_classification.items() if old in v}
            if not old_reference: return []

            changes = {
                c: list(dict.fromkeys(new if x == old else x for x in v))
                for c, v in old_reference.items()
            }

            backups = {}
            for class_ in changes:
                path = os.path.join(core.userenv.directory.classification, class_)
                try:
                    with open(path, "rb") as file_object: backups[class_] = file_object.read()
                except OSError: backups[class_] = None

            try:
                for class_, objects in changes.items():
                    self.__write_reference_file(class_, objects)
                    self.__reference_classification[class_] = objects

            except Exception:
                for class_, backup in backups.items():
                    if backup is None: continue
                    path = os.path.join(core.userenv.directory.classification, class_)
                    try: atomic.write_bytes(path, backup)
                    except OSError as e: core.log.error(f"回滚分类文件失败 {path} {e.__class__} {e}", L.MODULE_MODS_MANAGE)
                    self.__reference_classification[class_] = old_reference[class_]
                raise

        core.construct.event.set_event(E.MODS_MANAGE_CACHE_REFRESHED)
        return list(changes)


    def get_object_sha_list(self, object_: str) -> list[str]:
        return self.__local_object_sha_lst.get(object_, []).copy()


    def get_load_object_sha(self, object_: str) -> str | None:
        return self.__table_loads.get(object_, None)


    def is_load_object(self, object_: str):
        if object_ in self.__table_loads: return True
        return False


    def is_local_sha(self, SHA: str):
        if SHA in self.__local_sha_lst: return True
        return False


    def get_local_sha_list(self) -> list[str]:
        """本地已有原始文件且在索引中的全部 SHA"""
        return self.__local_sha_lst.copy()


    def get_loaded_table(self) -> dict[str, str]:
        """已加载 Mod 表的副本 dict :: 对象名称 : SHA"""
        with self.__call_lock:
            return dict(self.__table_loads)


    def is_loaded_sha(self, SHA: str) -> bool:
        """该 SHA 是否正在被使用 (已加载到工作目录且处于启用状态)"""
        with self.__call_lock:
            return SHA in self.__table_loads.values()


    def is_cached_sha(self, SHA: str) -> bool:
        """该 SHA 是否在工作目录中存在解压缓存 (含已启用与已卸载)

        直接探测文件系统而不依赖内存缓存, 避免状态与磁盘实际情况不一致
        """
        for name in (SHA, f"{K.DISABLED}-{SHA}"):
            try:
                if os.path.isdir(os.path.join(core.userenv.directory.work_mods, name)):
                    return True

            except Exception:
                return False

        return False


    def refresh(self):
        core.log.info("刷新 Mods 管理索引缓存...", L.MODULE_MODS_MANAGE)

        # 先在新实例中完整构建缓存, 构建完成后再一次性替换:
        # 读取方 (主界面刷新, 不加锁) 只会看到刷新前或刷新后的完整缓存,
        # 不会看到清空后的空缓存而误删列表节点、丢失选中项; 构建失败时保留原缓存.
        # 持有操作锁仅用于与加载 / 卸载 / 修改分类参照等写操作互斥
        with self.__call_lock:
            fresh = type(self)()
            fresh.update_reference_classification()
            fresh.update_local_sha_list()
            fresh.update_local_object_list()
            fresh.update_local_object_sha_list()
            fresh.update_local_classification()
            fresh.update_loaded_mods()

            self.__reference_classification = fresh.__reference_classification
            self.__table_loads = fresh.__table_loads
            self.__local_sha_lst = fresh.__local_sha_lst
            self.__local_object_lst = fresh.__local_object_lst
            self.__local_object_sha_lst = fresh.__local_object_sha_lst
            self.__classification = fresh.__classification
            self.__classification_lst = fresh.__classification_lst

        core.construct.event.set_event(E.MODS_MANAGE_CACHE_REFRESHED)


    def load(self, SHA: str, delete_old_cache: bool = False, _notify: bool = True) -> None:
        """加载 Mod, 同一对象已加载的旧 SHA 会被卸载

        delete_old_cache: 用户主动切换 Mod (双击) 时传入 True,
            当前用户开启了「卸载 Mod 时删除缓存」则同时删除旧 SHA 的解压缓存;
            其他内部重新加载保持默认 False, 始终保留旧缓存
        _notify: 批量加载 (例如应用组合预设) 时传入 False, 由调用方在全部完成后统一发出 MOD_LOADED
        """
        core.log.debug(f"加载 Mod {SHA}", L.MODULE_MODS_MANAGE)
        self.__switch_cache_deleted = None
        with self.__call_lock:
            item = core.module.mods_index.get_item(SHA)
            object_ = item['object']

            # 如果 SHA 已经被加载则不做任何操作
            if SHA == self.__table_loads.get(object_, None):
                return

            # 如果 SHA 存在且拥有禁用标识则去除
            dsname = f"{K.DISABLED}-{SHA}"
            if dsname in os.listdir(core.userenv.directory.work_mods):
                old_path = os.path.join(core.userenv.directory.work_mods, dsname)
                new_path = os.path.join(core.userenv.directory.work_mods, SHA)
                os.rename(old_path, new_path)

            # 如果 SHA 不存在则从资源部署
            else:
                from_file = os.path.join(core.env.directory.resources.mods, SHA)
                to_path = os.path.join(core.userenv.directory.work_mods, SHA)

                mod_type = str(item.get(K.INDEX.TYPE, '')).lower()

                # 单文件形式的 Mod (例如 .ini) 无需解压, 直接复制到工作目录
                if mod_type in K.MOD_TYPE.PLAIN:
                    _deploy_plain_mod(from_file, to_path, item.get(K.INDEX.NAME, ''), mod_type, SHA)

                else:
                    core.external.x7z(from_file, to_path)

            # 卸载同一对象已加载的旧 SHA Mod (切换 Mod)
            # 主动切换时按当前用户设置删除旧缓存, 否则保留旧缓存
            # 由本方法统一发出 MOD_LOADED 事件, 无需 unload 重复通知
            try:
                self.unload(object_, _notify=False, _keep_cache=not delete_old_cache)
                self.__switch_cache_deleted = self.__unload_cache_deleted
            except Exception as e:
                core.log.error(f"切换 Mod 时卸载旧版本失败 {object_} {e.__class__} {e}", L.MODULE_MODS_MANAGE)

            # 更新缓存
            self.__table_loads[object_] = SHA

        if _notify: core.construct.event.set_event(E.MOD_LOADED)
        return None


    def unload(self, object_: str, _notify: bool = True, _keep_cache: bool = False) -> None:
        """卸载 Mod (将工作目录中的 SHA 文件夹重命名为 disabled-SHA)

        _keep_cache: 批量卸载 / 内部维护性卸载时跳过「卸载 Mod 时删除缓存」的自动删缓存
        """
        core.log.debug(f"卸载 Mod {object_}", L.MODULE_MODS_MANAGE)
        self.__unload_cache_deleted = None
        delete_target: str | None = None

        with self.__call_lock:
            SHA = self.__table_loads.get(object_, None)
            if SHA is None: return None

            try:
                # 在文件夹前面加上禁用标识
                dsname = f"{K.DISABLED}-{SHA}"
                old_path = os.path.join(core.userenv.directory.work_mods, SHA)
                new_path = os.path.join(core.userenv.directory.work_mods, dsname)
                os.rename(old_path, new_path)

                # 当前用户开启了卸载删除缓存时, 重命名成功后删除解压缓存
                if not _keep_cache and is_unload_delete_cache_enabled():
                    delete_target = new_path

            except FileNotFoundError:
                # 工作目录中已不存在 (被手动删除或移动), 视为已卸载
                core.log.warn(f"卸载 Mod 时未找到工作目录 {object_} {SHA}", L.MODULE_MODS_MANAGE)

            except Exception as e:
                # 常见原因: 文件被游戏占用或权限不足, 此时工作目录中的 Mod 可能仍处于启用状态
                core.log.error(f"卸载 Mod 失败, 工作目录可能仍处于启用状态 {object_} {SHA} {e.__class__} {e}", L.MODULE_MODS_MANAGE)

            finally:
                del self.__table_loads[object_]

        # 卸载只是重命名目录, 解压缓存默认保留; 删除放在锁外执行
        if delete_target is not None:
            self.__unload_cache_deleted = self.__delete_unloaded_cache(delete_target)

        if _notify: core.construct.event.set_event(E.MOD_UNLOADED)
        return None


    def __delete_unloaded_cache(self, path: str) -> bool:
        """删除已卸载 Mod 的缓存目录, 成功返回 True, 失败仅记录日志并保留目录"""
        from window.interface.tools.cache_cleanup import remove_path, describe_error

        try:
            remove_path(path)
            core.log.debug(f"已删除 Mod 缓存 {path}", L.MODULE_MODS_MANAGE)
            return True

        except Exception as e:
            core.log.warning(f"删除 Mod 缓存失败 {path} {describe_error(e)}", L.MODULE_MODS_MANAGE)
            return False


    def get_unload_cache_deleted(self) -> bool | None:
        """最近一次卸载是否自动删除了缓存: None 未触发, True 成功, False 失败"""
        return self.__unload_cache_deleted


    def get_switch_cache_deleted(self) -> bool | None:
        """最近一次切换 Mod 是否自动删除了旧缓存: None 未触发, True 成功, False 失败"""
        return self.__switch_cache_deleted


    def get_loaded_objects(self, class_: str | None = None) -> list[str]:
        """返回已加载 Mod 的对象列表; 指定 class_ 时仅返回该分类下的对象

        对象所属分类以分类参照为准, 不在任何分类参照中的对象视为 "未分类";
        多分类模式下, 对象属于其中任一分类即会被包含
        """
        with self.__call_lock:
            objects = list(self.__table_loads)
            if class_ is None: return objects
            return [x for x in objects if class_ in (self.get_object_classes(x) or [UNCLASSIFIED])]


    def unload_objects(self, objects: list[str]) -> int:
        """批量卸载指定对象的 Mod, 只发出一次 MOD_UNLOADED 事件, 返回实际卸载的数量

        批量卸载 (卸载本分类 / 全部 Mods) 始终保留解压缓存, 不受「卸载 Mod 时删除缓存」影响
        """
        count = 0
        with self.__call_lock:
            for object_ in list(objects):
                if object_ not in self.__table_loads: continue
                try:
                    self.unload(object_, _notify=False, _keep_cache=True)
                    count += 1

                except Exception as e:
                    core.log.error(f"卸载 \"{object_}\" 失败 {e.__class__} {e}", L.MODULE_MODS_MANAGE)

        core.log.info(f"批量卸载 Mod {count} 个", L.MODULE_MODS_MANAGE)
        if count: core.construct.event.set_event(E.MOD_UNLOADED)
        return count


    def unload_class(self, class_: str) -> int:
        """卸载分类下全部已加载的 Mod"""
        return self.unload_objects(self.get_loaded_objects(class_))


    def unload_all(self) -> int:
        """卸载全部已加载的 Mod (所有分类)"""
        return self.unload_objects(self.get_loaded_objects())


    def remove(self, SHA: str) -> None:
        with self.__call_lock:
            target = os.path.join(core.userenv.directory.work_mods, SHA)
            shutil.rmtree(target)


def _safe_filename(name: str, default: str) -> str:
    """将任意文本转换为安全的文件名主干 (不含扩展名)"""
    text = ''.join('_' if char in '\\/:*?"<>|' else char for char in str(name))
    text = ''.join(char for char in text if char.isprintable()).strip(' .')
    if not text: return default
    return text[:64].strip(' .') or default


def _deploy_plain_mod(from_file: str, to_path: str, name: str, mod_type: str, SHA: str) -> None:
    """部署单文件形式的 Mod

    归档形式的 Mod 由 7zip 解压出目录结构, 而单文件形式的 Mod (例如 .ini)
    在 resources/mods 中就是文件本体, 只需要在工作目录中建立同名文件夹并复制进去
    """
    # 与 7zip 解压失败时的行为保持一致: 不抛出异常, 仅记录日志
    if not os.path.isfile(from_file):
        core.log.error(f"部署单文件 Mod 失败: 找不到 Mod 文件 {from_file}", L.MODULE_MODS_MANAGE)
        return

    filename = f"{_safe_filename(name, SHA)}.{mod_type}"
    core.log.debug(f"部署单文件 Mod {SHA} -> {filename}", L.MODULE_MODS_MANAGE)

    try:
        os.makedirs(to_path, exist_ok=True)
        shutil.copyfile(from_file, os.path.join(to_path, filename))

    except Exception as e:
        core.log.error(f"部署单文件 Mod 失败 {SHA} {e.__class__} {e}", L.MODULE_MODS_MANAGE)


def _read_class_order() -> list[str]:
    """读取分类自定义顺序 list :: 分类名称[]"""
    try:
        with open(core.userenv.file.classification_order, "r", encoding="utf-8") as file_object:
            data = json.load(file_object)
    except Exception:
        return []

    if not isinstance(data, list): return []
    return [x for x in data if isinstance(x, str)]


def _write_class_order(order: list[str]) -> None:
    atomic.write_json(core.userenv.file.classification_order, order, ensure_ascii=False, indent=4)


def _list_sort_for_item_name(key) -> str:
    try:
        return core.module.mods_index.get_item(key)["name"]

    except Exception:
        return key


def _list_sort_for_item_grading(key) -> str:
    try:
        return core.module.mods_index.get_item(key)[K.INDEX.GRADING]

    except Exception:
        return key


CLASS_NAME_SORT_LIST = ["角色", "武器", "."]


def _list_sort_for_class_name(key) -> int:
    for index, value in enumerate(CLASS_NAME_SORT_LIST):
        if value in key:
            return index

    else:
        return len(CLASS_NAME_SORT_LIST)
