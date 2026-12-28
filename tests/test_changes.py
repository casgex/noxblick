import io
import json
import os
import stat
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest import TestCase, skipIf
from unittest.mock import patch

from noxblick import read_all
from noxblick.approved import Entry, approved_file, fingerprint, load, save
from noxblick.changes import differences_shown, may, plain, run, unchecked
from noxblick.compare import compare, differences
from noxblick.model import Extension


def entry(version="1", files=None, folder="/made/up", **fields):
    fields.setdefault("id", "aaa")
    fields.setdefault("name", "Demo")
    return Entry(Extension(fields.pop("program", "brave"), "Default", version=version, **fields),
                 folder, files)


def kinds(old, new):
    return {c.kind: c.warn for c in differences(old, new)}


class Base(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.config = self.home / ".config"
        self.b = self.config / "BraveSoftware/Brave-Browser/Default"
        self.v = self.home / ".vscode/extensions"
        self.file = approved_file(self.root / "data")

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    def brave(self, extensions):
        """Write made-up extensions: ID -> manifest fields."""
        settings = {}
        for identifier, fields in extensions.items():
            manifest = dict(manifest_version=3, name="Example Helper", version="1.0")
            manifest.update(fields)
            folder = f"{identifier}/{manifest['version']}"
            self.put(self.b / "Extensions" / folder / "manifest.json", manifest)
            self.put(self.b / "Extensions" / folder / "main.js", b"code")
            settings[identifier] = dict(location=1, path=folder)
        self.put(self.b / "Preferences", {"extensions": {"settings": settings}})

    def run_(self, command, ids=(), status=0, answer="y", full=False):
        def ask(prompt):
            self.assertEqual(prompt, "Approve? [y/N] ")
            if isinstance(answer, BaseException):
                raise answer
            return answer

        with redirect_stdout(io.StringIO()) as output:
            code = run(command, list(ids), read_all(self.home, self.config), self.file, full, ask)
        self.assertEqual(code, status, output.getvalue())
        return output.getvalue()

    def stored(self):
        entries, error = load(self.file)
        self.assertIsNone(error)
        return {e.ext.id: e for e in entries}


class Stored(Base):
    def test_round_trip(self):
        broken = os.fsdecode(b"bad-\xff")
        first = entry(name="\ud800 x", files={broken: "1", "a\\xff": "2"},
                      path=Path("/made/up") / broken, hosts=["<all_urls>"], enabled=False)
        save(self.file, [first, entry(id=None)])
        self.assertEqual(load(self.file), ([first, entry(id=None)], None))
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.file.parent.stat().st_mode), 0o700)

    def test_missing_and_broken(self):
        self.assertEqual(load(self.file), (None, None))
        save(self.file, [entry()])
        good = json.loads(self.file.read_bytes())
        item = good["approved"][0]
        bad = [b"", b"{", b"[]", b"\xff", b"[" * 100000, dict(format=2, approved=[]),
               dict(format=True, approved=[]), dict(format=1), dict(format=1, approved={}),
               dict(format=1, approved=[1]), dict(format=1, approved=[{}])]
        for key, value in (("permissions", "x"), ("hosts", [1]), ("enabled", 1), ("name", 2),
                           ("files", []), ("files", {"a": 1}), ("folder", None),
                           ("program", "other"), ("origin", "x"), ("hosts_limited", None)):
            bad.append(dict(format=1, approved=[{**item, key: value}]))
        for value in bad:
            self.put(self.file, value)
            entries, error = load(self.file)
            self.assertIsNone(entries, value)
            self.assertTrue(error, value)
        self.file.unlink()
        self.file.symlink_to(self.root / "nowhere")
        self.assertTrue(load(self.file)[1])
        self.file.unlink()
        os.mkfifo(self.file)
        self.assertTrue(load(self.file)[1])

    def test_duplicate_keys(self):
        save(self.file, [entry(files={"a": "1"})])
        good = self.file.read_text()
        for old, new in (('{"format"', '{"approved": [], "format"'),
                         ('"hosts": []', '"hosts": ["x"], "hosts": []'),
                         ('{"a": "1"}', '{"a": "2", "a": "1"}')):
            self.assertIn(old, good)
            self.put(self.file, good.replace(old, new).encode())
            entries, error = load(self.file)
            self.assertIsNone(entries, new)
            self.assertIn("twice", error)

    def test_folder_modes(self):
        deep = self.root / "new/data/noxblick/approved.json"
        save(deep, [])
        for folder in list(deep.parents)[:3]:
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        deep.parent.chmod(0o750)
        save(deep, [])
        self.assertEqual(stat.S_IMODE(deep.parent.stat().st_mode), 0o750)

    def test_failed_save_keeps_old(self):
        save(self.file, [entry()])
        before = self.file.read_bytes()
        for name in ("noxblick.approved.os.replace", "noxblick.approved.os.fsync"):
            with patch(name, side_effect=OSError("full")), self.assertRaises(OSError):
                save(self.file, [])
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(os.listdir(self.file.parent), [self.file.name])


class Fingerprint(Base):
    def setUp(self):
        super().setUp()
        self.code = self.root / "code"
        self.put(self.code / "main.js", b"one")
        self.put(self.code / "package.json", dict(name="demo", main="main.js"))

    def snap(self, program="brave"):
        return fingerprint(self.code, program)

    def test_ignored(self):
        before = self.snap("vscode")
        self.put(self.code / "package.json",
                 dict(name="demo", main="main.js", __metadata=dict(id="x")))
        (self.code / "empty").mkdir()
        self.assertEqual(self.snap("vscode"), before)
        self.put(self.code / "package.json", dict(name="demo", main="other.js"))
        self.assertNotEqual(self.snap("vscode"), before)
        before = self.snap()
        self.put(self.code / "_metadata/computed_hashes.json", b"x")
        self.assertEqual(self.snap(), before)

    def test_ignored_only_for_its_program(self):
        for program in ("firefox", "vscode"):
            before = self.snap(program)
            self.put(self.code / "_metadata/computed_hashes.json", program.encode())
            self.assertNotEqual(self.snap(program), before, program)
        for program in ("brave", "firefox"):
            before = self.snap(program)
            self.put(self.code / "package.json", dict(__metadata=program))
            self.assertNotEqual(self.snap(program), before, program)

    def test_number_texts(self):
        seen = set()
        for number in (b"1", b"1.0", b"1.00", b"1e0", b"1.0000000000000000001",
                       b'"n:1"', b'"1"', b"[1]", b"100000000000000000000.0"):
            self.put(self.code / "package.json", b'{"a": ' + number + b"}")
            seen.add(self.snap("vscode")["package.json"])
        self.assertEqual(len(seen), 9)

    def test_changes(self):
        before = self.snap()
        self.put(self.code / "main.js", b"two")
        changed = self.snap()
        self.assertNotEqual(changed["main.js"], before["main.js"])
        self.put(self.code / "sub/new.js", b"x")
        self.assertIn("sub/new.js", self.snap())
        (self.code / "main.js").unlink()
        self.assertNotIn("main.js", self.snap())
        self.put(self.code / "package.json", b"not json")
        self.assertIsNotNone(self.snap())

    def test_links_and_special(self):
        outside = self.root / "outside.js"
        outside.write_bytes(b"one")
        (self.code / "link.js").symlink_to(outside)
        before = self.snap()
        self.assertTrue(before["link.js"].startswith(f"link:{outside}"))
        outside.write_bytes(b"two")
        self.assertNotEqual(self.snap(), before)
        os.mkfifo(self.code / "pipe")
        self.assertEqual(self.snap()["pipe"], "special")
        top = self.root / "top"
        top.symlink_to(self.code)
        linked = fingerprint(top, "brave")
        self.put(self.code / "main.js", b"changed")
        self.assertNotEqual(fingerprint(top, "brave"), linked)
        (self.code / "folder").symlink_to(self.root)
        self.assertIsNone(self.snap())

    def test_unchecked(self):
        self.assertIsNone(fingerprint(None, "brave"))
        self.assertIsNone(fingerprint(self.root / "missing", "brave"))
        os.mkfifo(self.root / "pipe")
        self.assertIsNone(fingerprint(self.root / "pipe", "brave"))
        for name, limit in (("_MAX_FILES", 1), ("_MAX_BYTES", 4)):
            with patch("noxblick.approved." + name, limit):
                self.assertIsNone(self.snap())

    @skipIf(os.geteuid() == 0, "root can read everything")
    def test_unreadable(self):
        (self.code / "main.js").chmod(0)
        self.assertIsNone(self.snap())


class Compare(TestCase):
    def test_each_kind(self):
        cases = (
            (dict(permissions=["history"]), "permissions", True),
            (dict(hosts=["https://example.com/*"]), "websites", True),
            (dict(inactive_permissions=["history"]), "asked permissions", True),
            (dict(inactive_hosts=["https://example.com/*"]), "asked websites", True),
            (dict(optional_permissions=["history"]), "optional permissions", False),
            (dict(optional_hosts=["https://example.com/*"]), "optional websites", False),
            (dict(file_access=True), "files access", True),
            (dict(private_windows=True), "private windows", True),
            (dict(update_url="https://new.example/u"), "update address", True),
            (dict(publisher="B"), "publisher", True),
            (dict(publisher_id="2"), "publisher", True),
            (dict(source="unpacked folder"), "source", True),
            (dict(origin="other program"), "source", True),
            (dict(access_unknown=True), "access unknown", True),
            (dict(name="Other"), "name", False),
            (dict(version="2"), "version", False),
        )
        for fields, kind, warn in cases:
            self.assertEqual(kinds(entry(), entry(**fields)), {kind: warn}, fields)
        self.assertEqual(kinds(entry(hosts_limited=True), entry()), {"limit removed": True})
        self.assertEqual(kinds(entry(permissions=["tabs"]), entry()), {"less permissions": False})
        self.assertEqual(kinds(entry(enabled=False), entry(enabled=True)), {"switched on": False})
        self.assertEqual(kinds(entry(enabled=True), entry(enabled=False)), {"switched off": False})

    def test_code(self):
        one, two = {"a": "1"}, {"a": "2"}
        self.assertEqual(kinds(entry(files=one), entry(files=two)), {"code": True})
        self.assertNotIn("code", kinds(entry(files=one), entry("2", two)))
        self.assertEqual(kinds(entry(files=one), entry()), {"code unreadable": True})
        self.assertFalse(kinds(entry(files=one), entry("2"))["code unreadable"])
        self.assertEqual(kinds(entry(), entry(files=one)), {"code not approved": False})

    def test_websites(self):
        def adds(old, new, **fields):
            return kinds(entry(hosts=old, **fields), entry(hosts=new, **fields))

        narrow, wide = ["https://a.example.com/*"], ["*://*.example.com/*"]
        self.assertTrue(adds(narrow, wide)["websites"])
        self.assertNotIn("websites", adds(wide, narrow))
        self.assertTrue(adds(wide, ["<all_urls>"])["websites"])
        self.assertTrue(adds(["*://*/*"], ["<all_urls>"], file_access=True)["files access"])

    def test_more_on_a_known_site(self):
        def adds(old, new, kind="websites", **fields):
            field = "optional_hosts" if kind == "optional websites" else "hosts"
            return kind in kinds(entry(hosts=old, **fields),
                                 entry(**{"hosts": old, field: new}, **fields))

        wider = (("http://a.example/*", "*://a.example/*"),
                 ("https://a.example/docs/*", "https://a.example/*"),
                 ("https://a.example:8/*", "https://a.example/*"),
                 ("https://a.example/*", "http://a.example/*"),
                 ("https://*/*", "<all_urls>"))
        for old, new in wider:
            self.assertTrue(adds([old], [new]), (old, new))
            self.assertTrue(adds([old], [new], "optional websites"), (old, new))
        for old, new in (("*://a.example/*", "http://a.example/*"),
                         ("https://a.example/*", "https://a.example/docs/*"),
                         ("https://a.example/*", "https://a.example:8/*"),
                         ("<all_urls>", "https://*/*"),
                         ("file:///*", "file:///made/up/*")):
            self.assertFalse(adds([old], [new]), (old, new))
        for old in (["http://a.example/*", "https://a.example/*"], ["*://*.example/*"],
                    ["<all_urls>"]):
            self.assertFalse(adds(old, ["*://a.example/*"]), old)
        self.assertFalse(adds(["https://a.example/*"], ["https://a.example:8/docs"]))
        self.assertIn("files access", kinds(entry(hosts=["file:///made/up/*"], file_access=True),
                                            entry(hosts=["file:///*"], file_access=True)))
        self.assertFalse(adds(["<all_urls>"], ["<all_urls>", "file:///*"], file_access=True))
        self.assertIn("files asked", kinds(entry(hosts=["<all_urls>"]),
                                           entry(hosts=["<all_urls>", "file:///*"])))

    def test_pairing_prefers_the_folder(self):
        old = [entry("1", path=Path("a")), entry("2", path=Path("b"))]
        result = compare(old, [entry("2", path=Path("a"))])[0]
        self.assertEqual(result.old.ext.path, Path("a"))

    def test_builtin(self):
        old = entry(origin="built-in")
        self.assertEqual(kinds(old, entry("2", origin="built-in", name="New")), {})
        self.assertEqual(kinds(old, entry(origin="built-in", permissions=["tabs"])),
                         {"permissions": False})

    def test_pairing(self):
        one, two = entry("1"), entry("2", permissions=["history"])
        self.assertEqual([r.status for r in compare([one, two], [two, one])], ["same", "same"])
        twins = [entry(), entry()]
        self.assertEqual([r.status for r in compare(twins, [entry(), entry()])], ["same", "same"])
        self.assertEqual([r.status for r in compare(twins, [entry()])], ["same", "gone"])
        self.assertEqual([r.status for r in compare([entry()], twins)], ["same", "new"])
        results = compare([one, two], [entry("2", permissions=["history"]), entry("3")])
        self.assertEqual([(r.status, r.old.ext.version) for r in results],
                         [("same", "2"), ("changed", "1")])

    def test_ids_and_folders(self):
        self.assertEqual(compare([entry(program="vscode", id="A.b")],
                                 [entry(program="vscode", id="a.B")])[0].status, "same")
        self.assertEqual([r.status for r in compare([entry(id="A")], [entry(id="a")])],
                         ["new", "gone"])
        self.assertEqual([r.status for r in compare([entry()], [entry(folder="/other")])],
                         ["new", "gone"])
        self.assertEqual([r.status for r in compare([entry(id=None, path=Path("a"))],
                                                    [entry(id=None, path=Path("b"))])],
                         ["new", "gone"])


class SecondReview(Base):
    def firefox(self, old, new, field="hosts"):
        first = entry(program="firefox", hosts=old)
        return kinds(first, entry(program="firefox", **{"hosts": old, field: new}))

    def test_firefox_all_urls_reaches_files(self):
        web, everything = ["*://*/*"], ["<all_urls>"]
        self.assertTrue(self.firefox(web, everything)["files access"])
        self.assertTrue(self.firefox(web, everything, "inactive_hosts")["asked websites"])
        self.assertIn("optional websites", self.firefox(web, everything, "optional_hosts"))
        self.assertNotIn("files access", self.firefox(everything, everything))
        self.assertEqual(kinds(entry(hosts=web), entry(hosts=everything)), {})

    def test_firefox_local_files_are_said(self):
        folder = self.home / ".mozilla/firefox/demo"

        def put(active, optional):
            self.put(folder / "extensions.json", dict(schemaVersion=1, addons=[dict(
                id="a", location="app-profile", version="1",
                userPermissions=dict(origins=active),
                optionalPermissions=dict(origins=optional))]))
            self.put(folder / "extension-preferences.json", {})

        for active, optional, text in (
                (["*://*/*"], [], "Now may read local files."),
                ([], ["*://*/*"], "- read local files")):
            put(active, optional)
            self.run_("approve")
            put(*[["<all_urls>"] if group else [] for group in (active, optional)])
            self.assertIn(text, self.run_("changes", status=1 if optional else 3))

    def test_asked_websites_by_pattern(self):
        old = entry(hosts=["http://a.example/*"])
        new = entry(hosts=["http://a.example/*"], inactive_hosts=["https://a.example/*"])
        self.assertEqual(kinds(old, new), {"asked websites": True})

    def test_path_prefixes(self):
        def added(old, new):
            return "websites" in kinds(entry(hosts=["https://a.example" + old]),
                                       entry(hosts=["https://a.example" + new]))

        for path in ("/docs/help/*", "/docs/a"):
            self.assertFalse(added("/docs/*", path), path)
        self.assertFalse(added("/*/docs/*", "/x/docs/a"))
        for old, path in (("/docs/*", "/docs*"), ("/docs/*", "/other"),
                          ("/*/docs/*", "/docs/a"), ("/docs", "/docs/a")):
            self.assertTrue(added(old, path), (old, path))

    def test_many_paths_are_quick(self):
        old = [f"https://a.example/{i}/*" for i in range(5000)]
        inside = [f"https://a.example/{i}/x" for i in range(5000)]
        outside = [f"*://a.example/no{i}/x" for i in range(5000)]
        start = perf_counter()
        self.assertNotIn("websites", kinds(entry(hosts=old), entry(hosts=inside)))
        self.assertIn("websites", kinds(entry(hosts=old), entry(hosts=outside)))
        self.assertLess(perf_counter() - start, 2)

    def test_notes_for_less(self):
        for old, new, kind in (
                (dict(private_windows=True), {}, "private windows off"),
                (dict(file_access=True), {}, "files access off"),
                ({}, dict(hosts_limited=True), "limit added"),
                (dict(hosts=["*://a.example/*"]), dict(hosts=["https://a.example/*"]),
                 "narrower websites")):
            self.assertEqual(kinds(entry(**old), entry(**new)), {kind: False}, kind)

    def test_notes_are_said(self):
        self.brave(dict(aaa=dict(host_permissions=["*://a.example/*"])))
        preferences = self.b / "Preferences"
        data = json.loads(preferences.read_bytes())
        settings = data["extensions"]["settings"]["aaa"]
        settings.update(incognito=True, newAllowFileAccess=True)
        self.put(preferences, data)
        self.run_("approve")
        self.brave(dict(aaa=dict(version="2", host_permissions=["https://a.example/*"])))
        data = json.loads(preferences.read_bytes())
        data["extensions"]["settings"]["aaa"]["withholding_permissions"] = True
        data["extensions"]["settings"]["aaa"]["runtime_granted_permissions"] = dict(
            explicit_host=["https://a.example/*"])
        self.put(preferences, data)
        output = self.run_("approve", answer="n", status=1)
        for text in ("Access to private windows was switched off.",
                     "Access to local files was switched off.",
                     "You limited which websites it can access.",
                     "Reaches fewer pages or connections on a.example\n"):
            self.assertIn(text, output)

    def test_equal_entries_pair_first(self):
        one, two = entry(files={"a": "1"}), entry(files={"a": "2"})
        results = compare([one, two], [entry(files={"a": "2"}), entry(files={"a": "1"})])
        self.assertEqual([r.status for r in results], ["same", "same"])

    def test_approve_builtin_by_id(self):
        self.put(self.b / "Preferences", {"extensions": {"settings": {"ccc": dict(
            location=5, path="ccc", manifest=dict(name="Inner", version="1"))}}})
        named = "Built-in: “Inner” 1, ID ccc, Brave, profile Default"
        for text in (named, named.replace("Built-in", "No change")):
            output = self.run_("approve", ["ccc"])
            self.assertIn(text, output)
            self.assertNotIn("no extensions", output)
            self.assertIn("Approved 1 extension.", output)

    def test_folder_vanishes_while_approving(self):
        self.brave(dict(aaa={}))
        self.run_("approve")
        self.brave({})
        self.put(self.b / "Secure Preferences", b"{")
        (self.b / "Extensions").rename(self.root / "moved")
        answers = iter([False])
        with patch("noxblick.changes.folder_gone", lambda folder: next(answers, True)):
            output = self.run_("approve")
        self.assertIn("kept as approved before", output)
        self.assertIn("This profile could not be read completely.", output)
        self.assertIn("aaa", self.stored())

    def test_unknown_id_with_unread_profile(self):
        self.brave(dict(aaa={}))
        self.put(self.b / "Secure Preferences", b"{")
        output = self.run_("approve", ["zzz"], status=1)
        first = output.index("No extension with the ID “zzz” was found in what could be read.")
        second = output.index("Could not be read, or needs a look:")
        self.assertLess(first, second)
        self.assertLess(second, output.index("Nothing was saved."))

    def test_odd_values_are_quoted(self):
        self.assertEqual(plain("1.2-b+c@{d}_e", 40), "1.2-b+c@{d}_e")
        self.assertEqual(plain("Profile 1", 80, spaces=True), "Profile 1")
        for text in ("1, Firefox", "a b", "a\u3164b", "a:b", ""):
            self.assertTrue(plain(text, 40).startswith("“"), repr(text))
        self.b = self.b.parent / "Default, ID x"
        self.brave({"a b": dict(version="1, Firefox")})
        self.run_("approve")
        self.brave({"a b": dict(version="2, x")})
        self.put(self.b / "Secure Preferences", b"{")
        output = self.run_("changes", status=1)
        for text in ("“Example Helper” “2, x”", "ID “a b”, Brave, profile “Default, ID x”",
                     "New version: “1, Firefox”, now “2, x”", "Brave “Default, ID x”: "):
            self.assertIn(text, output)

    def test_publisher_account_lost(self):
        self.put(self.v / "a/package.json", dict(name="a", publisher="demo"))
        listing = [dict(identifier=dict(id="demo.a"), relativeLocation="a", version="1",
                        metadata=dict(publisherId="2", publisherDisplayName="B"))]
        self.put(self.v / "extensions.json", listing)
        self.run_("approve")
        for metadata in (dict(publisherDisplayName="B"), {}):
            listing[0]["metadata"] = metadata
            self.put(self.v / "extensions.json", listing)
            output = self.run_("changes", status=3)
            self.assertIn("Publisher account is no longer known.", output)
            self.assertNotIn("changed", output.replace("Also changed", ""))

    def test_package_with_repeated_keys(self):
        code = self.root / "code"
        self.put(code / "package.json", b'{"a": 1, "a": 2}')
        before = fingerprint(code, "vscode")
        self.put(code / "package.json", b'{"a": 3, "a": 2}')
        self.assertNotEqual(fingerprint(code, "vscode"), before)


def shown(old, new):
    """What would be printed for these two states."""
    with redirect_stdout(io.StringIO()) as output:
        differences_shown(compare(old, new), [], False)
    return output.getvalue()


LOSSES = {"less websites", "narrower websites", "no files", "fewer files", "files access off"}


class ThirdReview(Base):
    def pair(self, old, new, program="firefox", **fields):
        first = entry(program=program, hosts=old, **fields)
        second = entry(program=program, hosts=new, **fields)
        self.assertEqual(LOSSES & set(kinds(first, second)), set(), (old, new))
        return kinds(first, second), shown([first], [second])

    def test_both_schemes_to_any(self):
        old = ["http://example.org/*", "https://example.org/*"]
        found, output = self.pair(old, ["*://example.org/*"])
        self.assertEqual(found, {"websites": True})
        self.assertIn("reach more pages or connections on example.org\n", output)
        self.assertEqual(self.pair(old, ["*://example.org/*"], "brave")[0], {})
        self.assertEqual(kinds(entry(hosts=["*://example.org/*"]),
                               entry(hosts=["ws://example.org/*"])),
                         {"websites": True, "narrower websites": False})
        any_scheme = entry(program="firefox", hosts=["*://example.org/*"])
        sockets = entry(program="firefox", hosts=["wss://example.org/*"])
        self.assertEqual(kinds(any_scheme, sockets), {"narrower websites": False})

    def test_wider_and_local_files_are_both_named(self):
        found, output = self.pair(["https://*/*"], ["<all_urls>"])
        self.assertEqual(found, {"websites": True, "files access": True})
        self.assertIn("reach more pages or connections on all websites\n", output)
        self.assertEqual(output.count("local files"), 1)

    def test_a_gain_is_not_a_loss(self):
        found, output = self.pair(["*://*/*", "file:///docs/*"], ["<all_urls>"])
        self.assertEqual(found, {"files access": True})
        self.assertIn("Now may read local files.", output)
        self.assertNotIn("No longer", output)

    def test_local_files_are_named_each_time(self):
        everything = ["<all_urls>"]
        plain_one = entry(program="firefox")
        for field in ("optional_hosts", "inactive_hosts", "hosts"):
            new = entry(program="firefox", **{field: everything})
            for output in (shown([plain_one], [new]), shown([], [new])):
                self.assertEqual(output.count("local files"), 1, (field, output))
        both = entry(program="firefox", hosts=everything, optional_hosts=everything,
                     inactive_hosts=everything)
        self.assertEqual(shown([plain_one], [both]).count("local files"), 1)
        switched = entry(hosts=everything, file_access=True)
        self.assertEqual(shown([entry(hosts=everything)], [switched]).count("local files"), 1)

    def test_builtin_optional(self):
        old = entry(origin="built-in")
        new = entry(origin="built-in", optional_permissions=["tabs"],
                    optional_hosts=["https://a.example/*"])
        self.assertEqual(kinds(old, new),
                         {"optional permissions": False, "optional websites": False})

    def test_unknown_access_claims_nothing_lost(self):
        old = entry(private_windows=True, file_access=True)
        self.assertEqual(kinds(old, entry(access_unknown=True)), {"access unknown": True})

    def test_file_pattern_dropped(self):
        for new, text in (([], "No longer reads local files."),
                          (["file:///docs/*"], "Reads fewer local files.")):
            output = shown([entry(hosts=["file:///*"], file_access=True)],
                           [entry(hosts=new, file_access=True)])
            self.assertIn(text, output)
            self.assertNotIn("switched off", output)

    def test_approve_id_shows_every_profile(self):
        self.brave(dict(aaa={}))
        first = self.b
        self.b = first.parent / "Work"
        self.brave(dict(aaa={}))
        self.run_("approve")
        self.brave(dict(aaa=dict(version="2")))
        output = self.run_("approve", ["aaa"])
        question = output.index("Approving means")
        self.assertLess(output.index("No change: “Example Helper” 1.0, ID aaa, Brave, "
                                     "profile Default"), question)
        self.assertLess(output.index("ID aaa, Brave, profile Work"), question)

    def test_first_approval_names_unknown_access(self):
        folder = self.home / ".mozilla/firefox/demo"
        self.put(folder / "extensions.json", dict(schemaVersion=1, addons=[dict(
            id="a", location="app-profile", version="1",
            requestedPermissions=dict(permissions=["tabs"]))]))
        output = self.run_("approve")
        self.assertIn("Could not read everything these may do:\n  “a” 1, ID a, Firefox", output)

    def test_relative_and_absolute_home(self):
        self.brave(dict(aaa={}))
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run("approve", [], read_all(Path("home"), Path("home/.config")),
                                 self.file, ask=lambda _: "y"), 0)
        self.assertIn("Nothing to report", self.run_("changes"))

    def test_may_is_documented(self):
        self.assertTrue(may.__doc__)


class LastBatch(Base):
    def paths(self, old, new):
        return kinds(entry(hosts=["https://a.example" + p for p in old]),
                     entry(hosts=["https://a.example" + p for p in new]))

    def test_inner_stars(self):
        wide = ["/*/docs/*"]
        for path in ("/x/docs/a", "/x/y/docs/", "/*/docs/a*", "/x*/docs/*"):
            self.assertNotIn("websites", self.paths(wide, [path]), path)
            self.assertNotIn("narrower websites", self.paths(wide + [path], wide), path)
        for old, path in ((wide, "/docs/a"), (["/a*a"], "/a"), (["/*ab*b"], "/ab"),
                          (["/x/*.js"], "/x/a.css"), (["/x/y*"], "/x/*")):
            self.assertIn("websites", self.paths(old, [path]), (old, path))
        self.assertNotIn("websites", self.paths(["/x/*.js"], ["/x/*/b.js"]))

    def test_only_so_many_inner_stars(self):
        old = [f"/*/{i}/*" for i in range(201)]
        self.assertNotIn("websites", self.paths(old, ["/x/199/y"]))
        self.assertIn("websites", self.paths(old, ["/x/200/y"]))
        self.assertNotIn("websites", self.paths(old, ["/*/200/*"]))

    def test_many_inner_stars_are_quick(self):
        for program in ("brave", "firefox"):
            old = entry(program=program,
                        hosts=[f"*://a.example/*/{i}/*" for i in range(5000)])
            for inside in ("no", ""):
                new = entry(program=program,
                            hosts=[f"*://a.example/x/{inside}{i}/y" for i in range(5000)])
                start = perf_counter()
                self.assertIn("websites", kinds(old, new))
                self.assertLess(perf_counter() - start, 2, (program, inside))
            covered = entry(program=program,
                            hosts=[f"*://a.example/x/{i % 200}/y{i}" for i in range(5000)])
            start = perf_counter()
            self.assertNotIn("websites", kinds(old, covered))
            self.assertLess(perf_counter() - start, 2, program)

    def test_wider_files_asked_and_later(self):
        new = entry(program="firefox", inactive_hosts=["file:///docs/*"],
                    optional_hosts=["file:///*"])
        for output in (shown([entry(program="firefox")], [new]), shown([], [new])):
            self.assertEqual(output.count("- read local files"), 2, output)
        active = entry(program="firefox", hosts=["file:///docs/*"], optional_hosts=["file:///*"])
        output = shown([entry(program="firefox")], [active])
        self.assertIn("Now may read local files.", output)
        self.assertIn("- read local files", output)

    def test_website_called_file(self):
        site = entry(hosts=["https://file/*"])
        for output in (shown([entry()], [site]), shown([], [site]), shown([site], [entry()]),
                       shown([entry(hosts=["*://file/*"])], [site])):
            self.assertIn("the website “file”", output)
            self.assertNotIn("files on this computer", output)

    def test_file_pattern_with_switch_off(self):
        sentence = "asks to read local files. The switch for it is off."
        save(self.file, [])
        self.brave(dict(aaa={}))
        self.run_("approve")
        self.brave(dict(aaa=dict(version="2", host_permissions=["file:///*"]),
                        bbb=dict(host_permissions=["file:///*"])))
        output = self.run_("changes", status=3)
        self.assertIn("Now " + sentence, output)
        self.assertIn("    A" + sentence[1:], output)
        self.assertNotIn("may read local files", output.lower())
        self.assertNotIn("- read local files", output)
        for switch in (None, False):
            output = shown([entry()], [entry(hosts=["file:///*"], file_access=switch)])
            self.assertIn("Look at these:", output)
            self.assertIn("Now " + sentence, output)
            self.assertNotIn("Now may read", output)
        output = shown([entry(program="firefox")],
                       [entry(program="firefox", hosts=["file:///*"])])
        self.assertIn("Now may read local files.", output)

    def test_unchecked_lists_have_ids(self):
        old = entry(access_unknown=True)
        save(self.file, [old])
        with redirect_stdout(io.StringIO()) as output:
            unchecked(compare([old], [old]))
        for heading in ("Code could not be checked:", "Could not read everything these may do:"):
            self.assertIn(heading + "\n  “Demo” 1, ID aaa, Brave, profile Default\n",
                          output.getvalue())

    def test_loss_with_access_still_unknown_is_silent(self):
        old = entry(program="firefox", access_unknown=True, private_windows=True,
                    file_access=True, permissions=["tabs"], hosts=["<all_urls>"])
        self.assertEqual(kinds(old, entry(program="firefox", access_unknown=True)), {})


class Commands(Base):
    def test_nothing_approved_and_broken(self):
        self.brave(dict(aaa={}))
        self.assertIn("python3 -m noxblick approve", self.run_("changes", status=1))
        self.put(self.file, b"{")
        for command in ("changes", "approve"):
            output = self.run_(command, status=1)
            self.assertIn(str(self.file), output)
            self.assertIn("Reason:", output)
        self.assertEqual(self.file.read_bytes(), b"{")

    def test_approve_then_harmless_update(self):
        self.brave(dict(aaa={}))
        output = self.run_("approve")
        self.assertIn("“Example Helper” 1.0, Brave, profile Default", output)
        self.assertEqual(output.count("It does not mean they are safe."), 1)
        self.assertIn("Approved 1 extension.", output)
        self.assertIn("Nothing to report since you approved.\n1 extension checked.",
                      self.run_("changes"))
        self.brave(dict(aaa=dict(version="1.1")))
        output = self.run_("changes")
        self.assertNotIn("Look at these:", output)
        self.assertIn("Also changed:", output)
        self.assertIn("New version: 1.0, now 1.1", output)

    def test_suspicious_update(self):
        self.brave(dict(aaa=dict(update_url="https://old.example/u")))
        self.run_("approve")
        self.brave(dict(aaa=dict(version="2.0", update_url="https://new.example/u",
                                 permissions=["history", "madeUpThing"],
                                 host_permissions=["<all_urls>"])))
        output = self.run_("changes", status=3)
        for text in ("Look at these:", "ID aaa, Brave, profile Default", "Now also may:",
                     "- read and change what you see on all websites", "browsing history",
                     "“madeUpThing” (not explained here)",
                     "from “https://old.example/u” to “https://new.example/u”"):
            self.assertIn(text, output)

    def test_changed_files(self):
        self.brave(dict(aaa={}))
        self.run_("approve")
        folder = self.b / "Extensions/aaa/1.0"
        for number in range(8):
            self.put(folder / f"x{number}.js", b"new")
        output = self.run_("changes", status=3)
        self.assertIn("although the version is still 1.0: “x0.js”", output)
        self.assertIn("and 3 more", output)
        self.assertIn("“x7.js”", self.run_("changes", status=3, full=True))

    def test_no_answer(self):
        self.brave(dict(aaa={}))
        for answer in ("", "n", "yess", EOFError(), KeyboardInterrupt()):
            self.assertIn("Nothing was saved.", self.run_("approve", status=1, answer=answer))
            self.assertFalse(self.file.exists())
        self.run_("approve", answer="YES")

    def test_failed_save(self):
        self.brave(dict(aaa={}))
        with patch("noxblick.changes.save", side_effect=OSError("full")):
            self.assertIn("Could not save", self.run_("approve", status=1))

    def test_ids(self):
        self.brave(dict(aaa={}, bbb={}))
        self.run_("approve", ["aaa"])
        self.assertEqual(list(self.stored()), ["aaa"])
        before = self.file.read_bytes()
        self.assertIn("“zzz”", self.run_("approve", ["aaa", "zzz"], status=1))
        self.assertEqual(self.file.read_bytes(), before)
        self.brave(dict(aaa=dict(version="2"), bbb={}))
        output = self.run_("changes", status=3)
        self.assertIn("New: you have not approved it.", output)
        self.run_("approve", ["bbb"])
        self.assertEqual({k: e.ext.version for k, e in self.stored().items()},
                         dict(aaa="1.0", bbb="1.0"))
        self.brave(dict(bbb={}))
        self.assertIn("Removed.", self.run_("changes"))
        self.run_("approve", ["aaa"])
        self.assertEqual(list(self.stored()), ["bbb"])

    def test_gone(self):
        self.brave(dict(aaa={}, bbb={}))
        self.run_("approve")
        self.brave(dict(bbb={}))
        (self.b / "Extensions/aaa/1.0/manifest.json").unlink()
        self.assertIn("Removed.", self.run_("changes"))
        self.run_("approve")
        self.assertEqual(list(self.stored()), ["bbb"])

    def test_incomplete_and_missing_profile(self):
        self.brave(dict(aaa={}))
        self.run_("approve")
        self.put(self.b / "Preferences", b"{")
        for path in (self.b / "Extensions/aaa/1.0").iterdir():
            path.unlink()
        (self.b / "Extensions/aaa/1.0").rmdir()
        output = self.run_("changes", status=1)
        self.assertIn("could not be read completely", output)
        self.assertNotIn("Removed", output)
        self.assertIn("Could not be read, or needs a look:", output)
        self.run_("approve")
        self.assertIn("aaa", self.stored())
        self.b.rename(self.root / "moved")
        self.assertIn("Its profile folder no longer exists.", self.run_("changes"))
        for ids in (["aaa"], []):
            save(self.file, [entry(folder=str(self.b), files={})])
            self.run_("approve", ids)
            self.assertEqual(self.stored(), {})

    def test_code_not_checked(self):
        self.brave(dict(aaa={}))
        os.symlink(self.root, self.b / "Extensions/aaa/1.0/outside")
        self.assertIn("Code could not be checked:", self.run_("approve"))
        output = self.run_("changes", status=1)
        self.assertIn("0 extensions checked.\nThe code of 1 could not be checked.", output)
        self.assertIn("Code could not be checked:", output)

    def test_vscode_and_builtin(self):
        self.put(self.v / "a/package.json", dict(name="a", publisher="demo"))
        listing = [dict(identifier=dict(id="demo.a"), relativeLocation="a", version="1",
                        metadata=dict(publisherId="1", publisherDisplayName="A"))]
        self.put(self.v / "extensions.json", listing)
        self.run_("approve")
        listing[0]["metadata"] = dict(publisherId="2", publisherDisplayName="B")
        self.put(self.v / "extensions.json", listing)
        self.put(self.b / "Preferences", {"extensions": {"settings": {"ccc": dict(
            location=5, path="ccc", manifest=dict(name="Inner", version="1"))}}})
        output = self.run_("changes", status=3)
        self.assertIn("Publisher changed from “A” to “B”", output)
        self.assertIn("New built-in: “Inner” 1, ID ccc, Brave, profile Default", output)
        self.assertNotIn("permission", output)

    def test_hostile_names(self):
        name = "Evil\nLook at these:\x1b[2J\u202e \u2028fake " + os.fsdecode(b"x") + "\ud800"
        self.brave(dict(aaa={}))
        self.run_("approve")
        self.brave(dict(aaa=dict(name=name, version="1\n2", permissions=["a\n    Removed."],
                                 update_url="u” to “v\nRemoved.")))
        folder = self.b / "Extensions/aaa/1\n2"
        self.assertTrue(folder.is_dir())
        output = self.run_("changes", status=3, full=True)
        lines = output.splitlines()
        self.assertEqual(lines.count("Look at these:"), 1)
        self.assertNotIn("    Removed.", lines)
        self.assertIn("to “u' to 'v Removed.”", output)
        for char in "\x1b\u202e\u2028\ud800":
            self.assertNotIn(char, output)

    def update(self, old, new, full=False, status=3):
        """Approve one made-up extension, change it and return what "changes" says."""
        save(self.file, [])
        self.brave(dict(aaa=old))
        self.run_("approve")
        self.brave(dict(aaa=new))
        return self.run_("changes", status=status, full=full)

    def test_first_approval(self):
        self.brave(dict(aaa={}, bbb=dict(name="Other, Firefox, profile x")))
        output = self.run_("approve")
        self.assertIn("“Example Helper” 1.0, Brave, profile Default\n    ID aaa\n", output)
        self.assertIn("“Other, Firefox, profile x” 1.0, Brave", output)
        hint = "To see what each one may do, run: python3 -m noxblick\n"
        self.assertEqual(output.count(hint), 1)
        self.assertNotIn(hint, self.run_("approve"))

    def test_ids_ignore_case_only_for_vscode(self):
        self.brave(dict(aaa={}))
        self.put(self.v / "a/package.json", dict(name="a", publisher="demo"))
        self.assertIn("“AAA”", self.run_("approve", ["AAA"], status=1))
        self.assertFalse(self.file.exists())
        self.run_("approve", ["DEMO.A"])
        self.assertEqual(list(self.stored()), ["demo.a"])

    def test_approve_keeps_what_may_still_be_there(self):
        self.brave(dict(aaa={}, bbb={}))
        self.run_("approve")
        self.brave(dict(bbb={}))
        self.put(self.b / "Secure Preferences", b"{")
        for path in (self.b / "Extensions/aaa/1.0").iterdir():
            path.unlink()
        (self.b / "Extensions/aaa/1.0").rmdir()
        for ids in (["aaa"], []):
            output = self.run_("approve", ids)
            self.assertLess(output.index("kept as approved before"), output.index("Approving"))
            self.assertIn("This profile could not be read completely.", output)
            self.assertIn("aaa", self.stored())
        (self.b / "Secure Preferences").unlink()
        (self.b / "Preferences").unlink()
        (self.b / "Extensions").rename(self.root / "moved")
        for ids in (["aaa"], []):
            self.assertIn("Its profile was not read.", self.run_("approve", ids))
            self.assertIn("aaa", self.stored())

    def test_list_changed_in_the_meantime(self):
        self.brave(dict(aaa={}))
        for first in (True, False):
            def ask(prompt):
                save(self.file, [entry(id="other" + str(first))])
                return "y"

            with redirect_stdout(io.StringIO()) as output:
                code = run("approve", [], read_all(self.home, self.config), self.file, ask=ask)
            self.assertEqual(code, 1)
            self.assertIn("changed in the meantime. Nothing was saved.", output.getvalue())
            self.assertEqual(list(self.stored()), ["other" + str(first)])

    def test_local_files_switched_on(self):
        self.brave(dict(aaa=dict(host_permissions=["<all_urls>"])))
        self.run_("approve")
        preferences = self.b / "Preferences"
        data = json.loads(preferences.read_bytes())
        data["extensions"]["settings"]["aaa"]["newAllowFileAccess"] = True
        self.put(preferences, data)
        self.assertIn("Access to local files was switched on.", self.run_("changes", status=3))

    def test_switched_off_and_more(self):
        self.brave(dict(aaa={}))
        self.run_("approve")
        self.brave(dict(aaa=dict(version="2", permissions=["history"])))
        preferences = self.b / "Preferences"
        data = json.loads(preferences.read_bytes())
        data["extensions"]["settings"]["aaa"]["disable_reasons"] = [1]
        self.put(preferences, data)
        self.assertIn("Now also may, when switched on:", self.run_("changes", status=3))

    def test_no_longer_has(self):
        output = self.update(dict(permissions=["history", "madeUpThing"],
                                  host_permissions=["https://a.example/*"]), dict(version="2"), status=0)
        self.assertIn("No longer has: history, “madeUpThing”, a.example\n", output)

    def test_more_on_a_known_site(self):
        output = self.update(dict(host_permissions=["http://a.example/*"]),
                             dict(host_permissions=["*://a.example/*", "https://b.example/*"]))
        self.assertIn("- reach more pages or connections on a.example\n", output)
        self.assertIn("- read and change what you see on b.example\n", output)

    def test_unknown_version(self):
        self.put(self.v / "a/package.json", dict(name="a", publisher="demo"))
        self.run_("approve")
        self.put(self.v / "a/new.js", b"x")
        self.assertIn("Files changed, and no version is known: “new.js”",
                      self.run_("changes", status=3))

    def test_publisher_account_newly_known(self):
        self.put(self.v / "a/package.json", dict(name="a", publisher="demo"))
        listing = [dict(identifier=dict(id="demo.a"), relativeLocation="a", version="1",
                        metadata={})]
        self.put(self.v / "extensions.json", listing)
        self.run_("approve")
        listing[0]["metadata"] = dict(publisherId="2", publisherDisplayName="B")
        self.put(self.v / "extensions.json", listing)
        output = self.run_("changes", status=3)
        self.assertIn("Publisher account was not known before.", output)
        self.assertNotIn("changed", output.replace("Also changed", ""))

    def test_update_address_secrets(self):
        base = "https://host.example/path"
        old = "https://user:pass1@host.example/path?key=secret1#part1"
        output = self.update(dict(update_url=old), dict(update_url=old.replace("1", "2")))
        self.assertIn(f"Update address changed in its details: “{base}”", output)
        other = self.update(dict(update_url=old),
                            dict(update_url="//user:pass2@new.example/u?key=secret2"), full=True)
        self.assertIn(f"from “{base}” to “//new.example/u”", other)
        for text in (output, other):
            for secret in ("user", "pass", "secret", "part"):
                self.assertNotIn(secret, text)
        self.assertEqual(self.stored()["aaa"].ext.update_url, old)

    def test_profiles_untouched(self):
        self.brave(dict(aaa={}))
        self.put(self.v / "a/package.json", dict(name="a", publisher="demo"))

        def snapshot():
            return {str(p): (p.lstat().st_mode, p.lstat().st_mtime_ns,
                             p.read_bytes() if p.is_file() else None)
                    for p in [self.home, *self.home.rglob("*")]}

        before = snapshot()
        with patch.dict(os.environ, HOME=str(self.home)):
            self.run_("changes", status=1)
            self.run_("approve", status=0)
            self.run_("changes", status=1)
        self.assertEqual(snapshot(), before)
