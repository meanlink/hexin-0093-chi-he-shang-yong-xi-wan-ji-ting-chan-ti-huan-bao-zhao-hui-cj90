"""Errors a caller can correct at the next request."""


class BusinessError(Exception):
    def __init__(self, message, status=409, *, code="business_rule"):
        super().__init__(message)
        self.status = status
        self.code = code

    def payload(self):
        return {"error": self.code, "detail": str(self)}
