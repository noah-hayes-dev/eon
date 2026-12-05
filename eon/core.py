"""Clock, ids, errors. Nothing here touches the database or the network."""
import time
import uuid


class EonError(Exception):
    """Base class for errors EON raises on purpose."""


class InvalidInput(EonError):
    pass


def now() -> float:
    return time.time()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


EVERY = {"hourly": 3600, "daily": 86400, "weekly": 604800}
