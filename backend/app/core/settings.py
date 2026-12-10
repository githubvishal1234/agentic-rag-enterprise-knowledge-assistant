"""Server settings from the environment (or .env)."""

import os


def setting(name: str) -> str | None:
    """ASSISTANT_<name>, or the older POLICY_DESK_<name> if only that is set."""

    return os.environ.get(f"ASSISTANT_{name}") or os.environ.get(f"POLICY_DESK_{name}") or None


def number_setting(name: str, default: int) -> int:
    value = setting(name)
    if value is None:
        return default
    if not value.isdigit() or int(value) < 1:
        raise ValueError(f"ASSISTANT_{name} must be a whole number above 0")
    return int(value)
