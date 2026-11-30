# -*- coding: utf-8 -*-
"""DuckDuckGo 搜索核心逻辑（移植自旧版 SearchTool，已去除 masu 依赖）"""


def duckduckgo_search(query: str, num_results: int = 5):
    """使用 ddgs 执行搜索，返回 [{title, url, snippet}, ...]。

    缺少 ddgs 依赖时抛出 ImportError，由上层转为安装提示。
    """
    from ddgs import DDGS

    results = []
    with DDGS() as ddgs:
        for r in ddgs.text(query, max_results=num_results):
            results.append({
                "title": r.get("title", ""),
                "url": r.get("href", ""),
                "snippet": r.get("body", ""),
            })
    return results


def format_results(query: str, results: list, max_snippet: int = 100) -> str:
    """把搜索结果格式化为纯文本：序号 + 标题 + 链接 + 摘要（截断）"""
    if not results:
        return f"未找到「{query}」的相关结果。"
    lines = [f"🔍 搜索「{query}」的结果："]
    for i, r in enumerate(results, 1):
        title = (r.get("title") or "无标题").strip()
        url = (r.get("url") or "").strip()
        snippet = (r.get("snippet") or "").strip()
        if len(snippet) > max_snippet:
            snippet = snippet[:max_snippet] + "……"
        lines.append(f"{i}. {title}")
        if url:
            lines.append(f"   链接：{url}")
        if snippet:
            lines.append(f"   摘要：{snippet}")
        lines.append("")
    return "\n".join(lines).rstrip()
