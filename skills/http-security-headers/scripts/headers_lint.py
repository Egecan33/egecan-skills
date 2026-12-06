#!/usr/bin/env python3
"""Lint saved HTTP response headers for browser security headers and cookie flags.

Input is a capture such as `curl -sI`, `curl -sD -` or `curl -sIL` output.
The script reads that text only; it never makes a request.

Checks
  WEB-HDR-001  no Strict-Transport-Security on the final response
  WEB-HDR-002  HSTS max-age missing, invalid, zero or under one year
  WEB-HDR-003  HSTS without includeSubDomains (info)
  WEB-HDR-004  HSTS sent on an http:// hop, where browsers ignore it (info)
  WEB-HDR-005  HSTS preload directive without the preload requirements
  WEB-HDR-010  no Content-Security-Policy on an HTML response
  WEB-HDR-011  CSP is delivered only as Report-Only
  WEB-HDR-012  CSP lets every inline script run ('unsafe-inline')
  WEB-HDR-013  CSP does not govern scripts (no script-src or default-src)
  WEB-HDR-014  CSP allows 'unsafe-eval'
  WEB-HDR-015  CSP script sources are a wildcard, a bare scheme or http
  WEB-HDR-016  CSP does not restrict object-src
  WEB-HDR-017  CSP sets no base-uri
  WEB-HDR-018  no frame-ancestors and no usable X-Frame-Options
  WEB-HDR-020  X-Content-Type-Options is not nosniff
  WEB-HDR-021  no Referrer-Policy (info)
  WEB-HDR-022  Referrer-Policy is unsafe-url
  WEB-HDR-030  cookie without Secure
  WEB-HDR-031  session-looking cookie without HttpOnly
  WEB-HDR-032  cookie without a valid SameSite
  WEB-HDR-033  SameSite=None without Secure
  WEB-HDR-034  __Host-, __Secure- or __Http- prefix rules violated
  WEB-HDR-040  Access-Control-Allow-Origin * together with credentials
  WEB-HDR-041  Access-Control-Allow-Origin null
  WEB-HDR-050  Server header discloses a version
  WEB-HDR-051  X-Powered-By or X-AspNet-Version header present
  WEB-HDR-052  deprecated X-XSS-Protection filter enabled
  WEB-HDR-060  session cookie set on a response that caches may store
  WEB-HDR-070  no Permissions-Policy (info)
  WEB-HDR-071  no Cross-Origin-Opener-Policy (info)
  WEB-HDR-072  no Cross-Origin-Resource-Policy on a non-HTML response (info)

Parser: several responses in one capture (a redirect chain) are split on
status lines, including the `HTTP/2 200` form; 1xx responses are skipped and
the last remaining response is the one judged. Field names are
case-insensitive, CRLF and bare LF both work, folded lines are joined,
repeated headers are kept apart (each Set-Cookie is one cookie; several CSP
headers must all allow something, so a restriction in any of them counts).
`curl -v` output is accepted by keeping its `< ` lines. Text after the blank
line that ends a header block is treated as a body and skipped. CSP is parsed
into directives with the default-src fallback: script-src-elem, then
script-src, then default-src; object-src, then default-src; base-uri and
frame-ancestors have no fallback. A nonce, a hash or 'strict-dynamic' cancels
'unsafe-inline', and 'strict-dynamic' cancels host and scheme sources.

Scope: 010 to 018, 021, 070 and 071 apply to HTML documents only and 072 to
other responses only (--type, default auto from Content-Type; a final
redirect or 204 counts as a non-document). Cookie checks
and 060 run on every response in the chain, because login redirects set
cookies; everything else looks at the final response. The scheme of each hop
comes from --url and the Location headers; without --url the first hop is
assumed to be https, and a note says so. A final status of 401, 403, 405, 429
or 5xx gets a note that the capture may be an error or challenge page.

Limits: the script cannot see a CSP set in a <meta> element, whether a nonce
is really random, which origins the server reflects for CORS, or whether a
cookie is a session cookie (that is a name heuristic). It does not test TLS,
does not fetch anything and does not prove the absence of a vulnerability.
Cookie values, nonces, Location targets and other header values are never
echoed; only header names, cookie names and fixed keywords appear.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input.
"""

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]
YEAR = 31536000
STATUS_LINE = re.compile(r"^HTTP/\d(?:\.\d)?\s+(\d{3})(?:\s.*)?$")
PSEUDO_STATUS = re.compile(r"^:status:?\s+(\d{3})\s*$", re.IGNORECASE)
FIELD = re.compile(r"^([!#$%&'*+.^_`|~0-9A-Za-z-]+):(.*)$")
KNOWN_FIELDS = {
    "content-type", "content-length", "date", "server", "set-cookie", "cache-control", "location", "etag",
    "strict-transport-security", "content-security-policy", "content-security-policy-report-only",
    "x-content-type-options", "x-frame-options", "referrer-policy", "permissions-policy", "vary",
    "access-control-allow-origin", "x-powered-by", "last-modified", "expires", "content-encoding",
}
SESSION_NAME = re.compile(
    r"(?<!pos)(?<!ob)sess(?!ment)|(?:^|[._-])sid(?:$|[._-])|auth(?!or)|token|jwt|login|remember|passport",
    re.IGNORECASE)
NOT_SESSION = re.compile(r"csrf|xsrf", re.IGNORECASE)
REFERRER_VALUES = {
    "no-referrer", "no-referrer-when-downgrade", "origin", "origin-when-cross-origin", "same-origin",
    "strict-origin", "strict-origin-when-cross-origin", "unsafe-url",
}
BROAD_SCHEMES = {"http:", "https:", "data:", "blob:", "filesystem:", "ws:", "wss:"}
CANONICAL = {
    "strict-transport-security": "Strict-Transport-Security",
    "content-security-policy": "Content-Security-Policy",
    "content-security-policy-report-only": "Content-Security-Policy-Report-Only",
    "x-content-type-options": "X-Content-Type-Options",
    "x-frame-options": "X-Frame-Options",
    "referrer-policy": "Referrer-Policy",
    "permissions-policy": "Permissions-Policy",
    "cross-origin-opener-policy": "Cross-Origin-Opener-Policy",
    "cross-origin-resource-policy": "Cross-Origin-Resource-Policy",
    "x-powered-by": "X-Powered-By",
    "x-aspnet-version": "X-AspNet-Version",
    "x-aspnetmvc-version": "X-AspNetMvc-Version",
}


class InputError(Exception):
    pass


def read_text(path):
    try:
        if path == "-":
            return sys.stdin.buffer.read().decode("utf-8", errors="replace")
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise InputError(f"cannot read {path}: {error.strerror or 'read error'}")


class Response:
    def __init__(self, status, line):
        self.status = status
        self.line = line
        self.fields = []  # (lower-case name, value, line number)
        self.scheme = "https"
        self.number = 0

    def all(self, name):
        return [(value, line) for field, value, line in self.fields if field == name]

    def first(self, name):
        found = self.all(name)
        return found[0] if found else (None, 0)

    def tokens(self, name):
        """Comma-separated list members across every line of a list-valued field."""
        members = []
        for value, line in self.all(name):
            members.extend((part.strip(), line) for part in value.split(",") if part.strip())
        return members


def parse(text):
    """Return (responses, notes). Raises InputError when the text is not a header capture."""
    text = text.lstrip("﻿")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    numbered = list(enumerate(lines, 1))
    if any(line.startswith("< HTTP/") for line in lines):
        # curl -v: response lines carry a "< " prefix; request and info lines do not.
        numbered = [(number, line[2:] if line.startswith("< ") else "")
                    for number, line in numbered if line.startswith("<")]
    notes, responses, current, in_body, malformed = [], [], None, False, 0
    for number, raw in numbered:
        line = raw.rstrip()
        status = STATUS_LINE.match(line.strip())
        pseudo = PSEUDO_STATUS.match(line.strip())
        if status or (pseudo and (current is None or in_body or not current.fields)):
            if pseudo and current is not None and not in_body and not current.fields and current.status == 0:
                current.status = int(pseudo.group(1))
                continue
            current = Response(int((status or pseudo).group(1)), number)
            responses.append(current)
            in_body = False
            continue
        if current is None:
            if not line.strip():
                continue
            current = Response(0, number)  # a bare header block without a status line
            responses.append(current)
        if in_body:
            continue
        if not line.strip():
            in_body = True
            continue
        if raw[:1] in (" ", "\t") and current.fields:
            name, value, first_line = current.fields[-1]
            current.fields[-1] = (name, (value + " " + line.strip()).strip(), first_line)
            continue
        field = FIELD.match(line.strip())
        if field:
            current.fields.append((field.group(1).lower(), field.group(2).strip(), number))
        elif not line.strip().startswith(":"):
            malformed += 1
    if not responses:
        raise InputError("empty input: no response headers found")
    bare = [item for item in responses if item.status == 0]
    if bare:
        names = {name for item in bare for name, _, _ in item.fields}
        if malformed or not names & KNOWN_FIELDS:
            raise InputError("input does not look like HTTP response headers (no status line, no known header)")
        notes.append("no status line in the capture; treated as one response of unknown status")
    if not any(item.fields for item in responses):
        raise InputError("input has a status line but no header fields")
    if malformed:
        notes.append(f"{malformed} line(s) inside a header block were not header fields and were skipped")
    kept = [item for item in responses if not 100 <= item.status < 200]
    if not kept:
        raise InputError("only informational (1xx) responses found")
    if len(kept) != len(responses):
        notes.append(f"{len(responses) - len(kept)} informational (1xx) response(s) skipped")
    for number, item in enumerate(kept, 1):
        item.number = number
    return kept, notes


def assign_schemes(responses, url):
    scheme = "https"
    if url:
        scheme = "http" if url.lower().startswith("http://") else "https"
    for index, item in enumerate(responses):
        if index:
            previous = responses[index - 1]
            location = (previous.first("location")[0] or "").lower()
            if 300 <= previous.status < 400:
                if location.startswith("http://"):
                    scheme = "http"
                elif location.startswith("https://"):
                    scheme = "https"
        item.scheme = scheme


def parse_policy(text):
    """One serialized CSP -> {directive name: [source expressions]}; the first of a repeated directive wins."""
    directives = {}
    for part in text.split(";"):
        words = part.split()
        if words and words[0].lower() not in directives:
            directives[words[0].lower()] = words[1:]
    return directives


def policies_of(response, name):
    found = []
    for value, line in response.tokens(name):
        policy = parse_policy(value)
        if policy:
            found.append((policy, line))
    return found


def effective(policy, chain):
    for name in chain:
        if name in policy:
            return policy[name]
    return None


def lowered(sources):
    return [source.lower() for source in sources]


def allows_all_inline(sources):
    low = lowered(sources)
    if any(item.startswith(("'nonce-", "'sha256-", "'sha384-", "'sha512-")) for item in low):
        return False
    if "'strict-dynamic'" in low:
        return False
    return "'unsafe-inline'" in low


def broad_sources(sources):
    """Fixed labels for source expressions that match almost anything. Never returns the expression itself."""
    low = lowered(sources)
    if "'strict-dynamic'" in low:
        return []
    labels = []
    for item in low:
        if item == "*" or item in ("http://*", "https://*", "*:*"):
            labels.append("*")
        elif item in BROAD_SCHEMES:
            labels.append(item)
        elif item.startswith("http://"):
            labels.append("an http:// host")
    return sorted(set(labels))


def is_restrictive(sources):
    if sources is None:
        return False
    return not any(item == "*" or item in BROAD_SCHEMES or item in ("http://*", "https://*", "*:*")
                   for item in lowered(sources))


def parse_cookie(value):
    parts = value.split(";")
    name, separator, cookie_value = parts[0].partition("=")
    if not separator:  # no "=": browsers store it as a nameless cookie, so the text is a value, not a name
        name, cookie_value = "", name
    attributes = {}
    for part in parts[1:]:
        key, _, attribute_value = part.partition("=")
        key = key.strip().lower()
        if key and key not in attributes:
            attributes[key] = attribute_value.strip()
    return name.strip(), cookie_value.strip(), attributes


def safe_name(name):
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]", "?", name)[:120]  # names are not secrets; keep the part that matched
    return cleaned or "(unnamed)"


def is_deletion(cookie_value, attributes):
    max_age = attributes.get("max-age", "")
    if re.fullmatch(r"-\d+|0+", max_age):
        return True
    expires = attributes.get("expires", "")
    year = re.search(r"\b(\d{4})\b", expires) or re.search(r"-(\d{2})\s", expires)
    if year:
        number = int(year.group(1))
        if number < 100:
            number += 1900 if number >= 70 else 2000
        if number < 2000:
            return True
    return False


def looks_like_session(name):
    return bool(SESSION_NAME.search(name)) and not NOT_SESSION.search(name)


def cache_directives(response):
    names = {}
    for token, _ in response.tokens("cache-control"):
        key, _, value = token.partition("=")
        names[key.strip().lower()] = value.strip().strip('"')
    return names


def finding(check, severity, where, message, fix):
    line = where if isinstance(where, int) else 0
    return {"id": check, "severity": severity, "where": f"line {where}" if isinstance(where, int) else where,
            "message": message, "fix": fix, "_line": line}


def check_hsts(responses, final, results):
    for item in responses:
        if item.scheme == "http" and item.all("strict-transport-security"):
            results.append(finding(
                "WEB-HDR-004", "info", item.first("strict-transport-security")[1],
                f"Strict-Transport-Security is sent on response {item.number}, which was served over http://, "
                "where browsers ignore it",
                "Send HSTS on the HTTPS responses; the plain-HTTP hop only needs the redirect to https://."))
    if final.scheme == "http":
        results.append(finding(
            "WEB-HDR-001", "medium", "Strict-Transport-Security",
            "the final response is served over http://, so HSTS cannot apply to it",
            "Redirect HTTP to HTTPS and send Strict-Transport-Security on the HTTPS response."))
        return
    value, line = final.first("strict-transport-security")
    if value is None:
        results.append(finding(
            "WEB-HDR-001", "medium", "Strict-Transport-Security", "the final response has no Strict-Transport-Security",
            "Add Strict-Transport-Security with a short max-age first, raise it once every subdomain works over HTTPS. "
            "Breaks: any host that still needs plain HTTP stops loading for returning visitors."))
        return
    directives = {}
    for part in value.split(";"):
        key, _, directive_value = part.partition("=")
        if key.strip():
            directives.setdefault(key.strip().lower(), directive_value.strip().strip('"'))
    max_age = directives.get("max-age", "")
    if not max_age.isdigit():
        results.append(finding(
            "WEB-HDR-002", "medium", line, "Strict-Transport-Security has no valid max-age, so browsers ignore the header",
            "Write max-age=<seconds>; the directive is required."))
        return
    seconds = int(max_age)
    if seconds == 0:
        results.append(finding(
            "WEB-HDR-002", "medium", line, "Strict-Transport-Security max-age=0 tells browsers to forget the policy",
            "Set a positive max-age unless you are deliberately switching HSTS off."))
        return
    if seconds < YEAR:
        results.append(finding(
            "WEB-HDR-002", "low", line, f"Strict-Transport-Security max-age is {seconds} seconds, under one year",
            f"Raise max-age to at least {YEAR} once the site is stable on HTTPS. Breaks: a longer value is a longer "
            "wait if HTTPS ever has to be withdrawn."))
    if "includesubdomains" not in directives:
        results.append(finding(
            "WEB-HDR-003", "info", line, "Strict-Transport-Security does not cover subdomains",
            "Add includeSubDomains after checking that every subdomain, internal ones included, serves HTTPS."))
    if "preload" in directives and (seconds < YEAR or "includesubdomains" not in directives):
        results.append(finding(
            "WEB-HDR-005", "low", line,
            "Strict-Transport-Security asks for preload without max-age of at least one year and includeSubDomains",
            "Either drop preload or meet both requirements. Preload-list entries take months to remove, so get the "
            "domain owner's explicit yes first."))


def check_csp(final, results):
    enforced = policies_of(final, "content-security-policy")
    report_only = policies_of(final, "content-security-policy-report-only")
    frame_options = [token.lower() for token, _ in final.tokens("x-frame-options")]
    framing_header = bool(frame_options) and all(token in ("deny", "sameorigin") for token in frame_options)
    framing_csp = any(is_restrictive(policy.get("frame-ancestors")) for policy, _ in enforced)
    if not framing_csp and not framing_header:
        results.append(finding(
            "WEB-HDR-018", "medium", "Content-Security-Policy",
            "no frame-ancestors directive and no usable X-Frame-Options: any site can frame this page",
            "Add frame-ancestors 'none' (or 'self' and the origins that embed you) to the CSP; default-src does not "
            "cover it. Breaks: legitimate embedding on other origins."))
    if not enforced:
        if report_only:
            results.append(finding(
                "WEB-HDR-011", "medium", report_only[0][1],
                "Content-Security-Policy is delivered only as Report-Only, which reports and blocks nothing",
                "Once the violation reports are quiet, send the same policy as Content-Security-Policy."))
        else:
            results.append(finding(
                "WEB-HDR-010", "medium", "Content-Security-Policy", "the HTML response has no Content-Security-Policy",
                "Draft a policy, ship it as Content-Security-Policy-Report-Only, fix what the reports show, then "
                "enforce it. Breaks: inline scripts, inline handlers and unlisted third-party scripts."))
        return
    first_line = enforced[0][1]
    script_lists = [(effective(policy, ("script-src-elem", "script-src", "default-src")), line)
                    for policy, line in enforced]
    eval_lists = [effective(policy, ("script-src", "default-src")) for policy, _ in enforced]
    governed = [(sources, line) for sources, line in script_lists if sources is not None]
    if not governed:
        results.append(finding(
            "WEB-HDR-013", "medium", first_line,
            "Content-Security-Policy has no script-src and no default-src, so scripts are not restricted",
            "Add script-src with nonces or hashes, or at least default-src 'self'. Breaks: inline and third-party "
            "scripts that the new list does not cover."))
    else:
        if all(allows_all_inline(sources) for sources, _ in governed):
            results.append(finding(
                "WEB-HDR-012", "medium", governed[0][1],
                "the script policy allows 'unsafe-inline' without a nonce or hash, so injected inline script runs",
                "Move inline scripts to files or add a per-response nonce or hashes, then remove 'unsafe-inline'. "
                "Breaks: inline event handlers and javascript: URLs."))
        if all(sources is None or "'unsafe-eval'" in lowered(sources) for sources in eval_lists):
            results.append(finding(
                "WEB-HDR-014", "low", governed[0][1], "the script policy allows 'unsafe-eval'",
                "Remove 'unsafe-eval' after replacing eval(), new Function() and string timers. Breaks: libraries "
                "and template engines that compile code at run time."))
        broad = [broad_sources(sources) for sources, _ in governed]
        if all(broad):
            results.append(finding(
                "WEB-HDR-015", "medium", governed[0][1],
                "the script policy accepts very broad sources: " + ", ".join(broad[0]),
                "List the exact HTTPS hosts you load scripts from, or use nonces with 'strict-dynamic'. Breaks: "
                "scripts from hosts you forget to list."))
    if not any(is_restrictive(effective(policy, ("object-src", "default-src"))) for policy, _ in enforced):
        results.append(finding(
            "WEB-HDR-016", "low", first_line, "Content-Security-Policy does not restrict object-src",
            "Add object-src 'none'. Breaks: <object> and <embed> content, which few sites still use."))
    if not any(is_restrictive(policy.get("base-uri")) for policy, _ in enforced):
        results.append(finding(
            "WEB-HDR-017", "low", first_line,
            "Content-Security-Policy sets no base-uri, and default-src does not cover it",
            "Add base-uri 'none' (or 'self'). Breaks: pages that rely on a <base> element pointing elsewhere."))


def check_cookies(responses, results):
    seen = set()
    for item in responses:
        session_cookie_line = None
        for value, line in item.all("set-cookie"):
            name, cookie_value, attributes = parse_cookie(value)
            if is_deletion(cookie_value, attributes):
                continue
            shown = safe_name(name)
            session = looks_like_session(name)
            if session and session_cookie_line is None:
                session_cookie_line = line
            secure = "secure" in attributes
            same_site = attributes.get("samesite", "").lower()
            secure_reported = False
            problems = []
            prefix = name.lower()
            if prefix.startswith(("__host-", "__secure-", "__http-")):
                if not secure:
                    problems.append("Secure is missing")
                if prefix.startswith(("__http-", "__host-http-")) and "httponly" not in attributes:
                    problems.append("HttpOnly is missing")
                if prefix.startswith("__host-"):
                    if attributes.get("path") != "/":
                        problems.append("Path is not /")
                    if "domain" in attributes:
                        problems.append("Domain is set")
            found = []
            if problems:
                secure_reported = not secure
                found.append(finding(
                    "WEB-HDR-034", "medium", line,
                    f"cookie {shown} uses a name prefix whose rules it breaks ({', '.join(problems)}), so browsers "
                    "that enforce prefixes reject it",
                    "Meet the prefix rules: Secure for every prefix, HttpOnly for __Http-, and Path=/ without "
                    "Domain for __Host-."))
            if same_site == "none" and not secure:
                secure_reported = True
                found.append(finding(
                    "WEB-HDR-033", "medium", line, f"cookie {shown} sets SameSite=None without Secure",
                    "Add Secure, or use SameSite=Lax if the cookie is not needed in cross-site requests."))
            if not secure and not secure_reported:
                found.append(finding(
                    "WEB-HDR-030", "high" if session else "low", line,
                    f"cookie {shown} is set without Secure" + (" and its name looks like a session cookie" if session else ""),
                    "Add Secure. Breaks: the cookie is no longer sent over plain HTTP, including local http:// "
                    "development hosts other than localhost."))
            if session and "httponly" not in attributes:
                found.append(finding(
                    "WEB-HDR-031", "medium", line,
                    f"cookie {shown} looks like a session cookie and is readable by JavaScript (no HttpOnly)",
                    "Add HttpOnly. Breaks: front-end code that reads this cookie from document.cookie."))
            if same_site not in ("strict", "lax", "none"):
                found.append(finding(
                    "WEB-HDR-032", "low", line,
                    f"cookie {shown} has no valid SameSite attribute, so the browser's default applies",
                    "Set SameSite=Lax or Strict explicitly. Breaks: Strict drops the cookie on links from other "
                    "sites; cross-site embeds and some single-sign-on flows need None with Secure."))
            for entry in found:
                key = (entry["id"], name)
                if key not in seen:
                    seen.add(key)
                    results.append(entry)
        if session_cookie_line is not None:
            cache = cache_directives(item)
            if "no-store" not in cache:
                shared = "public" in cache or "s-maxage" in cache or (
                    cache.get("max-age", "0").isdigit() and int(cache.get("max-age", "0")) > 0 and "private" not in cache)
                results.append(finding(
                    "WEB-HDR-060", "medium" if shared else "low", session_cookie_line,
                    f"response {item.number} sets a session-looking cookie without Cache-Control no-store"
                    + (" and is marked as cacheable" if shared else ""),
                    "Send Cache-Control: no-store on responses that set or carry session identifiers. Breaks: "
                    "back/forward and CDN caching of that response."))


def check_final(final, kind, results):
    value, line = final.first("x-content-type-options")
    if value is None or value.split(",")[0].strip().lower() != "nosniff":
        results.append(finding(
            "WEB-HDR-020", "medium", line if value is not None else "X-Content-Type-Options",
            "X-Content-Type-Options is not nosniff, so browsers may guess the content type",
            "Send X-Content-Type-Options: nosniff. Breaks: scripts and stylesheets served with a wrong Content-Type "
            "stop loading, so fix those types first."))
    referrer = [(token.lower(), token_line) for token, token_line in final.tokens("referrer-policy")]
    valid = [(token, token_line) for token, token_line in referrer if token in REFERRER_VALUES]
    if valid and valid[-1][0] == "unsafe-url":
        results.append(finding(
            "WEB-HDR-022", "medium", valid[-1][1],
            "Referrer-Policy is unsafe-url: full URLs, query strings included, go to every destination",
            "Use strict-origin-when-cross-origin or stricter. Breaks: partners or analytics that expect full "
            "referrer URLs."))
    elif not valid and kind == "html":
        results.append(finding(
            "WEB-HDR-021", "info", referrer[0][1] if referrer else "Referrer-Policy",
            "no Referrer-Policy with a recognised value; the browser default applies",
            "Set Referrer-Policy: strict-origin-when-cross-origin (or stricter) so the behaviour is explicit."))
    origin, origin_line = final.first("access-control-allow-origin")
    credentials = (final.first("access-control-allow-credentials")[0] or "").strip().lower() == "true"
    if origin is not None and origin.strip() == "*" and credentials:
        results.append(finding(
            "WEB-HDR-040", "medium", origin_line,
            "Access-Control-Allow-Origin is * together with Access-Control-Allow-Credentials: true; browsers refuse "
            "this pair",
            "Answer with one origin from an exact-match allowlist plus Vary: Origin. Do not fix it by echoing any "
            "Origin back. Breaks: nothing that works today."))
    if origin is not None and origin.strip().strip('"').lower() == "null":
        results.append(finding(
            "WEB-HDR-041", "high" if credentials else "medium", origin_line,
            "Access-Control-Allow-Origin is null, an origin that sandboxed and data: documents can claim"
            + (", and credentials are allowed" if credentials else ""),
            "Remove null from the allowlist and return only exact trusted origins. Breaks: local file:// test "
            "pages that relied on it."))
    server, server_line = final.first("server")
    if server is not None and re.search(r"\d+\.\d+", server):
        results.append(finding(
            "WEB-HDR-050", "low", server_line, "the Server header discloses a product version",
            "Remove the header or send a generic value. It is cheap hardening, not a fix for an outdated server."))
    for name in ("x-powered-by", "x-aspnet-version", "x-aspnetmvc-version"):
        value, line = final.first(name)
        if value is not None:
            results.append(finding(
                "WEB-HDR-051", "low", line, f"{CANONICAL[name]} discloses the technology stack",
                "Remove the header at the framework or proxy."))
    value, line = final.first("x-xss-protection")
    if value is not None and value.strip().startswith("1"):
        results.append(finding(
            "WEB-HDR-052", "low", line,
            "X-XSS-Protection enables a deprecated browser filter that can itself introduce flaws",
            "Remove the header or send X-XSS-Protection: 0, and rely on a Content-Security-Policy instead."))
    if kind == "html":
        if not final.all("permissions-policy"):
            results.append(finding(
                "WEB-HDR-070", "info", "Permissions-Policy", "no Permissions-Policy header",
                "Switch off the browser features the site does not use, for example geolocation=(), camera=(), "
                "microphone=(). Breaks: embedded third-party frames that need a feature you disabled."))
        if not final.all("cross-origin-opener-policy"):
            results.append(finding(
                "WEB-HDR-071", "info", "Cross-Origin-Opener-Policy", "no Cross-Origin-Opener-Policy header",
                "Consider same-origin, or same-origin-allow-popups. Breaks: pop-up flows that talk to their opener "
                "across origins, such as some sign-in and payment windows."))
    elif not final.all("cross-origin-resource-policy"):
        results.append(finding(
            "WEB-HDR-072", "info", "Cross-Origin-Resource-Policy", "no Cross-Origin-Resource-Policy header",
            "Consider same-origin or same-site for responses other sites should not embed. Breaks: other origins "
            "that load this resource with a plain <img> or <script> tag."))


def detect_kind(final, requested, notes):
    if requested != "auto":
        return requested
    if 300 <= final.status < 400 or final.status == 204:
        notes.append(f"the final response has status {final.status} and renders no document; judged as --type api")
        return "api"
    content_type = final.first("content-type")[0]
    if content_type is None:
        if (final.first("content-length")[0] or "").strip() == "0":
            notes.append("the final response has no Content-Type and no body; judged as --type api")
            return "api"
        notes.append("no Content-Type on the final response; judged as an HTML document (override with --type api)")
        return "html"
    media = content_type.split(";")[0].strip().lower()
    return "html" if media in ("text/html", "application/xhtml+xml") else "api"


def lint(text, kind="auto", url=None):
    """Return (findings, info) for one capture."""
    responses, notes = parse(text)
    assign_schemes(responses, url)
    final = responses[-1]
    kind = detect_kind(final, kind, notes)
    if final.status == 304:
        notes.append("the final response is 304 Not Modified, which usually omits headers; capture a full response")
    elif 300 <= final.status < 400:
        notes.append("the final response is a redirect; capture with curl -L to judge the page it leads to")
    elif final.status in (401, 403, 405, 429) or 500 <= final.status < 600:
        notes.append(f"the final response has status {final.status}; it may be an error or challenge page and not "
                     "the site, so capture a page that answers 200 (HEAD can be refused where GET is not)")
    if url is None:
        notes.append("the first hop is assumed to be https; pass --url if the capture started on http://")
    results = []
    check_hsts(responses, final, results)
    if kind == "html":
        check_csp(final, results)
    check_final(final, kind, results)
    check_cookies(responses, results)
    results.sort(key=lambda item: (item["_line"], item["id"], item["message"]))
    for item in results:
        del item["_line"]
    info = {
        "responses": len(responses),
        "judged": {"response": final.number, "status": final.status or None, "scheme": final.scheme, "type": kind},
        "notes": notes,
    }
    return results, info


def build_report(findings, fail_on, extra):
    counts = {name: 0 for name in reversed(SEVERITIES)}
    for item in findings:
        counts[item["severity"]] += 1
    failed = fail_on != "none" and any(
        SEVERITIES.index(item["severity"]) >= SEVERITIES.index(fail_on) for item in findings)
    report = {"tool": "headers_lint"}
    report.update(extra)
    report["summary"] = {"findings": len(findings), "by_severity": counts, "fail_on": fail_on, "failed": failed}
    report["findings"] = findings
    return report, failed


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Lint saved HTTP response headers. Reads the capture only; makes no request.")
    parser.add_argument("capture", help="file with response headers, e.g. from curl -sIL (or - for stdin)")
    parser.add_argument("--type", choices=["auto", "html", "api"], default="auto",
                        help="judge the final response as an HTML document or as an API/other response "
                             "(default auto, from Content-Type)")
    parser.add_argument("--url", default=None,
                        help="URL of the first request; only its scheme is used, to follow http/https across redirects")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    try:
        if args.url is not None and not re.match(r"(?i)https?://", args.url):
            raise InputError("--url must start with http:// or https://")
        findings, info = lint(read_text(args.capture), args.type, args.url)
    except InputError as error:
        print(json.dumps({"tool": "headers_lint", "error": str(error)}, indent=2))
        return 2
    extra = {"file": args.capture}
    extra.update(info)
    report, failed = build_report(findings, args.fail_on, extra)
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
