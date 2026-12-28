import argparse
import os
from pathlib import Path
import sys

from . import read_all
from .approved import approved_file
from .changes import run
from .show import show


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python3 -m noxblick", allow_abbrev=False, add_help=False,
        description="List Brave, Firefox and VS Code extensions and explain what they can do.")
    parser.add_argument("-h", "--help", action="help", help="Show this help and exit.")
    parser.add_argument("--all", action="store_true",
                        help="Show built-ins, leftover folders, all websites and permission names.")
    parser.add_argument("--home", type=Path, metavar="DIR", help="Read profiles from another home folder.")
    parser.add_argument("command", nargs="?", choices=["approve", "changes"],
                        help="approve saves the current extensions as known; changes shows what changed since.")
    parser.add_argument("ids", nargs="*", metavar="ID", help="Approve only these extensions.")
    args = parser.parse_intermixed_args(argv)
    if args.ids and args.command != "approve":
        parser.error("only approve takes extension IDs")
    if args.home is not None and not args.home.is_dir():
        parser.error("--home must be an existing folder")
    home = args.home or Path.home()
    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if args.home or not config.is_absolute():
        config = home / ".config"
    reports = read_all(home, config)
    if args.command is not None:
        data_home = Path(os.environ.get("XDG_DATA_HOME", ""))
        if args.home or not data_home.is_absolute():
            data_home = home / ".local/share"
        try:
            result = run(args.command, args.ids if args.command == "approve" else [],
                         reports, approved_file(data_home), args.all)
            sys.stdout.flush()
        except BrokenPipeError:
            sys.stdout = None
            return 1
        return result
    try:
        show(reports, args.all)
        sys.stdout.flush()
    except BrokenPipeError:
        sys.stdout = None
    return int(any(r.problems for r in reports))
