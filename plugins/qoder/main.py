"""Qoder 插件（标准版）：群内用「qoder <任务描述>」调用 Qoder Agent 执行编码任务。

qodercn-agent-sdk 为可选依赖，未安装时返回安装提示；
SDK 调用阻塞耗时较长，统一通过 asyncio.to_thread 在线程中执行。
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

from .core import INSTALL_HINT, format_result, run_qoder

logger = logging.getLogger(__name__)

MAX_REPLY_LEN = 3500      # 回复文本上限，超出后截断
DEFAULT_TIMEOUT = 180.0   # 单次任务超时（秒）

HELP_TEXT = (
    "🤖 Qoder 用法：\n"
    "qoder <任务描述> - 让 Qoder Agent 在工作区执行编码任务（默认只读）\n"
    "qoder帮助 - 显示本说明\n"
    "工作区：项目 data/workspace 目录；任务可能耗时数分钟，请耐心等待。\n"
    f"需安装 qodercn-agent-sdk 并配置认证（安装：{INSTALL_HINT.split('，请执行：')[-1]}）。"
)


class QoderPlugin(PluginBase):
    """Qoder Agent 编码任务插件"""

    PREFIX = "qoder"

    def __init__(self) -> None:
        super().__init__()
        self.name = "qoder"
        self.version = "2.0.0"
        self.description = "Qoder Agent 编码任务：通过 qodercn-agent-sdk 在工作区执行代码类任务"
        self.author = "rqh"
        self.auth_file: Path | None = None
        self.workdir: Path | None = None

    async def on_load(self, api: Any, event_bus: Any, plugin_dir: Any = None) -> None:
        """加载时初始化认证文件与工作区目录"""
        await super().on_load(api, event_bus, plugin_dir)
        self.auth_file = self._resolve_plugin_dir() / "data" / "auth.json"
        self.workdir = Path(__file__).resolve().parents[2] / "data" / "workspace"
        self.workdir.mkdir(parents=True, exist_ok=True)

    @filter_registry.group_server(prefixes=["qoder"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理 qoder 任务命令"""
        text: str = event.message.get_plain_text().strip()
        prompt = text[len(self.PREFIX):].strip()
        try:
            if not prompt or prompt.lower() in ("帮助", "help", "?"):
                reply: str = HELP_TEXT
            elif self.workdir is None or self.auth_file is None:
                reply = "Qoder 插件尚未完成初始化，请稍后再试或重新加载插件。"
            else:
                result = await asyncio.to_thread(
                    run_qoder, prompt, self.auth_file, self.workdir,
                    timeout=DEFAULT_TIMEOUT,
                )
                reply = format_result(result, prompt, max_len=3000)
        except Exception as exc:  # 错误不外抛，返回可读提示
            logger.error(f"qoder 命令执行异常: {exc}", exc_info=True)
            reply = f"Qoder 功能异常：{exc}"
        await self.reply_with_event(event, reply[:MAX_REPLY_LEN])
