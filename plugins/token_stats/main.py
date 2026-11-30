"""Token 用量统计插件（标准版）

读取插件目录 ``data/token_stats`` 下的 *.jsonl 用量记录文件，
字段按旧格式尽力兼容（model / tokens / total_tokens / prompt_tokens /
completion_tokens / usage.total_tokens / date / time / timestamp）。
报告框架移植自旧 core.py 的 build_report。
"""

from __future__ import annotations

import asyncio
import glob
import json
import logging
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 7
MAX_DAYS = 60
TOP_N = 5

HELP_TEXT = (
    "📊 用量命令：\n"
    "用量 - 统计最近 7 天\n"
    "用量 <天数> - 统计最近 N 天（上限 60）\n"
    "用量 all - 统计全部留存数据\n"
    "用量帮助 - 显示本说明\n"
    "数据源：插件目录 data/token_stats/ 下的 *.jsonl 用量记录"
)


class TokenStatsPlugin(PluginBase):
    """JSONL 用量账本统计器"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "token_stats"
        self.version = "2.0.0"
        self.description = "Token 用量统计：读取本地 JSONL 用量账本，按模型/日期汇总"
        self.author = "rqh"

    @filter_registry.group_server(prefixes=["用量"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理用量统计命令"""
        text: str = event.message.get_plain_text().strip()
        if text == "用量帮助":
            reply: str = HELP_TEXT
        else:
            args = text[len("用量"):].strip()
            try:
                reply = await self.build_report(args)
            except Exception as e:  # 兜底：不向宿主抛异常
                logger.warning("用量统计失败：%s", e)
                reply = f"用量统计失败：{e}"
        await self.reply_with_event(event, reply)

    # ==================== 统计 ====================

    async def build_report(self, args: str = "") -> str:
        days = self._parse_days(args)
        rows = await self._load_rows(days)

        lines: list[str] = ["📊 Token 用量", "─" * 24]
        if rows is None or not rows:
            lines.append(f"未读取到网关用量数据（目录：{os.path.abspath(self._dir_path())}），"
                         f"将 JSONL 用量文件放入该目录后可再试")
            return "\n".join(lines)

        start, end = rows[0]["date"], rows[-1]["date"]
        lines.append(f"范围：{self._range_label(days, start, end)}")
        total_calls = len(rows)
        total_tokens = sum(r["tokens"] for r in rows)
        lines += ["", f"记录条数：{self._fmt(total_calls)}",
                  f"合计 token：{self._fmt(total_tokens)}"]

        by_model: defaultdict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "tokens": 0})
        by_date: defaultdict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "tokens": 0})
        for r in rows:
            m = by_model[r["model"]]
            m["calls"] += 1
            m["tokens"] += r["tokens"]
            d = by_date[r["date"] or "未知日期"]
            d["calls"] += 1
            d["tokens"] += r["tokens"]

        lines += ["", "按模型："]
        ranked = sorted(by_model.items(), key=lambda kv: kv[1]["tokens"], reverse=True)
        for name, bucket in ranked[:TOP_N]:
            lines.append(f"- {name}：{self._fmt(bucket['calls'])} 条 / {self._fmt(bucket['tokens'])} token")
        if len(ranked) > TOP_N:
            lines.append(f"- 其余 {len(ranked) - TOP_N} 个模型略")

        lines += ["", "按日期："]
        dated = sorted(by_date.items(), key=lambda kv: kv[0], reverse=True)
        for day, bucket in dated[:TOP_N]:
            lines.append(f"- {day}：{self._fmt(bucket['calls'])} 条 / {self._fmt(bucket['tokens'])} token")
        if len(dated) > TOP_N:
            lines.append(f"- 其余 {len(dated) - TOP_N} 天略")

        lines += ["", "用法：用量 [天数|all]"]
        return "\n".join(lines)

    # ==================== 数据读取 ====================

    def _dir_path(self) -> Path:
        """用量记录目录：<插件目录>/data/token_stats"""
        return self._resolve_plugin_dir() / "data" / "token_stats"

    async def _load_rows(self, days: int) -> list[dict[str, Any]]:
        """扫描目录下 *.jsonl（在线程池中执行），解析为 [{model, tokens, date}]"""
        return await asyncio.to_thread(self._load_rows_sync, days)

    def _load_rows_sync(self, days: int) -> list[dict[str, Any]]:
        """同步扫描并解析用量记录文件，按日期升序"""
        rows: list[dict[str, Any]] = []
        for path in sorted(glob.glob(os.path.join(self._dir_path(), "*.jsonl"))):
            try:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        tokens = self._row_tokens(obj)
                        if tokens <= 0:
                            continue
                        rows.append({"model": str(obj.get("model") or obj.get("model_name") or "未知模型"),
                                     "tokens": tokens,
                                     "date": self._row_date(obj)})
            except OSError as e:
                logger.warning("读取用量文件失败 %s：%s", path, e)
        if days > 0:
            floor = (date.today() - timedelta(days=days - 1)).isoformat()
            rows = [r for r in rows if not r["date"] or r["date"] >= floor]
        rows.sort(key=lambda r: r["date"])
        return rows

    @staticmethod
    def _row_tokens(row: dict[str, Any]) -> int:
        """按旧格式尽力兼容提取 token 数"""
        for key in ("tokens", "total_tokens"):
            v = row.get(key)
            if isinstance(v, (int, float)) and v > 0:
                return int(v)
        usage = row.get("usage")
        if isinstance(usage, dict):
            v = usage.get("total_tokens")
            if isinstance(v, (int, float)) and v > 0:
                return int(v)
        total = 0
        for key in ("prompt_tokens", "completion_tokens"):
            v = row.get(key)
            if isinstance(v, (int, float)) and v > 0:
                total += int(v)
        return total

    @staticmethod
    def _row_date(row: dict[str, Any]) -> str:
        """提取记录日期（YYYY-MM-DD），解析失败返回空串"""
        for key in ("date", "day"):
            m = re.search(r"\d{4}-\d{2}-\d{2}", str(row.get(key) or ""))
            if m:
                return m.group(0)
        for key in ("time", "timestamp", "created_at"):
            v = row.get(key)
            if isinstance(v, (int, float)) and v > 0:
                try:
                    return datetime.fromtimestamp(v).strftime("%Y-%m-%d")
                except (OverflowError, OSError, ValueError):
                    continue
            m = re.search(r"\d{4}-\d{2}-\d{2}", str(v or ""))
            if m:
                return m.group(0)
        return ""

    # ==================== 展示辅助 ====================

    @staticmethod
    def _parse_days(args: str) -> int:
        """解析统计范围：空 → 7 天；all → 全部；数字 → 最近 N 天"""
        raw = (args or "").strip().lower()
        if not raw:
            return DEFAULT_DAYS
        first = raw.split()[0]
        if first in ("all", "全部"):
            return 0
        if first.isdigit():
            return min(MAX_DAYS, max(1, int(first)))
        return DEFAULT_DAYS

    @staticmethod
    def _range_label(days: int, start: str, end: str) -> str:
        if days == 0:
            return f"全部（{start} ~ {end}）" if start else "全部"
        if days == 1:
            return f"今天（{end}）" if end else "今天"
        return f"最近 {days} 天（{start} ~ {end}）"

    @staticmethod
    def _fmt(n: int) -> str:
        return f"{int(n):,}"
