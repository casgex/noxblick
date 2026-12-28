# Noxblick: plan

Plan of 2026-12-28. Steps 1 and 2 are done. Each step is tried out before the next one starts.

**Goal:** you approve your browser and editor extensions once. After that, the tool tells you in plain words when one of them changes.

**Why:** extensions update by themselves, and an update can bring new permissions or come from a new owner.

## What it warns about

- a new extension that is not approved
- new permissions, or access to more websites
- a different update address
- code that changed although the version number stayed the same
- a new publisher (at first only for VS Code)

## Steps

1. **Read (done).** A terminal command lists all extensions in Brave, Firefox and VS Code, with what each one may do in plain words.
2. **Compare (done).** Save what was approved and show what changed since. Test with made-up harmless and suspicious updates.
3. **Window.** A list with green, yellow and red, an Approve button, an icon next to the clock and a notification.

**Later:** Chrome, Chromium and other editors; an online publisher check, off by default, because it tells the store what is installed; AI add-ons (agent skills, hooks, MCP servers).

## Limits to state openly

- It warns after an update is installed. It does not block it.
- A bad update with the same publisher and permissions only shows as "new version".
- Malware already running under the same account could change the saved list.

## Fixed decisions

- Linux first, Python 3, PySide6 for the window (step 3), GPLv3.
- The look follows its sibling project [Noxkeep](https://github.com/casgex/noxkeep). Helper code may be taken over from it in step 3.
- It only reads extension files and never changes them. No internet, no admin rights.

## What the programs store (seen on Fedora 44, 2026-12-28)

| Program | Where | Useful fields |
|---|---|---|
| Brave | `~/.config/BraveSoftware/Brave-Browser/<profile>/Extensions/<id>/<version>/manifest.json`, and `extensions.settings` in the profile's `Preferences` | manifest: `permissions`, `host_permissions`, `content_scripts`, `update_url`, `version`; settings: `granted_permissions`, `active_permissions`, `location`, `from_webstore`, `disable_reasons`, `path` |
| Firefox | `~/.config/mozilla/firefox/<profile>/extensions.json` (older installs: `~/.mozilla/firefox`) | `id`, `version`, `location`, `userPermissions`, `requestedPermissions`, `optionalPermissions`, `updateURL`, `sourceURI`, `signedDate`, `active` |
| VS Code | `~/.vscode/extensions/extensions.json` and `<extension>/package.json` | `identifier`, `version`, `metadata.publisherId`, `metadata.publisherDisplayName`, `metadata.source` |

Watch out for:

- Brave's files showed no publisher field.
- VS Code has no permissions per extension: each one can do what the user can. Say that; do not invent a permission list.
- Built-in extensions (in Firefox `app-builtin` and `app-builtin-addons`) must not look like something the user installed.
- Names in Chromium manifests can be placeholders such as `__MSG_appName__` that point to `_locales`.
- Names, descriptions and manifests are untrusted input: clean them before showing them, and survive broken or half-written files.
