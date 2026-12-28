import re

from . import sites
from .files import LARGE, Problems, exists, folders, get, items, read, resolve
from .model import Extension, ProfileReport

SOURCES = {1: "internal", 2: "external", 3: "external", 4: "unpacked folder",
           5: "component", 6: "external", 7: "policy", 8: "command line",
           9: "policy", 10: "component"}


def localized(manifest, folder, errors):
    name = get(manifest, "name", errors)
    locale = get(manifest, "default_locale", errors)
    if locale is not None and not re.fullmatch(r"[A-Za-z]{2,3}(?:_[A-Za-z0-9]{2,8})*", locale):
        errors.append(f"Invalid default_locale: {locale}")
        locale = None
    match = re.fullmatch(r"__MSG_(.+)__", name or "")
    if match and not folder:
        errors.append(f"No translation for {name}")
    if match and folder:
        for lang in dict.fromkeys([locale, "en", "en_US"]):
            if not lang:
                continue
            path = resolve(folder, f"_locales/{lang}/messages.json", errors)
            messages = read(path, errors, optional=True) if path else None
            for key in messages or {}:
                if key.casefold() == match[1].casefold():
                    entry = get(messages, key, errors, dict, {})
                    if message := get(entry, "message", errors):
                        return message
        errors.append(f"No translation for {name}")
    return name


def names(data, key, errors):
    for value in get(data, key, errors, list, []):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict) and len(value) == 1:
            yield next(iter(value))
        else:
            errors.append(f"Invalid item in {key}")


def declared(data, prefix, errors):
    api = []
    hosts = list(names(data, prefix + "host_permissions", errors))
    for value in names(data, prefix + "permissions", errors):
        (hosts if "://" in value or value == "<all_urls>" else api).append(value)
    return api, hosts


def access(ext, entry, manifest, errors):
    active = get(entry, "active_permissions", errors, dict)
    ext.access_unknown = manifest is None and (ext.origin == "built-in" or active is None)
    manifest = manifest or {}
    get(manifest, "manifest_version", errors, int)
    required = declared(manifest, "", errors)
    for script in items(get(manifest, "content_scripts", errors, list, []), errors):
        required[1].extend(names(script, "matches", errors))
    if active is None:
        now = required
    else:
        now = tuple([item for key in keys for item in names(active, key, errors)]
                    for keys in (("api", "manifest_permissions"), ("explicit_host", "scriptable_host")))
    if ext.hosts_limited:
        runtime = get(entry, "runtime_granted_permissions", errors, dict, {})
        granted = [item for key in ("explicit_host", "scriptable_host")
                   for item in names(runtime, key, errors)]
        if active is not None:
            required[1].extend(now[1])
        now = now[0], granted
    if get(manifest, "devtools_page", errors):
        now[0].append("devtools_page")
    overrides = get(manifest, "chrome_url_overrides", errors, dict, {})
    for key in ("newtab", "history", "bookmarks"):
        if get(overrides, key, errors) is not None:
            now[0].append("chrome_url_overrides." + key)

    if not ext.file_access:
        if now[1] is not required[1]:
            required[1].extend(h for h in now[1] if h[:7].lower() == "file://")
        now = now[0], [h for h in now[1] if h[:7].lower() != "file://"]
    optional = declared(manifest, "optional_", errors)
    inactive, later = sites.remaining(now[1], required[1], optional[1], ext.file_access)
    ext.access(now, (required[0], inactive), (optional[0], later))


def add(report, identifier, entry, recovered=False):
    errors = Problems()
    read_entry(report, identifier, entry, errors, recovered)
    report.problems.extend(f"{identifier}: {error}" for error in errors)


def read_entry(report, identifier, entry, errors, recovered):
    state = get(entry, "state", errors, int)
    if state == 2 or not ("path" in entry or "manifest" in entry):
        return
    location = get(entry, "location", errors, int)
    ext = Extension("brave", report.profile, identifier)
    if location in (5, 10):
        ext.origin = "built-in"
    elif location in (2, 3, 6):
        ext.origin = "other program"
    ext.from_webstore = get(entry, "from_webstore", errors, bool, False)
    ext.source = SOURCES.get(location, "unknown")
    if ext.from_webstore and ext.source not in ("policy", "external"):
        ext.source = "Chrome Web Store"
    if not recovered and "state" not in entry and "disable_reasons" not in entry:
        ext.enabled = True
    if state in (0, 1, 3):
        ext.enabled = bool(state)
    elif state is not None:
        errors.append("unknown state")
    if "disable_reasons" in entry:
        reasons = entry["disable_reasons"]
        if type(reasons) in (list, int):
            ext.enabled = not reasons and state != 0
        else:
            errors.append("invalid disable_reasons")
    withheld = get(entry, "withholding_permissions", errors, bool, False)
    ext.hosts_limited = withheld and location not in (5, 7, 9, 10)
    ext.private_windows = get(entry, "incognito", errors, bool) or None
    ext.file_access = get(entry, "newAllowFileAccess", errors, bool) or None
    path = get(entry, "path", errors)
    if path is not None:
        ext.path = resolve(report.folder / "Extensions", path, errors, absolute=True)
    cached = get(entry, "manifest", errors, dict)
    manifest = None
    if ext.path:
        file = resolve(ext.path, "manifest.json", errors)
        if file:
            manifest = read(file, [] if ext.origin == "built-in" else errors)
    elif ext.origin != "built-in":
        errors.append("missing manifest path")
    if manifest is None:
        manifest = cached
    if manifest is None and ext.origin == "built-in":
        errors.append("Could not read the built-in manifest")
    access(ext, entry, manifest, errors)
    manifest = manifest or {}
    ext.name = localized(manifest, ext.path, errors)
    ext.version = get(manifest, "version", errors)
    ext.update_url = get(manifest, "update_url", errors)
    if get(manifest, "theme", errors, dict) is not None:
        ext.kind = "theme"
    report.extensions.append(ext)


def profile(folder):
    report = ProfileReport("brave", folder.name, folder)
    errors = report.problems
    settings = {}
    recover = False
    for filename in ("Preferences", "Secure Preferences"):
        optional = filename.startswith("Secure")
        before = len(errors)
        data = read(folder / filename, errors, limit=LARGE, optional=optional) or {}
        extensions = get(data, "extensions", errors, dict, {})
        entries = get(extensions, "settings", errors, dict, {})
        recover |= len(errors) > before
        for identifier in entries:
            entry = entries[identifier]
            if not isinstance(entry, dict):
                errors.append(f"{identifier}: expected an extension record")
                recover = True
            else:
                settings.setdefault(identifier, {}).update(entry)
    for identifier, entry in settings.items():
        add(report, identifier, entry)
    installed = {ext.id for ext in report.extensions}
    if recover:
        errors.append("Brave: status is unknown for extensions found only on disk")
    root = folder / "Extensions"
    for path in folders(root, errors):
        if path.name == "Temp" or path.name in installed:
            continue
        if recover and settings.get(path.name, {}).get("state") != 2:
            versions = folders(path, errors)
            if not versions:
                errors.append(f"{path.name}: no extension version folder")
            for version in versions:
                add(report, path.name, {"path": str(version.relative_to(root))}, recovered=True)
        else:
            report.leftovers.append(path)
    return report


def read_profiles(home, config):
    for base in (config, home / ".var/app/com.brave.Browser/config"):
        root = base / "BraveSoftware/Brave-Browser"
        scan = ProfileReport("brave", "", root)
        for folder in folders(root, scan.problems):
            if any(exists(folder / name, scan.problems)
                   for name in ("Preferences", "Secure Preferences", "Extensions")):
                yield profile(folder)
        if scan.problems:
            yield scan
