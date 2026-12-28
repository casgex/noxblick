import json
from pathlib import Path

from .sites import key

_table = json.loads(Path(__file__).with_name("meanings.json").read_text("utf-8"))
MEANINGS = {(program, row["name"]): row["text"]
            for row in _table["permissions"] for program in row["programs"]}


def meaning(program, name):
    return MEANINGS.get((program, name))


def website_groups(patterns, full=False):
    broad, wild, single, other = set(), {}, {}, {}
    for pattern in patterns:
        host = key(pattern)
        if host == pattern:
            other[pattern] = None
        elif host in ("*", "file"):
            broad.add(host)
        elif host.startswith("*."):
            wild[host[2:]] = None
        else:
            single[host] = None
    if "*" in broad and not full:
        wild.clear()
        single.clear()
    broad = [label for k, label in (("*", "all websites"), ("file", "files on this computer")) if k in broad]
    labels = [f"{h} and everything ending in .{h}" if "." in h else f"every website ending in .{h}"
              for h in sorted(wild, key=lambda h: h.count("."))]
    return broad, labels, list(single), list(other)


def websites(patterns):
    return [label for group in website_groups(patterns) for label in group]
