"""本地问答库插件（标准版）

提供精确/模糊问答的增删改查与管理命令，数据分别落在插件目录
``data/precise_ans.json`` 与 ``data/fuzzy_ans.json``，实时原子写盘。

- 管理命令（``问答帮助`` 除外）仅限管理员使用，非管理员静默忽略。
- 同时承担问答查询能力：普通群消息命中精确匹配，或模糊 key
  （长度 >= 2）在文本中出现时回复答案；为避免抢词，跳过以常见
  命令前缀开头的消息并限制回复长度。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from sdk.config import config_manager
from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

logger = logging.getLogger(__name__)

PRECISE_FILE = "data/precise_ans.json"
FUZZY_FILE = "data/fuzzy_ans.json"

# 回复长度上限，防止答案过长刷屏
MAX_REPLY_LEN = 500

# 管理命令前缀（问答帮助 对所有人开放）
ADMIN_PREFIXES = ("精确问", "模糊问", "修改", "删问答", "列出", "清空问答", "清空所有问答")

# 其他插件的常见命令前缀，命中时跳过问答查询，避免抢词
SKIP_PREFIXES = (
    "吃什么", "吃啥", "打卡", "签到", "词云", "日记", "群总结", "插件",
    "文件", "网页", "截图", "搜索", "用量", "工作区", "发文件", "邮件",
    "qoder", "查词", "粗查", "转写", "爬", "问答", "精确问", "模糊问",
)

HELP_TEXT = (
    "问答帮助：\n"
    "精确问 问题 答 答案\n"
    "模糊问 问题 答 答案\n"
    "修改 原问题 答 新答案\n"
    "删问答 问题\n"
    "列出/清空问答"
)


class QnaPlugin(PluginBase):
    """本地问答库插件：精确/模糊匹配与管理命令"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "qna"
        self.version = "2.0.0"
        self.description = "本地问答库：精确/模糊匹配与管理命令"
        self.author = "rqh"
        self._precise: dict[str, str] = {}
        self._fuzzy: dict[str, str] = {}
        self._admins: set[str] = set()

    async def on_load(self, api: Any, event_bus: Any, plugin_dir: Any = None) -> None:
        """加载时读取问答数据与管理员配置"""
        await super().on_load(api, event_bus, plugin_dir)
        self._precise = await self.safe_load_data(PRECISE_FILE)
        self._fuzzy = await self.safe_load_data(FUZZY_FILE)
        self._admins = self._resolve_admins()

    @staticmethod
    def _resolve_admins() -> set[str]:
        """从全局配置解析管理员集合，过滤空值后转字符串"""
        admins = config_manager.get("bot.admins", []) or [config_manager.get("napcat.root")]
        result: set[str] = set()
        for item in admins:
            if item is None or str(item).strip() == "":
                continue
            result.add(str(item))
        return result

    @staticmethod
    def _is_admin_command(text: str) -> bool:
        return text == "问答帮助" or text.startswith(ADMIN_PREFIXES)

    # ==================== 管理命令 ====================

    @filter_registry.group_server(prefixes=["问答", "精确问", "模糊问", "修改", "删问答", "列出", "清空问答", "清空所有问答"])
    async def handle_admin(self, event: GroupMessageEvent) -> None:
        """问答管理命令（增删改查）"""
        text: str = event.message.get_plain_text().strip()
        if text == "问答帮助":
            reply: str | None = HELP_TEXT
        elif str(event.user_id) in self._admins:
            reply = self._run_admin_command(text)
        else:
            # 非管理员静默忽略，避免误删/误改问答库
            reply = None
        if reply is not None:
            await self.reply_with_event(event, reply)

    def _run_admin_command(self, text: str) -> str | None:
        """执行管理命令并返回回复文本；非管理命令返回 None"""
        if text.startswith("精确问") or text.startswith("模糊问"):
            m = re.match(r"^(精确问|模糊问) (.+?) 答 (.+)$", text, re.DOTALL)
            if not m:
                return "格式：精确问/模糊问 问题 答 答案"
            kind, q, a = m.groups()
            self._add_answer(q, a, fuzzy=(kind == "模糊问"))
            return f"问答添加成功：\n问：{q.strip()}\n答：{a.strip()}"
        if text.startswith("修改"):
            parts = text[2:].split("答", 1)
            if len(parts) == 2:
                if self._update_answer(parts[0].strip(), parts[1].strip()):
                    return f"修改成功：{parts[0].strip()}"
                return f"未找到问题：{parts[0].strip()}"
            return "格式：修改 原问题 答 新答案"
        if text.startswith("删问答"):
            q = text[3:].strip()
            if not q:
                return "格式：删问答 问题"
            return "删除成功" if self._delete_answer(q) else "未找到该问题"
        if text.startswith("清空所有问答") or text.startswith("清空问答"):
            self._clear_all_answers()
            return "问答已清空"
        if text.startswith("列出"):
            data = self._all_data()
            if not data:
                return "还没有任何问答记录"
            listing = "\n".join(f"问：{q}\n答：{a}" for q, a in list(data.items())[:10])
            return "当前问答（智能抽查10条）：\n" + listing
        return None

    # ==================== 问答查询 ====================

    @filter_registry.group_server()
    async def handle_query(self, event: GroupMessageEvent) -> None:
        """普通群消息的问答查询：命中精确/模糊匹配时回复答案"""
        text: str = event.message.get_plain_text().strip()
        if not text or text.startswith(SKIP_PREFIXES) or self._is_admin_command(text):
            return
        answer = self._search(text)
        if answer is None:
            return
        if len(answer) > MAX_REPLY_LEN:
            answer = answer[:MAX_REPLY_LEN] + "……"
        await self.reply_with_event(event, answer)

    def _search(self, text: str) -> str | None:
        """返回精确或模糊匹配的答案"""
        t = self._norm(text)
        for q, a in self._precise.items():
            if self._norm(q) == t:
                return a
        # 模糊匹配：key 作为连续整体出现（key 长度 >= 2）
        tl = text.lower()
        best: str | None = None
        best_score = 0
        for q, a in self._fuzzy.items():
            ql = q.lower()
            if len(ql) < 2:
                continue
            if ql == tl:
                score = 100 + len(q)
            elif ql in tl:
                score = 80 + len(q)
            else:
                score = 0
            if score > best_score:
                best_score, best = score, a
        return best

    # ==================== 数据读写 ====================

    @staticmethod
    def _norm(s: str) -> str:
        return re.sub(r"\s+", " ", s).strip()

    def _all_data(self) -> dict[str, str]:
        data = dict(self._precise)
        data.update(self._fuzzy)
        return data

    def _get_bucket(self, fuzzy: bool) -> tuple[dict[str, str], str]:
        if fuzzy:
            return self._fuzzy, FUZZY_FILE
        return self._precise, PRECISE_FILE

    async def _save_bucket(self, path: str, data: dict[str, str]) -> None:
        ok = await self.safe_save_data(data, path)
        if not ok:
            logger.warning("问答数据保存失败：%s", path)

    def _add_answer(self, question: str, answer: str, fuzzy: bool = False) -> None:
        bucket, path = self._get_bucket(fuzzy)
        bucket[question.strip()] = answer.strip()
        asyncio.ensure_future(self._save_bucket(path, bucket))

    def _update_answer(self, question: str, new_answer: str) -> bool:
        for bucket, path in (self._precise, PRECISE_FILE), (self._fuzzy, FUZZY_FILE):
            if question in bucket:
                bucket[question] = new_answer.strip()
                asyncio.ensure_future(self._save_bucket(path, bucket))
                return True
        return False

    def _delete_answer(self, question: str) -> bool:
        changed = False
        for bucket, path in (self._precise, PRECISE_FILE), (self._fuzzy, FUZZY_FILE):
            if question in bucket:
                del bucket[question]
                asyncio.ensure_future(self._save_bucket(path, bucket))
                changed = True
        return changed

    def _clear_all_answers(self) -> None:
        self._precise, self._fuzzy = {}, {}
        asyncio.ensure_future(self._save_bucket(PRECISE_FILE, self._precise))
        asyncio.ensure_future(self._save_bucket(FUZZY_FILE, self._fuzzy))
