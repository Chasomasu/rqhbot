# -*- coding: utf-8 -*-
"""插件自省插件（标准版）

通过插件管理器读取已加载插件清单与 manifest 详情，
不访问宿主私有数据文件，仅做只读展示。
"""

from __future__ import annotations

import logging
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "🔍 插件自省命令：\n"
    "插件列表 - 列出已加载插件（按优先级排序）\n"
    "插件 <名称> - 查看指定插件的 manifest 详情\n"
    "插件帮助 - 显示本说明"
)

DEFAULT_PRIORITY = 100


class SelfPlugin(PluginBase):
    """插件清单与详情查询"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "self"
        self.version = "2.0.0"
        self.description = "插件自省：查看已加载插件清单与 manifest 详情"
        self.author = "rqh"

    @filter_registry.group_server(prefixes=["插件"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理插件自省命令"""
        text: str = event.message.get_plain_text().strip()
        reply: str
        if text in ("插件帮助", "插件"):
            reply = HELP_TEXT
        elif text.startswith("插件列表"):
            reply = self._list()
        else:
            parts = text.split(None, 1)
            if len(parts) == 2 and parts[0] == "插件":
                reply = self._detail(parts[1].strip())
            else:
                reply = "未识别的插件命令。\n" + HELP_TEXT
        await self.reply_with_event(event, reply)

    # ==================== 管理器数据 ====================

    def _manifests(self) -> dict[str, dict[str, Any]]:
        """从插件管理器读取 name -> manifest 映射"""
        manager = self._plugin_manager
        if manager is None:
            return {}
        plugins: dict[str, Any] = getattr(manager, "plugins", {}) or {}
        configs: dict[str, Any] = getattr(manager, "_plugin_configs", {}) or {}
        manifests: dict[str, dict[str, Any]] = {}
        for name, plugin in plugins.items():
            manifest = configs.get(name)
            if not isinstance(manifest, dict):
                # manifest 缺失时退化为插件实例自身的描述信息
                manifest = {
                    "name": name,
                    "version": getattr(plugin, "version", "未声明"),
                    "description": getattr(plugin, "description", ""),
                    "author": getattr(plugin, "author", ""),
                    "enabled": getattr(plugin, "enabled", True),
                }
            manifests[name] = manifest
        return manifests

    # ==================== 列表 ====================

    def _list(self) -> str:
        manifests = self._manifests()
        if not manifests:
            return "当前没有已加载的插件。"
        ranked = sorted(
            manifests.items(),
            key=lambda item: (item[1].get("priority", DEFAULT_PRIORITY), item[0]),
        )
        lines: list[str] = [f"🧩 已加载插件 {len(ranked)} 个（按优先级排序）："]
        for name, manifest in ranked:
            desc = manifest.get("description") or "无描述"
            priority = manifest.get("priority", DEFAULT_PRIORITY)
            lines.append(f"- {name} - {desc}（优先级 {priority}）")
        return "\n".join(lines)

    # ==================== 详情 ====================

    def _detail(self, name: str) -> str:
        manifests = self._manifests()
        manifest = manifests.get(name.lower()) or manifests.get(name)
        if manifest is None:
            return (f"未找到插件「{name}」，发送「插件列表」查看全部插件。")
        lines: list[str] = [f"🧩 插件详情：{name}"]
        lines.append(f"名称：{manifest.get('name', name)}")
        lines.append(f"版本：{manifest.get('version', '未声明')}")
        lines.append(f"描述：{manifest.get('description') or '无描述'}")
        lines.append(f"作者：{manifest.get('author') or '未声明'}")
        lines.append(f"优先级：{manifest.get('priority', DEFAULT_PRIORITY)}")
        lines.append(f"启用：{'是' if manifest.get('enabled', True) else '否'}")
        return "\n".join(lines)
