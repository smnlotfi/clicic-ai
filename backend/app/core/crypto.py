import base64
import os
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings


class KeyRing:
    def __init__(self, keys_spec: str, active_key_id: str) -> None:
        self._keys: dict[str, bytes] = {}
        for item in keys_spec.split(","):
            item = item.strip()
            if not item or ":" not in item:
                continue
            key_id, b64_key = item.split(":", 1)
            raw = base64.urlsafe_b64decode(b64_key.strip())
            if len(raw) not in (16, 24, 32):
                raise ValueError(f"Invalid AES key length for key_id={key_id}")
            self._keys[key_id.strip()] = raw
        if active_key_id not in self._keys:
            raise ValueError(f"ACTIVE_ENCRYPTION_KEY_ID '{active_key_id}' not found in DATA_ENCRYPTION_KEYS")
        self.active_key_id = active_key_id

    def encrypt(self, plaintext: str | None) -> tuple[str | None, str | None]:
        if plaintext is None:
            return None, None
        key = self._keys[self.active_key_id]
        nonce = os.urandom(12)
        ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
        payload = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
        return payload, self.active_key_id

    def decrypt(self, ciphertext_b64: str | None, key_id: str | None) -> str | None:
        if ciphertext_b64 is None:
            return None
        if not key_id:
            return ciphertext_b64
        key = self._keys.get(key_id)
        if key is None:
            raise ValueError(f"Unknown encryption key_id: {key_id}")
        raw = base64.urlsafe_b64decode(ciphertext_b64)
        nonce, ct = raw[:12], raw[12:]
        pt = AESGCM(key).decrypt(nonce, ct, None)
        return pt.decode("utf-8")


@lru_cache
def get_keyring() -> KeyRing:
    settings = get_settings()
    return KeyRing(settings.DATA_ENCRYPTION_KEYS, settings.ACTIVE_ENCRYPTION_KEY_ID)


def encrypt_text(plaintext: str | None) -> tuple[str | None, str | None]:
    return get_keyring().encrypt(plaintext)


def decrypt_text(ciphertext_b64: str | None, key_id: str | None) -> str | None:
    return get_keyring().decrypt(ciphertext_b64, key_id)
