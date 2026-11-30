# -*- coding: utf-8 -*-
"""群词云插件（标准版）

基于群总结（group_summary）插件记录的发言做高频词文本榜；
依赖插件未加载时给出提示。jieba 可选，缺失时用正则切词。
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 7
MAX_DAYS = 30
TOP_N = 20

HELP_TEXT = (
    "☁ 词云命令：\n"
    "词云 - 本群最近 7 天高频词榜\n"
    "词云 <天数> - 最近 N 天（上限 30）\n"
    "词云帮助 - 显示本说明\n"
    "数据源：群总结（group_summary）插件记录的发言"
)

# 停用词（参考群总结插件 STOP_WORDS 扩充）
STOP_WORDS = {
    "的", "了", "是", "我", "你", "他", "她", "它", "和", "就", "都", "也", "很",
    "在", "有", "没", "不", "啊", "吗", "吧", "呢", "一个", "这个", "那个", "什么",
    "怎么", "为什么", "可以", "不是", "还是", "然后", "如果", "但是", "所以", "因为", "已经",
    "没有", "自己", "大家", "现在", "一下", "一些", "一样", "一般", "比较", "非常",
    "真的", "还有", "只是", "不过", "其实", "可能", "应该", "这样", "那样", "这里",
    "那里", "以后", "之前", "而且", "或者", "虽然", "哈哈", "哈哈哈", "嘿嘿", "嗯嗯",
    "哦哦", "呜呜", "嗷嗷", "emm", "emmm", "hhh", "ok", "OK", "xswl", "yyds", "nb",
    "之类的", "什么的", "是吧", "对吧", "怎么样", "好吧", "这样", "这样子的",
}

# 非内容标记清理
_NOISE_RES = (
    re.compile(r"\[上方为合并[^\]]*\]"),
    re.compile(r"\[表情:[^\]]*\]"),
    re.compile(r"https?://\S+"),
    re.compile(r"@\d+"),
    re.compile(r"\[图片\]|\[语音\]|\[视频\]|\[文件\]"),
)
_FALLBACK_WORD_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9_]{2,}")


class AnalysisPlugin(PluginBase):
    """群词云插件：高频词统计"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "analysis"
        self.version = "2.0.0"
        self.description = "群词云：基于群总结发言记录的高频词文本榜"
        self.author = "rqh"

    @filter_registry.group_server(prefixes=["词云"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """处理词云命令"""
        text: str = event.message.get_plain_text().strip()
        if text == "词云帮助":
            reply: str = HELP_TEXT
        else:
            args = text[len("词云"):].strip()
            days = DEFAULT_DAYS
            if args:
                m = re.search(r"\d+", args)
                if m:
                    days = max(1, min(int(m.group(0)), MAX_DAYS))
            try:
                reply = await self._report(str(event.group_id), days)
            except Exception as e:  # 兜底：不向宿主抛异常
                logger.warning("词云统计失败：%s", e)
                reply = f"词云统计失败：{e}"
        await self.reply_with_event(event, reply)

    # ==================== 统计 ====================

    async def _report(self, group_id: str, days: int) -> str:
        manager = self._plugin_manager
        if manager is None:
            return "词云功能依赖「群总结」插件，当前插件管理器未就绪，无法统计。"
        summary = manager.get_plugin("group_summary")
        if summary is None:
            return "词云功能依赖「群总结」插件的发言记录，当前 group_summary 插件未加载，无法统计。"
        try:
            records = list(summary._iter_records(group_id, days))
        except Exception as e:
            logger.warning("读取群发言记录失败：%s", e)
            return "读取群发言记录失败，请稍后再试。"
        texts = [self._clean(str(r.get("text", ""))) for r in records]
        texts = [t for t in texts if t]
        period = "最近 7 天" if days == DEFAULT_DAYS else f"最近 {days} 天"
        if not texts:
            return f"☁ 本群{period}暂无发言记录，多聊聊天再来生成词云吧~"
        counter: Counter[str] = Counter()
        for t in texts:
            counter.update(self._extract_words(t))
        top = counter.most_common(TOP_N)
        if not top:
            return f"☁ 本群{period}有 {len(texts)} 条发言，但没有提取到有效词语（可能都太短或是表情）。"
        lines: list[str] = [f"☁ 本群词云榜（{period}，{len(texts)} 条发言）", ""]
        for idx, (word, count) in enumerate(top, 1):
            lines.append(f"{idx}. {word} ×{count}")
        return "\n".join(lines)

    @staticmethod
    def _clean(text: str) -> str:
        for pattern in _NOISE_RES:
            text = pattern.sub(" ", text)
        return text.strip()

    @staticmethod
    def _extract_words(text: str) -> list[str]:
        """分词：优先 jieba，缺失时降级为正则切词；过滤停用词与纯数字"""
        try:
            import jieba
            words: list[str] | list[Any] = jieba.lcut(text)
        except ImportError:
            words = _FALLBACK_WORD_RE.findall(text)
        result: list[str] = []
        for w in words:
            w = w.strip()
            if len(w) < 2 or w in STOP_WORDS or w.isdigit():
                continue
            if not re.search(r"[\u4e00-\u9fffA-Za-z0-9_]", w):
                continue
            result.append(w)
        return result
