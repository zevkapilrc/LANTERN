from typing import Any


class LanternAPIError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        code: str,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.details = details


class LanternTransportError(Exception):
    def __init__(self, message: str, *, outcome_unknown: bool) -> None:
        super().__init__(message)
        self.outcome_unknown = outcome_unknown
