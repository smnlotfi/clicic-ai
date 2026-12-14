from dataclasses import dataclass
from typing import Protocol


@dataclass
class NotificationResult:
    ok: bool
    provider: str
    detail: str = ""


class NotificationProvider(Protocol):
    name: str

    async def send(self, recipient: str, subject: str, body: str) -> NotificationResult: ...
