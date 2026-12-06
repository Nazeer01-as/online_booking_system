class AppError(Exception):
    """Domain error carrying an HTTP status, a stable machine code and a safe message."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def not_found(what: str = "Resource") -> AppError:
    # Used for both "does not exist" and "belongs to someone else" so ids can't be probed.
    return AppError(404, "NOT_FOUND", f"{what} not found")
