class ToolGuardrail:
    """Checks whether a tool operation is permitted."""

    def __init__(
        self,
        allowed_tools: set[str],
        authorize_action,
    ):
        self.allowed_tools = allowed_tools
        self.authorize_action = authorize_action

    def validate(
        self,
        user_id,
        tool_name: str,
        resource_type: str,
        resource_id,
        action: str,
    ) -> dict:

        if tool_name not in self.allowed_tools:
            return {
                "allowed": False,
                "reason": "TOOL_NOT_ALLOWED",
            }

        if not resource_type or resource_id is None:
            return {
                "allowed": False,
                "reason": "INVALID_RESOURCE",
            }

        if not self.authorize_action(
            user_id,
            action,
            resource_type,
            resource_id,
        ):
            return {
                "allowed": False,
                "reason": "PERMISSION_DENIED",
            }

        return {
            "allowed": True,
            "reason": None,
        }