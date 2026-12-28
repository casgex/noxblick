"""The "approve" and "changes" commands: say in plain words what is different."""

from itertools import islice
import os
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from .approved import Entry, fingerprint, load, save
from .compare import Reach, compare, id_key, new_reach
from .meanings import meaning
from .show import PROGRAMS, count, line, permission_names, quoted, short, sites
from .sites import key

CAVEAT = "Approving means you know these extensions. It does not mean they are safe."


def folder_of(report):
    """Absolute, so that a relative --home and an absolute one match."""
    return os.path.abspath(report.folder)


def current(reports) -> list[Entry]:
    """Take one snapshot; extensions shared by profiles are hashed once."""
    seen = {}
    entries = []
    for report in reports:
        for ext in report.extensions:
            files = None
            if ext.origin != "built-in":
                key = (ext.program, ext.path)
                if key not in seen:
                    seen[key] = fingerprint(ext.path, ext.program)
                files = seen[key]
            entries.append(Entry(ext, folder_of(report), files))
    return entries


def plain(value, limit, spaces=False):
    """Print a value from a file bare only if it cannot pass for our own text."""
    text = str(value)
    word = r"[\w.+@{}-]+"
    pattern = f"{word}(?: {word})*" if spaces else word
    if re.fullmatch(pattern, text) and short(text, None) == text:
        return short(text, limit)
    return quoted(text, limit)


def profile_name(profile):
    return plain(profile, 80, spaces=True)


def title(ext):
    name = short(ext.name or "", 80)
    if any(unicodedata.category(c)[0] not in "CMZ" for c in name.rstrip("…")):
        text = quoted(ext.name, 80)
    else:
        text = quoted(ext.id or "Unnamed", 80)
    if ext.version:
        text += " " + plain(ext.version, 40)
    return text


def place(ext):
    profile = ", profile " + profile_name(ext.profile) if ext.profile else ""
    return PROGRAMS[ext.program] + profile


def ident(ext):
    return "ID " + plain(ext.id or "unknown", 120)


def value(text, full, limit=200):
    return quoted(text, None if full else limit) if text else "none"


def address(url):
    """An update address without the parts that can hold secrets."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "unreadable address"
    if parts.netloc:
        host = parts.netloc.rpartition("@")[2]
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    return url.partition("?")[0].partition("#")[0].rpartition("@")[2]


def websites(patterns, full):
    """Like show.sites, but a website named "file" is not this computer."""
    odd = [p for p in patterns if key(p) == "file" and p[:7].lower() != "file://"]
    rest = [p for p in patterns if p not in odd]
    labels = [sites(rest, full)] if rest else []
    if odd:
        labels.append("the website “file”")
    return " and ".join(labels)


def may(heading, program, permissions, reached, full):
    """Print one list of access; unknown permissions are named, never guessed."""
    if not (permissions or reached):
        return
    line("    " + heading)
    if reached.sites:
        line("    - read and change what you see on " + websites(reached.sites, full))
    if reached.more:
        line("    - reach more pages or connections on " + websites(reached.more, full))
    if reached.files:
        line("    - read local files")
    unknown = []
    for key in permissions:
        text = meaning(program, key)
        if text is None:
            unknown.append(key)
        else:
            extra = f" ({short(key, 60)})" if full else ""
            line("    - " + text[0].lower() + text[1:] + extra)
    shown = unknown if full else unknown[:20]
    for key in shown:
        line(f"    - {quoted(key, None if full else 60)} (not explained here)")
    if len(unknown) > len(shown):
        line(f"    - {len(unknown) - len(shown)} more not explained here (see --all)")


def new_extension(entry, full):
    ext = entry.ext
    line("    New: you have not approved it.")
    if ext.publisher:
        line(f"    Publisher: {quoted(ext.publisher)} (not checked)")
    active, asked, optional, waiting = new_reach(ext)
    may("It may:", ext.program, ext.permissions, active, full)
    may("It may ask later to:", ext.program, ext.optional_permissions, optional, full)
    may("It asks for, but cannot use yet:", ext.program, ext.inactive_permissions, asked, full)
    if waiting:
        line("    Asks to read local files. The switch for it is off.")
    if ext.private_windows:
        line("    May run in private windows.")
    if ext.access_unknown:
        line("    Could not read everything it may do.")
    if entry.files is None:
        line("    Its code could not be checked.")


def changed(result, full):
    old, new = result.old.ext, result.entry.ext
    found = {change.kind: change for change in result.changes}

    def details(kind):
        return found[kind].details if kind in found else []

    def reached(kind):
        return found[kind].reach if kind in found else Reach()

    heading = "Now also may, when switched on:" if new.enabled is False else "Now also may:"
    may(heading, new.program, details("permissions"), reached("websites"), full)
    may("Now asks for, but cannot use yet:", new.program,
        details("asked permissions"), reached("asked websites"), full)
    for change in sorted(result.changes, key=lambda c: not c.warn):
        kind = change.kind
        if kind == "files access":
            if new.file_access and not old.file_access:
                line("    Access to local files was switched on.")
            else:
                line("    Now may read local files.")
        elif kind == "files asked":
            line("    Now asks to read local files. The switch for it is off.")
        elif kind == "private windows":
            line("    Now may run in private windows.")
        elif kind == "private windows off":
            line("    Access to private windows was switched off.")
        elif kind == "files access off":
            line("    Access to local files was switched off.")
        elif kind == "no files":
            line("    No longer reads local files.")
        elif kind == "fewer files":
            line("    Reads fewer local files.")
        elif kind == "limit added":
            line("    You limited which websites it can access.")
        elif kind == "narrower websites":
            line("    Reaches fewer pages or connections on " + websites(change.reach.more, full))
        elif kind == "limit removed":
            line("    Your limit on which websites it can access is gone.")
        elif kind == "update address":
            before, after = (value(address(v), full) for v in change.details)
            if address(change.details[0]) == address(change.details[1]):
                line(f"    Update address changed in its details: {after}")
            else:
                line(f"    Update address changed from {before} to {after}")
        elif kind == "publisher":
            before, after = change.details
            newly = not old.publisher_id and bool(new.publisher_id)
            lost = bool(old.publisher_id) and not new.publisher_id
            if newly:
                line("    Publisher account was not known before.")
            if lost:
                line("    Publisher account is no longer known.")
            if before == after:
                if not (newly or lost):
                    line(f"    Publisher account changed, the name is still {value(after, full)}")
            elif not (newly and not before or lost and not after):
                line(f"    Publisher changed from {value(before, full)} to {value(after, full)}")
        elif kind == "source":
            before, after = change.details
            if before == after:
                line("    The way it was installed has changed.")
            else:
                line(f"    Source changed from {value(before, full)} to {value(after, full)}")
        elif kind == "access unknown":
            line("    Could not read everything it may do.")
        elif kind == "code":
            names = change.details if full else change.details[:5]
            listed = ", ".join(value(name, full, 100) for name in names)
            if len(change.details) > len(names):
                listed += f" and {len(change.details) - len(names)} more"
            if new.version:
                version = plain(new.version, 40)
                line(f"    Files changed although the version is still {version}: {listed}")
            else:
                line(f"    Files changed, and no version is known: {listed}")
        elif kind == "code unreadable":
            line("    Its code could not be checked this time.")
        elif kind == "code not approved":
            line("    Its code was not checked when you approved.")
        elif kind == "name":
            before, after = (value(v, full, 80) for v in change.details)
            line(f"    Name changed from {before} to {after}")
        elif kind == "version":
            before, after = (plain(v, 40) if v else "none" for v in change.details)
            line(f"    New version: {before}, now {after}")
        elif kind == "switched on":
            line("    Now switched on.")
        elif kind == "switched off":
            line("    Now switched off.")
    lost = []
    if details("less permissions"):
        lost.append(permission_names(new.program, details("less permissions"), full))
    if details("less websites"):
        lost.append(websites(reached("less websites").sites, full))
    if lost:
        line("    No longer has: " + ", ".join(lost))
    may("May now ask later to:", new.program,
        details("optional permissions"), reached("optional websites"), full)


def by_folder(reports):
    return {(r.program, folder_of(r)): r for r in reports}


def folder_gone(folder):
    try:
        os.stat(folder)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except (OSError, ValueError):
        return False
    return False


def judge(entry, reports):
    """Decide about a missing entry: (may it still be there, what to say)."""
    if folder_gone(entry.folder):
        return False, "Removed. Its profile folder no longer exists."
    report = reports.get((entry.ext.program, entry.folder))
    if report is None:
        return True, "Its profile was not read."
    if report.problems:
        return True, "This profile could not be read completely."
    return False, "Removed."


def block(result, reports, full, verdicts):
    ext = result.entry.ext
    if result.status == "new" and ext.origin == "built-in":
        line(f"  New built-in: {title(ext)}, {ident(ext)}, {place(ext)}")
        return
    line("  " + title(ext))
    line(f"    {ident(ext)}, {place(ext)}")
    if result.status == "new":
        new_extension(result.entry, full)
    elif result.status == "changed":
        changed(result, full)
    else:
        doubtful, text = verdicts.get(id(result.entry)) or judge(result.entry, reports)
        line("    " + ("Not found. " if doubtful else "") + text)


def listed(results):
    return [r for r in results if r.status != "same"
            and not (r.status == "gone" and r.entry.ext.origin == "built-in")]


def differences_shown(results, reports, full, verdicts=None):
    folders = by_folder(reports)
    results = listed(results)
    for heading, warn in (("Look at these:", True), ("Also changed:", False)):
        group = [r for r in results if r.warn is warn]
        if group:
            line(heading)
            for result in group:
                block(result, folders, full, verdicts or {})
            line()


def name_all(heading, entries):
    if entries:
        line(heading)
        for entry in entries:
            line(f"  {title(entry.ext)}, {ident(entry.ext)}, {place(entry.ext)}")


def unchecked(results):
    """Name what stays unchecked, so that silence never means "looked at"."""
    present = [r for r in results if r.status != "gone" and r.entry.ext.origin != "built-in"]
    for heading, missing, explained in (
            ("Code could not be checked:", lambda e: e.files is None, "code unreadable"),
            ("Could not read everything these may do:",
             lambda e: e.ext.access_unknown, "access unknown")):
        name_all(heading, [r.entry for r in present if missing(r.entry)
                           and r.status != "new"
                           and explained not in (c.kind for c in r.changes)])


def problems(reports):
    total = sum(len(r.problems) for r in reports)
    if total:
        line("Could not be read, or needs a look:")
        found = ((r, p) for r in reports for p in r.problems)
        for report, problem in islice(found, 50):
            name = " " + profile_name(report.profile) if report.profile else ""
            line(f"  {PROGRAMS[report.program]}{name}: {short(problem)}")
        if total > 50:
            line(f"  {total - 50} more problems")


def broken(file, error):
    line("Cannot read the approved list: " + short(file, None))
    line("Reason: " + short(error.removeprefix(f"{file}: ")))


def installed(entries):
    return [e for e in entries if e.ext.origin != "built-in"]


def show_changes(old, entries, reports, full):
    results = compare(old, entries)
    if listed(results):
        differences_shown(results, reports, full)
    else:
        missed = sum(e.files is None for e in installed(entries))
        checked = len(installed(entries)) - missed
        line("Nothing to report since you approved.")
        line(f"{checked} extension{'' if checked == 1 else 's'} checked.")
        if missed:
            line(f"The code of {missed} could not be checked.")
    unchecked(results)
    problems(reports)
    if any(r.warn for r in listed(results)):
        return 3
    unread = any(r.problems for r in reports) or any(
        e.files is None or e.ext.access_unknown for e in installed(entries))
    return int(unread)


def approve(old, ids, reports, file, full, ask):
    entries = current(reports)
    before = old or []

    def selected(entry):
        program = entry.ext.program
        return not ids or id_key(program, entry.ext.id) in {id_key(program, i) for i in ids}

    unknown = [i for i in ids if not any(
        e.ext.id and id_key(e.ext.program, e.ext.id) == id_key(e.ext.program, i)
        for e in [*entries, *before])]
    if unknown:
        unread = any(r.problems for r in reports)
        for i in unknown:
            if unread:
                line(f"No extension with the ID {quoted(i, 120)} was found in what could be read.")
            else:
                line("No extension has the ID " + quoted(i, 120))
        problems(reports)
        line("Nothing was saved.")
        return 1
    chosen = [e for e in entries if selected(e)]
    folders = by_folder(reports)
    # A missing extension is only really gone if nothing casts doubt on that.
    verdicts = {id(r.entry): judge(r.entry, folders)
                for r in compare([e for e in before if selected(e)], chosen)
                if r.status == "gone"}
    kept = [e for e in before if id(e) in verdicts and verdicts[id(e)][0]]
    saved = [e for e in before if not selected(e)] + chosen + kept
    # Built-in ones count only when you name them.
    approved = chosen if ids else installed(chosen)
    named = [e for e in chosen if ids and e.ext.origin == "built-in"]

    if old is None:
        line("You are about to approve:")
        for entry in installed(saved):
            line(f"  {title(entry.ext)}, {place(entry.ext)}")
            line("    " + ident(entry.ext))
        if not installed(saved) and not named:
            line("  no extensions")
        builtin = len(saved) - len(installed(saved)) - len(named)
        if builtin:
            line(f"  and {builtin} built-in")
        name_all("Code could not be checked:",
                 [e for e in installed(saved) if e.files is None])
        name_all("Could not read everything these may do:",
                 [e for e in installed(saved) if e.ext.access_unknown])
        for entry in named:
            line(f"  Built-in: {title(entry.ext)}, {ident(entry.ext)}, {place(entry.ext)}")
        line("To see what each one may do, run: python3 -m noxblick")
    else:
        results = compare(old, saved)
        if listed(results):
            differences_shown(results, reports, full, verdicts)
        else:
            line("Nothing to approve has changed.")
        # Everything you named is shown, so you see each profile that is saved.
        shown = {id(r.entry) for r in listed(results)}
        for entry in chosen if ids else []:
            if id(entry) not in shown:
                line(f"  No change: {title(entry.ext)}, {ident(entry.ext)}, {place(entry.ext)}")
        approving = {id(e) for e in chosen}
        unchecked([r for r in results if id(r.entry) in approving])
    if kept:
        line("Not found now, kept as approved before:")
        for entry in kept:
            line(f"  {title(entry.ext)}, {ident(entry.ext)}, {place(entry.ext)}")
            line("    " + verdicts[id(entry)][1])
    problems(reports)
    line(CAVEAT)
    try:
        answer = ask("Approve? [y/N] ")
    except (EOFError, KeyboardInterrupt, UnicodeDecodeError):
        line()
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        line("Nothing was saved.")
        return 1
    if load(file) != (old, None):
        line("The approved list changed in the meantime. Nothing was saved. Please try again.")
        return 1
    try:
        save(file, saved)
    except OSError as exc:
        line("Could not save: " + short(exc))
        return 1
    line(f"Approved {count(len(approved))}.")
    return 0


def run(command, ids, reports, file, full=False, ask=input) -> int:
    """Run "approve" or "changes" and return the exit code."""
    old, error = load(file)
    if error:
        broken(file, error)
        if command == "approve":
            line("Nothing was saved. Move that file away to start again.")
        return 1
    if command == "approve":
        return approve(old, ids, reports, file, full, ask)
    if old is None:
        line("Nothing is approved yet. Run: python3 -m noxblick approve")
        return 1
    return show_changes(old, current(reports), reports, full)
