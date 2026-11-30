"""实用工具插件（标准版）

提供 查词/粗查/转写/爬 四个命令：

- ``查词`` / ``粗查``：基于插件目录 ``data/dictionary.json`` 的
  ``{"英文": "中文", ...}`` 词库，文件缺失时保持空词库并给出放置提示。
- ``转写``：使用 ``utils.py`` 的 NumberToChinese 把数字转成中文读法。
- ``爬``：百度搜索，抓取与解析为同步操作，统一用 ``asyncio.to_thread``
  包裹避免阻塞事件循环；缺少 bs4/aiohttp 依赖时返回安装提示。
"""

from __future__ import annotations

import asyncio
import logging
import re
import urllib.parse
from typing import Any

from sdk.core.events import GroupMessageEvent
from sdk.pluginsystem import PluginBase, filter_registry

from .utils import NumberToChinese

logger = logging.getLogger(__name__)

DICTIONARY_FILE = "data/dictionary.json"

HELP_TEXT = (
    "🧰 工具命令：\n"
    "查词 <单词> - 查询双语释义\n"
    "粗查 <关键词> - 模糊搜索单词\n"
    "转写 <数字> - 数字转中文读法\n"
    "爬 <关键词> - 百度搜索"
)


class ToolsPlugin(PluginBase):
    """实用工具插件：查词 / 粗查 / 数字转写 / 百度搜索"""

    def __init__(self) -> None:
        super().__init__()
        self.name = "tools"
        self.version = "2.0.0"
        self.description = "实用工具：查词/粗查/数字转写/搜索"
        self.author = "rqh"
        self._dictionary: dict[str, str] = {}
        self._num2cn = NumberToChinese()

    async def on_load(self, api: Any, event_bus: Any, plugin_dir: Any = None) -> None:
        """加载时读取插件目录 data/dictionary.json 词库"""
        await super().on_load(api, event_bus, plugin_dir)
        data = await self.safe_load_data(DICTIONARY_FILE)
        self._dictionary = {
            str(k): str(v)
            for k, v in data.items()
            if isinstance(k, str) and isinstance(v, str)
        }

    @filter_registry.group_server(prefixes=["查词", "粗查", "转写", "爬"])
    async def handle(self, event: GroupMessageEvent) -> None:
        """工具命令分发"""
        text: str = event.message.get_plain_text().strip()
        if text.startswith("查词"):
            reply: str = self._lookup(text[2:].strip())
        elif text.startswith("粗查"):
            reply = self._coarse_lookup(text[2:].strip())
        elif text.startswith("转写"):
            reply = self._zhuanxie_cmd(text[2:].strip())
        else:
            reply = await self._search_cmd(text[1:].strip())
        await self.reply_with_event(event, reply)

    # ---------------- 查词 / 粗查 ----------------

    def _lookup(self, word: str) -> str:
        """查词"""
        if not word:
            return "格式：查词 <单词>"
        if not self._dictionary:
            return (
                "词库为空。请把 dictionary.json（格式 {\"英文\": \"中文\"}）"
                "放到插件 data/ 目录后重启。"
            )
        if word in self._dictionary:
            return f"{word} ↔ {self._dictionary[word]}"
        # 反向：外文→中文
        rev = [w for w, d in self._dictionary.items() if d == word]
        if rev:
            return f"{word} ↔ {', '.join(rev)}"
        return f"抱歉，未找到「{word}」的双语信息。"

    def _coarse_lookup(self, keyword: str) -> str:
        """粗查"""
        if not keyword:
            return "格式：粗查 <关键词>"
        if not self._dictionary:
            return (
                "词库为空。请把 dictionary.json（格式 {\"英文\": \"中文\"}）"
                "放到插件 data/ 目录后重启。"
            )
        hits = [w for w in self._dictionary.keys() if keyword in w]
        if not hits:
            return f"未找到包含「{keyword}」的单词"
        lines = "\n".join(f"{i + 1}. {w}" for i, w in enumerate(hits))
        return f"找到 {len(hits)} 个包含「{keyword}」的单词：\n{lines}"

    # ---------------- 转写 ----------------

    def _zhuanxie_cmd(self, num: str) -> str:
        """数字转中文"""
        if not num:
            return "格式：转写 <数字>"
        try:
            return f"{num} 转写为 {self._num2cn.convert(num)}"
        except Exception as e:
            return f"转写失败：{e}"

    # ---------------- 爬（百度搜索） ----------------

    @staticmethod
    def _parse_baidu(html: str, query: str, search_url: str) -> str:
        """解析百度搜索结果页（同步阻塞，调用方需在线程中执行）"""
        from bs4 import BeautifulSoup  # 局部导入：缺失时转安装提示

        soup = BeautifulSoup(html, "html.parser")
        results: list[str] = []
        for res in soup.find_all("div", class_="result")[:3]:
            title_el = res.find("h3") or res.find("a")
            if not title_el:
                continue
            title = re.sub(r"\s+", " ", title_el.get_text().strip())
            c_el = (
                res.find("div", class_="c-abstract")
                or res.find("span", class_="c-font-normal")
            )
            content = (
                re.sub(r"\s+", " ", c_el.get_text().strip())[:200]
                if c_el
                else "暂无摘要"
            )
            results.append(f"• {title}\n  {content}")
        if results:
            return f"🔍 搜索「{query}」的结果：\n\n" + "\n\n".join(results) + f"\n\n完整搜索：{search_url}"
        return f"未找到「{query}」相关结果\n完整搜索：{search_url}"

    async def _search_cmd(self, query: str) -> str:
        """百度搜索：网络与解析均在 to_thread / 异步中执行，缺依赖不抛异常"""
        if not query:
            return "格式：爬 <关键词>"
        search_url = f"https://www.baidu.com/s?wd={urllib.parse.quote(query)}"
        try:
            import aiohttp

            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/91.0.4472.124"
                ),
                "Accept-Language": "zh-CN,zh;q=0.9",
            }
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession() as session:
                async with session.get(search_url, headers=headers, timeout=timeout) as resp:
                    if resp.status != 200:
                        return f"搜索失败，状态码：{resp.status}"
                    html = await resp.text(encoding="utf-8")
            return await asyncio.to_thread(self._parse_baidu, html, query, search_url)
        except ImportError:
            return "缺少搜索依赖，请在环境中安装：pip install beautifulsoup4 aiohttp"
        except Exception as e:
            return f"搜索失败：{e}\n您可直接访问：{search_url}"
