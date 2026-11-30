# -*- coding: utf-8 -*-
"""网页抓取核心逻辑（移植自旧版 WebpageTool，已去除 masu 依赖，本地实现 URL 安全校验）"""

import ipaddress
import re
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
        if a == 127 or a == 10 or a == 0:
            return False, "禁止访问内网地址"
        if a == 192 and b == 168:
            return False, "禁止访问内网地址"
        if a == 172 and 16 <= b <= 31:
            return False, "禁止访问内网地址"
        if a == 169 and b == 254:
            return False, "禁止访问内网地址"
    return True, ""


def fetch_page(url: str, timeout: int = 10, max_length: int = 600):
    """抓取网页，返回 dict：{ok, title, text, error}。

    缺少 requests/bs4 依赖时抛出 ImportError。
    """
    import requests
    from bs4 import BeautifulSoup

    result = {"ok": False, "title": "", "text": "", "error": ""}
    try:
        session = requests.Session()
        session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        })
        response = session.get(url, timeout=timeout)
        response.raise_for_status()
        response.encoding = response.apparent_encoding

        soup = BeautifulSoup(response.text, "html.parser")
        title = soup.title.string.strip() if soup.title and soup.title.string else ""

        for tag in soup(["script", "style", "nav", "footer", "header"]):
            tag.decompose()

        text = soup.get_text(separator="\n", strip=True)
        lines = [line.strip() for line in text.split("\n") if line.strip()]
        cleaned = "\n".join(lines)
        if len(cleaned) > max_length:
            cleaned = cleaned[:max_length] + "……（内容过长，已截断）"

        if not cleaned:
            result["error"] = "未提取到有效正文内容"
            return result

        result.update({"ok": True, "title": title, "text": cleaned})
    except requests.exceptions.Timeout:
        result["error"] = f"请求超时（{timeout}秒）"
    except requests.exceptions.ConnectionError:
        result["error"] = "连接失败，请检查网址或网络"
    except requests.exceptions.HTTPError as e:
        result["error"] = f"HTTP 错误：{e.response.status_code}" if e.response else f"HTTP 错误：{e}"
    except Exception as e:
        result["error"] = f"抓取失败：{e}"
    return result
