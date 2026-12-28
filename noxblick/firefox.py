import configparser
from urllib.parse import urlsplit

from . import sites
from .files import ERRORS, LARGE, entries, exists, folders, get, items, read, resolve
from .model import Extension, ProfileReport

BUILTINS = {"app-builtin", "app-builtin-addons", "app-system-defaults",
            "app-system-addons", "app-system-profile"}
EXTERNAL = {"app-global", "app-system-user", "app-system-local", "app-system-share",
            "winreg-app-user", "winreg-app-global"}


def permissions(addon, key, errors, nullable=True):
    group = get(addon, key, errors, dict, {}, nullable=nullable)

    def strings(field):
        return list(items(get(group, field, errors, list, []), errors, str))

    api = strings("permissions")
    api.extend("data_collection:" + value for value in strings("data_collection"))
    return api, strings("origins")


def add(report, addon, errors, preferences, uncertain):
    identifier = get(addon, "id", errors)
    if not identifier:
        errors.append("Firefox add-on without an ID")
    ext = Extension("firefox", report.profile, identifier)
    ext.version = get(addon, "version", errors)
    ext.kind = get(addon, "type", errors)
    location = get(addon, "location", errors)
    foreign = get(addon, "foreignInstall", errors, bool)
    if location in BUILTINS:
        ext.origin = "built-in"
    elif foreign or location in EXTERNAL:
        ext.origin = "other program"
    ext.enabled = get(addon, "active", errors, bool)
    if get(addon, "userDisabled", errors, bool) and ext.enabled is None:
        ext.enabled = False
    locale = get(addon, "defaultLocale", errors, dict, {}, nullable=True)
    ext.name = get(locale, "name", errors, nullable=True)
    ext.publisher = get(locale, "creator", errors, nullable=True)
    ext.update_url = get(addon, "updateURL", errors, nullable=True)
    uri = get(addon, "sourceURI", errors, nullable=True)
    if uri:
        try:
            ext.source = urlsplit(uri).hostname
        except ValueError:
            errors.append("invalid sourceURI")
    if ext.origin == "user" and location not in ("app-profile", "app-temporary"):
        ext.source = "unknown"
    path = get(addon, "path", errors, nullable=True)
    if path is not None:
        ext.path = resolve(report.folder, path, errors, absolute=True)
    api, hosts = permissions(addon, "userPermissions", errors)
    requested = permissions(addon, "requestedPermissions", errors)
    optional = permissions(addon, "optionalPermissions", errors)
    has_requests = any(requested) or any(optional)
    before = errors.count
    extra, origins = permissions(preferences, identifier, errors, nullable=False)
    api.extend(extra)
    hosts.extend(origins)
    private = "internal:privateBrowsingAllowed"
    if private in api:
        ext.private_windows = True
    for group in (api, requested[0], optional[0]):
        group[:] = [key for key in group if key != private]
    ext.access_unknown = (ext.origin != "built-in" and (uncertain or errors.count > before)
                          and has_requests)
    inactive, later = sites.remaining(hosts, requested[1], optional[1])
    ext.access((api, hosts), (requested[0], inactive), (optional[0], later))
    report.extensions.append(ext)


def candidates(root, errors):
    ini = read(root / "profiles.ini", errors, str, LARGE, optional=True)
    if ini:
        parser = configparser.ConfigParser(interpolation=None, strict=True)
        try:
            parser.read_string(ini)
        except (configparser.Error, ValueError) as exc:
            errors.append(f"profiles.ini: {exc}")
            yield from folders(root, errors)
            return
        for section in parser.sections():
            if not section.startswith("Profile"):
                continue
            path = parser.get(section, "Path", fallback="")
            relative = parser.get(section, "IsRelative", fallback="1")
            if relative not in ("0", "1"):
                errors.append(f"{section}: invalid IsRelative")
                continue
            folder = resolve(root, path, errors, absolute=relative == "0")
            if folder:
                yield folder
    yield from folders(root, errors)


def read_profiles(home, config):
    flat = home / ".var/app/org.mozilla.firefox"
    seen = set()
    for root in (config / "mozilla/firefox", home / ".mozilla/firefox",
                 flat / ".mozilla/firefox", flat / "config/mozilla/firefox",
                 home / "snap/firefox/common/.mozilla/firefox"):
        scan = ProfileReport("firefox", "", root)
        for folder in candidates(root, scan.problems):
            path = folder / "extensions.json"
            missing = not exists(path, scan.problems)
            try:
                if missing and not (exists(folder / "prefs.js", scan.problems)
                                    or (folder / "extensions").is_dir()):
                    continue
                key = folder.resolve()
            except ERRORS as exc:
                scan.problems.append(str(exc))
                continue
            if key in seen:
                continue
            seen.add(key)
            report = ProfileReport("firefox", folder.name, folder)
            errors = report.problems
            if missing:
                errors.append("The extension list extensions.json is missing")
                yield report
                continue
            data = read(path, errors, limit=LARGE)
            if data is not None:
                get(data, "schemaVersion", errors, int)
                if "addons" not in data:
                    errors.append("Missing addons list")
                addons = get(data, "addons", errors, list, [])
                preferences = read(folder / "extension-preferences.json", errors,
                                   limit=LARGE, optional=True)
                uncertain = preferences is None or exists(folder / "extension-store-permissions", errors)
                for addon, problems in entries(addons, errors):
                    add(report, addon, problems, preferences or {}, uncertain)
            yield report
        if scan.problems:
            yield scan
