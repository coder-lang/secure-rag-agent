import re


class PIIGuardrail:
    """Detects selected PII patterns in text."""

    PATTERNS = {
        "email": re.compile(
            r"\b[A-Za-z0-9._%+-]+@"
            r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
        ),

        "indian_mobile": re.compile(
            r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)"
        ),

        "aadhaar_candidate": re.compile(
            r"(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)"
        ),
    }

    def detect(self, text: str) -> dict:

        detected_types = []

        for pii_type, pattern in self.PATTERNS.items():

            if pattern.search(text):
                detected_types.append(pii_type)

        return {
            "contains_pii": bool(detected_types),
            "pii_types": detected_types,
        }

    def mask(self, text: str) -> str:

        masked = text

        for pii_type, pattern in self.PATTERNS.items():

            masked = pattern.sub(
                f"[{pii_type.upper()}_REDACTED]",
                masked,
            )

        return masked