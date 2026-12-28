# Noxblick

See what your browser and editor extensions can do, and what changed since you approved them.

Noxblick lists the extensions in Brave, Firefox and VS Code and says in plain words what each one may do. You approve them once. After that, it shows you what is new or different. It runs in the terminal, on Linux only for now.

> [!WARNING]
> Noxblick is at an early stage and has had no independent security review. It only checks when you run it. A window and notifications are planned, see [PLAN.md](PLAN.md).

## Run it

Needs Python 3.11 or newer. Nothing to install.

```bash
git clone https://github.com/casgex/noxblick.git
cd noxblick
python3 -m noxblick
```

| Command | What it does |
|---|---|
| `python3 -m noxblick` | shows all extensions and what each one may do |
| `python3 -m noxblick approve` | shows what you are about to approve, asks, and saves it |
| `python3 -m noxblick approve ID` | approves only this extension, in every profile that has it |
| `python3 -m noxblick changes` | shows what changed since you approved |

Options:

- `--all` shows built-ins, leftover folders, all websites and permission names. With `approve` and `changes` it only lengthens shortened lists.
- `--home DIR` reads profiles from another home folder.

Exit codes: 0 means all is well. 1 means the list or `changes` could not read or check everything, nothing is approved yet, or nothing was saved. 2 means a wrong option. 3 means `changes` found something you should look at.

## How to read the list

- `(on)` means the extension is switched on. `(off)` means it is switched off.
- "May" lists what the extension can do while it is switched on.
- "May ask later to" lists what it can ask you for later.
- "Asked for, but not active" lists what it wanted, but does not have now.
- "Not explained here" means the tool does not know this permission. It does not guess.
- Built-in extensions are hidden by default. Use `--all` to show them.
- A leftover folder is still on the disk, often an old version, but the program no longer uses it.

## What counts as a change

You should look at:

- a new extension
- new permissions, or more access to websites
- a different update address, publisher or source
- changed files although the version number stayed the same

Only notes: a new version, a new name, a removed extension, less access, switched on or off.

Approving means you know an extension. It does not mean it is safe.

## What it cannot do

- It does not say whether an extension is good or bad.
- It does not block anything. It tells you after a change is installed, and only when you run it.
- If an update brings changed code under a new version number, with the same permissions and publisher, it only shows as "new version".
- Some VS Code extensions change files in their own folder without an update. This then shows as changed files, with their names.
- Code is not checked for built-in extensions, for extensions with more than 100,000 files or 4 GB, or if a folder in them links to a place outside.
- VS Code has no permissions per extension, and the tool cannot see whether a VS Code extension is switched off. VS Code's own built-in extensions are not listed.
- If an extension already has access to a website, a wider request for the same website that is not active yet is not listed. It is reported once it becomes active.
- If a browser's own settings file is damaged, `changes` can wrongly say that access was removed. The reading problem is shown with it.
- Brave stores no publisher. The Firefox publisher name is written by the developer and is not checked.
- Firefox's list does not say whether an add-on changes your new tab page, homepage or search engine, so this tool cannot show it.
- Firefox Nightly stores permissions you allowed later in a database that this tool does not read. The list then says that more may be allowed.
- Other browsers and editors are not read.
- Flatpak versions, and Firefox as a Snap, are looked for but were not tested on a real installation. Brave as a Snap is not found.
- A browser saves its settings with a short delay. A change you just made may not show yet.
- The permission texts were checked against the official pages on 28 December 2026. Texts for harmless permissions were checked less closely.
- Malware running under your account could change the files this tool reads, and the list of what you approved.

## Privacy

It only reads the files of your browsers and editor and never changes them. It uses no internet and needs no admin rights.

What you approved is saved in `~/.local/share/noxblick/approved.json`, or under `$XDG_DATA_HOME` if you set it. With `--home DIR` it is saved inside that folder. Only your user account can read it. It contains the list of your extensions and their full update addresses, so do not share it.

## Tests

```bash
python3 -m unittest
```

The tests use made-up profiles only.

## Report a security problem

Please do not open a public issue. Use [the private report form](https://github.com/casgex/noxblick/security/advisories/new).

## License

[GNU General Public License v3.0](LICENSE)
