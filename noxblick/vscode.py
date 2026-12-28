from dataclasses import replace
import re
from pathlib import Path

from .files import ERRORS, LARGE, Problems, entries, exists, folders, get, read, resolve
from .model import Extension, ProfileReport


def package_file(folder, name, errors):
    path = resolve(folder, name, errors)
    return read(path, errors) if path else None


def add(report, folder, errors, entry=None):
    package = package_file(folder, "package.json", errors) if folder else None
    if entry is None:
        if package is None:
            return
        parts = [get(package, key, errors) for key in ("publisher", "name")]
        identifier = ".".join(parts) if all(parts) else folder.name
        version = get(package, "version", errors)
        meta = {}
    else:
        identity = get(entry, "identifier", errors, dict, {})
        identifier = get(identity, "id", errors)
        get(identity, "uuid", errors)
        version = get(entry, "version", errors)
        meta = get(entry, "metadata", errors, dict, {})
    if not identifier:
        errors.append("VS Code extension without an ID")
    ext = Extension("vscode", report.profile, identifier, version=version, path=folder)
    ext.publisher = get(meta, "publisherDisplayName", errors)
    ext.publisher_id = get(meta, "publisherId", errors)
    ext.source = get(meta, "source", errors)
    ext.marked_builtin = get(meta, "isBuiltin", errors, bool, False)
    ext.application_scoped = get(meta, "isApplicationScoped", errors, bool, False)
    name = get(package or {}, "displayName", errors)
    if match := re.fullmatch(r"%(.+)%", name or ""):
        translations = package_file(folder, "package.nls.json", errors) or {}
        name = translations.get(match[1])
        if isinstance(name, dict):
            name = get(name, "message", errors)
        if not isinstance(name, str) or not name:
            errors.append("missing translation")
            name = None
    ext.name = name or identifier
    report.extensions.append(ext)


def resolved(folder, errors):
    try:
        return folder.resolve()
    except ERRORS as exc:
        errors.append(f"{folder}: {exc}")
        return folder


def folder_index(disk):
    names = {p.name.casefold(): p for p in disk}
    for folder in disk:
        name = folder.name.casefold()
        base = re.sub(r"-(?:(?:linux|alpine|darwin|win32)-[a-z0-9]+|web|universal)$", "", name)
        names.setdefault(base, folder)
    return names


def listed(report, root, records, old, used, names, default_ids):
    for entry, errors in entries(records, report.problems, nested=True):
        identity = entry.get("identifier")
        identifier = identity.get("id") if isinstance(identity, dict) else None
        meta = entry.get("metadata")
        if isinstance(meta, dict) and meta.get("isApplicationScoped") is True:
            if isinstance(identifier, str) and identifier.casefold() in default_ids:
                continue
            if report.profile:
                errors.append("application-scoped extension missing from default list")
        relative = get(entry, "relativeLocation", errors)
        location = get(entry, "location", errors, dict, {})
        path = get(location, "path", errors)
        folder = None
        if relative is not None:
            folder = resolve(root, relative, errors)
        elif path and Path(path).is_absolute():
            folder = resolve(root, path, errors, absolute=True)
        else:
            errors.append("Missing or invalid VS Code extension path")
        try:
            usable = folder is not None and folder != root and folder.is_dir()
        except ERRORS as exc:
            errors.append(str(exc))
            usable = False
        if not usable:
            version = entry.get("version")
            if isinstance(identifier, str) and isinstance(version, str):
                match = names.get(f"{identifier}-{version}".casefold())
                if match:
                    if folder is not None:
                        errors.append("Listed folder unavailable, matched by ID and version")
                    folder = match
        if folder:
            key = resolved(folder, errors)
            if old.get(folder.name) is True and key.parent == resolved(root, errors):
                errors.append("marked for removal, but still listed")
            used.add(key)
        add(report, folder, errors, entry)


def inherit(report, defaults):
    """Keep local entries even when the default profile shares a different version."""
    def key(ext):
        return (ext.id.casefold() if ext.id else ext.id, ext.version, ext.path)

    seen = {key(ext) for ext in report.extensions}
    for ext in defaults:
        if (ext.application_scoped or ext.marked_builtin) and key(ext) not in seen:
            report.extensions.append(replace(ext, profile=report.profile))
            seen.add(key(ext))


def read_profiles(home, config):
    flat = home / ".var/app/com.visualstudio.code"
    for root, base in ((home / ".vscode/extensions", config),
                       (flat / "data/vscode/extensions", flat / "config")):
        main = ProfileReport("vscode", "", root)
        errors = main.problems
        disk = {p: resolved(p, errors) for p in folders(root, errors)}
        profiles = [p for p in folders(base / "Code/User/profiles", errors)
                    if exists(p / "extensions.json", errors)]
        old = read(root / ".obsolete", errors, limit=LARGE, optional=True) or {}
        obsolete = {key for folder, key in disk.items() if get(old, folder.name, errors, bool)}
        names = folder_index(disk)
        defaults = ()
        default_ids = set()
        used = set()
        reports = []
        for path in [root, *profiles]:
            report = main if path == root else ProfileReport("vscode", path.name, path)
            records = read(path / "extensions.json", report.problems, list, LARGE,
                           optional=path == root and not disk)
            if records and not any(isinstance(entry, dict) for entry in records):
                listed(report, root, records, old, used, names, default_ids)
                records = None
            if records is None:
                if path == root and not disk and not errors:
                    continue
                report.problems.append("Cannot tell which extensions belong to this profile")
                for folder, key in disk.items():
                    if key not in obsolete and exists(folder / "package.json", report.problems):
                        used.add(key)
                        problems = Problems()
                        add(report, folder, problems)
                        report.problems.extend(f"{folder.name}: {p}" for p in problems)
            else:
                listed(report, root, records, old, used, names, default_ids)
            if path != root:
                inherit(report, defaults)
            elif records is not None:
                defaults = main.extensions
                default_ids = {ext.id.casefold() for ext in defaults if ext.id}
            reports.append(report)
        main.leftovers = [p for p, key in disk.items() if key not in used]
        yield from reports
