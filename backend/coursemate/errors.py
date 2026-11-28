"""Errors whose message is meant for the student, independent of the web layer."""


class UserError(Exception):
    """Something the student can act on: a bad link, a missing setup step, Ollama down.

    The API turns it into `{"detail": message}` with `status` (see main.py); the MCP
    server shows the message as a tool error.
    """
    status = 400

    def __init__(self, message, status=None):
        super().__init__(message)
        if status is not None:
            self.status = status


class NotFound(UserError):
    status = 404
