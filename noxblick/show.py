from itertools import islice
import sys
import unicodedata

from .meanings import MEANINGS, meaning, website_groups

PROGRAMS = {"brave": "Brave", "firefox": "Firefox", "vscode": "VS Code"}


def line(text=""):
    clean = "".join("�" if unicodedata.category(c).startswith(("C", "Zl", "Zp"))
                    else c for c in text)
    encoding = sys.stdout.encoding
    if encoding:
        clean = clean.encode(encoding, "replace").decode(encoding, "replace")
    print(clean)


QUOTES = str.maketrans('“”"', "'" * 3)
BLANKS = str.maketrans(dict.fromkeys("\u3164\u115f\u1160\uffa0\u2800", " "))


def short(value, limit=200):
    text = " ".join(str(value).translate(BLANKS).split())
    return text if limit is None or len(text) <= limit else text[:limit - 1] + "…"


def quoted(value, limit=60):
    text = short(value, limit).translate(QUOTES)
    return f"“{text}”"


def sites(hosts, full):
    labels, wild, single, other = website_groups(hosts, full)
    limit = None if full else 200
    for group in (wild, single, other):
        shown = group if full else group[:10]
        format_value = quoted if group is other else short
        labels.extend(format_value(value, limit) for value in shown)
        if len(group) > len(shown):
            unit = "addresses" if group is other else "websites"
            labels[-1] += f" and {len(group) - 10} more {unit} (see --all)"
    if len(labels) < 2 or any(" and " in label for label in labels):
        return "; ".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def permission_names(program, keys, full):
    labels = []
    unknown = 0
    for key in keys:
        if meaning(program, key) is not None:
            labels.append(short(key, 60))
        else:
            unknown += 1
            if full or unknown <= 20:
                labels.append(quoted(key, None if full else 60))
    text = ", ".join(labels)
    if not full and unknown > 20:
        text += f" and {unknown - 20} more"
    return text


def explain(ext, api, hosts, full, later=False):
    keys = set(api)
    known = [key for program, key in MEANINGS if program == ext.program and key in keys]
    if hosts or known:
        if later:
            line("    May ask later to:")
        else:
            line("    May, when switched on:" if ext.enabled is False else "    May:")
    if hosts:
        line("    - read and change what you see on " + sites(hosts, full))
    for key in known:
        text = meaning(ext.program, key)
        line("    - " + text[0].lower() + text[1:] + (f" ({short(key, 60)})" if full else ""))
    unknown = [key for key in api if (ext.program, key) not in MEANINGS]
    if unknown:
        when = " (may ask later)" if later else ""
        line(f"    Not explained here{when}: " + permission_names(ext.program, unknown, full))


def access(ext, full, incomplete):
    explain(ext, ext.permissions, ext.hosts, full)
    explain(ext, ext.optional_permissions, ext.optional_hosts, full, later=True)
    if ext.access_unknown and ext.program == "brave":
        line("    Could not read what it may do.")
    elif not (ext.permissions or ext.hosts or ext.optional_permissions or ext.optional_hosts
            or ext.inactive_permissions or ext.inactive_hosts):
        if incomplete:
            line("    No permissions listed. Some information could not be read.")
        else:
            line("    asks for no special permissions")
    if ext.inactive_permissions or ext.inactive_hosts:
        values = []
        if ext.inactive_permissions:
            values.append(permission_names(ext.program, ext.inactive_permissions, full))
        if ext.inactive_hosts:
            values.append(sites(ext.inactive_hosts, full))
        line("    Asked for, but not active: " + ", ".join(values))
    if ext.access_unknown and ext.program == "firefox":
        line("    Firefox may have allowed more than is shown here.")
    if ext.hosts_limited:
        line("    You limited which websites it can access.")
    if ext.private_windows:
        line("    May run in private windows.")
    if ext.file_access and any(h[:7].lower() == "file://" or h == "<all_urls>" for h in ext.hosts):
        line("    May read local files.")


SOURCES = {
    "brave": {
        "Chrome Web Store": "from the Chrome Web Store",
        "unpacked folder": "loaded from a folder",
        "internal": "source unknown",
        "unknown": "source unknown",
        "policy": "installed by a policy",
        "command line": "loaded by a start option",
        "component": "",
        "external": "",
    },
    "firefox": {"unknown": "source unknown"},
    "vscode": {"gallery": "from the extension store", "vsix": "installed from a file"},
}


def show_extension(ext, full, incomplete):
    title = short(ext.name or "", 80)
    if not any(unicodedata.category(c)[0] not in "CMZ" for c in title.rstrip("…")):
        title = short(ext.id or "Unnamed", 120)
    if title.endswith(("(on)", "(off)", "(status unknown)")):
        title = quoted(title, None)
    if ext.version:
        title += " " + short(ext.version, 40)
    if ext.program != "vscode":
        title += {True: " (on)", False: " (off)", None: " (status unknown)"}[ext.enabled]
    line("  " + title)
    details = ["ID " + short(ext.id or "unknown", 120)]
    if ext.kind and ext.kind != "extension":
        details.append(short(ext.kind))
    if ext.origin == "built-in":
        details.append("built-in")
    elif ext.origin == "other program":
        details.append("installed by another program")
    if ext.marked_builtin:
        details.append("marked as built-in in VS Code's file")
    if ext.source:
        source = SOURCES.get(ext.program, {}).get(ext.source, "from " + short(ext.source))
        if source:
            details.append(source)
    if ext.from_webstore and ext.source != "Chrome Web Store":
        details.append("from the Chrome Web Store")
    line("    " + ", ".join(details))
    if ext.publisher:
        line(f"    Publisher: {quoted(ext.publisher)} (not checked)")
    if ext.program != "vscode":
        access(ext, full, incomplete)


def count(n):
    return f"{n or 'no'} extension" + ("" if n == 1 else "s")


def show(reports, full=False):
    for program, label in PROGRAMS.items():
        group = [r for r in reports if r.program == program]
        if not group:
            line(label + ": not found")
        visible_code = False
        for report in group:
            visible = [e for e in report.extensions if full or e.origin != "built-in"]
            hidden = len(report.extensions) - len(visible)
            profile = ", profile " + short(report.profile) if report.profile else ""
            total = count(len(visible))
            if report.problems:
                total += " found (incomplete)"
            line(label + profile + ": " + total)
            if program == "vscode" and visible:
                visible_code = True
                line("  VS Code sets no limits per extension. Each one can do what you can: "
                     "read and change your files, start programs and use the internet.")
            for ext in visible:
                line()
                show_extension(ext, full, report.problems)
            if hidden:
                plural = "" if hidden == 1 else "s"
                line(f"  {hidden} built-in extension{plural} not shown.")
            n = len(report.leftovers)
            if n:
                plural = "" if n == 1 else "s"
                line(f"  {n} leftover folder{plural}, not installed.")
                if full:
                    for path in report.leftovers:
                        line("    " + short(path))
            if visible_code and report is group[-1]:
                line("  VS Code does not say here whether an extension is switched off.")
            line()
    total = sum(len(r.problems) for r in reports)
    if total:
        line("Could not be read, or needs a look:")
        problems = ((r, p) for r in reports for p in r.problems)
        for report, problem in islice(problems, 50):
            line(f"  {PROGRAMS[report.program]} {short(report.profile)}: {short(problem)}")
        if total > 50:
            line(f"  {total - 50} more problems")
