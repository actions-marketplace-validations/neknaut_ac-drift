"""Measure ac-drift on changes that real projects made between two releases:

    python benchmark/releases.py [--cache DIR] [--min-confidence low]

It downloads the source releases from PyPI (about 80 MB) and only reads them: nothing in them
is run. Each criterion is written from the release notes. The truth is the tests of the old
release that asserted the old behaviour and that the new release changed or removed, picked by
hand from the diff of the two test folders. ac-drift reads the old release's tests/ folder.

Not part of the test suite: it needs the network, and Python 3.10.12, 3.11.4 or newer to
unpack archives safely.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import tarfile
import tempfile
import time
import urllib.request
from typing import List, NamedTuple, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ac_drift import analyze  # noqa: E402


class Case(NamedTuple):
    name: str
    package: str
    old_release: str
    new_release: str
    old: str
    new: str
    stale: List[Tuple[str, int]]  # (file under tests/, line) in the old release


CASES = [
    Case("Django 5.2: PBKDF2 iterations", "django", "5.1.15", "5.2",
         "The PBKDF2 password hasher uses 870,000 iterations by default.",
         "The PBKDF2 password hasher uses 1,000,000 iterations by default.",
         [("auth_tests/test_hashers.py", 82), ("auth_tests/test_hashers.py", 274),
          ("auth_tests/test_hashers.py", 284)]),
    Case("Django 3.0: X_FRAME_OPTIONS default", "django", "2.2.28", "3.0",
         'The X_FRAME_OPTIONS setting defaults to "SAMEORIGIN".',
         'The X_FRAME_OPTIONS setting defaults to "DENY".',
         [("middleware/tests.py", 621), ("project_template/test_settings.py", 23)]),
    Case("Django 6.0: URLField default scheme", "django", "5.2.9", "6.0",
         'A forms URLField assumes the "http" scheme for a URL that has none.',
         'A forms URLField assumes the "https" scheme for a URL that has none.',
         [("forms_tests/field_tests/test_urlfield.py", 147), ("forms_tests/field_tests/test_urlfield.py", 159),
          ("forms_tests/tests/test_error_messages.py", 165)]),
    Case("Click 8.2: exit code of no_args_is_help", "click", "8.1.8", "8.2.0",
         "When help is shown because no_args_is_help is enabled, the command exits with code 0.",
         "When help is shown because no_args_is_help is enabled, the command exits with code 2.",
         [("test_commands.py", 98)]),
    Case("Werkzeug 2.3: PBKDF2 iterations", "werkzeug", "2.2.3", "2.3.0",
         "A password hash uses 260,000 PBKDF2 iterations by default.",
         "A password hash uses 600,000 PBKDF2 iterations by default.",
         [("test_security.py", 11)]),
    Case("Werkzeug 2.1: relative Location header", "werkzeug", "2.0.3", "2.1.0",
         "The Location header of a redirect response is made an absolute URL, with the scheme and domain.",
         "The Location header of a redirect response remains a relative URL, without the scheme and domain.",
         [("middleware/test_proxy_fix.py", 12), ("test_test.py", 539), ("test_utils.py", 239)]),
    Case("Django 3.0: PBKDF2 iterations", "django", "2.2.28", "3.0",
         "The PBKDF2 password hasher uses 150,000 iterations by default.",
         "The PBKDF2 password hasher uses 180,000 iterations by default.",
         [("auth_tests/test_hashers.py", 53), ("auth_tests/test_hashers.py", 285),
          ("auth_tests/test_hashers.py", 291)]),
    Case("Werkzeug 3.0: default password hash", "werkzeug", "2.3.8", "3.0.0",
         'generate_password_hash uses the "pbkdf2" method by default.',
         'generate_password_hash uses the "scrypt" method by default.',
         [("test_security.py", 12)]),
    Case("Django 5.0: logout needs POST", "django", "4.2.16", "5.0",
         "A GET request to LogoutView logs the user out and returns status 200.",
         "A GET request to LogoutView is refused with status 405.",
         [("auth_tests/test_views.py", 1023), ("auth_tests/test_views.py", 1190)]),
    Case("Werkzeug 0.15: routing redirect code", "werkzeug", "0.14.1", "0.15.0",
         "A RequestRedirect from the URL map has status code 301.",
         "A RequestRedirect from the URL map has status code 308.",
         [("test_routing.py", 250)]),
    Case("FastAPI 0.122: 401 without credentials", "fastapi", "0.121.3", "0.122.0",
         "When a request has no credentials, the security scheme rejects it with status code 403.",
         "When a request has no credentials, the security scheme rejects it with status code 401.",
         [(f"test_security_{name}.py", line) for name, line in [
             ("api_key_cookie", 32), ("api_key_cookie_description", 32), ("api_key_header", 34),
             ("api_key_header_description", 34), ("api_key_query", 34), ("api_key_query_description", 34),
             ("http_base", 24), ("http_base_description", 24), ("http_bearer", 24), ("http_bearer", 30),
             ("http_bearer_description", 24), ("http_bearer_description", 30), ("http_digest", 24),
             ("http_digest", 30), ("http_digest_description", 24), ("http_digest_description", 30),
             ("oauth2", 57), ("openid_connect", 40), ("openid_connect_description", 42)]]
         + [("test_top_level_security_scheme_in_openapi.py", 28)]),
]


def tests_folder(cache: str, package: str, release: str) -> str:
    """The tests/ folder of a source release, downloaded and unpacked once."""
    folder = os.path.join(cache, f"{package}-{release}")
    if not os.path.isdir(folder):
        if not hasattr(tarfile, "data_filter"):
            raise SystemExit("this Python cannot unpack archives safely: use 3.10.12, 3.11.4 or newer")
        with urllib.request.urlopen(f"https://pypi.org/pypi/{package}/{release}/json", timeout=60) as reply:
            url = next(u["url"] for u in json.load(reply)["urls"] if u["packagetype"] == "sdist")
        with urllib.request.urlopen(url, timeout=300) as reply:
            archive = io.BytesIO(reply.read())
        partial = folder + ".partial"
        with tarfile.open(fileobj=archive, mode="r:gz") as tar:
            tar.extractall(partial, filter="data")
        os.rename(partial, folder)
    (top,) = os.listdir(folder)
    return os.path.join(folder, top, "tests")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "ac-drift-releases"),
                        help="where the releases are kept between runs (default: %(default)s)")
    parser.add_argument("--min-confidence", choices=["low", "medium", "high"], default="medium")
    args = parser.parse_args()
    os.makedirs(args.cache, exist_ok=True)

    totals = [0, 0, 0, 0, 0]  # found, stale, found in full, other in full, other listed briefly
    for case in CASES:
        root = tests_folder(args.cache, case.package, case.old_release)
        start = time.time()
        result = analyze(f"- {case.old}", f"- {case.new}", root, min_confidence=args.min_confidence)
        reported = {(f.path, f.line): f.tied for f in result.findings()}
        stale = [reported[t] for t in case.stale if t in reported]
        other = [tied for t, tied in reported.items() if t not in case.stale]
        counts = (len(stale), len(case.stale), sum(stale), sum(other), len(other) - sum(other))
        totals = [a + b for a, b in zip(totals, counts)]
        print(f"{case.name:40} {counts[0]:2}/{counts[1]:<2} stale ({counts[2]:2} in full), other: {counts[3]:3} in full,"
              f" {counts[4]:3} listed  ({result.tests} tests, {time.time() - start:.0f} s)")
    print("total: {0}/{1} stale tests found ({2} in full), other reports: {3} in full, {4} listed".format(*totals))


if __name__ == "__main__":
    main()
