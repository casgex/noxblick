from pathlib import Path

from . import brave, firefox, vscode
from .model import ProfileReport


def read_all(home, config_home) -> list[ProfileReport]:
    return [report for reader in (brave, firefox, vscode)
            for report in reader.read_profiles(Path(home), Path(config_home))]
