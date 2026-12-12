from enum import Enum


class IndexVersionStatus(str, Enum):
    STAGING = "staging"
    VALIDATED = "validated"
    ACTIVE = "active"
    RETIRED = "retired"
    FAILED = "failed"


class IndexVersionManager:
    """Validates allowed index-version state transitions."""

    ALLOWED_TRANSITIONS = {
        IndexVersionStatus.STAGING: {
            IndexVersionStatus.VALIDATED,
            IndexVersionStatus.FAILED
        },

        IndexVersionStatus.VALIDATED: {
            IndexVersionStatus.ACTIVE,
            IndexVersionStatus.FAILED
        },

        IndexVersionStatus.ACTIVE: {
            IndexVersionStatus.RETIRED
        },

        IndexVersionStatus.RETIRED: set(),

        IndexVersionStatus.FAILED: set()
    }

    def validate_transition(
        self,
        current_status: IndexVersionStatus,
        new_status: IndexVersionStatus
    ) -> bool:

        allowed = self.ALLOWED_TRANSITIONS[
            current_status
        ]

        if new_status not in allowed:
            raise ValueError(
                f"Invalid index transition: "
                f"{current_status.value} -> {new_status.value}"
            )

        return True