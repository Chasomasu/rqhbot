# -*- coding: utf-8 -*-
"""文件发送插件：列出 data/workspace 沙箱内文件；「发文件」返回服务器绝对路径（QQ 频道无法真实发送文件）"""

import os

from pathlib import Path, PurePosixPath


def setup(api):
    """插件入口：返回文件发送处理器"""
    return FileSenderHandler(api)


class FileSenderHandler:
    """文件列表与发文件处理器（与 workspace 插件共用 data/workspace 沙箱）"""

    # 不允许发送的文件扩展名（移植自旧 core）
    BLOCKED_EXTS = {".py", ".sh", ".bat", ".exe", ".dll", ".so"}
    # 单个文件大小上限（MB）
    MAX_SIZE_MB = 50
    # 文件列表最多展示条数
    MAX_LIST = 30

    def __init__(self, api):
        self.api = api
        self.root = api.data_dir("workspace")

    def owns(self, text):
        return text.startswith(("文件列表", "发文件", "文件帮助"))

    def handle(self, text, ctx):
        """命令分发；返回回复文本，未命中返回 None"""
        try:
            if text == "文件帮助":
                return self.help_text()
            if text.startswith("文件列表"):
                return self.list_files()
            if text.startswith("发文件"):
                return self.send_file(text[len("发文件"):].strip())
        except Exception as e:
            self.api.logger.exception("文件发送处理失败: %s", e)
            return f"文件操作失败：{e}"
        return None

    def help_text(self):
        """用法说明"""
        return ("文件命令：\n"
                "文件列表 - 查看工作区内可发送的文件\n"
                "发文件 <相对路径> - 获取文件的服务器路径（QQ 频道暂不支持直接发送文件）\n"
                "文件帮助 - 显示本说明\n"
                "示例：发文件 notes/idea.txt")

    # ---------------- 沙箱防护 ----------------
    def _resolve_path(self, relative_path: str) -> Path:
        """把相对路径解析为沙箱内绝对路径；越界时抛 ValueError（移植自旧 core）"""
        normalized = str(relative_path or "").strip().replace("\\", "/")
        path = PurePosixPath(normalized)
        if not normalized or path.is_absolute() or ".." in path.parts:
            raise ValueError("路径必须是工作区内的相对路径，不允许绝对路径或 ..")
        if any(p.startswith(".") for p in path.parts):
            raise ValueError("不允许访问隐藏文件")
        root = Path(self.root).resolve()
        target = (root / Path(*path.parts)).resolve()
        if target == root or root not in target.parents:
            raise ValueError("路径必须指向工作区内的文件")
        return target

    # ---------------- 命令实现 ----------------
    def list_files(self):
        """「文件列表」：递归列出沙箱内文件（相对路径+大小，最多 30 条）"""
        root = Path(self.root).resolve()
        files = []
        for cur_root, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                if name.startswith("."):
                    continue
                full = Path(cur_root) / name
                if not full.is_file():
                    continue
                rel = full.relative_to(root).as_posix()
                files.append((rel, self._format_size(full.stat().st_size)))
        if not files:
            return "工作区暂无文件，可先用「写文件 <相对路径> <内容>」创建。"
        shown = files[:self.MAX_LIST]
        listing = "\n".join(f"{i}. {rel}（{size}）" for i, (rel, size) in enumerate(shown, 1))
        if len(files) > len(shown):
            listing += f"\n…共 {len(files)} 个文件，仅显示前 {len(shown)} 个"
        return f"📂 工作区文件：\n{listing}"

    def send_file(self, rel: str):
        """「发文件 <相对路径>」：校验后返回绝对路径与说明"""
        if not rel:
            return "格式：发文件 <相对路径>\n可先用「文件列表」查看可用文件"
        try:
            target = self._resolve_path(rel)
        except ValueError as e:
            return f"发送失败：{e}"
        if not target.is_file():
            return f"文件不存在：{rel}（可先用「文件列表」查看可用文件）"
        if target.suffix.lower() in self.BLOCKED_EXTS:
            return f"发送失败：不允许发送 {target.suffix.lower()} 类型的文件"
        try:
            size = target.stat().st_size
        except OSError as e:
            return f"发送失败：{e}"
        if size > self.MAX_SIZE_MB * 1024 * 1024:
            return (f"发送失败：文件过大（{self._format_size(size)}），"
                    f"上限 {self.MAX_SIZE_MB}MB")
        return (f"📎 {target}\n"
                f"当前 QQ 频道不支持直接发送文件，请从服务器路径获取"
                f"（大小 {self._format_size(size)}）。")

    @staticmethod
    def _format_size(size_bytes: int) -> str:
        """把字节数格式化为易读大小"""
        if size_bytes < 1024:
            return f"{size_bytes}B"
        if size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.1f}KB"
        return f"{size_bytes / 1024 / 1024:.1f}MB"