# -*- coding: utf-8 -*-
"""截图插件（标准版）

「截图 <url>」用 Playwright 无头浏览器整页截图并保存到插件目录，
「截图帮助」显示用法。截图与 URL 校验均为阻塞调用，统一经 asyncio.to_thread 执行。
"""

from __future__ import annotations

import asyncio
import logging

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

from .core import capture_screenshot, check_url_safety

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "📸 截图命令：\n"
    "截图 <url> - 对网页整页截图并保存到本地（仅 http/https，禁止内网地址）\n"
    "截图帮助 - 显示本说明\n"
    "示例：截图 https://example.com"
)


class ScreenshotPlugin(PluginBase):
    """截图插件：Playwright 无头浏览器网页截图"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "screenshot"
        self.version = "2.0.0"
        self.description = "截图：Playwright 无头浏览器对网页截图并保存到本地"
        self.author = "rqh"

    @filter_registry.group_server(prefixes=["截图"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理截图 / 截图帮助命令"""
        text: str = event.message.get_plain_text().strip()
        if text == "截图帮助":
            reply: str = HELP_TEXT
        else:
            url = text[len("截图"):].strip()
            if not url:
                reply = HELP_TEXT
            else:
                reply = await self._capture(url)
        await self.reply_with_event(event, reply)

    # ---------------- 内部实现 ----------------

    async def _capture(self, url: str) -> str:
        """校验并截图；依赖缺失或截图失败时返回友好提示"""
        ok, reason = await asyncio.to_thread(check_url_safety, url)
        if not ok:
            return f"URL 校验不通过：{reason}"
        output_dir = str(self._resolve_plugin_dir() / "data" / "screenshots")
        try:
            path = await asyncio.to_thread(capture_screenshot, url, output_dir)
        except ImportError as e:
            return str(e)
        except Exception as e:
            logger.warning("截图失败: %s", e)
            return f"截图失败：{e}\n请检查网址是否可访问或稍后重试。"
        return (
            f"✅ 截图已保存（当前 QQ 频道暂不支持直接发图）\n"
            f"文件路径：{path}"
        )
