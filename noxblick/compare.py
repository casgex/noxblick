"""Spot what changed since approval, so added access is never missed."""

from dataclasses import dataclass, field
import re

from .approved import Entry

# Like sites.WEB, with the connection schemes and the parts captured.
WEBSITE = re.compile(r"(https?|wss?|\*)://(\*|(?:\*\.)?[\w.-]+|\[[0-9a-f:]+\])"
                     r"(?::(\d+|\*))?(?=/|$)", re.I)
# Paths with "*" elsewhere than at the end are tried one by one, so only so many.
MAX_GLOBS = 200


@dataclass
class Reach:
    """The patterns that reach something the approved ones did not."""

    sites: list[str] = field(default_factory=list)  # on a site not reached before
    more: list[str] = field(default_factory=list)   # more pages or connections on a site
    files: list[str] = field(default_factory=list)  # local files

    def __bool__(self):
        return bool(self.sites or self.more or self.files)


@dataclass
class Change:
    """One difference between approved and current, with raw values only."""

    kind: str
    warn: bool
    details: list[str] = field(default_factory=list)
    reach: Reach | None = None  # for the website kinds


@dataclass
class Result:
    """One current or vanished extension and how it compares to approval."""

    status: str
    entry: Entry
    old: Entry | None = None
    changes: list[Change] = field(default_factory=list)

    @property
    def warn(self) -> bool:
        """Warn for new non-built-in extensions and for any warning change."""
        if self.status == "new" and self.entry.ext.origin != "built-in":
            return True
        return any(change.warn for change in self.changes)


def id_key(program: str, ident: str | None) -> str:
    """The form in which IDs are compared. Only VS Code ignores case."""
    ident = ident or ""
    return ident.casefold() if program == "vscode" else ident


def _key(entry: Entry):
    """Group by program, profile folder and ID."""
    return (entry.ext.program, entry.folder, id_key(entry.ext.program, entry.ext.id))


def _added(values: list[str], known) -> list[str]:
    """Keep values not in known, in order, without repeats."""
    return [value for value in dict.fromkeys(values) if value not in known]


def local(ext) -> bool:
    """Whether <all_urls> includes files on this computer."""
    return ext.program == "firefox" or ext.file_access is True


def expand(pattern: str, program: str, files: bool) -> list:
    """Turn a pattern into plain (scheme, host, port, path) parts.

    This is the one place that says what a pattern means. What cannot be
    parsed stays as text and is only equal to itself.
    """
    schemes = ("http", "https", "ws", "wss") if program == "firefox" else ("http", "https")
    if pattern == "<all_urls>":
        parts = [(scheme, "*", None, "/*") for scheme in schemes]
        return parts + [("file", "", None, "/*")] if files else parts
    if pattern[:7].lower() == "file://":
        rest = pattern[7:]
        return [("file", "", None, rest[rest.find("/"):] if "/" in rest else "/*")]
    match = WEBSITE.match(pattern)
    if not match:
        return [pattern]
    scheme, host, port = match[1].lower(), match[2].lower(), match[3]
    path = pattern[match.end():] or "/*"
    return [(s, host, port, path) for s in (schemes if scheme == "*" else (scheme,))]


def _is_file(part) -> bool:
    return isinstance(part, tuple) and part[0] == "file"


def _hosts(host: str):
    """The hosts of patterns that include this one, as in sites.py."""
    yield host
    yield "*"
    if len(host) <= 253:
        while host and host != "*":
            yield "*." + host
            host = host.partition(".")[2]


def _glob(pieces: list[str], text: str) -> bool:
    """Match a path split at "*": each piece in order, without backtracking."""
    first, *middle, last = pieces
    at, end = len(first), len(text) - len(last)
    if at > end or not text.startswith(first) or not text.endswith(last):
        return False
    for piece in middle:
        at = text.find(piece, at, end)
        if at < 0:
            return False
        at += len(piece)
    return True


def reach(program: str, had: list, wanted: list[str], files: bool) -> Reach:
    """Return what the wanted patterns reach beyond the approved ones.

    had is a list of (patterns, files) pairs; files says whether <all_urls>
    includes local files there. Swap old and new to get what was lost.
    """
    known = set()
    starts: dict[tuple, list[str]] = {}
    inner: dict[tuple, dict[str, None]] = {}
    for patterns, with_files in had:
        for pattern in dict.fromkeys(patterns):
            for part in expand(pattern, program, with_files):
                known.add(part)
                if not isinstance(part, tuple) or "*" not in part[3]:
                    continue
                path = part[3]
                if path.find("*") == len(path) - 1:
                    starts.setdefault(part[:3], []).append(path[:-1])
                else:
                    inner.setdefault(part[:3], {})[path] = None
    prefixes = {key: tuple(paths) for key, paths in starts.items()}
    # Schemes often share the same paths; each such list is tried once per path.
    shared: dict[tuple, int] = {}
    globs, lists = {}, []
    for key, paths in inner.items():
        checked = tuple(paths)[:MAX_GLOBS]
        if checked not in shared:
            shared[checked] = len(lists)
            lists.append([path.split("*") for path in checked])
        globs[key] = shared[checked]
    tried: dict[tuple, bool] = {}
    known_hosts = {part[1] for part in known if isinstance(part, tuple) and part[0] != "file"}

    def matches(number, path):
        if (number, path) not in tried:
            tried[number, path] = any(_glob(pieces, path) for pieces in lists[number])
        return tried[number, path]

    def covered(part):
        if part in known:
            return True
        if not isinstance(part, tuple):
            return False
        scheme, host, port, path = part
        keys = [(scheme, h, p) for h in _hosts(host) for p in {None, "*", port}]
        return (any((*key, path) in known or path.startswith(prefixes.get(key, ()))
                    for key in keys)
                or any(key in globs and matches(globs[key], path) for key in keys))

    result = Reach()
    for pattern in dict.fromkeys(wanted):
        missing = [part for part in expand(pattern, program, files) if not covered(part)]
        if any(map(_is_file, missing)):
            result.files.append(pattern)
        web = [part for part in missing if not _is_file(part)]
        if web:
            seen = isinstance(web[0], tuple) and any(h in known_hosts for h in _hosts(web[0][1]))
            (result.more if seen else result.sites).append(pattern)
    return result


def _switch_off(ext) -> bool:
    """Brave reads no local file until you turn its switch on."""
    return ext.program == "brave" and ext.file_access is not True


def new_reach(ext) -> tuple[Reach, Reach, Reach, bool]:
    """What a new extension may do now, asks for, and may ask for later.

    The last value says that it asks for local files with the switch off.
    """
    files = local(ext)
    active = reach(ext.program, [], ext.hosts, files)
    asked = reach(ext.program, [(ext.hosts, files)], ext.inactive_hosts, files)
    optional = reach(ext.program, [(ext.hosts, files), (ext.inactive_hosts, files)],
                     ext.optional_hosts, files)
    waiting = _switch_off(ext) and bool(active.files or asked.files)
    if waiting:
        active.files, asked.files = [], []
    return active, asked, optional, waiting


def _pair(old: list[Entry], new: list[Entry]) -> dict[int, int]:
    """Match positions in new to positions in old; equal entries stay separate."""
    pairs: dict[int, int] = {}
    free = dict(enumerate(old))
    for criteria in (
        lambda o, n: o == n,
        lambda o, n: o.ext.path == n.ext.path and o.ext.version == n.ext.version,
        lambda o, n: o.ext.path == n.ext.path,
        lambda o, n: o.ext.version == n.ext.version,
        lambda o, n: True,
    ):
        for j, entry in enumerate(new):
            if j in pairs:
                continue
            for i, approved in free.items():
                # Without an ID only the folder says that it is the same one.
                if not entry.ext.id and approved.ext.path != entry.ext.path:
                    continue
                if criteria(approved, entry):
                    pairs[j] = i
                    del free[i]
                    break
    return pairs


def compare(old: list[Entry], new: list[Entry]) -> list[Result]:
    """Pair approved entries with current ones and report what changed."""
    groups: dict[object, tuple[list[int], list[int]]] = {}
    for i, entry in enumerate(old):
        groups.setdefault(_key(entry), ([], []))[0].append(i)
    for j, entry in enumerate(new):
        groups.setdefault(_key(entry), ([], []))[1].append(j)

    paired: dict[int, int] = {}  # position in new -> position in old
    for old_at, new_at in groups.values():
        for j, i in _pair([old[i] for i in old_at], [new[j] for j in new_at]).items():
            paired[new_at[j]] = old_at[i]

    results: list[Result] = []
    for j, entry in enumerate(new):
        if j not in paired:
            results.append(Result("new", entry))
            continue
        approved = old[paired[j]]
        changes = differences(approved, entry)
        results.append(Result("changed" if changes else "same", entry, approved, changes))
    matched = set(paired.values())
    results.extend(Result("gone", entry, entry)
                   for i, entry in enumerate(old) if i not in matched)
    return results


ACCESS = {"permissions", "websites", "asked permissions", "asked websites",
          "files access", "files asked", "private windows", "optional permissions", "optional websites"}


def differences(old: Entry, new: Entry) -> list[Change]:
    """List changes from approved to current, access first.

    Built-in extensions change with their program, so only added access is
    listed for them, and never as a warning.
    """
    o, n = old.ext, new.ext
    builtin = o.origin == "built-in" and n.origin == "built-in"
    changes: list[Change] = []

    def add(kind: str, warn: bool, details: list[str]) -> None:
        if details:
            changes.append(Change(kind, warn, details))

    def flag(kind: str, warn: bool) -> None:
        changes.append(Change(kind, warn))

    def websites(kind: str, warn: bool, gained: Reach) -> None:
        if gained:
            changes.append(Change(kind, warn, gained.sites + gained.more + gained.files, gained))

    program = n.program
    before, now = (o.hosts, local(o)), (n.hosts, local(n))

    add("permissions", True, _added(n.permissions, set(o.permissions)))
    gained = reach(program, [before], n.hosts, local(n))
    # Local files of the active list get their own line.
    websites("websites", True, Reach(gained.sites, gained.more))
    # A browser may hold back new permissions until you agree; they still count.
    add("asked permissions", True, _added(
        n.inactive_permissions,
        set(o.permissions) | set(o.inactive_permissions) | set(n.permissions)))
    asked = reach(program, [before, (o.inactive_hosts, local(o)), now],
                  n.inactive_hosts, local(n))
    switched = n.file_access is True and o.file_access is not True
    if _switch_off(n):
        if gained.files or asked.files:
            flag("files asked", True)
        asked.files = []
    elif switched or gained.files:
        flag("files access", True)
    websites("asked websites", True, asked)
    if n.private_windows is True and o.private_windows is not True:
        flag("private windows", True)
    add("optional permissions", False, _added(
        n.optional_permissions,
        set(o.permissions) | set(o.optional_permissions) | set(n.permissions)))
    optional = reach(program, [before, (o.optional_hosts, local(o)), now,
                               (n.inactive_hosts, local(n))], n.optional_hosts, local(n))
    websites("optional websites", False, optional)
    if builtin:
        return [Change(c.kind, False, c.details, c.reach) for c in changes if c.kind in ACCESS]
    if o.hosts_limited and not n.hosts_limited:
        flag("limit removed", True)
    if n.hosts_limited and not o.hosts_limited:
        flag("limit added", False)
    if o.update_url != n.update_url:
        add("update address", True, [o.update_url or "", n.update_url or ""])
    if o.publisher_id != n.publisher_id or o.publisher != n.publisher:
        add("publisher", True, [o.publisher or "", n.publisher or ""])
    if (o.source, o.origin, o.from_webstore, o.marked_builtin) != (
        n.source, n.origin, n.from_webstore, n.marked_builtin
    ):
        add("source", True, [o.source or "", n.source or ""])
    if n.access_unknown and not o.access_unknown:
        flag("access unknown", True)
    if o.name != n.name:
        add("name", False, [o.name or "", n.name or ""])
    if o.version != n.version:
        add("version", False, [o.version or "", n.version or ""])
    same_version = o.version == n.version
    if old.files is not None and new.files is not None:
        if same_version:
            add("code", True, sorted(
                name for name in old.files.keys() | new.files.keys()
                if old.files.get(name) != new.files.get(name)))
    elif old.files is not None and n.origin != "built-in":
        # Checkable before and not now: with the same version that hides changes.
        flag("code unreadable", same_version)
    elif new.files is not None and o.origin != "built-in":
        flag("code not approved", False)
    if n.enabled is True and o.enabled is False:
        flag("switched on", False)
    elif n.enabled is False and o.enabled is True:
        flag("switched off", False)
    if not n.access_unknown:
        add("less permissions", False, _added(o.permissions, set(n.permissions)))
        # The same comparison the other way round, so a gain is never a loss.
        lost = reach(program, [now], o.hosts, local(o))
        websites("less websites", False, Reach(sites=lost.sites))
        websites("narrower websites", False, Reach(more=lost.more))
        if o.private_windows is True and n.private_windows is not True:
            flag("private windows off", False)
        if o.file_access is True and n.file_access is not True:
            flag("files access off", False)
        elif lost.files:
            left = any(_is_file(part) for h in n.hosts for part in expand(h, program, local(n)))
            flag("fewer files" if left else "no files", False)
    return changes
