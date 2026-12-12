import re


class HeadingDetector:

    def is_heading(self, text: str) -> bool:

        text = text.strip()

        if not text:
            return False

        if len(text) > 120:
            return False

        if "\n" in text:
            return False

        numbered_heading = re.match(
            r"^\d+(?:\.\d+)*[.)]?\s+[A-Z]",
            text
        )

        if numbered_heading:
            return True

        if text.isupper() and len(text.split()) <= 12:
            return True

        return False