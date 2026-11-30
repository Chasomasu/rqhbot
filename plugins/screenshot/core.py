# -*- coding: utf-8 -*-
"""网页截图核心逻辑（Playwright 同步 API）

URL 安全校验在本模块内自实现，避免跨插件包导入。
"""

import ipaddress
import os
import re
import time
from urllib.parse import urlparse


def check_url_safety(url: str):
    """校验 URL 是否允许访问，返回 (ok, reason)。

    仅允许 http/https，拒绝 localhost 及内网/保留地址
    （127. / 10. / 192.168. / 172.16-31. / 169.254. / ::1）。
    """
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False, "URL 格式无效"
    if parsed.scheme not in ("http", "https"):
        return False, "仅支持 http/https 链接"
    host = parsed.hostname
    if not host:
        return False, "URL 缺少主机名"

    host = host.strip("[]")
    if host == "localhost" or host.endswith(".localhost"):
        return False, "禁止访问本机地址"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved:
            return False, "禁止访问内网地址"
        return True, ""

    # 域名形式仍可能是内网 IP 的变体写法，做前缀兜底
    m = re.match(r"^(\d{1,3})\.(\d{1,3})\.", host)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a in (127, 10, 0):
            return False, "禁止访问内网地址"
        if a == 192 and b == 168:
            return False, "禁止访问内网地址"
        if a == 172 and 16 <= b <= 31:
            return False, "禁止访问内网地址"
        if a == 169 and b == 254:
            return False, "禁止访问内网地址"
    return True, ""


def _generate_filename(url: str) -> str:
    """根据 URL 和时间戳生成截图文件名"""
    parsed = urlparse(url)
    domain = parsed.netloc.replace(":", "_") or "unknown"
    safe_domain = "".join(c if c.isalnum() or c in "._-" else "_" for c in domain)
    return f"{time.strftime('%Y%m%d_%H%M%S')}_{safe_domain}.png"


def capture_screenshot(url: str, output_dir: str, timeout_ms: int = 30000,
                       width: int = 1920, height: int = 1080) -> str:
    """同步执行网页截图（Playwright sync API），返回截图绝对路径。

    缺少 playwright 依赖时抛出 ImportError。
    本函数为阻塞调用，事件循环内请经 asyncio.to_thread 运行。
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise ImportError(
            "缺少 Playwright 依赖，请运行：\n"
            "pip install playwright && playwright install chromium"
        ) from None

    ok, reason = check_url_safety(url)
    if not ok:
        raise ValueError(f"URL 校验不通过：{reason}")

    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, _generate_filename(url))

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                viewport={"width": width, "height": height},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/125.0.0.0 Safari/537.36"
                ),
            )
            page = context.new_page()
            page.goto(url, wait_until="networkidle", timeout=timeout_ms)
            page.screenshot(path=output_path, full_page=True)
        finally:
            browser.close()

    return os.path.realpath(output_path)
