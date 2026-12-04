import importlib.util
import pathlib
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("verify_sources", HERE / "verify-sources.py")
verify_sources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify_sources)


class Response:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return b"ok"


def http_error(code):
    return urllib.error.HTTPError("https://example.test", code, "x", {}, None)


class FetchTests(unittest.TestCase):
    def fetch(self, outcomes):
        with mock.patch("urllib.request.urlopen", side_effect=outcomes) as opener:
            result = verify_sources.fetch("https://example.test", sleep=lambda _: None)
        return result, opener.call_count

    def test_not_found_is_an_answer_and_is_not_retried(self):
        self.assertEqual(self.fetch([http_error(404)]), ((404, b""), 1))

    def test_server_error_is_retried_until_it_succeeds(self):
        self.assertEqual(self.fetch([http_error(503), TimeoutError(), Response()]), ((200, b"ok"), 3))

    def test_rate_limit_is_retried(self):
        self.assertEqual(self.fetch([http_error(429), Response()]), ((200, b"ok"), 2))

    def test_persistent_failure_is_unavailable(self):
        outcomes = [urllib.error.URLError("reset")] * verify_sources.ATTEMPTS
        with mock.patch("urllib.request.urlopen", side_effect=outcomes):
            with self.assertRaises(verify_sources.Unavailable):
                verify_sources.fetch("https://example.test", sleep=lambda _: None)


class CachyosTests(unittest.TestCase):
    LISTING = (b'<a href="sunshine-2026.1127.15710-1-x86_64.pkg.tar.zst">x</a>'
               b'<a href="sunshine-bin-1-1-any.pkg.tar.zst">y</a>')

    def exists(self, name):
        return verify_sources.cachyos_exists(name, fetch=lambda _: (200, self.LISTING))

    def test_finds_a_package_file_by_exact_name(self):
        self.assertTrue(self.exists("sunshine"))

    def test_a_longer_name_with_the_same_prefix_does_not_match(self):
        self.assertFalse(self.exists("sun"))
        self.assertFalse(self.exists("sunshine-git"))


class VerifyTests(unittest.TestCase):
    def apps(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = pathlib.Path(directory.name)
        (root / "demo").mkdir()
        (root / "demo" / "app.toml").write_text(
            'id = "demo"\n[[sources]]\nkind = "pacman"\npackage = "gone"\n'
            '[[sources]]\nkind = "snap"\npackage = "flaky"\n'
            '[[sources]]\nkind = "flatpak"\npackage = "fine"\n'
        )
        return root

    def test_missing_and_unreachable_are_reported_separately(self):
        def unreachable(_):
            raise verify_sources.Unavailable("timed out")

        checks = {"pacman": lambda _: False, "snap": unreachable, "flatpak": lambda _: True}
        missing, unchecked = verify_sources.verify(checks, self.apps())
        self.assertEqual(missing, ["demo: pacman package gone not found"])
        self.assertEqual(len(unchecked), 1)
        self.assertIn("snap package flaky could not be checked", unchecked[0])

    def test_malformed_registry_reply_is_unchecked_not_a_crash(self):
        def bad_json(_):
            raise ValueError("bad json")

        checks = {"pacman": bad_json, "snap": lambda _: True, "flatpak": lambda _: True}
        missing, unchecked = verify_sources.verify(checks, self.apps())
        self.assertEqual((missing, len(unchecked)), ([], 1))


if __name__ == "__main__":
    unittest.main()
