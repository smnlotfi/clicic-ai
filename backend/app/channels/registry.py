from app.channels.base import ChannelAdapter
from app.channels.telegram import TelegramAdapter
from app.channels.web import WebChannelAdapter

_ADAPTERS: dict[str, ChannelAdapter] = {
    "web": WebChannelAdapter(),
    "telegram": TelegramAdapter(),
}


def get_channel_adapter(channel: str) -> ChannelAdapter | None:
    return _ADAPTERS.get(channel.lower())
