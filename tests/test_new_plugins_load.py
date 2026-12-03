"""插件加载冒烟测试：验证改写后的插件符合标准（main.py + PluginBase + 过滤器）"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sdk.core.event_bus import EventBus
from sdk.pluginsystem import HotReloadPluginManager

STANDARD_PLUGINS: list[str] = [
    "analysis",
    "checkin",
    "diary",
    "eat",
    "file_sender",
    "mail",
    "qoder",
    "screenshot",
    "search",
    "self",
    "token_stats",
    "webpage",
    "workspace",
]


@pytest.fixture
def manager() -> HotReloadPluginManager:
    """插件管理器：插件目录指向真实 plugins/"""
    return HotReloadPluginManager(plugin_dir=str(Path(__file__).resolve().parents[1] / "plugins"))


class _FakeAPI:
    """最小 IClient 替身"""

    async def send_group_message(self, group_id: int, message: str) -> dict[str, Any]:
        return {"status": "ok"}

    async def send_private_message(self, user_id: int, message: str) -> dict[str, Any]:
        return {"status": "ok"}


@pytest.mark.parametrize("plugin_name", STANDARD_PLUGINS)
async def test_standard_plugin_lifecycle(
    plugin_name: str, manager: HotReloadPluginManager
) -> None:
    """标准插件加载时注册消息处理器，卸载时移除登记和订阅。"""
    api = _FakeAPI()
    bus = EventBus()

    try:
        loaded = await manager.load_plugin(plugin_name, api, bus)
        assert loaded, f"插件 {plugin_name} 加载失败（检查日志）"

        plugin = manager.get_plugin(plugin_name)
        assert plugin is not None
        assert plugin.name == plugin_name
        assert plugin.api is api
        assert plugin.event_bus is bus
        assert any(bus._handlers.values())
    finally:
        await manager.unload_plugin(plugin_name)

    assert manager.get_plugin(plugin_name) is None
    assert not any(bus._handlers.values())
