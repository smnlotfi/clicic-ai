import logging
from app.notifications.base import NotificationResult

logger = logging.getLogger(__name__)


class LoggingNotificationProvider:
    name = "logging"

    async def send(self, recipient: str, subject: str, body: str) -> NotificationResult:
        logger.info("Notification [%s] subject='%s' body_len=%d", recipient, subject, len(body))
        return NotificationResult(ok=True, provider=self.name, detail="logged")
