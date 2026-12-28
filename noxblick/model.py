from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Extension:
    program: str
    profile: str
    id: str | None
    name: str | None = None
    version: str | None = None
    publisher: str | None = None
    publisher_id: str | None = None
    kind: str | None = "extension"
    origin: str = "user"
    source: str | None = None
    enabled: bool | None = None
    permissions: list[str] = field(default_factory=list)
    hosts: list[str] = field(default_factory=list)
    inactive_permissions: list[str] = field(default_factory=list)
    inactive_hosts: list[str] = field(default_factory=list)
    optional_permissions: list[str] = field(default_factory=list)
    optional_hosts: list[str] = field(default_factory=list)
    hosts_limited: bool = False
    private_windows: bool | None = None
    file_access: bool | None = None
    update_url: str | None = None
    path: Path | None = None
    marked_builtin: bool = False
    application_scoped: bool = False
    from_webstore: bool = False
    access_unknown: bool = False

    def access(self, active, requested, optional):
        for key, now, asked, later in zip(("permissions", "hosts"), active, requested, optional):
            current = dict.fromkeys(now)
            future = dict.fromkeys(x for x in later if x not in current)
            inactive = [x for x in dict.fromkeys(asked) if x not in current
                        and (self.program != "firefox" or x not in future)]
            setattr(self, key, list(current))
            setattr(self, "inactive_" + key, inactive)
            setattr(self, "optional_" + key, list(future))


@dataclass
class ProfileReport:
    program: str
    profile: str
    folder: Path
    extensions: list[Extension] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    leftovers: list[Path] = field(default_factory=list)
