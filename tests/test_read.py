import io
import json
import os
from time import perf_counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from noxblick import read_all
from noxblick.cli import main
from noxblick.files import read
from noxblick.meanings import websites
from noxblick.show import line, sites


class Profiles(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.config = self.home / ".config"
        self.b = self.config / "BraveSoftware/Brave-Browser/Default"
        self.f = self.home / ".mozilla/firefox/demo"
        self.v = self.home / ".vscode/extensions"

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    def reports(self):
        return read_all(self.home, self.config)

    def command(self, *args, status=0):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["--home", str(self.home), *args]), status)
        return output.getvalue()

    def brave(self, entries, file="Preferences"):
        self.put(self.b / file, {"extensions": {"settings": entries}})

    def test_empty(self):
        self.assertEqual(self.reports(), [])
        self.assertEqual(self.command().count("not found"), 3)

    def test_brave(self):
        folder = self.b / "Extensions/a/1"
        self.put(folder / "manifest.json", dict(
            manifest_version=3, name="__MSG_demo__", default_locale="fr", version="1",
            host_permissions=["*://*.example.com/*"], permissions=["tabs", "windows"],
            content_scripts=[dict(matches=["https://example.com/*"])],
            optional_permissions=["downloads"], devtools_page="test.html",
            chrome_url_overrides=dict(newtab="test.html"),
            chrome_settings_overrides=dict(search_provider={})))
        self.put(folder / "_locales/en/messages.json", {"Demo": {"message": "Demo"}})
        self.brave(dict(a=dict(location=1, path="a/1", disable_reasons=[1], incognito=True,
                               newAllowFileAccess=True, withholding_permissions=True,
                               from_webstore=True, active_permissions=dict(
                                   api=["tabs", {"usbDevices": []}], explicit_host=["*://*.example.com/*"])),
                        gone=dict(state=2, path="gone"), empty={}))
        self.brave(dict(b=dict(location=10, manifest={"name": "Hidden"})), "Secure Preferences")
        for name in ("old", "Temp"):
            (self.b / "Extensions" / name).mkdir()
        report, = self.reports()
        ext, builtin = report.extensions
        self.assertEqual((ext.name, ext.enabled, ext.source), ("Demo", False, "Chrome Web Store"))
        self.assertEqual(builtin.origin, "built-in")
        self.assertEqual(ext.permissions, ["tabs", "usbDevices", "devtools_page",
                                           "chrome_url_overrides.newtab"])
        self.assertEqual(ext.inactive_permissions, ["windows"])
        self.assertEqual(ext.hosts, [])
        self.assertEqual(ext.inactive_hosts, ["*://*.example.com/*", "https://example.com/*"])
        self.assertEqual(ext.optional_permissions, ["downloads"])
        self.assertEqual([p.name for p in report.leftovers], ["old"])
        output = self.command()
        self.assertNotIn("May read local files.", output)
        for value in ("(off)", "private windows", "limited", "Not explained here: “usbDevices”"):
            self.assertIn(value, output)
        self.assertNotIn("Hidden", output)
        self.assertIn("Hidden", self.command("--all"))
        self.assertIn("(tabs)", self.command("--all"))

    def test_cached_v2(self):
        self.brave(dict(a=dict(path="a/1", location=123, disable_reasons=0, manifest=dict(
            name="__MSG_missing__", manifest_version=2, permissions=["tabs", "<all_urls>"],
            optional_permissions=["http://*/*"]))))
        ext, = self.reports()[0].extensions
        self.assertEqual((ext.origin, ext.source, ext.enabled), ("user", "unknown", True))
        self.assertEqual(ext.hosts, ["<all_urls>"])
        self.assertEqual(ext.optional_hosts, [])
        self.assertIn("__MSG_missing__", self.command(status=1))

    def test_recovery(self):
        self.put(self.b / "Extensions/a/1/manifest.json", b'\xef\xbb\xbf{"name":"Demo"}')
        self.put(self.v / "a/package.json", dict(name="a", publisher="demo"))
        for data in (None, b'{"settings":', b'bad', b'[' * 3000 + b']' * 3000, b'\xff'):
            if data:
                self.put(self.b / "Preferences", data)
                self.put(self.v / "extensions.json", data)
            brave, code = self.reports()
            self.assertIsNone(brave.extensions[0].enabled)
            self.assertTrue(code.extensions, code)
            self.assertEqual(code.extensions[0].id, "demo.a")
            self.assertIn("status is unknown", self.command(status=1))

    def test_firefox(self):
        self.put(self.f.parent / "profiles.ini", (
            f"[Profile0]\nPath={self.f}\nIsRelative=0\n[Profile1]\nPath=unused\nIsRelative=1").encode())
        self.put(self.f / "extensions.json", dict(schemaVersion=1, addons=[
            dict(id="a", location="app-profile", active=False, foreignInstall=True,
                 defaultLocale=dict(name="Demo", creator="Example"), sourceURI="https://example.com/demo",
                 userPermissions=dict(permissions=["tabs"], origins=["<all_urls>"], data_collection=["demo"]),
                 requestedPermissions=dict(permissions=["tabs", "history"]), optionalPermissions=None),
            dict(id="b", location="app-builtin")]))
        report, = self.reports()
        a, b = report.extensions
        self.assertEqual((a.publisher, a.source, a.enabled), ("Example", "example.com", False))
        self.assertEqual(a.permissions, ["tabs", "data_collection:demo"])
        self.assertEqual(a.inactive_permissions, ["history"])
        self.assertEqual((a.origin, b.origin), ("other program", "built-in"))
        self.assertIn("1 built-in", self.command())

    def test_code(self):
        for name in ("a", "b", "old", "extra"):
            self.put(self.v / name / "package.json", dict(displayName="%key%"))
        self.put(self.v / "a/package.nls.json", dict(key=dict(message="Demo")))
        self.put(self.v / "b/package.nls.json", dict(key="Second"))
        self.put(self.v / ".obsolete", dict(old=True))
        self.put(self.v / "extensions.json", [
            dict(identifier=dict(id="demo.a"), relativeLocation="a", metadata=dict(
                publisherId="abc", publisherDisplayName="Demo", isBuiltin=True)),
            dict(identifier=dict(id="demo.old"), relativeLocation="old")])
        self.put(self.config / "Code/User/profiles/work/extensions.json", [
            dict(identifier=dict(id="demo.b"), location=dict(path=str(self.v / "b")))])
        first, second = self.reports()
        self.assertEqual([p.name for p in first.leftovers], ["extra"])
        a, old = first.extensions
        self.assertEqual(old.id, "demo.old")
        self.assertEqual([e.id for e in second.extensions], ["demo.b", "demo.a"])
        self.assertEqual((a.name, a.publisher_id, a.origin), ("Demo", "abc", "user"))
        self.assertIsNone(a.enabled)
        self.assertIn("Second", self.command(status=1))
        self.put(self.v / "b/package.nls.json", {})
        self.assertEqual(self.reports()[1].extensions[0].name, "demo.b")
        self.assertIn("no limits", self.command(status=1))

    def test_bad_types(self):
        bad = lambda fields: dict.fromkeys(fields.split(), 23.5)
        self.brave(dict(a=bad("state path location disable_reasons manifest active_permissions incognito "
                              "withholding_permissions newAllowFileAccess from_webstore"),
                        b=dict(location=5, manifest=bad("name version update_url permissions host_permissions "
                              "content_scripts default_locale optional_permissions optional_host_permissions"))))
        self.put(self.f / "extensions.json", dict(schemaVersion=[], addons=[
            None, bad("id version type location active userDisabled defaultLocale userPermissions "
                      "requestedPermissions optionalPermissions updateURL sourceURI foreignInstall path"),
            dict(id="ok", userPermissions=bad("permissions origins data_collection"))]))
        self.put(self.v / "extensions.json", [False, bad("identifier version metadata relativeLocation location"),
            dict(identifier=bad("id uuid"), metadata=bad("publisherId publisherDisplayName isBuiltin source"))])
        self.assertTrue(all(r.problems for r in self.reports()))
        self.assertIn("ID ok", self.command(status=1))

    def test_paths(self):
        self.brave(dict(a=dict(path="../wrong"), b=dict(path="b/1")))
        self.put(self.b / "Extensions/b/1/manifest.json", dict(name="__MSG_x__", default_locale="../bad"))
        self.put(self.v / "extensions.json", [dict(relativeLocation="../bad", identifier=dict(id="a"))])
        self.put(self.f.parent / "profiles.ini", b"[Profile0]\nPath=../bad\nIsRelative=1")
        output = self.command(status=1)
        self.assertIn("Invalid default_locale", output)
        self.assertEqual(output.count("path outside folder"), 3)

    def test_fifo_and_denied(self):
        self.f.mkdir(parents=True)
        os.mkfifo(self.f / "extensions.json")
        self.assertIn("not a regular file", self.command(status=1))
        with patch("noxblick.files.os.open", side_effect=PermissionError("denied")):
            self.assertIn("denied", self.command(status=1))
        self.put(self.home / "large", b"{} ")
        errors = []
        self.assertIsNone(read(self.home / "large", errors, limit=2))
        self.assertTrue(errors)

    def test_display(self):
        name = "X\x1b\n\u202e\ud800\ue000\u0378\u2028\u2029" + "a" * 100
        self.put(self.f / "extensions.json", dict(addons=[dict(id="demo", defaultLocale=dict(name=name))]))
        self.assertEqual(self.reports()[0].extensions[0].name, name)
        output = self.command()
        self.assertIn("X� ���� " + "a" * 71 + "…", output)
        stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
        with redirect_stdout(stream):
            line(name)
        with patch("noxblick.show.print", side_effect=BrokenPipeError):
            self.assertEqual(main(["--home", str(self.home)]), 0)

    def test_websites(self):
        patterns = ["*://*.example.com/*", "https://example.com/*", "*://*.com/*", "file:///*", "raw"]
        self.assertEqual(websites(patterns * 2), ["files on this computer", "every website ending in .com",
                         "example.com and everything ending in .example.com", "example.com", "raw"])
        self.assertEqual(websites(patterns + ["<all_urls>"]), ["all websites", "files on this computer", "raw"])
        many = [f"https://{i}.example.com/*" for i in range(12)]
        self.assertIn("and 2 more", sites(many, False))
        self.assertIn("11.example.com", sites(many, True))

    def test_unchanged(self):
        self.brave(dict(a=dict(path="a/1", state=1)))
        self.put(self.b / "Extensions/a/1/manifest.json", dict(name="Demo"))
        self.put(self.f / "extensions.json", dict(addons=[]))
        self.put(self.v / "extensions.json", [])

        def snapshot():
            return {p: (p.stat().st_size, p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                    for p in self.home.rglob("*")}

        before = snapshot()
        self.command("--all")
        self.assertEqual(before, snapshot())

    def test_empty_list_and_obsolete_recovery(self):
        self.put(self.v / ".obsolete", {"old": True})
        for folder in ("old", "extra"):
            self.put(self.v / folder / "package.json", {"displayName": folder})
        self.put(self.v / "extensions.json", [])
        report, = self.reports()
        self.assertEqual(report.extensions, [])
        self.assertEqual(len(report.leftovers), 2)
        self.put(self.v / "extensions.json", b"[")
        report, = self.reports()
        self.assertEqual([e.name for e in report.extensions], ["extra"])
        self.assertEqual(report.leftovers, [self.v / "old"])

    def test_bad_ini_and_json(self):
        self.put(self.f.parent / "profiles.ini", b"[Profile0]\nPath=demo\nPath=other")
        self.put(self.f / "extensions.json", b'{"addons": [')
        self.assertIn("profiles.ini", self.command(status=1))
        self.assertIn("extensions.json", self.command(status=1))

    def test_link_escape(self):
        self.brave(dict(a=dict(path="a/1")))
        root = self.b / "Extensions"
        root.mkdir()
        (root / "a").symlink_to(self.home)
        self.put(self.home / "1/manifest.json", {"name": "Outside"})
        self.assertIn("path outside folder", self.command(status=1))
        self.assertIsNone(self.reports()[0].extensions[0].name)

    def test_absolute_profile_and_xdg(self):
        root = self.home / "custom/mozilla/firefox"
        remote = self.home / "other"
        self.put(root / "profiles.ini", f"[Profile0]\nIsRelative=0\nPath={remote}".encode())
        self.put(remote / "extensions.json", dict(addons=[dict(id="alternate")]))
        with patch.dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / "custom")):
            self.assertNotIn("alternate", self.command())
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main([]), 0)
            self.assertIn("ID alternate", output.getvalue())

    def test_problem_labels(self):
        self.brave({"demo.b": dict(location=5, manifest=dict(name=[]))})
        self.put(self.f / "extensions.json", dict(addons=[
            dict(id="demo.f", defaultLocale=dict(name=[])), None, dict(id=4)]))
        self.put(self.v / "extensions.json", [
            dict(identifier=dict(id="demo.v"), relativeLocation="a", metadata=dict(source=[]))])
        self.put(self.v / "a/package.json", dict(displayName=[]))
        brave, firefox, code = self.reports()
        self.assertIn("demo.b: Wrong type for name", brave.problems)
        self.assertIn("demo.f: Wrong type for name", firefox.problems)
        self.assertIn("entry 3: Wrong type for id", firefox.problems)
        self.assertIn("demo.v: Wrong type for source", code.problems)
        self.assertIn("demo.v: Wrong type for displayName", code.problems)
        self.assertIn("entry 2:", self.command(status=1))

    def test_group_unknown(self):
        self.put(self.f / "extensions.json", dict(addons=[
            dict(id="demo", userPermissions=dict(permissions=["demoOne", "tabs", "demoTwo"]))]))
        for args in ((), ("--all",)):
            lines = self.command(*args).splitlines()
            self.assertEqual([s.strip() for s in lines if "Not explained here" in s],
                             ["Not explained here: “demoOne”, “demoTwo”"])

    def test_help(self):
        with patch("noxblick.cli.read_all") as reader, redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(SystemExit) as exit_status:
                main(["--help"])
            self.assertEqual(exit_status.exception.code, 0)
            reader.assert_not_called()
        text = " ".join(out.getvalue().split())
        for word in ("--help", "--home DIR", "--all", "Brave, Firefox and VS Code",
                     "permission names", "another home folder"):
            self.assertIn(word, text)

    def test_source_and_sites(self):
        self.assertEqual(sites(["https://example.com/*", "chrome://demo/*"], False),
                         "example.com and “chrome://demo/*”")
        self.brave(dict(a=dict(location=5, manifest={}), b=dict(location=1, path="b/1",
                                                               from_webstore=True)))
        self.put(self.b / "Extensions/b/1/manifest.json", {})
        output = self.command("--all")
        self.assertIn("from the Chrome Web Store", output)
        self.assertNotIn("from component", output)

    def test_code_closing_line(self):
        note = "VS Code does not say here whether an extension is switched off."
        self.put(self.v / "extensions.json", [])
        self.assertNotIn(note, self.command())
        entry = dict(identifier=dict(id="demo.a"), relativeLocation="a",
                     metadata=dict(source="gallery", isBuiltin=True))
        self.put(self.v / "a/package.json", {})
        self.put(self.v / "extensions.json", [entry])
        self.put(self.config / "Code/User/profiles/work/extensions.json", [entry])
        self.assertEqual(self.command().count(note), 1)
        output = self.command("--all")
        self.assertEqual(output.count(note), 1)
        self.assertTrue(output.rstrip().endswith(note))
        self.assertIn("from the extension store", output)
        self.assertEqual(self.reports()[0].extensions[0].source, "gallery")

    def test_broad_sites_first(self):
        sites_list = [f"https://{i}.example.org/*" for i in range(15)]
        patterns = sites_list + ["chrome://demo/*", "file:///*"]
        for broad in ("*://*:*/*", "https://*/a*", "http://*:8080/x"):
            self.assertEqual(sites(patterns + [broad], False),
                             "all websites, files on this computer and “chrome://demo/*”")
        self.assertTrue(sites(["*://*.a.example.org/*", "*://*.example.org/*"], False)
                        .startswith("example.org and"))

    def test_host_wording(self):
        self.assertEqual(websites(["https://*.co.uk:8080/a*", "*://demo.example:*/path"]),
                         ["co.uk and everything ending in .co.uk", "demo.example"])

    def test_value_limits(self):
        name = "  Demo\n  \t  X  "
        self.put(self.f / "extensions.json", dict(addons=[
            dict(id="i"*125, version="v"*50, defaultLocale=dict(name=name, creator="p"*65),
                 userPermissions=dict(permissions=["q"*70]))]))
        output = self.command()
        self.assertIn("Demo X " + "v"*39 + "…", output)
        for char, size in (("i", 120), ("p", 60), ("q", 60)):
            self.assertIn(char*(size-1) + "…", output)
        self.assertEqual(self.reports()[0].extensions[0].name, name)

    def test_quoted_claims(self):
        publisher = 'Demo”, "built-in“'
        self.put(self.f / "extensions.json", dict(addons=[dict(
            id="demo", defaultLocale=dict(creator=publisher),
            userPermissions=dict(permissions=['a"b']),
            optionalPermissions=dict(permissions=["tabs", "c”d"]),
            requestedPermissions=dict(permissions=["e“f"]))]))
        self.put(self.v / "extensions.json", [dict(identifier=dict(id="v"), relativeLocation="v",
                                                   metadata=dict(publisherDisplayName=publisher))])
        self.put(self.v / "v/package.json", {})
        output = self.command()
        self.assertEqual(output.count("\n    Publisher: “Demo', 'built-in'” (not checked)\n"), 2)
        self.assertIn("Not explained here: “a'b”", output)
        self.assertIn("Not explained here (may ask later): “c'd”", output)
        self.assertIn("Asked for, but not active: “e'f”", output)

    def test_builtin_claim(self):
        self.put(self.v / "extensions.json", [dict(identifier=dict(id="demo"), relativeLocation="v",
                                                   metadata=dict(isBuiltin=True))])
        self.put(self.v / "v/package.json", {})
        self.assertEqual(self.reports()[0].extensions[0].origin, "user")
        self.assertIn("marked as built-in in VS Code's file", self.command())

    def test_collection_limits(self):
        self.brave(dict(a=dict(path="a/1")))
        path = self.b / "Extensions/a/1/manifest.json"
        self.put(path, dict(permissions=[0]*5010))
        problems = self.reports()[0].problems
        self.assertEqual(len(problems), 21)
        self.assertEqual(problems[-1], "a: 4990 more problems")
        self.put(self.f / "extensions.json", dict(addons=[dict(id="b", userPermissions=dict(
            origins=[False]*100))]))
        self.assertEqual(self.reports()[1].problems[-1], "b: 80 more problems")

    def test_output_limits(self):
        api = [f"unknown{i}" for i in range(25)] + ["tabs"]
        self.put(self.f / "extensions.json", dict(addons=[
            dict(id="a", userPermissions=dict(permissions=api)), *([0]*60)]))
        for args in ((), ("--all",)):
            output = self.command(*args, status=1)
            self.assertEqual("and 5 more" in output, not args)
            self.assertEqual("unknown20" in output, bool(args))
            self.assertIn("open tab", output)
            errors = output.split("Could not be read, or needs a look:\n")[1].splitlines()
            self.assertEqual(len(errors), 51)
            self.assertIn("10 more problems", errors[-1])

    def test_invisible_names(self):
        self.put(self.f / "extensions.json", dict(addons=[
            dict(id=f"demo{i}", defaultLocale=dict(name=name)) for i, name in enumerate(
                ["\u3164\u115f\u1160\uffa0\u2800", "\u0301"*100, "  \t  ", "\u200b"])]))
        output = self.command()
        for i in range(4):
            self.assertIn(f"\n  demo{i} (status unknown)", output)

    def test_brave_stale_record(self):
        self.brave(dict(old=dict(location=1)))
        path = self.b / "Extensions/old"
        path.mkdir(parents=True)
        self.assertEqual(self.reports()[0].leftovers, [path])

    def test_runtime_hosts(self):
        self.brave(dict(a=dict(path="a/1", withholding_permissions=True,
            active_permissions=dict(explicit_host=["<all_urls>"], api=["tabs"]),
            runtime_granted_permissions=dict(explicit_host=["https://a/*"], scriptable_host=["https://b/*"]))))
        self.put(self.b / "Extensions/a/1/manifest.json", dict(host_permissions=["https://a/*", "*://*.com/*"]))
        ext = self.reports()[0].extensions[0]
        self.assertEqual(ext.hosts, ["https://a/*", "https://b/*"])
        self.assertCountEqual(ext.inactive_hosts, ["<all_urls>", "*://*.com/*"])
        self.assertEqual(ext.permissions, ["tabs"])
        self.assertIn("You limited which websites it can access.", self.command())

    def test_brave_state(self):
        self.brave(dict(a=dict(path="a/1"), b=dict(state=3, location=5, manifest={})))
        self.put(self.b / "Extensions/a/1/manifest.json", {})
        report, = self.reports()
        self.assertEqual([e.enabled for e in report.extensions], [True, True])
        self.assertFalse(report.problems)

    def test_firefox_grants(self):
        self.put(self.f / "extensions.json", dict(addons=[dict(id="demo", location="app-profile",
            userPermissions=dict(permissions=["tabs"], origins=[]),
            optionalPermissions=dict(permissions=["history", "downloads"], origins=["a", "b"]),
            requestedPermissions=dict(permissions=["history", "downloads", "other"], origins=["a","b","c"]))]))
        self.put(self.f / "extension-preferences.json", {"demo": dict(
            permissions=["history", "internal:privateBrowsingAllowed", "internal:demo"],
            origins=["a"], data_collection=["example"])})
        ext = self.reports()[0].extensions[0]
        self.assertEqual(ext.permissions, ["tabs", "history", "internal:demo", "data_collection:example"])
        self.assertEqual((ext.hosts, ext.optional_hosts, ext.inactive_hosts), (["a"], ["b"], ["c"]))
        self.assertEqual((ext.optional_permissions, ext.inactive_permissions), (["downloads"], ["other"]))
        self.assertTrue(ext.private_windows)
        self.assertFalse(ext.access_unknown)
        self.assertIn("Not explained here: “internal:demo”", self.command())

    def test_firefox_missing_grants(self):
        self.put(self.f / "extensions.json", dict(addons=[
            dict(id="a", requestedPermissions=dict(origins=["a"])),
            dict(id="b", optionalPermissions=dict(permissions=["tabs"])),
            dict(id="c", location="app-builtin", optionalPermissions=dict(origins=["a"])),
            dict(id="d")]))
        warning = "Firefox may have allowed more than is shown here."
        path = self.f / "extension-preferences.json"
        self.assertEqual(self.command("--all").count(warning), 2)
        self.put(path, b"{")
        self.assertEqual(self.command(status=1).count(warning), 2)
        self.put(path, {"a": None})
        self.assertEqual(self.command(status=1).count(warning), 1)
        self.put(path, {})
        self.assertNotIn(warning, self.command())
        (self.f / "extension-store-permissions").mkdir()
        self.assertEqual(self.command().count(warning), 2)

    def test_firefox_locations(self):
        self.put(self.f / "extensions.json", dict(addons=[dict(id="a", location="app-system-profile"),
                                                         dict(id="b", location="app-system-builtin")]))
        self.assertEqual([e.origin for e in self.reports()[0].extensions], ["built-in", "user"])

    def test_flatpak_profile(self):
        base = self.home / ".var/app/com.visualstudio.code"
        root = base / "data/vscode/extensions"
        self.put(root / "extensions.json", [])
        self.put(root / "a/package.json", dict(displayName="Demo"))
        self.put(base / "config/Code/User/profiles/work/extensions.json",
                 [dict(identifier=dict(id="demo"), relativeLocation="a")])
        main_report, other = self.reports()
        self.assertFalse(main_report.leftovers)
        self.assertEqual(other.extensions[0].path, root / "a")
        self.assertEqual(other.profile, "work")

    def install_brave(self, manifest, **entry):
        self.brave({"demo": dict(path="demo/1", **entry)})
        self.put(self.b / "Extensions/demo/1/manifest.json", manifest)
        return self.reports()[0].extensions[0]

    def test_file_access_gate(self):
        note = "May read local files."
        file = "file:///demo/*"
        ext = self.install_brave({}, active_permissions=dict(explicit_host=[file, "<all_urls>"]))
        self.assertEqual(ext.hosts, ["<all_urls>"])
        self.assertEqual(ext.inactive_hosts, [file])
        self.assertNotIn(note, self.command())
        self.install_brave(dict(host_permissions=["*://*/*"]), newAllowFileAccess=True)
        self.assertNotIn(note, self.command())
        for host in (file, "<all_urls>"):
            self.install_brave(dict(host_permissions=[host]), newAllowFileAccess=True)
            self.assertIn(note, self.command())

    def test_brave_optional_granted(self):
        ext = self.install_brave(dict(optional_permissions=["tabs", "history"],
                                      optional_host_permissions=["https://a/*", "https://b/*"]),
                                 active_permissions=dict(api=["tabs"], explicit_host=["https://a/*"]))
        self.assertEqual(ext.optional_permissions, ["history"])
        self.assertEqual(ext.optional_hosts, ["https://b/*"])

    def test_uninstalled_leftover(self):
        self.brave(dict(old=dict(path="old/1", state=2), empty={}))
        root = self.b / "Extensions"
        for name in ("empty", "old"):
            (root / name).mkdir(parents=True)
        report, = self.reports()
        self.assertFalse(report.extensions)
        self.assertEqual(report.leftovers, [root / "empty", root / "old"])

    def test_used_firefox_missing_list(self):
        self.put(self.f / "prefs.js", b"")
        (self.f.parent / "other/extensions").mkdir(parents=True)
        (self.f.parent / "unused").mkdir()
        self.assertEqual({r.profile for r in self.reports()}, {"demo", "other"})
        output = self.command(status=1)
        self.assertNotIn("Firefox: not found", output)
        self.assertEqual(output.count("extensions.json is missing"), 2)

    def test_brave_unknown_access(self):
        self.brave(dict(a=dict(location=5, path="a/1"), b=dict(location=10, manifest={})))
        a, b = self.reports()[0].extensions
        self.assertTrue(a.access_unknown)
        self.assertFalse(b.access_unknown)
        output = self.command("--all", status=1)
        self.assertEqual(output.count("Could not read what it may do."), 1)
        self.assertNotIn("asks for no special permissions", output)
        self.brave(dict(c=dict(path="c/1"), d=dict(path="d/1", active_permissions=dict(api=["tabs"]))))
        c, d = self.reports()[0].extensions
        self.assertTrue(c.access_unknown)
        self.assertFalse(d.access_unknown)
        self.assertIn("Could not read what it may do.", self.command(status=1))

    def test_firefox_unknown_location(self):
        locations = ["app-global", "app-system-user", "app-system-local", "app-system-share",
                     "winreg-app-user", "winreg-app-global"]
        self.put(self.f / "extensions.json", dict(addons=[
            dict(id="a"), dict(id="b", location=[]), dict(id="c", location="new-location"),
            dict(id="d", foreignInstall=True), *[dict(id=x, location=x) for x in locations]]))
        origins = [ext.origin for ext in self.reports()[0].extensions]
        self.assertEqual(origins, ["user"] * 3 + ["other program"] * 7)
        self.assertEqual(self.command(status=1).count("source unknown"), 3)

    def test_store_install_method(self):
        for location, method in ((7, "installed by a policy"), (2, "installed by another program")):
            ext = self.install_brave({}, location=location, from_webstore=True)
            self.assertTrue(ext.from_webstore)
            self.assertEqual(ext.source, "policy" if location == 7 else "external")
            self.assertIn(method + ", from the Chrome Web Store", self.command())

    def test_external_source(self):
        self.install_brave({}, location=3)
        output = self.command()
        self.assertNotIn("from external", output)
        self.assertIn("installed by another program", output)

    def test_full_unknown_names(self):
        name = "demo" * 40
        self.install_brave(dict(permissions=[name+"a", name+"b"], optional_permissions=[name+"c"]),
                           active_permissions=dict(api=[name+"a"]))
        self.assertNotIn(name, self.command())
        output = self.command("--all")
        for suffix in "abc":
            self.assertIn(f"“{name}{suffix}”", output)

    def test_resolved_code_folders(self):
        self.put(self.v / "a/package.json", {})
        self.put(self.v / "extensions.json", [
            dict(identifier=dict(id="demo"), location=dict(path=str((self.v / "a").resolve())))])
        link = self.home / "alias"
        link.symlink_to(self.home, target_is_directory=True)
        for home in (link, Path(os.path.relpath(self.home))):
            report, = read_all(home, home / ".config")
            self.assertEqual(len(report.extensions), 1)
            self.assertFalse(report.leftovers)

    def test_linux_overrides(self):
        ext = self.install_brave(dict(chrome_url_overrides=dict(history="page"),
            chrome_settings_overrides=dict(homepage="page", search_provider={}, startup_pages=[])))
        self.assertEqual(ext.permissions, ["chrome_url_overrides.history"])

    def test_optional_explanations(self):
        self.install_brave(dict(permissions=["tabs", "history"]))
        bullets = self.command().split("    May:\n")[1].split("\n\n")[0]
        self.install_brave(dict(optional_permissions=["history", "tabs", "demoUnknown"],
                                optional_host_permissions=["https://example.org/*"]))
        output = self.command()
        self.assertIn("May ask later to:\n    - read and change what you see on example.org\n" + bullets,
                      output)
        self.assertIn("Not explained here (may ask later): “demoUnknown”", output)
        self.assertIn("(tabs)", self.command("--all"))

    def test_complex_site_separator(self):
        self.assertEqual(sites(["*://*.co.uk/*", "*://*.example.org/*"], False),
                         "co.uk and everything ending in .co.uk; example.org and everything ending in .example.org")

    def test_off_heading(self):
        self.install_brave(dict(permissions=["tabs"]), disable_reasons=[1])
        self.assertIn("May, when switched on:", self.command())

    def test_site_keys(self):
        asked = ["*://example.com/*", "http://A.demo.org:80/new", "https://*.sub.demo.org/*",
                 "https://*.example.com/*", "chrome://demo/"]
        ext = self.install_brave(dict(host_permissions=asked, optional_host_permissions=asked),
            active_permissions=dict(explicit_host=["https://example.com/*", "*://*.demo.org/old",
                                                   "chrome://demo/*"]))
        self.assertEqual(ext.inactive_hosts, asked[-2:])
        self.assertEqual(ext.optional_hosts, asked[-2:])
        self.put(self.f / "extensions.json", dict(addons=[dict(id="a",
            userPermissions=dict(origins=["<all_urls>"]),
            requestedPermissions=dict(origins=["<all_urls>", "https://example.com/*"]),
            optionalPermissions=dict(origins=["https://example.com/*", "file:///*"]))]))
        firefox = self.reports()[1].extensions[0]
        self.assertFalse(firefox.inactive_hosts)
        self.assertEqual(firefox.optional_hosts, ["file:///*"])

    def test_late_grants(self):
        hosts = [f"https://a{i}.org/*" for i in range(5000)] + ["https://*/*"]
        api = [f"demo{i}" for i in range(5000)] + ["debugger"]
        ext = self.install_brave(dict(host_permissions=hosts, permissions=api))
        self.assertEqual((len(ext.hosts), len(ext.permissions)), (5001, 5001))
        output = self.command("--all")
        self.assertIn("all websites", output)
        self.assertIn("(debugger)", output)

    def test_independent_groups(self):
        hosts = [f"*://*.x{i}/*" for i in range(11)] + [f"https://a{i}.org/*" for i in range(12)]
        hosts += [f"custom://{i}" for i in range(13)]
        output = sites(hosts, False)
        for text in ("ending in .x9", "a9.org", "“custom://9”", "and 1 more websites (see --all)",
                     "and 2 more websites (see --all)", "and 3 more addresses (see --all)"):
            self.assertIn(text, output)
        self.assertIn("“custom://12”", sites(hosts, True))
        self.assertIn("a11.org", sites(["<all_urls>"] + hosts, True))

    def test_all_unknown_lists(self):
        names = [f"demo{i}" for i in range(25)]
        self.install_brave(dict(permissions=names, optional_permissions=["later"+n for n in names]),
                           active_permissions=dict(api=["now"+n for n in names]))
        output = self.command("--all")
        for prefix in ("now", "later", ""):
            self.assertIn(f"“{prefix}demo24”", output)

    def test_missing_builtin_manifest(self):
        self.brave(dict(a=dict(location=5, path="a/1")))
        self.assertIn("a:", self.command(status=1))

    def test_partial_secure_recovery(self):
        self.brave(dict(a=dict(location=1), b=dict(state=2)))
        self.put(self.b / "Secure Preferences", b"{")
        for name in ("a", "b"):
            self.put(self.b / "Extensions" / name / "1/manifest.json", {})
        report, = self.reports()
        self.assertEqual([(e.id, e.enabled) for e in report.extensions], [("a", None)])
        self.assertEqual([p.name for p in report.leftovers], ["b"])

    def test_blank_padding(self):
        value = "A" + "\u3164\u115f\u1160\uffa0\u2800"*30 + "B"
        self.put(self.f / "extensions.json", dict(addons=[dict(id="a", version=value,
                 defaultLocale=dict(name=value, creator=value))]))
        self.assertEqual(self.command().count("A B"), 3)

    def test_status_in_names(self):
        self.install_brave(dict(name="Demo (off)"))
        self.put(self.f / "extensions.json", dict(addons=[dict(id="a", defaultLocale=dict(name="Demo (on)"))]))
        self.put(self.v / "extensions.json", [dict(identifier=dict(id="demo"), relativeLocation="a")])
        self.put(self.v / "a/package.json", dict(displayName="Demo (status unknown)"))
        output = self.command()
        for status in ("on", "off", "status unknown"):
            self.assertIn(f"“Demo ({status})”", output)

    def test_long_sites(self):
        paths = [f"*://example.org/{i}/".ljust(1000, "*") for i in range(3000)]
        paths.append("http://example.org/" + "x"*999999)
        long_host = "a"*254
        paths += ["https://" + "a"*253 + "/*", f"https://{long_host}/*"]
        ext = self.install_brave(dict(host_permissions=paths),
                                 active_permissions=dict(explicit_host=["https://*/*"]))
        self.assertEqual(ext.inactive_hosts, paths[-1:])

    def test_all_urls_files(self):
        for active, allow, inactive in [("<all_urls>", True, []), ("*://*/*", True, ["file:///*"]),
                                        ("<all_urls>", False, ["file:///*"])]:
            ext = self.install_brave(dict(host_permissions=["file:///*"]), newAllowFileAccess=allow,
                                     active_permissions=dict(explicit_host=[active]))
            self.assertEqual(ext.inactive_hosts, inactive)

    def test_listed_for_removal(self):
        self.put(self.v / "demo/package.json", {})
        self.put(self.v / ".obsolete", {"demo": True})
        self.put(self.v / "extensions.json", [dict(identifier=dict(id="demo"), relativeLocation="demo")])
        report, = self.reports()
        self.assertFalse(report.leftovers)
        self.assertEqual([e.id for e in report.extensions], ["demo"])
        self.assertIn("demo: marked for removal, but still listed", self.command(status=1))
        self.put(self.v / ".obsolete", {"missing": True})
        self.put(self.v / "extensions.json", [dict(identifier=dict(id="demo"), relativeLocation="missing")])
        self.assertIn("demo: marked for removal, but still listed", self.command(status=1))

    def test_shared_extensions(self):
        def entry(name, **metadata):
            return dict(identifier=dict(id=name), relativeLocation=name, metadata=metadata)

        flat = self.home / ".var/app/com.visualstudio.code"
        for root, config in ((self.v, self.config), (flat / "data/vscode/extensions", flat / "config")):
            for name in ("global", "builtin", "local", "orphan", "own"):
                self.put(root / name / "package.json", {})
            self.put(root / "extensions.json", [entry("global", isApplicationScoped=True),
                     entry("builtin", isBuiltin=True), entry("local")])
            self.put(config / "Code/User/profiles/work/extensions.json", [
                entry("own"), dict(identifier=dict(id="GLOBAL"), metadata=dict(isApplicationScoped=True)),
                entry("local", isApplicationScoped=True), entry("orphan", isApplicationScoped=True)])
        named = [r for r in self.reports() if r.profile == "work"]
        self.assertEqual(len(named), 2)
        for report in named:
            self.assertCountEqual([e.id for e in report.extensions], ["own", "global", "builtin", "orphan"])
            self.assertTrue(all(e.profile == "work" for e in report.extensions))
            self.assertEqual(len(report.problems), 1)
            self.assertIn("orphan", report.problems[0])

    def test_many_obsolete_names(self):
        self.put(self.v / "extensions.json", [])
        self.put(self.v / "old-123/package.json", {})
        self.put(self.v / ".obsolete", {f"old-{i}": True for i in range(200000)})
        start = perf_counter()
        report, = self.reports()
        self.assertLess(perf_counter() - start, 1)
        self.assertEqual(report.leftovers, [self.v / "old-123"])

    def test_folder_by_version(self):
        self.put(self.v / "not-a-folder", {})
        for name in ("Demo.A-1", "demo.b-2-linux-x64", "demo.c-3", "other-3"):
            self.put(self.v / name / "package.json", dict(displayName=name))
        self.put(self.v / "extensions.json", [dict(identifier=dict(id="demo.a"), version="1"),
                 dict(identifier=dict(id="Demo.B"), version="2", relativeLocation="gone"),
                 dict(identifier=dict(id="demo.c"), version="3", relativeLocation="not-a-folder"),
                 dict(identifier=dict(id="unmatched"), version="3")])
        report, = self.reports()
        self.assertEqual(report.leftovers, [self.v / "other-3"])
        self.assertEqual([e.name for e in report.extensions], ["Demo.A-1", "demo.b-2-linux-x64", "demo.c-3", "unmatched"])
        self.assertTrue(any("unmatched" in problem for problem in report.problems))

    def test_invalid_home(self):
        self.put(self.home / "file", {})
        for path in ("file", "missing"):
            with redirect_stderr(io.StringIO()) as output, self.assertRaises(SystemExit) as caught:
                main(["--home", str(self.home / path)])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("--home", output.getvalue())

    def test_unrestricted_install_locations(self):
        for location in (5, 7, 9, 10):
            ext = self.install_brave({}, location=location, withholding_permissions=True,
                                     active_permissions=dict(explicit_host=["<all_urls>"]))
            self.assertFalse(ext.hosts_limited)
            self.assertEqual(ext.hosts, ["<all_urls>"])

    def code_versions(self, defaults, own):
        def records(entries):
            result = []
            for identifier, version, folder, metadata in entries:
                self.put(self.v / folder / "package.json", {})
                result.append(dict(identifier=dict(id=identifier), version=version,
                                   relativeLocation=folder, metadata=metadata))
            return result

        self.put(self.v / "extensions.json", records(defaults))
        self.put(self.config / "Code/User/profiles/work/extensions.json", records(own))
        _, work = self.reports()
        self.assertFalse(work.problems)
        return [(e.id, e.version, e.path.name) for e in work.extensions]

    def test_named_profile_keeps_both_versions(self):
        own = [("d.a", "1", "first", {}), ("D.A", "2", "second", {})]
        self.assertEqual(self.code_versions([], own), [("d.a", "1", "first"), ("D.A", "2", "second")])

    def test_scoped_version_survives_later_default(self):
        defaults = [("d.a", "2", "second", dict(isApplicationScoped=True)), ("d.a", "1", "first", {})]
        self.assertEqual(self.code_versions(defaults, []), [("d.a", "2", "second")])

    def test_builtin_and_named_versions(self):
        defaults = [("d.a", "1", "first", dict(isBuiltin=True))]
        own = [("d.a", "2", "second", {})]
        self.assertEqual(self.code_versions(defaults, own), [("d.a", "2", "second"), ("d.a", "1", "first")])

    def test_inherit_skips_only_exact_duplicates(self):
        defaults = [("d.a", "1", folder, dict(isBuiltin=True)) for folder in ("first", "other", "other")]
        own = [("D.A", "1", "first", {})]
        self.assertEqual(self.code_versions(defaults, own), [("D.A", "1", "first"), ("d.a", "1", "other")])
