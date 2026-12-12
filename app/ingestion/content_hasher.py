import hashlib
import unicodedata


class ContentHasher:

    @staticmethod
    def hash_bytes(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    @staticmethod
    def hash_text(text: str) -> str:
        normalized = unicodedata.normalize(
            "NFC",
            text
        )

        normalized = " ".join(normalized.split())

        return hashlib.sha256(
            normalized.encode("utf-8")
        ).hexdigest()