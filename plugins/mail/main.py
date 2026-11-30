"""邮件插件（标准版）：群内只读查询 agently-cli 邮箱（状态/列表/阅读/搜索/下载附件）。

外部 CLI（agently-cli）调用是阻塞的，统一通过 asyncio.to_thread 执行；
写操作（发送/回复/转发/删除）不暴露到群命令。
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import TYPE_CHECKING, Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

if TYPE_CHECKING:
    from pathlib import Path

from .core import (
    check_status,
    format_message_body,
    format_message_list,
    resolve_saved_path,
    run_cli,
)

logger = logging.getLogger(__name__)

MAX_REPLY_LEN = 3500  # 回复文本上限，超出后截断

HELP_TEXT = (
    "📬 邮件命令用法（只读）：\n"
    "邮件帮助 - 显示本说明\n"
    "邮件状态 - 检查 agently-cli 是否可用\n"
    "邮件 me - 查看当前授权账号\n"
    "邮件列表 [N] - 收件箱最近 N 封（默认 10，最多 20）\n"
    "邮件读 <邮件id> - 查看邮件正文\n"
    "邮件搜 <关键词> - 搜索邮件\n"
    "邮件下载 <邮件id> <附件id> - 下载附件到插件数据目录\n"
    "注：发送/回复/转发/删除等写操作不支持群命令。"
)


class MailPlugin(PluginBase):
    """邮件只读命令插件：通过 agently-cli 查询邮箱"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "mail"
        self.version = "2.0.0"
        self.description = "邮件只读助手：基于 agently-cli 查看状态/收件箱/读邮件/搜索/下载附件"
        self.author = "rqh"
        self._attachments_dir: Path | None = None

    async def on_load(self, api: Any, event_bus: Any, plugin_dir: Any = None) -> None:
        """加载时初始化附件下载目录"""
        await super().on_load(api, event_bus, plugin_dir)
        self._attachments_dir = self._resolve_plugin_dir() / "data" / "downloads"
        self._attachments_dir.mkdir(parents=True, exist_ok=True)

    @filter_registry.group_server(prefixes=["邮件"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """分发「邮件 <子命令>」命令"""
        text: str = event.message.get_plain_text().strip()
        try:
            reply: str = await self._dispatch(text)
        except Exception as exc:  # 错误不外抛，返回可读提示
            logger.error(f"邮件命令执行异常: {exc}", exc_info=True)
            reply = f"邮件功能异常：{exc}"
        await self.reply_with_event(event, reply[:MAX_REPLY_LEN])

    # ---------------- 子命令分发 ----------------

    async def _dispatch(self, text: str) -> str:
        rest = text[len("邮件"):].strip()
        parts = rest.split()
        if not parts or parts[0] in ("帮助", "help", "?"):
            return HELP_TEXT

        sub = parts[0].lower()
        args = parts[1:]

        if sub == "状态":
            return await asyncio.to_thread(check_status)
        if sub == "me":
            return await self._me()
        if sub == "列表":
            return await self._list(args)
        if sub == "读":
            return await self._read(args)
        if sub == "搜":
            keyword = rest[len(parts[0]):].strip()
            return await self._search(keyword)
        if sub == "下载":
            return await self._download(args)
        return f"未知子命令「{parts[0]}」\n\n{HELP_TEXT}"

    # ---------------- 各子命令实现 ----------------

    async def _me(self) -> str:
        ok, text, _payload = await asyncio.to_thread(run_cli, ["+me"])
        if not ok:
            return self._fail(text)
        return f"👤 当前邮箱账号\n{text[:800]}"

    async def _list(self, args: list[str]) -> str:
        limit = 10
        if args:
            try:
                limit = max(1, min(int(args[0]), 20))
            except ValueError:
                return "邮件列表的数量须为数字，如：邮件列表 5"
        ok, text, payload = await asyncio.to_thread(
            run_cli, ["message", "+list", "--limit", str(limit)]
        )
        if not ok:
            return self._fail(text)
        return f"📥 收件箱最近 {limit} 封\n{format_message_list(payload)}"

    async def _read(self, args: list[str]) -> str:
        if not args:
            return "格式：邮件读 <邮件id>（id 可从「邮件列表」获取，如 msg_xxx）"
        ok, text, payload = await asyncio.to_thread(
            run_cli, ["message", "+read", "--id", args[0]]
        )
        if not ok:
            return self._fail(text)
        return f"📖 邮件 {args[0]}\n{format_message_body(payload)}"

    async def _search(self, keyword: str) -> str:
        if not keyword:
            return "格式：邮件搜 <关键词>"
        ok, text, payload = await asyncio.to_thread(
            run_cli, ["message", "+search", "--q", keyword]
        )
        if not ok:
            return self._fail(text)
        return f"🔍 搜索「{keyword}」\n{format_message_list(payload)}"

    async def _download(self, args: list[str]) -> str:
        if len(args) < 2:
            return "格式：邮件下载 <邮件id> <附件id>（如：邮件下载 msg_xxx att_xxx）"
        output_dir = str(self.attachments_dir)
        ok, text, payload = await asyncio.to_thread(
            run_cli,
            ["attachment", "+download", "--msg", args[0], "--att", args[1],
             "--output", output_dir],
        )
        if not ok:
            return self._fail(text)
        path = resolve_saved_path(payload)
        if path and os.path.isfile(path):
            return f"📎 附件已下载：{path}"
        return f"⚠️ 附件下载结果无法确认落盘路径，CLI 输出：\n{text[:600]}"

    # ---------------- 辅助 ----------------

    @property
    def attachments_dir(self) -> Path:
        """附件下载目录：插件目录下 data/downloads（on_load 时已创建）"""
        if self._attachments_dir is None:
            self._attachments_dir = self._resolve_plugin_dir() / "data" / "downloads"
            self._attachments_dir.mkdir(parents=True, exist_ok=True)
        return self._attachments_dir

    @staticmethod
    def _fail(text: str) -> str:
        return f"❌ {text}"
