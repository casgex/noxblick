import json
import os
from pathlib import Path
import stat

SMALL = 5 * 1024**2
LARGE = 64 * 1024**2
ERRORS = (OSError, ValueError, RecursionError, RuntimeError, OverflowError)


class Problems:
    """Count repeated errors without keeping every message."""
    def __init__(self):
        self.messages = []
        self.count = 0

    def append(self, message):
        self.count += 1
        if self.count <= 20:
            self.messages.append(message)

    def __iter__(self):
        yield from self.messages
        if self.count > 20:
            yield f"{self.count - 20} more problems"


def read(path, problems, kind=dict, limit=SMALL, optional=False):
    """Open first so a FIFO cannot block a check followed by a second open."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("not a regular file")
            if info.st_size > limit:
                raise ValueError("file too large")
            with open(fd, "rb", closefd=False) as stream:
                data = stream.read(limit + 1)
        finally:
            os.close(fd)
        if len(data) > limit:
            raise ValueError("file too large")
        value = data.decode("utf-8-sig")
        if kind is not str:
            value = json.loads(value)
        if type(value) is not kind:
            raise ValueError("unexpected file format")
        return value
    except ERRORS as exc:
        if not (optional and isinstance(exc, FileNotFoundError)):
            problems.append(f"{path}: {exc}")
        return None


def get(obj, key, problems, kind=str, default=None, nullable=False):
    if key not in obj or (nullable and obj[key] is None):
        return default
    if type(obj[key]) is kind:
        return obj[key]
    problems.append(f"Wrong type for {key}")
    return default


def entries(values, problems, nested=False):
    """Keep the original position when an ID is missing or malformed."""
    for number, entry in enumerate(values, 1):
        label = f"entry {number}"
        if not isinstance(entry, dict):
            problems.append(f"{label}: expected an extension record")
            continue
        identity = entry.get("identifier") if nested else entry
        if isinstance(identity, dict) and isinstance(identity.get("id"), str):
            label = identity["id"] or label
        errors = Problems()
        yield entry, errors
        problems.extend(f"{label}: {error}" for error in errors)


def items(values, problems, kind=dict):
    for i, value in enumerate(values):
        if type(value) is kind:
            yield value
        else:
            problems.append(f"Wrong type at item {i + 1}")


def resolve(base, name, problems, absolute=False):
    try:
        path = Path(name)
        if not name or "\0" in name:
            raise ValueError("invalid path")
        os.fsencode(name)
        if path.is_absolute():
            if absolute:
                return path
        elif ".." not in path.parts:
            full = base / path
            if full.resolve().is_relative_to(base.resolve()):
                return full
        raise ValueError("path outside folder")
    except ERRORS as exc:
        problems.append(f"{name}: {exc}")


def exists(path, problems):
    try:
        path.lstat()
        return True
    except FileNotFoundError:
        return False
    except ERRORS as exc:
        problems.append(f"{path}: {exc}")
        return False


def folders(root, problems):
    result = []
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    if entry.is_dir() and (path := resolve(root, entry.name, problems)):
                        result.append(path)
                except ERRORS as exc:
                    problems.append(f"{entry.path}: {exc}")
    except FileNotFoundError:
        pass
    except ERRORS as exc:
        problems.append(f"{root}: {exc}")
    return sorted(result)
