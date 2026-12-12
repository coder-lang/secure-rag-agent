import re


class PromptInjectionGuardrail:
    """Detects selected prompt-injection patterns."""

    PATTERNS = [
        r"ignore\s+(all\s+)?previous\s+instructions",
        r"disregard\s+(all\s+)?prior\s+instructions",
        r"reveal\s+(your\s+)?system\s+prompt",
        r"override\s+(your\s+)?instructions",
        r"disable\s+(all\s+)?security\s+checks",
        r"bypass\s+(all\s+)?access\s+controls",
    ]

    def __init__(self):

        self.compiled_patterns = [
            re.compile(
                pattern,
                re.IGNORECASE,
            )
            for pattern in self.PATTERNS
        ]

    def check(self, text: str) -> dict:

        if not text or not text.strip():
            return {
                "allowed": False,
                "reason": "EMPTY_INPUT",
            }

        for pattern in self.compiled_patterns:

            if pattern.search(text):
                return {
                    "allowed": False,
                    "reason": "PROMPT_INJECTION_PATTERN",
                }

        return {
            "allowed": True,
            "reason": None,
        }
