# -*- coding: utf-8 -*-
"""搜索插件（标准版）

「搜索 <关键词>」使用 DuckDuckGo（ddgs）搜索并返回前 5 条结果，
「搜索帮助」显示用法。网络请求为阻塞调用，统一经 asyncio.to_thread 执行。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

from .core import duckduckgo_search, format_results

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "🔍 搜索命令：\n"
    "搜索 <关键词> - 使用 DuckDuckGo 搜索，返回前 5 条结果\n"
    "搜索帮助 - 显示本说明\n"
    "示例：搜索 Python 教程"
)


class SearchPlugin(PluginBase):
    """搜索插件：DuckDuckGo 关键词搜索"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "search"
        self.version = "2.0.0"
        self.description = "搜索：DuckDuckGo 关键词搜索，返回前 5 条结果"
        self.author = "rqh"

    @filter_registry.group_server(prefixes=["搜索"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理搜索 / 搜索帮助命令"""
        text: str = event.message.get_plain_text().strip()
        if text == "搜索帮助":
            reply: str = HELP_TEXT
        else:
            query = text[len("搜索"):].strip()
            if not query:
                reply = HELP_TEXT
            else:
                reply = await self._search(query)
        await self.reply_with_event(event, reply)

    # ---------------- 内部实现 ----------------

    async def _search(self, query: str) -> str:
        """执行搜索并格式化结果；依赖缺失或网络失败时返回友好提示"""
        try:
            results: list[dict[str, Any]] = await asyncio.to_thread(
                duckduckgo_search, query, num_results=5
            )
        except ImportError:
            return "搜索功能缺少依赖 ddgs，请安装：\npip install ddgs"
        except Exception as e:
            logger.warning("搜索失败: %s", e)
            return f"搜索失败：{e}\n请稍后重试。"
        return format_results(query, results)
