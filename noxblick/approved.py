"""Persist approved extensions so changed code can be spotted later."""

import dataclasses
import hashlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .files import ERRORS, LARGE, Problems, read
from .model import Extension
from .show import PROGRAMS

_MAX_FILES = 100000
_MAX_BYTES = 4 * 1024**3
_BLOCK = 1024 * 1024
# File lists make this much larger than a browser's own files; save never exceeds it.
_LIMIT = 4 * LARGE


@dataclass
class Entry:
    """One approved extension, tied to its profile folder."""
    ext: Extension
    folder: str
    files: dict[str, str] | None = None


def approved_file(data_home: Path) -> Path:
    """Keep approvals under the data home, out of profile folders."""
    return data_home / "noxblick" / "approved.json"


def _digest(path, budget: int, package: bool = False, follow: bool = False) -> tuple[str, int]:
    """Hash one regular file; return (hex, bytes read) or raise."""
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | (0 if follow else os.O_NOFOLLOW)
    with open(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > budget:
            raise ValueError("not a regular file, or too large")
        if package and info.st_size <= LARGE:
            data = stream.read(LARGE + 1)
            if len(data) > min(budget, LARGE):
                raise ValueError("file grew while reading")
            return hashlib.sha256(_without_metadata(data)).hexdigest(), len(data)
        digest = hashlib.sha256()
        total = 0
        while chunk := stream.read(_BLOCK):
            total += len(chunk)
            if total > budget:
                raise ValueError("file grew while reading")
            digest.update(chunk)
        return digest.hexdigest(), total


class _Number(str):
    """A number kept as written, so that nearly equal ones stay different."""


def _tagged(value):
    """Mark numbers and texts, so that neither can pass for the other."""
    if isinstance(value, str):
        return ("n:" if isinstance(value, _Number) else "s:") + value
    if isinstance(value, list):
        return [_tagged(item) for item in value]
    if isinstance(value, dict):
        return {key: _tagged(item) for key, item in value.items()}
    return value


def _without_metadata(data: bytes) -> bytes:
    """VS Code adds "__metadata" to package.json on install. Key order is kept."""
    try:
        # A repeated key raises, so such a file is hashed as it is.
        value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique,
                           parse_float=_Number, parse_int=_Number)
        if not isinstance(value, dict):
            return data
        value.pop("__metadata", None)
        return json.dumps(_tagged(value)).encode("ascii")
    except (ValueError, RecursionError):
        return data


def fingerprint(path: Path | None, program: str) -> dict[str, str] | None:
    """Snapshot extension code; None means it could not be checked completely."""
    if path is None:
        return None
    try:
        result = {}
        if os.path.islink(path):
            result["."] = "link:" + os.readlink(path)
        root = os.path.realpath(path, strict=True)
        info = os.stat(root)
        if stat.S_ISREG(info.st_mode):
            result[path.name] = _digest(root, _MAX_BYTES)[0]
            return result
        if not stat.S_ISDIR(info.st_mode):
            return None
        count = total = 0
        for dirpath, dirnames, filenames in os.walk(root, onerror=_raise):
            for name in [*dirnames, *filenames]:
                full = os.path.join(dirpath, name)
                mode = os.lstat(full).st_mode
                relative = os.path.relpath(full, root)
                if stat.S_ISDIR(mode) or (
                        program == "brave" and relative == "_metadata/computed_hashes.json"):
                    continue
                count += 1
                if count > _MAX_FILES:
                    return None
                size = 0
                if stat.S_ISLNK(mode):
                    value = "link:" + os.readlink(full)
                    try:
                        target = os.stat(full).st_mode
                    except FileNotFoundError:
                        target = 0
                    if stat.S_ISREG(target):
                        digest, size = _digest(full, _MAX_BYTES - total, follow=True)
                        value += " " + digest
                    elif stat.S_ISDIR(target):
                        # A folder outside is not walked, so its code would go unseen.
                        if not Path(os.path.realpath(full)).is_relative_to(root):
                            return None
                elif stat.S_ISREG(mode):
                    value, size = _digest(full, _MAX_BYTES - total,
                                          package=program == "vscode" and relative == "package.json")
                else:
                    value = "special"
                total += size
                result[relative] = value
        return result
    except (OSError, ValueError, RecursionError):
        return None


def _raise(error):
    raise error


def _make_private(folder: Path) -> None:
    """Create what is missing for this user only; leave existing folders as they are."""
    if folder.is_dir():
        return
    _make_private(folder.parent)
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        return
    folder.chmod(0o700)


def save(file: Path, entries: list[Entry]) -> None:
    """Write approvals atomically so a crash never leaves a half file."""
    approved = []
    for entry in entries:
        data = dataclasses.asdict(entry.ext)
        data["path"] = str(data["path"]) if data["path"] is not None else None
        data["folder"] = entry.folder
        data["files"] = entry.files
        approved.append(data)
    # ensure_ascii keeps broken Unicode in names as escapes, so it survives.
    payload = json.dumps({"format": 1, "approved": approved}, ensure_ascii=True)
    if len(payload) > _LIMIT:
        raise OSError("the approved list would be too large")
    _make_private(file.parent)
    fd, temporary = tempfile.mkstemp(dir=str(file.parent), prefix=file.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, file)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


_STR_OR_NONE = {"id", "name", "version", "publisher", "publisher_id", "kind",
                "source", "update_url", "path"}
_BOOL_OR_NONE = {"enabled", "private_windows", "file_access"}
_LIST_FIELDS = {"permissions", "hosts", "inactive_permissions", "inactive_hosts",
                "optional_permissions", "optional_hosts"}
_BOOL_FIELDS = {"hosts_limited", "marked_builtin", "application_scoped",
                "from_webstore", "access_unknown"}
_STR_FIELDS = {"program", "profile", "origin"}
_FIELDS = _STR_OR_NONE | _BOOL_OR_NONE | _LIST_FIELDS | _BOOL_FIELDS | _STR_FIELDS


def _valid_value(name, value) -> bool:
    """Check one field exactly as the model declares it."""
    if name in _STR_FIELDS:
        return type(value) is str
    if name in _STR_OR_NONE:
        return value is None or type(value) is str
    if name in _BOOL_OR_NONE:
        return value is None or type(value) is bool
    if name in _BOOL_FIELDS:
        return type(value) is bool
    return type(value) is list and all(type(item) is str for item in value)


def _unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("the same key appears twice")
    return value


def load(file: Path) -> tuple[list[Entry] | None, str | None]:
    """Load approvals; any defect invalidates the file instead of dropping an entry."""
    problems = Problems()
    text = read(file, problems, kind=str, limit=_LIMIT, optional=True)
    if text is None:
        if problems.count:
            return None, problems.messages[0]
        # A link that leads nowhere is damage, not "nothing approved".
        return None, "broken link or unreadable file" if os.path.lexists(file) else None
    try:
        data = json.loads(text, object_pairs_hook=_unique)
    except ERRORS as exc:
        return None, str(exc)
    if type(data) is not dict or type(data.get("format")) is not int or data["format"] != 1:
        return None, "unsupported format"
    if type(data.get("approved")) is not list:
        return None, "approved must be a list"
    entries = []
    for item in data["approved"]:
        if type(item) is not dict or not _FIELDS.issubset(item) or "folder" not in item or "files" not in item:
            return None, "approved entry is incomplete"
        if type(item["folder"]) is not str:
            return None, "approved entry has a bad folder"
        files = item["files"]
        if files is not None and not (type(files) is dict
                                      and all(type(k) is str and type(v) is str for k, v in files.items())):
            return None, "approved entry has bad files"
        values = {}
        for name in _FIELDS:
            if not _valid_value(name, item[name]):
                return None, f"approved entry has a bad {name}"
            values[name] = Path(item[name]) if name == "path" and item[name] is not None else item[name]
        if values["program"] not in PROGRAMS:
            return None, "approved entry has a bad program"
        if values["origin"] not in ("user", "built-in", "other program"):
            return None, "approved entry has a bad origin"
        entries.append(Entry(Extension(**values), item["folder"], files))
    return entries, None
