import re

WEB = re.compile(r"(?:https?|\*)://(\*|(?:\*\.)?[\w.-]+|\[[0-9a-f:]+\])(?::(?:\d+|\*))?(?=/|$)", re.I)


def key(pattern):
    if pattern == "<all_urls>":
        return "*"
    if pattern[:7].lower() == "file://":
        return "file"
    match = WEB.match(pattern)
    return match[1].lower() if match else pattern


def covered(pattern, active, file_access):
    host = key(pattern)
    if host in active:
        return True
    if host == "file":
        return file_access and "<all_urls>" in active
    if host == pattern or len(host) > 253:
        return False
    while host:
        if "*" in active or "*." + host in active:
            return True
        host = host.partition(".")[2]
    return False


def remaining(active, requested, optional, file_access=False):
    """Keep raw patterns in the report even though we compare by site."""
    keys = {key(h) for h in active}
    if "<all_urls>" in active:
        keys.add("<all_urls>")
    return ([h for h in group if not covered(h, keys, file_access)]
            for group in (requested, optional))
