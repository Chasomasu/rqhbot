"""邮件核心：封装 agently-cli（@tencent-qqmail/agently-cli）的只读调用。

通过子进程调用 agently-cli 完成邮件查询：
- status / me / list / read / search / download（写操作不暴露到群命令）

CLI 统一输出 JSON envelope：成功 {"ok": true, "data": {...}}，失败含 error.message。
run_cli 返回 (ok, text, payload) 三元组，text 为可读中文文本。
"""

import json
import os
import shutil
import subprocess

CLI_NAME = "agently-cli"
DEFAULT_TIMEOUT = 25      # 单次 CLI 调用超时（秒）
MAX_TIMEOUT = 120
INSTALL_HINT = "npm install -g @tencent-qqmail/agently-cli"

# 退出码语义（详见 agently-mail skill）
_EXIT_MEANING = {
    1: "服务端错误/网络抖动，可重试",
    2: "参数不合规",
    3: "需要登录授权",
    4: "本地网络错误，可重试",
    6: "业务永久拒绝（已退订/黑名单/不存在/已删除等）",
    7: "触发限频，请稍后再试",
    8: "写操作缺少 confirmation-token，需两阶段确认",
}


def cli_argv():
    """定位 agently-cli 可执行文件（Windows 下为 .CMD，可直接 exec，无需 shell）。"""
    exe = shutil.which(CLI_NAME)
    if exe:
        return [exe]
    # 兜底：npm 全局安装路径（避免运行时 PATH 不完整导致找不到）
    npm_global = os.path.join(os.environ.get("APPDATA", ""), "npm", f"{CLI_NAME}.CMD")
    if os.path.isfile(npm_global):
        return [npm_global]
    return None


def check_status():
    """检查 agently-cli 是否可用：先定位可执行文件，再尝试 --version。"""
    prefix = cli_argv()
    if prefix is None:
        return (f"❌ 未找到 agently-cli，无法使用邮件功能。\n"
                f"请先安装：{INSTALL_HINT}")
    try:
        proc = subprocess.run(
            [*prefix, "--version"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=15, shell=False,
        )
        version = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode == 0:
            return f"✅ agently-cli 可用\n路径：{prefix[0]}\n版本：{version or '(未知)'}"
        return (f"⚠️ agently-cli 已安装但 --version 执行失败（exit={proc.returncode}）\n"
                f"路径：{prefix[0]}\n输出：{version[:200] or '(无)'}")
    except (subprocess.TimeoutExpired, OSError) as exc:
        return f"⚠️ agently-cli 已安装但无法执行：{exc}\n路径：{prefix[0]}"


def run_cli(args, timeout=DEFAULT_TIMEOUT):
    """执行 agently-cli 子命令，返回 (ok, text, payload)。"""
    prefix = cli_argv()
    if prefix is None:
        return False, f"未找到 agently-cli，请先安装：{INSTALL_HINT}", None

    try:
        timeout = max(5, min(int(timeout), MAX_TIMEOUT))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT

    try:
        proc = subprocess.run(
            [*prefix, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return False, f"agently-cli 执行超时（{timeout}s）", None
    except OSError as exc:
        return False, f"无法启动 agently-cli：{exc}", None

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    payload = _parse_json(stdout)
    rc = proc.returncode

    if rc != 0:
        meaning = _EXIT_MEANING.get(rc, f"未知退出码 {rc}")
        detail = _extract_error(payload) or stderr or stdout or "(无输出)"
        return False, f"邮件操作失败（exit={rc}，{meaning}）：{detail}", payload

    if payload is None:
        return True, stdout or stderr or "(空输出)", None
    return True, format_payload(payload), payload


def resolve_saved_path(payload):
    """从 envelope 中提取附件落盘的绝对路径。"""
    saved = None
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict):
            saved = data.get("saved_to") or data.get("savedTo") or data.get("path")
        if saved is None:
            saved = payload.get("saved_to") or payload.get("savedTo") or payload.get("path")
    if not isinstance(saved, str) or not saved.strip():
        return None
    saved = saved.strip()
    if os.path.isabs(saved):
        return saved
    return os.path.abspath(saved)


def format_message_list(payload, limit=20):
    """把 list/search 的 envelope 渲染为「id + 主题 + 发件人 + 时间」文本。"""
    items = _extract_items(payload)
    if items is None:
        # 结构不认识时退化为截断的 JSON 输出
        return _truncate(format_payload(payload), 800)
    if not items:
        return "没有查询到邮件。"
    lines = [f"共 {len(items)} 封："]
    for item in items[:limit]:
        mid = _pick(item, "id", "message_id", "messageId", "msg_id") or "?"
        subject = _pick(item, "subject", "title") or "(无主题)"
        sender = _format_sender(item.get("from") or item.get("sender") or item.get("from_addr"))
        when = _pick(item, "date", "time", "created_at", "createdAt", "received_at", "receivedAt") or "?"
        lines.append(f"• {mid}\n  主题：{subject}\n  发件人：{sender}\n  时间：{when}")
    return _truncate("\n".join(lines), 1500)


def format_message_body(payload):
    """把 read 的 envelope 渲染为正文文本（截断约 800 字）。"""
    data = payload.get("data") if isinstance(payload, dict) else None
    msg = data if isinstance(data, dict) else (payload if isinstance(payload, dict) else None)
    if not isinstance(msg, dict):
        return _truncate(str(payload), 800)
    subject = _pick(msg, "subject", "title") or "(无主题)"
    sender = _format_sender(msg.get("from") or msg.get("sender"))
    when = _pick(msg, "date", "time", "created_at", "createdAt", "received_at", "receivedAt") or ""
    body = _pick(msg, "body", "text", "content", "snippet") or ""
    if not isinstance(body, str):
        body = json.dumps(body, ensure_ascii=False)
    head = f"主题：{subject}"
    if sender:
        head += f"\n发件人：{sender}"
    if when:
        head += f"\n时间：{when}"
    return _truncate(f"{head}\n\n{body.strip()}" if body.strip() else head, 900)


# ── 内部辅助 ──────────────────────────────────────────────────────────


def _parse_json(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _extract_error(payload):
    """从 JSON envelope 中取 error.message（CLI 错误文案照原样透出）。"""
    if isinstance(payload, dict):
        err = payload.get("error")
        if isinstance(err, dict):
            msg = err.get("message")
            if msg:
                return str(msg)
        if isinstance(err, str) and err:
            return err
    return None


def format_payload(payload):
    try:
        return json.dumps(payload, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return str(payload)


def _extract_items(payload):
    """从 envelope 中尽力提取邮件列表；结构未知返回 None。"""
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if not isinstance(payload, dict):
        return None
    data = payload.get("data", payload)
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("items", "messages", "list", "results", "data"):
            value = data.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
    return None


def _pick(item, *keys):
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return str(value)
    return None


def _format_sender(sender):
    if isinstance(sender, dict):
        name = str(sender.get("name") or "").strip()
        addr = str(sender.get("address") or sender.get("email") or "").strip()
        return f"{name} <{addr}>" if name and addr else (addr or name or "?")
    if sender is None:
        return "?"
    return str(sender)


def _truncate(text, max_len):
    text = text or ""
    if len(text) <= max_len:
        return text
    return text[:max_len] + f"\n…（已截断，共 {len(text)} 字）"
