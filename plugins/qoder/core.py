"""Qoder Agent SDK 调用封装：一次性 query() 运行 Qoder Agent，收集文本回复与工具活动。

外部依赖 qodercn-agent-sdk 为可选项，未安装时由调用方透出安装提示。
run_qoder 为阻塞函数（内部自管事件循环），供 asyncio.to_thread 在线程中调用。
"""

import asyncio
import json
import os
from dataclasses import dataclass, field

DEFAULT_ALLOWED_TOOLS = ["Read", "Glob", "Grep"]
DEFAULT_MODEL = "auto"
MAX_TURNS = 20
DEFAULT_TIMEOUT = 180.0

INSTALL_HINT = "未安装 qodercn-agent-sdk，请执行：pip install qodercn-agent-sdk"


@dataclass
class QoderResult:
    """Qoder Agent 单次运行结果"""

    ok: bool
    text: str = ""
    tools: list = field(default_factory=list)
    error: str = ""
    session_id: str = ""
    cost_usd: float = None


def _read_pat(auth_file):
    """读取 PAT：环境变量优先，其次 auth.json。"""
    token = os.environ.get("QODERCN_PERSONAL_ACCESS_TOKEN", "").strip()
    if token:
        return token
    try:
        with open(auth_file, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return ""
    return str(data.get("personal_access_token", "")).strip()


def _build_auth(auth_file):
    """按 PAT > 本机 qoderclicn 登录态 的顺序选择认证方式。"""
    from qodercn_agent_sdk import access_token_from_env, qodercli_auth

    pat = _read_pat(auth_file)
    if pat:
        # SDK 只从环境变量读取 PAT，这里注入后交给官方构造函数
        os.environ["QODERCN_PERSONAL_ACCESS_TOKEN"] = pat
        return access_token_from_env()
    return qodercli_auth()


def _build_prompt(prompt, cwd):
    return f"{prompt.strip()}\n\n（工作目录：{cwd}，只读任务优先，不要做超出要求的改动。）"


def _collect_message(message, result):
    """从 SDK 消息中提取文本与工具调用，并记录最终结果。"""
    msg_type = type(message).__name__
    if msg_type == "AssistantMessage":
        for block in getattr(message, "content", None) or []:
            block_type = type(block).__name__
            if block_type == "TextBlock":
                text = getattr(block, "text", "") or ""
                if text.strip():
                    result.text = f"{result.text}\n{text.strip()}".strip()
            elif block_type == "ToolUseBlock":
                name = getattr(block, "name", "") or ""
                if name:
                    result.tools.append(name)
    elif msg_type == "ResultMessage":
        result.session_id = getattr(message, "session_id", "") or result.session_id
        cost = getattr(message, "total_cost_usd", None)
        if isinstance(cost, (int, float)):
            result.cost_usd = float(cost)
        if getattr(message, "is_error", False):
            result.ok = False
            detail = getattr(message, "result", "") or getattr(message, "subtype", "")
            result.error = str(detail)[:300]


async def _run_async(prompt, auth_file, workdir, timeout):
    """在调用方提供的事件循环中运行一次 Qoder Agent 任务。"""
    try:
        from qodercn_agent_sdk import QoderAgentOptions, query
    except ImportError:
        return QoderResult(False, error=INSTALL_HINT)

    workdir.mkdir(parents=True, exist_ok=True)
    allowed_tools = list(DEFAULT_ALLOWED_TOOLS)

    try:
        auth = _build_auth(auth_file)
    except Exception as exc:
        return QoderResult(False, error=f"认证配置失败：{exc}")

    options = QoderAgentOptions(
        auth=auth,
        cwd=str(workdir),
        model=DEFAULT_MODEL,
        max_turns=MAX_TURNS,
        tools=allowed_tools,
        allowed_tools=allowed_tools,
        permission_mode="default",
    )

    result = QoderResult(True)

    async def _consume():
        async for message in query(prompt=_build_prompt(prompt, str(workdir)), options=options):
            _collect_message(message, result)

    try:
        await asyncio.wait_for(_consume(), timeout=timeout)
    except asyncio.TimeoutError:
        return QoderResult(False, error=f"任务超时（{int(timeout)} 秒）")
    except Exception as exc:
        # 未登录时 SDK 的 initialize 握手会静默超时，且 stderr 无输出
        lowered = str(exc).lower()
        if "initialize" in lowered or "login" in lowered:
            return QoderResult(False, error=_auth_hint(auth_file))
        return QoderResult(False, error=f"Qoder 调用失败：{exc}")

    if not result.text and result.ok:
        result.ok = False
        result.error = "Agent 未返回文本内容"
    return result


def _auth_hint(auth_file):
    return (
        "Qoder 未认证。请二选一：\n"
        f'1. 在 {auth_file} 中写入 {{"personal_access_token": "pt-..."}}；\n'
        "2. 设置环境变量 QODERCN_PERSONAL_ACCESS_TOKEN 后重启机器人。"
    )


def run_qoder(prompt, auth_file, workdir, timeout=DEFAULT_TIMEOUT):
    """阻塞运行一次 Qoder Agent 任务（内部自管事件循环，供线程中调用）。"""
    if not prompt or not prompt.strip():
        return QoderResult(False, error="任务描述不能为空")
    try:
        return asyncio.run(_run_async(prompt, auth_file, workdir, timeout))
    except Exception as exc:
        return QoderResult(False, error=f"Qoder 调用失败：{exc}")


def format_result(result, prompt, max_len=1000):
    """把运行结果整理成聊天可读文本（正文截断约 max_len 字）。"""
    if not result.ok and not result.text:
        return f"❌ Qoder 任务失败\n{result.error}"

    header = f"🤖 Qoder Agent\n📝 {prompt.strip()[:80]}"
    footer_parts = []
    if result.tools:
        unique_tools = list(dict.fromkeys(result.tools))
        footer_parts.append(f"🔧 工具：{', '.join(unique_tools)}")
    if result.cost_usd is not None:
        footer_parts.append(f"💰 用量：${result.cost_usd:.4f}")
    footer = ("\n" + "\n".join(footer_parts)) if footer_parts else ""
    body = result.text or f"⚠️ {result.error}"
    if len(body) > max_len:
        body = body[:max_len] + f"\n…（已截断，共 {len(body)} 字）"
    return f"{header}\n{'━' * 14}\n{body}{footer}"
