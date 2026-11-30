# -*- coding: utf-8 -*-
"""受限工作区插件（标准版）

在项目根 ``data/workspace`` 沙箱内读写文本文件（与 file_sender 共用同一沙箱）：
「写文件 <相对路径> <内容>」「读文件 <相对路径>」「工作区帮助」。
路径必须位于沙箱内，拒绝绝对路径与 ``..``；文件 IO 经 asyncio.to_thread 执行。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path, PurePosixPath

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

HELP_TEXT = (
    "📁 工作区命令：\n"
    "写文件 <相对路径> <内容> - 在工作区内写入文本文件（自动建子目录）\n"
    "读文件 <相对路径> - 读取工作区文件（超长自动截断）\n"
    "工作区帮助 - 显示本说明\n"
    "示例：写文件 notes/idea.txt 今天天气不错"
)


class WorkspacePlugin(PluginBase):
    """工作区插件：沙箱内文本文件读写"""

    MAX_READ_CHARS = 1000

    def __init__(self) -> None:
        super().__init__()
        self.name = "workspace"
        self.version = "2.0.0"
        self.description = "受限工作区：在 data/workspace 沙箱内读写文本文件"
        self.author = "rqh"
        # __file__ 为 plugins/workspace/main.py，parents[2] 即项目根目录
        self.root: Path = Path(__file__).resolve().parents[2] / "data" / "workspace"

    @filter_registry.group_server(prefixes=["写文件", "读文件", "工作区帮助"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理写文件 / 读文件 / 工作区帮助命令"""
        text: str = event.message.get_plain_text().strip()
        try:
            if text == "工作区帮助":
                reply = HELP_TEXT
            elif text.startswith("写文件"):
                reply = await self._write_file(text[len("写文件"):].strip())
            elif text.startswith("读文件"):
                reply = await self._read_file(text[len("读文件"):].strip())
            else:
                reply = "未识别的工作区命令。\n" + HELP_TEXT
        except Exception as e:
            logger.exception("工作区处理失败: %s", e)
            reply = f"工作区操作失败：{e}"
        await self.reply_with_event(event, reply)

    # ---------------- 沙箱防护 ----------------

    def _resolve_path(self, relative_path: str) -> Path:
        """把相对路径解析为沙箱内绝对路径；越界时抛 ValueError"""
        normalized = str(relative_path or "").strip().replace("\\", "/")
        path = PurePosixPath(normalized)
        if not normalized or path.is_absolute() or ".." in path.parts:
            raise ValueError("路径必须是工作区内的相对路径，不允许绝对路径或 ..")
        root = Path(self.root).resolve()
        target = (root / Path(*path.parts)).resolve()
        if target == root or root not in target.parents:
            raise ValueError("路径必须指向工作区内的文件")
        return target

    # ---------------- 命令实现 ----------------

    async def _write_file(self, args: str) -> str:
        """「写文件 <相对路径> <内容>」：覆盖写入沙箱内文本文件"""
        parts = args.split(maxsplit=1)
        if len(parts) < 2:
            return "格式：写文件 <相对路径> <内容>\n示例：写文件 notes/idea.txt 今天天气不错"
        # 只切一次：内容可含空格，保留剩余原文
        rel, content = parts[0], parts[1]
        if not content:
            return "写文件内容不能为空，格式：写文件 <相对路径> <内容>"
        try:
            target = self._resolve_path(rel)
        except ValueError as e:
            return f"写入失败：{e}"
        try:
            await asyncio.to_thread(self._write_sync, target, content)
        except OSError as e:
            return f"写入失败：{e}"
        return f"✅ 已写入（{len(content)} 字）：{target}"

    async def _read_file(self, rel: str) -> str:
        """「读文件 <相对路径>」：读取并截断返回"""
        if not rel:
            return "格式：读文件 <相对路径>"
        try:
            target = self._resolve_path(rel)
        except ValueError as e:
            return f"读取失败：{e}"
        if not await asyncio.to_thread(target.is_file):
            return f"文件不存在：{rel}（可先用「文件列表」查看工作区内容）"
        try:
            content = await asyncio.to_thread(self._read_sync, target)
        except OSError as e:
            return f"读取失败：{e}"
        if not content:
            return f"文件为空：{rel}"
        if len(content) > self.MAX_READ_CHARS:
            return (f"📄 {rel}（共 {len(content)} 字，已截断显示前 "
                    f"{self.MAX_READ_CHARS} 字）：\n{content[:self.MAX_READ_CHARS]}…")
        return f"📄 {rel}（{len(content)} 字）：\n{content}"

    # ---------------- 同步 IO（供线程池调用） ----------------

    @staticmethod
    def _write_sync(target: Path, content: str) -> None:
        """写文本文件（阻塞）"""
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="") as f:
            f.write(content)

    @staticmethod
    def _read_sync(target: Path) -> str:
        """读文本文件（阻塞）"""
        return target.read_text(encoding="utf-8", errors="replace")
