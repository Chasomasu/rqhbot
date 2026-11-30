# -*- coding: utf-8 -*-
"""网页插件（标准版）

「网页 <url>」抓取网页标题与正文（仅 http/https，禁止内网地址），
「网页帮助」显示用法。抓取为阻塞调用，统一经 asyncio.to_thread 执行。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

from .core import check_url_safety, fetch_page

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "🌐 网页命令：\n"
    "网页 <url> - 抓取网页标题与正文（仅 http/https，禁止内网地址）\n"
    "网页帮助 - 显示本说明\n"
    "示例：网页 https://example.com"
)


class WebpagePlugin(PluginBase):
    """网页插件：抓取指定 URL 的标题与正文"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "webpage"
        self.version = "2.0.0"
        self.description = "网页：抓取指定 URL 的标题与正文文本"
        self.author = "rqh"

    @filter_registry.group_server(prefixes=["网页"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理网页 / 网页帮助命令"""
        text: str = event.message.get_plain_text().strip()
        if text == "网页帮助":
            reply: str = HELP_TEXT
        else:
            url = text[len("网页"):].strip()
            if not url:
                reply = HELP_TEXT
            else:
                reply = await self._fetch(url)
        await self.reply_with_event(event, reply)

    # ---------------- 内部实现 ----------------

    async def _fetch(self, url: str) -> str:
        """校验并抓取网页；依赖缺失或抓取失败时返回友好提示"""
        ok, reason = check_url_safety(url)
        if not ok:
            return f"URL 校验不通过：{reason}"
        try:
            page: dict[str, Any] = await asyncio.to_thread(fetch_page, url, max_length=600)
        except ImportError:
            return "网页抓取缺少依赖，请安装：\npip install requests beautifulsoup4"
        except Exception as e:
            logger.warning("网页抓取失败: %s", e)
            return f"网页抓取失败：{e}\n请稍后重试。"
        if not page["ok"]:
            return f"网页抓取失败：{page['error']}\n链接：{url}"
        title: str = page["title"] or "无标题"
        return f"🌐 {title}\n链接：{url}\n\n{page['text']}"
