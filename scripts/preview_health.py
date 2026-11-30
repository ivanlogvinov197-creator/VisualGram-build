"""Transient failures on a loaded hosted Mac must not immediately end a session."""


class PreviewHealthMonitor:
    def __init__(self, check, failure_limit=3):
        self.check = check
        self.failure_limit = failure_limit
        self.failures = 0

    def poll(self):
        try:
            self.check()
        except Exception:
            self.failures += 1
            if self.failures >= self.failure_limit:
                raise RuntimeError("Simulator helper failed consecutive health checks") from None
            return False
        self.failures = 0
        return True
