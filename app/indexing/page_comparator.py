from difflib import SequenceMatcher


class PageComparator:
    """Identifies unchanged, modified, added, and removed pages."""

    @staticmethod
    def compare(
        old_pages: list[dict],
        new_pages: list[dict]
    ) -> dict:
        """
        Each page requires:
        page_id, page_number, content_hash
        """

        old_hashes = [
            page["content_hash"]
            for page in old_pages
        ]

        new_hashes = [
            page["content_hash"]
            for page in new_pages
        ]

        matcher = SequenceMatcher(
            a=old_hashes,
            b=new_hashes,
            autojunk=False
        )

        unchanged = []
        added = []
        removed = []

        for operation, old_start, old_end, new_start, new_end in (
            matcher.get_opcodes()
        ):

            if operation == "equal":

                for old_index, new_index in zip(
                    range(old_start, old_end),
                    range(new_start, new_end)
                ):

                    unchanged.append({
                        "old_page": old_pages[old_index],
                        "new_page": new_pages[new_index]
                    })

            else:

                removed.extend(
                    old_pages[old_start:old_end]
                )

                added.extend(
                    new_pages[new_start:new_end]
                )

        return {
            "unchanged": unchanged,
            "added_or_changed": added,
            "removed_or_changed": removed
        }