# -*- coding: utf-8 -*-
"""主题日记插件（标准版）

自动记录群消息到插件目录 ``data/<group_id>/<YYYY-MM-DD>.jsonl``，
支持按日期 / 关键词 / 主题查询。查询命令本身不写入日记。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

# 日记查询命令前缀（必须以此开头才视为日记命令，避免与「爬」「查词」等抢词）
QUERY_PREFIXES = ("日记", "查日记", "搜索日记", "日记主题")

# 主题判定关键词
TOPIC_KEYWORDS = {
    "AI与模型": ("模型", "ai", "AI", "gpt", "GPT", "qwen", "Qwen", "deepseek", "DeepSeek", "api", "API"),
    "代码与开发": ("代码", "bug", "Bug", "插件", "函数", "报错", "修复", "开发", "github", "GitHub"),
    "群聊日常": ("早", "晚安", "吃", "睡", "摸鱼", "聊天", "日常"),
    "图片与表情": ("[图片", "[表情", "表情包", "骰子", "猜拳", "戳一戳"),
}

# 日记帮助文本
HELP_TEXT = (
    "📘 主题日记帮助：\n"
    "日记 - 查看最近3天日记\n"
    "日记 YYYY-MM-DD - 按日期查看（如 日记 2026-09-28）\n"
    "查日记 [YYYY-MM-DD] - 同上\n"
    "搜索日记 关键词 - 全文搜索日记\n"
    "日记主题 - 列出所有主题\n"
    "日记主题 主题名 - 按主题查看\n"
    "日记帮助 - 显示本帮助"
)


class DiaryPlugin(PluginBase):
    """主题日记插件：记录群消息并支持查询"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "diary"
        self.version = "2.0.0"
        self.description = "主题日记：自动记录群消息，支持按日期/关键词/主题查询"
        self.author = "rqh"

    # ==================== 消息处理 ====================

    @filter_registry.group_server()
    async def handle(self, event: GroupMessageEvent) -> None:
        """记录每条群消息；查询命令则返回查询结果而不写入日记"""
        text: str = event.message.get_plain_text().strip()
        if not text:
            return
        if text.startswith(QUERY_PREFIXES):
            reply: str = await self._handle_query(event.group_id, text)
            await self.reply_with_event(event, reply)
            return
        self.create_task(self._record(text, event.group_id, event.user_id, event.user_name))

    async def _handle_query(self, group_id: int, text: str) -> str:
        """处理日记查询命令：按长前缀优先分派"""
        try:
            if text.startswith("搜索日记"):
                return await self._search(str(group_id), text[len("搜索日记"):].strip())
            if text.startswith("日记主题"):
                return await self._search_by_topic(str(group_id), text[len("日记主题"):].strip())
            if text.startswith("查日记"):
                return await self._read_by_date(str(group_id), text[len("查日记"):].strip())
            # 其余为「日记」开头：帮助或按日期查看
            arg = text[len("日记"):].strip()
            if arg in ("帮助", "help", "Help", "HELP"):
                return HELP_TEXT
            return await self._read_by_date(str(group_id), arg)
        except Exception as e:
            return f"查询日记时出错: {e}"

    # ==================== 记录 ====================

    async def _record(self, text: str, group_id: int, user_id: int, username: str) -> None:
        """记录一条群消息进日记，任何情况下都不抛异常"""
        try:
            await asyncio.to_thread(
                self._record_sync, text, str(group_id), str(user_id), username
            )
        except Exception:
            return  # 记录失败不影响主流程

    def _record_sync(self, text: str, group_id: str, user_id: str, username: str) -> None:
        """同步写日记文件：按天写入 <日期>.jsonl（逐行追加，O(1)）"""
        text = (text or "").strip()
        if not text or not group_id:
            return
        now = datetime.now()
        directory = self._resolve_plugin_dir() / "data" / group_id
        path = directory / (now.strftime("%Y-%m-%d") + ".jsonl")
        os.makedirs(directory, exist_ok=True)
        entry = {
            "time": now.strftime("%H:%M:%S"),
            "topic": self._detect_topic(text),
            "user_id": str(user_id or ""),
            "username": str(username or user_id or ""),
            "text": text,
        }
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # ==================== 查询（文件 IO 走线程池） ====================

    async def _read_by_date(self, group_id: str, date_str: str) -> str:
        """按日期读取日记；无日期则返回最近 3 天摘要"""
        if not date_str:
            blocks: list[str] = []
            for date in (await asyncio.to_thread(self._list_dates, group_id))[:3]:
                entries = await asyncio.to_thread(self._load_entries, group_id, date)
                if not entries:
                    continue
                blocks.append(self._clip(self._format_day(date, entries), 800))
            if not blocks:
                return "暂无日记记录"
            return self._clip("\n\n".join(blocks), 1500)

        # 解析日期
        try:
            target = datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            return "❌ 日期格式错误，应为 YYYY-MM-DD（如 2026-08-27）"
        date = target.strftime("%Y-%m-%d")
        entries = await asyncio.to_thread(self._load_entries, group_id, date)
        if not entries:
            return f"❌ 未找到 {date} 的日记"
        return self._clip(self._format_day(date, entries), 1500)

    async def _search(self, group_id: str, keyword: str) -> str:
        """全文搜索日记"""
        if not keyword:
            return "请提供搜索关键词，如：搜索日记 bug"

        matches: list[tuple[str, str]] = []  # (日期, 展示行)
        for date in await asyncio.to_thread(self._list_dates, group_id):
            entries = await asyncio.to_thread(self._load_entries, group_id, date)
            for entry in entries:
                body = str(entry.get("text", ""))
                name = str(entry.get("username", ""))
                if keyword in body or keyword in name:
                    matches.append((date, self._entry_line(entry)))
                    if len(matches) >= 20:
                        break
            if len(matches) >= 20:
                break

        if not matches:
            return f"🔍 未找到包含「{keyword}」的日记记录"

        lines: list[str] = [f"🔍 搜索「{keyword}」找到 {len(matches)} 条记录："]
        prev_date: str | None = None
        for date, line in matches:
            if date != prev_date:
                lines.append(f"\n📅 {date}")
                prev_date = date
            lines.append(f"   {line}")
        return self._clip("\n".join(lines), 1500)

    async def _search_by_topic(self, group_id: str, topic: str) -> str:
        """按主题搜索日记"""
        files = await asyncio.to_thread(self._list_dates, group_id)

        if not topic:
            # 未指定主题则列出全部可用主题
            topics: set[str] = set()
            for date in files:
                entries = await asyncio.to_thread(self._load_entries, group_id, date)
                for entry in entries:
                    t = str(entry.get("topic", "")).strip()
                    if t:
                        topics.add(t)
            if not topics:
                return "暂无主题记录"
            return "📚 可用主题：\n" + "\n".join(f"- {t}" for t in sorted(topics))

        matches: list[tuple[str, str]] = []
        for date in files:
            entries = await asyncio.to_thread(self._load_entries, group_id, date)
            for entry in entries:
                if str(entry.get("topic", "")).strip() == topic:
                    matches.append((date, self._entry_line(entry)))
                    if len(matches) >= 20:
                        break
            if len(matches) >= 20:
                break

        if not matches:
            return f"📚 未找到主题「{topic}」的日记记录"

        lines: list[str] = [f"📚 主题「{topic}」找到 {len(matches)} 条记录："]
        prev_date: str | None = None
        for date, line in matches:
            if date != prev_date:
                lines.append(f"\n📅 {date}")
                prev_date = date
            lines.append(f"   {line}")
        return self._clip("\n".join(lines), 1500)

    # ==================== 同步辅助 ====================

    @staticmethod
    def _detect_topic(content: str) -> str:
        """按关键词判定消息主题"""
        for topic, keywords in TOPIC_KEYWORDS.items():
            if any(keyword in content for keyword in keywords):
                return topic
        if re.search(r"https?://|www\.", content, re.IGNORECASE):
            return "链接与资料"
        if re.search(r"[?？]$|怎么|为什么|如何|能不能|可不可以", content):
            return "问题与讨论"
        return "未分类记录"

    def _list_dates(self, group_id: str) -> list[str]:
        """列出该群所有有记录的日期，按日期倒序"""
        directory = self._resolve_plugin_dir() / "data" / str(group_id or "")
        if not directory.is_dir():
            return []
        dates: set[str] = set()
        for name in os.listdir(directory):
            base, ext = os.path.splitext(name)
            if ext in (".json", ".jsonl"):
                dates.add(base)
        return sorted(dates, reverse=True)

    def _load_entries(self, group_id: str, date: str) -> list[dict[str, Any]]:
        """读取某天的条目列表，兼容旧版 <日期>.json 与新版 <日期>.jsonl"""
        directory = self._resolve_plugin_dir() / "data" / str(group_id or "")
        entries: list[dict[str, Any]] = []

        json_path = directory / (date + ".json")
        if json_path.exists():
            try:
                with open(json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and isinstance(data.get("entries"), list):
                    entries.extend(data["entries"])
            except (FileNotFoundError, json.JSONDecodeError, OSError):
                pass

        jsonl_path = directory / (date + ".jsonl")
        if jsonl_path.exists():
            try:
                with open(jsonl_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entries.append(json.loads(line))
                        except json.JSONDecodeError:
                            continue
            except OSError:
                pass

        return entries

    @staticmethod
    def _entry_line(entry: dict[str, Any]) -> str:
        """条目转单行展示文本"""
        text = str(entry.get("text", "")).replace("\r\n", "\n").replace("\r", "\n")
        text = text.replace("\n", " ").strip()
        return f"[{entry.get('time', '')}] {entry.get('username', '')}：{text}"

    @staticmethod
    def _format_day(date_str: str, entries: list[dict[str, Any]]) -> str:
        """把一天的条目按主题分组渲染"""
        lines: list[str] = [f"📅 {date_str}"]
        current: str | None = None
        for entry in entries:
            topic = str(entry.get("topic", "") or "未分类记录")
            if topic != current:
                lines.append(f"## {topic}")
                current = topic
            lines.append(DiaryPlugin._entry_line(entry))
        return "\n".join(lines)

    @staticmethod
    def _clip(content: str, limit: int) -> str:
        """超长截断"""
        if len(content) > limit:
            return content[:limit] + "\n...(内容过长，已截断)"
        return content
