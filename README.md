# Noxblick

See what your browser and editor extensions can do.

Noxblick lists the extensions in Brave, Firefox and VS Code and says in plain words what each one may do. It runs in the terminal, on Linux only for now.

> [!WARNING]
> Noxblick is at an early stage and has had no independent security review. It does not warn you yet when an extension changes. That is planned, see [PLAN.md](PLAN.md).

## Run it

Needs Python 3.11 or newer. Nothing to install.

```bash
git clone https://github.com/casgex/noxblick.git
cd noxblick
python3 -m noxblick
```

Options:

- `--all` shows built-ins, leftover folders, all websites and permission names.
- `--home DIR` reads profiles from another home folder.

Exit code 0 means everything was read. 1 means something could not be read or needs a look. 2 means a wrong option.

## How to read the list

- `(on)` means the extension is switched on. `(off)` means it is switched off.
- "May" lists what the extension can do while it is switched on.
- "May ask later to" lists what it can ask you for later.
- "Asked for, but not active" lists what it wanted, but does not have now.
- "Not explained here" means the tool does not know this permission. It does not guess.
- Built-in extensions are hidden by default. Use `--all` to show them.
- A leftover folder is still on the disk, often an old version, but the program no longer uses it.

## What it cannot do

- It does not say whether an extension is good or bad.
- It does not warn, block or compare yet.
- VS Code has no permissions per extension, and the tool cannot see whether a VS Code extension is switched off. VS Code's own built-in extensions are not listed.
- Brave stores no publisher. The Firefox publisher name is written by the developer and is not checked.
- Firefox's list does not say whether an add-on changes your new tab page, homepage or search engine, so this tool cannot show it.
- Firefox Nightly stores permissions you allowed later in a database that this tool does not read. The list then says that more may be allowed.
- Other browsers and editors are not read.
- Flatpak versions, and Firefox as a Snap, are looked for but were not tested on a real installation. Brave as a Snap is not found.
- A browser saves its settings with a short delay. A change you just made may not show yet.
- The permission texts were checked against the official pages on 28 December 2026. Texts for harmless permissions were checked less closely.
- Malware running under your account could change the files this tool reads.

## Privacy

It only reads files. It changes nothing. It uses no internet and needs no admin rights.

## Tests

```bash
python3 -m unittest
```

The tests use made-up profiles only.

## Report a security problem

Please do not open a public issue. Use [the private report form](https://github.com/casgex/noxblick/security/advisories/new).

## License

[GNU General Public License v3.0](LICENSE)
