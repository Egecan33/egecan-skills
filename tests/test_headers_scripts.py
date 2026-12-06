"""Tests for the http-security-headers script.

Every check id has a failing control (the id is reported) and a passing
control (it is not). Parsing edge cases, the no-echo rule for secret-looking
values and the CLI exit codes are covered, and every sample command shown in
the SKILL.md is run and compared with the exit code written next to it.
"""

import ast
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "http-security-headers"
SCRIPT = SKILL / "scripts" / "headers_lint.py"
BAD_SAMPLE = SKILL / "assets" / "headers.bad.txt"
GOOD_SAMPLE = SKILL / "assets" / "headers.good.txt"


def load():
    # Keep the skill folder free of __pycache__: it is copied as it is.
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("web_headers_lint", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


headers_lint = load()

STRICT_CSP = "default-src 'self'; script-src 'self' 'nonce-PLACEHOLDER'; object-src 'none'; base-uri 'none'; " \
             "frame-ancestors 'none'"
BASE = [
    ("Content-Type", "text/html; charset=utf-8"),
    ("Server", "webserver"),
    ("Strict-Transport-Security", "max-age=63072000; includeSubDomains"),
    ("Content-Security-Policy", STRICT_CSP),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("Permissions-Policy", "geolocation=(), camera=(), microphone=()"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Cache-Control", "no-store"),
    ("Set-Cookie", "__Host-session=placeholder; Path=/; Secure; HttpOnly; SameSite=Lax"),
]
API = [
    ("Content-Type", "application/json"),
    ("Strict-Transport-Security", "max-age=63072000; includeSubDomains"),
    ("X-Content-Type-Options", "nosniff"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
]
HOP = "HTTP/1.1 301 Moved Permanently\nLocation: https://app.example.test/\n{extra}Content-Length: 0\n\n"


def page(changes=None, base=BASE, status="HTTP/2 200"):
    """Build one response. `changes` maps a header name to a new value, a list of values, or None to drop it;
    names that are not in the base are appended."""
    changes = dict(changes or {})
    lines = [status]
    for name, value in base:
        replacement = changes.pop(name, value)
        if replacement is None:
            continue
        for item in replacement if isinstance(replacement, list) else [replacement]:
            lines.append(f"{name}: {item}")
    for name, replacement in changes.items():
        for item in replacement if isinstance(replacement, list) else [replacement]:
            lines.append(f"{name}: {item}")
    return "\n".join(lines) + "\n\n"


def csp(value):
    return page({"Content-Security-Policy": value})


def cookie(value):
    return page({"Set-Cookie": value})


def findings(case):
    """A control is a capture, or (capture, keyword arguments for lint)."""
    text, options = case if isinstance(case, tuple) else (case, {})
    return headers_lint.lint(text, **options)[0]


def ids(case):
    return {item["id"] for item in findings(case)}


def by_id(case, check):
    return [item for item in findings(case) if item["id"] == check]


def run_cli(*args, stdin=None, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=cwd,
                          capture_output=True, text=True, timeout=60)


GOOD = page()
HTTP_START = {"url": "http://app.example.test/"}
CONTROLS = {
    "WEB-HDR-001": (page({"Strict-Transport-Security": None}), GOOD),
    "WEB-HDR-002": (page({"Strict-Transport-Security": "max-age=300; includeSubDomains"}), GOOD),
    "WEB-HDR-003": (page({"Strict-Transport-Security": "max-age=63072000"}), GOOD),
    "WEB-HDR-004": ((HOP.format(extra="Strict-Transport-Security: max-age=63072000\n") + GOOD, HTTP_START),
                    (HOP.format(extra="Strict-Transport-Security: max-age=63072000\n") + GOOD,
                     {"url": "https://app.example.test/"})),
    "WEB-HDR-005": (page({"Strict-Transport-Security": "max-age=63072000; preload"}),
                    page({"Strict-Transport-Security": "max-age=63072000; includeSubDomains; preload"})),
    "WEB-HDR-010": (page({"Content-Security-Policy": None}), GOOD),
    "WEB-HDR-011": (page({"Content-Security-Policy": None, "Content-Security-Policy-Report-Only": STRICT_CSP}),
                    page({"Content-Security-Policy-Report-Only": "script-src 'none'"})),
    "WEB-HDR-012": (csp("script-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'"),
                    csp("script-src 'self' 'unsafe-inline' 'nonce-PLACEHOLDER'; object-src 'none'; base-uri 'none'")),
    "WEB-HDR-013": (csp("object-src 'none'; base-uri 'none'; frame-ancestors 'none'"), GOOD),
    "WEB-HDR-014": (csp("script-src 'self' 'unsafe-eval'"), GOOD),
    "WEB-HDR-015": (csp("script-src 'self' https:"), csp("script-src 'nonce-PLACEHOLDER' 'strict-dynamic' https:")),
    "WEB-HDR-016": (csp("script-src 'self'; base-uri 'none'; frame-ancestors 'none'"), GOOD),
    "WEB-HDR-017": (csp("default-src 'self'; frame-ancestors 'none'"), GOOD),
    "WEB-HDR-018": (csp("default-src 'none'; base-uri 'none'"),
                    page({"Content-Security-Policy": "default-src 'none'; base-uri 'none'", "X-Frame-Options": "DENY"})),
    "WEB-HDR-020": (page({"X-Content-Type-Options": None}), GOOD),
    "WEB-HDR-021": (page({"Referrer-Policy": None}), GOOD),
    "WEB-HDR-022": (page({"Referrer-Policy": "unsafe-url"}), page({"Referrer-Policy": "unsafe-url, strict-origin"})),
    "WEB-HDR-030": (cookie("session=placeholder; Path=/; HttpOnly; SameSite=Lax"), GOOD),
    "WEB-HDR-031": (cookie("session=placeholder; Path=/; Secure; SameSite=Lax"),
                    cookie("XSRF-TOKEN=placeholder; Path=/; Secure; SameSite=Lax")),
    "WEB-HDR-032": (cookie("theme=dark; Path=/; Secure"), GOOD),
    "WEB-HDR-033": (cookie("embed=placeholder; Path=/; SameSite=None"),
                    cookie("embed=placeholder; Path=/; SameSite=None; Secure")),
    "WEB-HDR-034": (cookie("__Host-id=placeholder; Path=/; Secure; Domain=example.test; SameSite=Lax"), GOOD),
    "WEB-HDR-040": (page({"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Credentials": "true"}),
                    page({"Access-Control-Allow-Origin": "*"})),
    "WEB-HDR-041": (page({"Access-Control-Allow-Origin": "null"}),
                    page({"Access-Control-Allow-Origin": "https://app.example.test",
                          "Access-Control-Allow-Credentials": "true", "Vary": "Origin"})),
    "WEB-HDR-050": (page({"Server": "nginx/1.24.0"}), GOOD),
    "WEB-HDR-051": (page({"X-Powered-By": "Express"}), GOOD),
    "WEB-HDR-052": (page({"X-XSS-Protection": "1; mode=block"}), page({"X-XSS-Protection": "0"})),
    "WEB-HDR-060": (page({"Cache-Control": None}), GOOD),
    "WEB-HDR-070": (page({"Permissions-Policy": None}), GOOD),
    "WEB-HDR-071": (page({"Cross-Origin-Opener-Policy": None}), GOOD),
    "WEB-HDR-072": (page({"Cross-Origin-Resource-Policy": None}, base=API), page(base=API)),
}


class CheckControlTests(unittest.TestCase):
    def test_controls_for_every_check(self):
        documented = set(re.findall(r"WEB-HDR-\d{3}", headers_lint.__doc__))
        self.assertEqual(set(CONTROLS), documented, "every documented check id needs a control pair")
        for check, (bad, good) in sorted(CONTROLS.items()):
            with self.subTest(check=check, control="failing"):
                self.assertIn(check, ids(bad))
            with self.subTest(check=check, control="passing"):
                self.assertNotIn(check, ids(good))

    def test_good_captures_are_clean(self):
        self.assertEqual(findings(GOOD), [])
        self.assertEqual(findings(page(base=API)), [])
        self.assertEqual(findings(GOOD_SAMPLE.read_text(encoding="utf-8")), [])

    def test_finding_shape(self):
        for item in findings(BAD_SAMPLE.read_text(encoding="utf-8")):
            self.assertEqual(list(item), ["id", "severity", "where", "message", "fix"])
            self.assertIn(item["severity"], headers_lint.SEVERITIES)
            self.assertTrue(re.fullmatch(r"line \d+|[A-Za-z-]+", item["where"]), item["where"])

    def test_bad_sample_shows_what_the_docs_claim(self):
        report = json.loads(run_cli(str(BAD_SAMPLE), "--url", "http://shop.example.test/").stdout)
        not_in_sample = {"WEB-HDR-001", "WEB-HDR-010", "WEB-HDR-011", "WEB-HDR-013", "WEB-HDR-021",
                         "WEB-HDR-040", "WEB-HDR-072"}  # each excludes a check the sample does show
        found = {item["id"] for item in report["findings"]}
        self.assertFalse(found & not_in_sample)
        self.assertEqual(found | not_in_sample, set(CONTROLS))
        self.assertEqual(report["responses"], 2)
        self.assertEqual(report["judged"], {"response": 2, "status": 200, "scheme": "https", "type": "html"})
        self.assertEqual(report["summary"]["by_severity"]["high"], 2)

    # Severity and scope.

    def test_hsts_severity_levels(self):
        def hsts(value):
            return by_id(page({"Strict-Transport-Security": value}), "WEB-HDR-002")
        self.assertEqual(hsts("max-age=300")[0]["severity"], "low")
        self.assertEqual(hsts("max-age=0")[0]["severity"], "medium")
        self.assertEqual(hsts("includeSubDomains")[0]["severity"], "medium")
        self.assertEqual(hsts("max-age=abc; includeSubDomains")[0]["severity"], "medium")
        self.assertEqual(hsts('MAX-AGE="63072000";INCLUDESUBDOMAINS;preload'), [])
        self.assertEqual(hsts("max-age=31536000; includeSubDomains"), [])

    def test_only_the_first_hsts_header_counts(self):
        both = page({"Strict-Transport-Security": ["max-age=63072000; includeSubDomains", "max-age=0"]})
        self.assertEqual(findings(both), [])

    def test_final_response_over_http_is_reported_once(self):
        capture = "HTTP/1.1 302 Found\nLocation: /login\n\n" + GOOD
        found = findings((capture, HTTP_START))
        self.assertEqual({item["id"] for item in found}, {"WEB-HDR-001", "WEB-HDR-004"})
        self.assertIn("http://", by_id((capture, HTTP_START), "WEB-HDR-001")[0]["message"])

    def test_cookie_severity_follows_the_name(self):
        self.assertEqual(by_id(cookie("session=x; HttpOnly; SameSite=Lax"), "WEB-HDR-030")[0]["severity"], "high")
        self.assertEqual(by_id(cookie("theme=dark; SameSite=Lax"), "WEB-HDR-030")[0]["severity"], "low")
        self.assertEqual(by_id(page({"Access-Control-Allow-Origin": "null"}), "WEB-HDR-041")[0]["severity"], "medium")
        with_credentials = page({"Access-Control-Allow-Origin": "null", "Access-Control-Allow-Credentials": "true"})
        self.assertEqual(by_id(with_credentials, "WEB-HDR-041")[0]["severity"], "high")

    def test_cache_severity(self):
        session = {"Set-Cookie": "__Host-session=placeholder; Path=/; Secure; HttpOnly; SameSite=Lax"}
        self.assertEqual(by_id(page({**session, "Cache-Control": "private, no-cache"}), "WEB-HDR-060")[0]["severity"], "low")
        self.assertEqual(by_id(page({**session, "Cache-Control": "max-age=3600"}), "WEB-HDR-060")[0]["severity"], "medium")
        self.assertEqual(by_id(page({**session, "Cache-Control": "public"}), "WEB-HDR-060")[0]["severity"], "medium")
        no_session = page({"Set-Cookie": "theme=dark; Secure; SameSite=Lax", "Cache-Control": "public, max-age=600"})
        self.assertEqual(by_id(no_session, "WEB-HDR-060"), [])

    def test_api_responses_skip_document_checks(self):
        bare_api = "HTTP/1.1 200 OK\nContent-Type: application/json\n\n"
        self.assertEqual(ids(bare_api), {"WEB-HDR-001", "WEB-HDR-020", "WEB-HDR-072"})
        self.assertEqual(ids((bare_api, {"kind": "html"})) & {"WEB-HDR-010", "WEB-HDR-018", "WEB-HDR-070"},
                         {"WEB-HDR-010", "WEB-HDR-018", "WEB-HDR-070"})
        self.assertEqual(ids((GOOD, {"kind": "api"})), {"WEB-HDR-072"})

    def test_bodyless_final_responses_are_not_judged_as_documents(self):
        hsts = "Strict-Transport-Security: max-age=63072000; includeSubDomains\nX-Content-Type-Options: nosniff\n" \
               "Cross-Origin-Resource-Policy: same-site\n\n"
        for status_line in ("HTTP/1.1 204 No Content\n", "HTTP/1.1 301 Moved\nContent-Type: text/html\n",
                            "HTTP/1.1 200 OK\nContent-Length: 0\n"):
            with self.subTest(status=status_line):
                found, info = headers_lint.lint(status_line + hsts)
                self.assertEqual(found, [])
                self.assertEqual(info["judged"]["type"], "api")
                self.assertTrue(info["notes"])
        _, info = headers_lint.lint("HTTP/1.1 200 OK\nServer: webserver\n\n")
        self.assertEqual(info["judged"]["type"], "html")

    # CSP parsing.

    def test_csp_keywords_and_directive_names_are_case_insensitive(self):
        loud = csp("SCRIPT-SRC 'UNSAFE-INLINE' 'Unsafe-Eval' HTTPS:; Object-Src 'NONE'; BASE-URI 'none'; "
                   "Frame-Ancestors 'none'")
        self.assertEqual(ids(loud), {"WEB-HDR-012", "WEB-HDR-014", "WEB-HDR-015"})

    def test_default_src_fallback(self):
        self.assertEqual(ids(csp("default-src 'self' 'unsafe-inline' 'unsafe-eval' *")),
                         {"WEB-HDR-012", "WEB-HDR-014", "WEB-HDR-015", "WEB-HDR-016", "WEB-HDR-017", "WEB-HDR-018"})
        overridden = csp("default-src * 'unsafe-inline'; script-src 'self'; object-src 'none'; base-uri 'self'; "
                         "frame-ancestors 'self'")
        self.assertEqual(findings(overridden), [])
        # default-src covers object-src, but never base-uri or frame-ancestors.
        self.assertEqual(ids(csp("default-src 'none'")), {"WEB-HDR-017", "WEB-HDR-018"})

    def test_script_src_elem_is_the_effective_directive_for_script_elements(self):
        elem = csp("default-src 'self'; script-src 'self'; script-src-elem 'self' 'unsafe-inline'; object-src 'none'; "
                   "base-uri 'none'; frame-ancestors 'none'")
        self.assertEqual(ids(elem), {"WEB-HDR-012"})

    def test_first_of_a_repeated_directive_wins(self):
        repeated = csp("script-src 'self'; script-src 'unsafe-inline' *; object-src 'none'; base-uri 'none'; "
                       "frame-ancestors 'none'")
        self.assertEqual(findings(repeated), [])

    def test_nonce_hash_and_strict_dynamic_cancel_unsafe_inline(self):
        tail = "; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        for sources in ("'unsafe-inline' 'nonce-PLACEHOLDER'", "'unsafe-inline' 'sha256-PLACEHOLDER='",
                        "'unsafe-inline' 'strict-dynamic' 'nonce-PLACEHOLDER' https: http:"):
            with self.subTest(sources=sources):
                self.assertEqual(findings(csp("script-src " + sources + tail)), [])
        # Without strict-dynamic the scheme source still applies next to a nonce.
        self.assertEqual(ids(csp("script-src 'nonce-PLACEHOLDER' https:" + tail)), {"WEB-HDR-015"})

    def test_several_csp_headers_intersect(self):
        weak = "script-src 'self' 'unsafe-inline' 'unsafe-eval' https:"
        two_headers = page({"Content-Security-Policy": [weak, STRICT_CSP]})
        one_line = csp(weak + ", " + STRICT_CSP)
        self.assertEqual(findings(two_headers), [])
        self.assertEqual(findings(one_line), [])
        both_weak = page({"Content-Security-Policy": [weak, weak + "; base-uri 'none'"]})
        self.assertEqual(ids(both_weak), {"WEB-HDR-012", "WEB-HDR-014", "WEB-HDR-015", "WEB-HDR-016", "WEB-HDR-018"})

    def test_report_only_never_counts_as_protection(self):
        only = page({"Content-Security-Policy": None, "Content-Security-Policy-Report-Only": STRICT_CSP})
        self.assertEqual(ids(only), {"WEB-HDR-011", "WEB-HDR-018"})
        self.assertEqual(ids(page({"Content-Security-Policy": ""})), {"WEB-HDR-010", "WEB-HDR-018"})

    def test_framing_controls(self):
        open_csp = "default-src 'self'; base-uri 'none'"
        for value in ("DENY", "sameorigin"):
            self.assertNotIn("WEB-HDR-018", ids(page({"Content-Security-Policy": open_csp, "X-Frame-Options": value})))
        ignored = page({"Content-Security-Policy": open_csp, "X-Frame-Options": "ALLOW-FROM https://partner.example.test"})
        self.assertIn("WEB-HDR-018", ids(ignored))
        self.assertIn("WEB-HDR-018", ids(csp(open_csp + "; frame-ancestors *")))
        self.assertNotIn("WEB-HDR-018", ids(csp(open_csp + "; frame-ancestors 'self' https://partner.example.test")))

    # Cookies.

    def test_cookie_attributes_are_case_insensitive(self):
        self.assertEqual(findings(cookie("__Host-session=abc==; PATH=/; SECURE; httponly; samesite=LAX")), [])

    def test_cookie_deletions_are_not_judged(self):
        deletions = ["session=; Max-Age=0; Path=/", "sid=deleted; expires=Thu, 01 Jan 1970 00:00:00 GMT",
                     "auth=x; Expires=Thu, 01-Jan-70 00:00:01 GMT; path=/", "token=; Max-Age=-1"]
        self.assertEqual(findings(page({"Set-Cookie": deletions})), [])

    def test_a_value_that_says_secure_is_not_the_attribute(self):
        self.assertIn("WEB-HDR-030", ids(cookie("mode=secure; Path=/; SameSite=Lax")))

    def test_session_name_heuristic(self):
        def http_only_flagged(name):
            return bool(by_id(cookie(f"{name}=placeholder; Secure; SameSite=Lax"), "WEB-HDR-031"))
        for name in ("PHPSESSID", "JSESSIONID", "connect.sid", "sid", "auth_token", "jwt", "remember_me",
                     "ASP.NET_SessionId"):
            with self.subTest(name=name):
                self.assertTrue(http_only_flagged(name))
        for name in ("csrftoken", "XSRF-TOKEN", "author_pref", "consideration", "assessment_step", "theme", "lang"):
            with self.subTest(name=name):
                self.assertFalse(http_only_flagged(name))

    def test_prefix_rules(self):
        def problems(value):
            return by_id(cookie(value), "WEB-HDR-034")
        self.assertTrue(problems("__Host-id=1; Secure; SameSite=Lax"))                    # Path missing
        self.assertTrue(problems("__Host-id=1; Secure; Path=/app; SameSite=Lax"))
        self.assertTrue(problems("__Secure-id=1; Path=/; SameSite=Lax"))
        self.assertTrue(problems("__Http-id=1; Secure; SameSite=Lax"))                    # HttpOnly missing
        self.assertTrue(problems("__Host-Http-id=1; Secure; HttpOnly; Path=/; Domain=example.test; SameSite=Lax"))
        self.assertFalse(problems("__Secure-id=1; Secure; Domain=example.test; SameSite=Lax"))
        self.assertFalse(problems("__Host-Http-id=1; Secure; HttpOnly; Path=/; SameSite=Lax"))
        # A missing Secure is reported once, by the more specific check.
        self.assertEqual(ids(cookie("__Secure-id=1; Path=/; SameSite=Lax")), {"WEB-HDR-034"})
        self.assertEqual(ids(cookie("embed=1; SameSite=None")), {"WEB-HDR-033"})

    def test_cookies_on_redirect_hops_are_checked_and_deduplicated(self):
        hop = "HTTP/1.1 302 Found\nLocation: /next\nSet-Cookie: session=placeholder; Path=/\n\n"
        found = findings(hop + hop + GOOD)
        self.assertEqual([item["id"] for item in found].count("WEB-HDR-030"), 1)
        self.assertEqual(by_id(hop + GOOD, "WEB-HDR-030")[0]["where"], "line 3")
        self.assertEqual(by_id(hop + GOOD, "WEB-HDR-060")[0]["where"], "line 3")

    # Other headers.

    def test_referrer_policy_uses_the_last_recognised_value(self):
        self.assertEqual(findings(page({"Referrer-Policy": "unsafe-url, no-referrer, future-value"})), [])
        self.assertIn("WEB-HDR-022", ids(page({"Referrer-Policy": ["no-referrer", "UNSAFE-URL"]})))
        self.assertIn("WEB-HDR-021", ids(page({"Referrer-Policy": "yes"})))
        self.assertIn("WEB-HDR-022", ids(page({"Referrer-Policy": "unsafe-url"}, base=API)))

    def test_server_header_without_a_version_passes(self):
        for value in ("cloudflare", "Apache", "gws", "nginx"):
            self.assertNotIn("WEB-HDR-050", ids(page({"Server": value})))
        for value in ("Apache/2.4.57 (Ubuntu)", "Jetty(9.4.51.v20230217)", "Microsoft-IIS/10.0"):
            self.assertIn("WEB-HDR-050", ids(page({"Server": value})))
        self.assertIn("WEB-HDR-051", ids(page({"X-AspNet-Version": "4.0.30319"})))

    def test_nosniff_value_handling(self):
        self.assertIn("WEB-HDR-020", ids(page({"X-Content-Type-Options": ""})))
        self.assertIn("WEB-HDR-020", ids(page({"X-Content-Type-Options": "sniff"})))
        self.assertNotIn("WEB-HDR-020", ids(page({"X-Content-Type-Options": ["NoSniff", "nosniff"]})))


class TrialRegressionTests(unittest.TestCase):
    """Found by running the script on captures from real sites."""

    ADOBE = "kndctr_8AD56F28618A50850A495FB6_AdobeOrg_identity"

    def test_analytics_identity_cookie_is_not_a_session(self):
        capture = cookie(f"{self.ADOBE}=placeholder; Path=/; Secure; SameSite=Lax")
        self.assertFalse(by_id(capture, "WEB-HDR-031"))
        self.assertFalse(by_id(page({"Set-Cookie": f"{self.ADOBE}=placeholder; Path=/; Secure; SameSite=Lax",
                                     "Cache-Control": None}), "WEB-HDR-060"))
        for name in ("identity", "user_identity", "visitor-identity"):
            with self.subTest(name=name):
                self.assertFalse(by_id(cookie(f"{name}=placeholder; Secure; SameSite=Lax"), "WEB-HDR-031"))

    def test_long_cookie_name_is_shown_whole(self):
        found = by_id(cookie(f"{self.ADOBE}=placeholder; Path=/"), "WEB-HDR-030")
        self.assertTrue(found)
        self.assertIn(self.ADOBE, found[0]["message"])
        long_session = "x" * 60 + "_session"
        found = by_id(cookie(f"{long_session}=placeholder; Secure; SameSite=Lax"), "WEB-HDR-031")
        self.assertTrue(found)
        self.assertIn(long_session, found[0]["message"])

    def test_single_response_without_url_notes_the_assumed_scheme(self):
        _, info = headers_lint.lint(GOOD)
        self.assertTrue(any("assumed" in note and "--url" in note for note in info["notes"]), info["notes"])
        _, info = headers_lint.lint(GOOD, url="https://app.example.test/")
        self.assertFalse(any("assumed" in note for note in info["notes"]), info["notes"])

    def test_error_or_challenge_status_is_noted(self):
        for status in ("HTTP/2 403", "HTTP/1.1 401 Unauthorized", "HTTP/1.1 405 Method Not Allowed",
                       "HTTP/2 429", "HTTP/1.1 503 Service Unavailable"):
            with self.subTest(status=status):
                _, info = headers_lint.lint(page(status=status))
                self.assertTrue(any("error or challenge" in note for note in info["notes"]), info["notes"])
        _, info = headers_lint.lint(GOOD)
        self.assertFalse(any("error or challenge" in note for note in info["notes"]), info["notes"])


class ParsingTests(unittest.TestCase):
    def test_crlf_bom_tabs_and_upper_case_names(self):
        self.assertEqual(findings(GOOD.replace("\n", "\r\n")), [])
        self.assertEqual(findings("﻿" + GOOD), [])
        self.assertEqual(findings(GOOD.replace(": ", ":\t")), [])
        shouted = "\n".join(line.split(":", 1)[0].upper() + ":" + line.split(":", 1)[1] if ":" in line else line
                            for line in GOOD.split("\n"))
        self.assertEqual(findings(shouted), [])

    def test_status_line_forms(self):
        for status in ("HTTP/1.0 200 OK", "HTTP/1.1 200 OK", "HTTP/1.1 200", "HTTP/2 200", "HTTP/3 200   "):
            with self.subTest(status=status):
                found, info = headers_lint.lint(page(status=status))
                self.assertEqual(found, [])
                self.assertEqual(info["judged"]["status"], 200)

    def test_redirect_chain_judges_the_final_response(self):
        weak_hop = "HTTP/1.1 301 Moved Permanently\nLocation: https://app.example.test/\nServer: nginx/1.24.0\n" \
                   "X-Powered-By: PHP/8.2.1\n\n"
        found, info = headers_lint.lint(weak_hop + GOOD)
        self.assertEqual(found, [])
        self.assertEqual((info["responses"], info["judged"]["response"]), (2, 2))
        self.assertTrue(any("--url" in note for note in info["notes"]))
        # Judged the other way round, the weak response is the final one.
        self.assertIn("WEB-HDR-050", ids(GOOD + weak_hop))

    def test_scheme_follows_location_headers(self):
        def scheme(first, url):
            return headers_lint.lint(first + GOOD, url=url)[1]["judged"]["scheme"]
        hop = "HTTP/1.1 301 Moved\nLocation: {}\n\n"
        self.assertEqual(scheme(hop.format("https://app.example.test/"), "http://app.example.test/"), "https")
        self.assertEqual(scheme(hop.format("/login"), "http://app.example.test/"), "http")
        self.assertEqual(scheme(hop.format("//www.example.test/"), "http://app.example.test/"), "http")
        self.assertEqual(scheme(hop.format("http://legacy.example.test/"), "https://app.example.test/"), "http")
        self.assertEqual(scheme(hop.format("/login"), None), "https")
        # A Location on a non-redirect status does not change the scheme.
        created = "HTTP/1.1 201 Created\nLocation: http://legacy.example.test/item\n\n"
        self.assertEqual(scheme(created, "https://app.example.test/"), "https")

    def test_hsts_on_the_http_hop_is_ignored_not_credited(self):
        capture = HOP.format(extra="Strict-Transport-Security: max-age=63072000; includeSubDomains\n") \
            + page({"Strict-Transport-Security": None})
        self.assertEqual(ids((capture, HTTP_START)), {"WEB-HDR-001", "WEB-HDR-004"})

    def test_informational_and_proxy_responses(self):
        found, info = headers_lint.lint("HTTP/1.1 100 Continue\n\nHTTP/1.1 103 Early Hints\nLink: </a.css>\n\n" + GOOD)
        self.assertEqual((found, info["responses"]), ([], 1))
        found, info = headers_lint.lint("HTTP/1.1 200 Connection established\n\n" + GOOD)
        self.assertEqual((found, info["judged"]["response"]), ([], 2))

    def test_folded_headers_are_joined(self):
        folded = page({"Set-Cookie": "__Host-session=placeholder; Path=/;\n\tSecure; HttpOnly;\n   SameSite=Strict",
                       "Content-Security-Policy": "default-src 'self';\n  object-src 'none'; base-uri 'none';\n"
                                                  "\tframe-ancestors 'none'"})
        self.assertEqual(findings(folded), [])
        sample = BAD_SAMPLE.read_text(encoding="utf-8")
        self.assertIn("\n  http://cdn.example.test", sample, "the bad sample is meant to contain a folded line")
        self.assertIn("an http:// host", by_id(sample, "WEB-HDR-015")[0]["message"])

    def test_body_after_the_headers_is_skipped(self):
        body = "<html>\nSet-Cookie: session=placeholder\nServer: nginx/1.2.3\nprose with HTTP/1.1 200 OK inside\n</html>\n"
        self.assertEqual(findings(GOOD + body), [])

    def test_curl_verbose_output(self):
        verbose = "* Connected to app.example.test\n> GET / HTTP/2\n> Host: app.example.test\n>\n" \
            + "\n".join("< " + line for line in GOOD.strip().split("\n")) + "\n<\n<html>body</html>\n"
        self.assertEqual(findings(verbose), [])
        weak = verbose.replace("< Server: webserver", "< Server: nginx/1.24.0")
        self.assertEqual(ids(weak), {"WEB-HDR-050"})

    def test_headers_without_a_status_line(self):
        bare = "\n".join(GOOD.strip().split("\n")[1:]) + "\n"
        found, info = headers_lint.lint(bare)
        self.assertEqual(found, [])
        self.assertIsNone(info["judged"]["status"])
        pseudo = ":status: 200\n" + bare
        self.assertEqual(headers_lint.lint(pseudo)[1]["judged"]["status"], 200)

    def test_malformed_lines_inside_a_block_are_noted(self):
        found, info = headers_lint.lint(GOOD.replace("Server: webserver", "Server: webserver\nthis is not a header"))
        self.assertEqual(found, [])
        self.assertTrue(any("skipped" in note for note in info["notes"]))

    def test_unusable_input_raises(self):
        unusable = {
            "empty": "",
            "whitespace": " \r\n\r\n\t\n",
            "json": '{"server": "nginx", "date": 1}\n',
            "html": "<!DOCTYPE html>\n<html><head><title>x</title></head></html>\n",
            "yaml": "apiVersion: v1\nkind: Pod\nmetadata:\n  name: x\n",
            "request": "GET / HTTP/1.1\nHost: app.example.test\nAccept: */*\n\n",
            "binary": "\x00\x01\x02��PK\x03\x04",
            "status only": "HTTP/1.1 200 OK\n\n",
            "prose": "Note: remember to check the headers\nTodo: later\n",
            "only 1xx": "HTTP/1.1 100 Continue\nX-Trace: 1\n\n",
        }
        for label, text in unusable.items():
            with self.subTest(input=label):
                with self.assertRaises(headers_lint.InputError):
                    headers_lint.lint(text)

    def test_large_input_does_not_crash(self):
        padding = "".join(f"X-Pad-{number}: {'a' * 200}\n" for number in range(3000))
        self.assertEqual(findings(GOOD.rstrip("\n") + "\n" + padding + "\n"), [])


class NoEchoTests(unittest.TestCase):
    SECRETS = ["SECRETCODE123", "SECRETVALUE456", "SECRETVALUE789", "SECRETTOKEN000", "SECRETNONCE111",
               "SECRETHOST222", "SECRETBUILD333", "SECRETQUERY444"]
    CAPTURE = (
        "HTTP/1.1 302 Found\n"
        "Location: https://app.example.test/callback?code=SECRETCODE123\n"
        "Set-Cookie: session=SECRETVALUE456; Path=/\n"
        "Set-Cookie: SECRETVALUE789\n"
        "X-Auth-Token: SECRETTOKEN000\n"
        "\n"
        "HTTP/1.1 200 OK\n"
        "Content-Type: text/html\n"
        "Content-Security-Policy: script-src 'nonce-SECRETNONCE111' 'unsafe-eval' http://SECRETHOST222.example.test\n"
        "Server: nginx/1.2.3-SECRETBUILD333\n"
        "X-Powered-By: SECRETBUILD333\n"
        "Set-Cookie: id=SECRETVALUE456; Domain=SECRETHOST222.example.test\n"
        "\n"
    )

    def test_secret_looking_values_never_reach_the_output(self):
        result = run_cli("-", "--url", "https://app.example.test/?key=SECRETQUERY444", stdin=self.CAPTURE)
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads(result.stdout)
        self.assertGreater(report["summary"]["findings"], 8)
        for secret in self.SECRETS:
            with self.subTest(secret=secret):
                self.assertNotIn(secret, result.stdout)
                self.assertNotIn(secret, result.stderr)

    def test_cookie_names_are_sanitised(self):
        found = by_id(cookie('se ss"<i>=placeholder; Path=/'), "WEB-HDR-030")
        self.assertIn("cookie se?ss??i? ", found[0]["message"])
        nameless = findings(cookie("SECRETVALUE789; Path=/"))
        self.assertTrue(nameless)
        self.assertTrue(all("SECRETVALUE789" not in json.dumps(item) for item in nameless))
        self.assertIn("(unnamed)", nameless[0]["message"])


class CliTests(unittest.TestCase):
    def test_help_works(self):
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0)
        for option in ("--fail-on", "--type", "--url"):
            self.assertIn(option, result.stdout)

    def test_exit_codes(self):
        self.assertEqual(run_cli(str(GOOD_SAMPLE)).returncode, 0)
        self.assertEqual(run_cli(str(BAD_SAMPLE)).returncode, 1)
        self.assertEqual(run_cli(str(BAD_SAMPLE), "--fail-on", "none").returncode, 0)
        medium_only = page({"X-Content-Type-Options": None})
        self.assertEqual(run_cli("-", stdin=medium_only).returncode, 0)
        self.assertEqual(run_cli("-", "--fail-on", "medium", stdin=medium_only).returncode, 1)
        info_only = page({"Permissions-Policy": None})
        self.assertEqual(run_cli("-", "--fail-on", "low", stdin=info_only).returncode, 0)
        self.assertEqual(run_cli("-", "--fail-on", "info", stdin=info_only).returncode, 1)

    def test_unusable_input_exits_2_with_a_json_error(self):
        cases = [(("-",), ""), (("-",), "<!DOCTYPE html>\n<html></html>\n"), (("-",), '{"a": 1}\n'),
                 ((str(SKILL / "assets" / "no-such-file.txt"),), None), (("-", "--url", "ftp://app.example.test/"), GOOD)]
        for args, stdin in cases:
            with self.subTest(args=args[-1], stdin=(stdin or "")[:12]):
                result = run_cli(*args, stdin=stdin)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("error", json.loads(result.stdout))
                self.assertNotIn("Traceback", result.stderr)

    def test_undecodable_bytes_on_stdin_do_not_crash(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "-"], input=b"\xff\xfe\x00\x01binary\x00",
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_type_and_url_options(self):
        api = json.loads(run_cli(str(GOOD_SAMPLE), "--type", "api").stdout)
        self.assertEqual(api["judged"]["type"], "api")
        self.assertEqual([item["id"] for item in api["findings"]], ["WEB-HDR-072"])
        http = json.loads(run_cli(str(GOOD_SAMPLE), "--url", "http://app.example.test/").stdout)
        self.assertEqual(http["judged"]["scheme"], "http")
        self.assertEqual({item["id"] for item in http["findings"]}, {"WEB-HDR-001", "WEB-HDR-004"})

    def test_output_is_deterministic_indented_json(self):
        first = run_cli(str(BAD_SAMPLE)).stdout
        second = run_cli(str(BAD_SAMPLE)).stdout
        self.assertEqual(first, second)
        self.assertTrue(first.startswith('{\n  "tool": "headers_lint"'))

    def test_skill_md_sample_commands_run_with_documented_exit_codes(self):
        pattern = re.compile(r"^(python3 scripts/\S+\.py[^#\n]*?)\s+# exit (\d)\s*$", re.MULTILINE)
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        commands = pattern.findall(text)
        self.assertTrue(commands, "SKILL.md documents no sample command")
        undocumented = [line for line in text.splitlines()
                        if line.startswith("python3 scripts/") and not pattern.match(line)]
        self.assertEqual(undocumented, [], "a sample command has no documented exit code")
        self.assertEqual({expected for _, expected in commands}, {"0", "1"})
        for command, expected in commands:
            with self.subTest(command=command):
                arguments = shlex.split(command)[1:]
                result = subprocess.run([sys.executable, *arguments], cwd=SKILL, capture_output=True, text=True,
                                        timeout=60)
                self.assertEqual(result.returncode, int(expected), result.stderr)
                self.assertEqual(json.loads(result.stdout)["summary"]["failed"], expected == "1")


class ScriptContractTests(unittest.TestCase):
    def banned_from_authoring(self):
        text = (ROOT / "docs" / "AUTHORING.md").read_text(encoding="utf-8")
        line = next(item for item in text.splitlines() if "These imports are rejected" in item)
        imports_part, calls_part = line.split("So are", 1)
        imports = set(re.findall(r"`([a-z_.]+)`", imports_part.split("rejected:", 1)[1]))
        calls = set(re.findall(r"`([a-z_.]+)`", calls_part))
        return imports, calls

    def test_authoring_list_is_read_correctly(self):
        imports, calls = self.banned_from_authoring()
        self.assertTrue({"subprocess", "socket", "urllib.request", "http.client", "tempfile"} <= imports)
        self.assertEqual(calls, {"os.system", "os.popen", "os.remove", "eval", "exec"})

    def test_no_banned_imports_or_calls(self):
        imports, calls = self.banned_from_authoring()
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        self.assertTrue(ast.get_docstring(tree))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported |= {node.module or ""} | {f"{node.module}.{alias.name}" for alias in node.names}
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, calls)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                self.assertNotIn(f"{node.value.id}.{node.attr}", calls)
        self.assertFalse(imported & imports)
        self.assertFalse({name.split(".")[0] for name in imported} & {name.split(".")[0] for name in imports})
        # Stricter than the contract asks: this script needs nothing beyond these.
        self.assertEqual(imported, {"argparse", "json", "re", "sys"})

    def test_script_opens_files_read_only_and_never_writes(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\bopen\(([^)]*)\)", source), ['path, "r", encoding="utf-8", errors="replace"'])
        for call in (".write(", "write_text", "write_bytes", "os.", "socket", "urlopen"):
            self.assertNotIn(call, source)

    def test_samples_are_synthetic(self):
        for sample in (BAD_SAMPLE, GOOD_SAMPLE):
            text = sample.read_text(encoding="utf-8")
            hosts = set(re.findall(r"[a-z0-9.-]+\.[a-z]{2,}(?=[/;\s])", re.sub(r"\d+\.\d+\.\d+", "", text)))
            self.assertTrue(all(host.endswith("example.test") for host in hosts), hosts)
            self.assertNotIn("@", text)


if __name__ == "__main__":
    unittest.main()
