"""打卡插件（标准版）

机器人自建打卡记录：数据落在插件目录 ``data/records.json``，
结构为 ``{group_id: {user_id: {"name": 用户名, "dates": ["YYYY-MM-DD", ...]}}}``，
同一用户同一天只记一次。
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

DATA_FILE = "data/records.json"

HELP_TEXT = (
    "📅 打卡命令：\n"
    "打卡 / 签到 - 记录今日打卡\n"
    "打卡排行 - 本群累计打卡天数 Top5\n"
    "打卡帮助 - 显示本说明"
)


class CheckinPlugin(PluginBase):
    """打卡插件：记录、连续天数计算与排行"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "checkin"
        self.version = "2.0.0"
        self.description = "群打卡：机器人自建打卡记录、连续天数与排行榜"
        self.author = "rqh"
        self._records: dict[str, Any] = {}

    async def on_load(self, api: Any, event_bus: Any, plugin_dir: Any = None) -> None:
        """加载时读取历史打卡数据"""
        await super().on_load(api, event_bus, plugin_dir)
        self._records = await self.safe_load_data(DATA_FILE)

    @filter_registry.group_server(prefixes=["打卡", "签到"])
    async def handle_checkin(self, event: GroupMessageEvent) -> None:
        """处理打卡 / 排行 / 帮助命令"""
        text: str = event.message.get_plain_text().strip()
        if text in ("打卡帮助", "签到帮助"):
            reply: str = HELP_TEXT
        elif text in ("打卡排行", "签到排行"):
            reply = self._ranking(event.group_id)
        elif text in ("打卡", "签到"):
            reply = await self._checkin(event)
        else:
            reply = "未识别的打卡命令。\n" + HELP_TEXT
        await self.reply_with_event(event, reply)

    # ---------------- 打卡 ----------------

    async def _checkin(self, event: GroupMessageEvent) -> str:
        today: str = date.today().isoformat()
        group: dict[str, Any] = self._records.setdefault(str(event.group_id), {})
        rec: dict[str, Any] = group.setdefault(
            str(event.user_id), {"name": "", "dates": []}
        )
        rec["name"] = event.user_name or rec.get("name") or str(event.user_id)

        dates: list[str] = rec.setdefault("dates", [])
        first_time: bool = today not in dates
        if first_time:
            dates.append(today)
            dates.sort()
            await self.safe_save_data(self._records, DATA_FILE)

        streak: int = self._streak(dates)
        total: int = len(dates)
        today_count: int = sum(
            1 for r in group.values() if today in r.get("dates", [])
        )
        if not first_time:
            return (
                f"今天已经打过卡啦，不用重复打卡~\n"
                f"连续 {streak} 天，累计 {total} 天；本群今日 {today_count} 人打卡"
            )
        return (
            f"今日已为你记录打卡 ✅\n"
            f"连续 {streak} 天，累计 {total} 天；本群今日 {today_count} 人打卡"
        )

    # ---------------- 排行 ----------------

    def _ranking(self, group_id: int) -> str:
        group: dict[str, Any] = self._records.get(str(group_id), {})
        if not group:
            return "本群还没有人打卡，快来抢第一个吧~"
        ranked = sorted(
            group.items(),
            key=lambda kv: (len(kv[1].get("dates", [])), kv[0]),
            reverse=True,
        )[:5]
        lines: list[str] = ["🏆 本群打卡排行（累计天数 Top5）"]
        for idx, (uid, rec) in enumerate(ranked, 1):
            name: str = rec.get("name") or uid
            total: int = len(rec.get("dates", []))
            streak: int = self._streak(rec.get("dates", []))
            lines.append(f"{idx}. {name}：累计 {total} 天，连续 {streak} 天")
        lines.append(f"\n共 {len(group)} 人参与打卡")
        return "\n".join(lines)

    # ---------------- 工具方法 ----------------

    @staticmethod
    def _streak(dates: list[str]) -> int:
        """连续天数：从最近一次打卡日往前连续的天数"""
        if not dates:
            return 0
        try:
            days: list[date] = sorted({date.fromisoformat(d) for d in dates})
        except ValueError:
            return len(dates)
        streak: int = 1
        cursor: date = days[-1]
        for d in reversed(days[:-1]):
            if d == cursor - timedelta(days=1):
                streak += 1
                cursor = d
            else:
                break
        return streak
