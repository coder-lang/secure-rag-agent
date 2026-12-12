import re
import unicodedata


class TextCleaner:

    def clean(self, text: str) -> str:

        text = unicodedata.normalize(
            "NFC",
            text
        )

        text = text.replace("\r\n", "\n")
        text = text.replace("\r", "\n")

        text = re.sub(
            r"[ \t]+",
            " ",
            text
        )

        text = re.sub(
            r"\n{3,}",
            "\n\n",
            text
        )

        return text.strip()