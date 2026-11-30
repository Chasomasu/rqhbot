"""今天吃什么插件（标准版）

基于插件目录 ``dishes.json`` 报菜名词库随机推荐餐食，按餐次分为
早餐/午餐/下午茶/晚餐/夜宵/米饭 六个池。``吃什么`` 按当前时段推荐，
``吃什么 早餐`` 等可指定餐次；菜库缺失或损坏时返回空池而非崩溃。
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
from datetime import datetime
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

# 餐次 -> 时段（小时区间，用于 `吃什么` 按当前时间推荐）
_MEAL_HOURS: tuple[tuple[str, range], ...] = (
    ("早餐", range(5, 10)),
    ("午餐", range(10, 14)),
    ("下午茶", range(14, 17)),
    ("晚餐", range(17, 22)),
    ("夜宵", range(22, 24)),
    ("夜宵", range(0, 5)),
)

# 指定餐次的别名
_MEAL_ALIASES: dict[str, str] = {
    "早": "早餐", "早餐": "早餐", "早饭": "早餐",
    "午": "午餐", "午餐": "午餐", "午饭": "午餐", "中": "午餐", "中午": "午餐",
    "下午茶": "下午茶", "下午": "下午茶",
    "晚": "晚餐", "晚餐": "晚餐", "晚饭": "晚餐",
    "夜宵": "夜宵", "宵夜": "夜宵", "夜": "夜宵",
    "饭": "米饭", "米饭": "米饭", "盖饭": "米饭",
}

# 这些餐次本就是正餐，抽取时并入米饭池
_MERGE_RICE: tuple[str, ...] = ("午餐", "晚餐")

HELP_TEXT = (
    "🍽️ 吃什么命令：\n"
    "吃什么 - 按当前时段推荐一餐\n"
    "吃什么 早餐/午餐/下午茶/晚餐/夜宵 - 指定餐次推荐\n"
    "吃什么 饭 - 从各类盖饭/烩饭/拌饭里挑一道\n"
    "吃什么帮助 - 显示本说明"
)


class EatPlugin(PluginBase):
    """吃什么插件：按时段选池、池内随机抽一道"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "eat"
        self.version = "2.0.0"
        self.description = "今天吃什么：从报菜名词库随机推荐餐食"
        self.author = "rqh"
        self._dishes: dict[str, Any] = {}

    async def on_load(self, api: Any, event_bus: Any, plugin_dir: Any = None) -> None:
        """加载时读取插件目录下的菜库 dishes.json"""
        await super().on_load(api, event_bus, plugin_dir)
        self._dishes = await self._load_dishes()

    @filter_registry.group_server(prefixes=["吃什么", "吃啥", "今天吃什么"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理吃什么 / 指定餐次 / 帮助命令"""
        text: str = event.message.get_plain_text().strip()
        if text in ("吃什么帮助", "吃啥帮助", "今天吃什么帮助"):
            reply: str = HELP_TEXT
        else:
            # 剥离命令前缀，剩余部分当作餐次别名（如「吃什么 晚餐」）
            rest = text
            for prefix in ("今天吃什么", "吃什么", "吃啥"):
                if rest.startswith(prefix):
                    rest = rest[len(prefix):].strip()
                    break

            if rest:
                meal = _MEAL_ALIASES.get(rest)
                if meal is None:
                    reply = f"没有「{rest}」这一餐哦~\n{HELP_TEXT}"
                else:
                    reply = self._pick(meal)
            else:
                reply = self._pick(self._current_meal())
        await self.reply_with_event(event, reply)

    # ---------------- 内部实现 ----------------

    @staticmethod
    def _current_meal() -> str:
        """按当前小时确定餐次，未命中默认晚餐"""
        hour = datetime.now().hour
        for meal, hours in _MEAL_HOURS:
            if hour in hours:
                return meal
        return "晚餐"

    def _pick(self, meal: str) -> str:
        pool = self._pool(meal)
        if not pool:
            return f"菜库里还没有{meal}的菜，先饿一会儿吧~"
        label = "今天吃" if meal == "米饭" else f"今天的{meal}"
        return f"🍽️ {label}：{random.choice(pool)}"

    def _pool(self, meal: str) -> list[str]:
        """餐次菜池：午餐/晚餐并入米饭池"""
        pool: list[str] = list(self._dishes.get(meal) or [])
        if meal in _MERGE_RICE:
            pool += self._dishes.get("米饭") or []
        return pool

    async def _load_dishes(self) -> dict[str, Any]:
        """读取插件目录 dishes.json，缺失或损坏时返回空结构"""
        path = self._resolve_plugin_dir() / "dishes.json"
        try:
            data = await asyncio.to_thread(path.read_text, "utf-8")
            loaded = json.loads(data)
            return loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError) as e:
            logger.warning("菜库读取失败：%s", e)
            return {}
