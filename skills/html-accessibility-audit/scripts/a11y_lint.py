#!/usr/bin/env python3
"""Audit HTML files for accessibility failures that markup alone decides.

Checks (the WCAG 2.2 success criterion is repeated in every message)
  WEB-A11Y-001  image without a text alternative: img, input type=image,
                area, or role=img with no name (SC 1.1.1)
  WEB-A11Y-002  form control without an accessible name (SC 4.1.2)
  WEB-A11Y-003  button or link without an accessible name (SC 4.1.2, 2.4.4);
                when its only content is an image with no alt, this one
                finding covers the image too and 001 is not repeated
  WEB-A11Y-004  html element with no lang attribute, or an empty one
                (SC 3.1.1)
  WEB-A11Y-005  missing, empty or placeholder title (SC 2.4.2)
  WEB-A11Y-006  heading level skipped going down (SC 1.3.1, advisory)
  WEB-A11Y-007  duplicate id that a label or ARIA reference points at
                (SC 4.1.2, 1.3.1)
  WEB-A11Y-008  positive tabindex (SC 2.4.3)
  WEB-A11Y-009  click handler on a non-interactive element that lacks a
                role or a tabindex (SC 2.1.1, 4.1.2)
  WEB-A11Y-010  viewport meta that blocks zoom (SC 1.4.4)
  WEB-A11Y-011  autoplaying audio or video without controls or muted
                (SC 1.4.2)
  WEB-A11Y-012  table of data cells with no header cells (SC 1.3.1)
  WEB-A11Y-013  iframe without a title (SC 4.1.2)
  WEB-A11Y-014  inline colour and background colour with too little
                contrast (SC 1.4.3)
  WEB-A11Y-015  focusable element inside aria-hidden="true" (SC 4.1.2);
                low, not medium, when the aria-hidden container looks like
                a closed overlay (role dialog or alertdialog, tabindex -1,
                or a class such as modal, offcanvas, dropdown-menu), since
                a stylesheet usually keeps that undisplayed
  WEB-A11Y-016  role attribute with no valid role (SC 4.1.2); reported
                inside hidden content as well
  WEB-A11Y-017  link whose whole text is generic, such as "click here"
                (SC 2.4.4, review)

Parser: html.parser builds a small tree with the common implied end tags
(p, li, dt, dd, option, table parts, a second a or button). Content of script, style, template
and noscript is not audited. Inline svg and math are opaque except for an
svg title, text and ARIA name. Elements hidden in the markup itself (the
hidden or inert attribute, inline display:none or visibility:hidden,
aria-hidden="true") are skipped by every check except 016, as a browser
would not expose them. A file with no doctype, html, head or body is treated as
a fragment and the page-level checks 004 and 005 are skipped.

Accessible names follow the order aria-labelledby (ids must exist),
aria-label, the native source (alt, label for or wrapping label, value,
element content), then title, then placeholder. A button or link whose
content includes a custom element or a slot is not reported, because the
script cannot see what it renders.

Limits: this is static markup, not a browser. It does not load
stylesheets or run scripts, so it cannot see computed styles, contrast
that comes from CSS rules, focus order, keyboard traps, focus visibility,
handlers attached with addEventListener, or content built at run time.
Check 014 only fires when one element carries both colours as opaque
literal hex or rgb values and has text of its own; everything else is
skipped, never guessed. Whether a name is accurate, a table is a layout
table, or autoplaying media is longer than three seconds needs a person.
The report lists these under manual_checks, and counts the elements it
did not audit (hidden or inert content) as skipped_elements. Template syntax (Jinja, JSX)
is read as plain text, so audit rendered output. manual_checks also says
when a fragment looks like an unrendered template (front matter, {{ }} or
{% %} tags) and when most controls reported without a name carry a
localisation hook such as data-l10n-id, whose names may arrive at run
time. Both notes and the overlay rule are pattern matches, not proofs.

Input: UTF-8 (with or without a byte order mark), UTF-16 with a byte order
mark, otherwise Windows-1252. One path gives one report. Several paths
give {"summary", "files"}: one report per file, or {"file", "error"} for
a file that cannot be used, and one overall summary.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input (unreadable, binary, empty, or no HTML elements). With
several paths: 1 if any file has such findings, otherwise 2 if any file
was unusable, otherwise 0.
"""

import argparse
import json
import re
import sys
from html.parser import HTMLParser

SEVERITIES = ["info", "low", "medium", "high"]
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
INERT_CONTAINERS = {"script", "style", "template", "noscript"}
RAW_TEXT_CONTAINERS = INERT_CONTAINERS | {"textarea", "title", "iframe", "xmp", "noembed", "noframes"}
HTML_TAGS = set(
    "a abbr address area article aside audio b base bdi bdo big blockquote body br button canvas caption center cite "
    "code col colgroup data datalist dd del details dfn dialog div dl dt em embed fieldset figcaption figure font "
    "footer form frame frameset h1 h2 h3 h4 h5 h6 head header hgroup hr html i iframe img input ins kbd label legend "
    "li link main map mark menu meta meter nav noscript object ol optgroup option output p picture pre progress q rp "
    "rt ruby s samp script search section select slot small source span strike strong style sub summary sup table "
    "tbody td template textarea tfoot th thead time title tr track tt u ul var video wbr".split())
BLOCKS = set(
    "address article aside blockquote details div dl fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header "
    "hgroup hr main menu nav ol p pre section table ul li dt dd tr td th br option".split())
P_CLOSERS = set(
    "address article aside blockquote details div dl fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 header "
    "hgroup hr main menu nav ol p pre section table ul".split())
P_SCOPE = (P_CLOSERS - {"p"}) | {"td", "th", "li", "button", "body", "html", "caption", "object", "dd", "dt"}
FOREIGN_BREAKOUT = set(
    "b big blockquote body br center code dd div dl dt em embed h1 h2 h3 h4 h5 h6 head hr i img li menu meta ol p pre "
    "ruby s small span strong strike sub sup table tt u ul var".split())
TABLE_TAGS = {"table", "thead", "tbody", "tfoot", "tr", "td", "th", "caption"}
END_SCOPE = {"td", "th", "caption", "html"}
IMPLIED_END = {  # start tag: (open tags it closes, tags that stop the search)
    "li": ({"li"}, {"ul", "ol", "menu"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr", "td", "th"}, {"table"}),
    "td": ({"td", "th"}, {"tr", "table"}),
    "th": ({"td", "th"}, {"tr", "table"}),
    "thead": ({"thead", "tbody", "tfoot", "tr", "td", "th"}, {"table"}),
    "tbody": ({"thead", "tbody", "tfoot", "tr", "td", "th"}, {"table"}),
    "tfoot": ({"thead", "tbody", "tfoot", "tr", "td", "th"}, {"table"}),
    "option": ({"option"}, {"select", "datalist", "optgroup"}),
    "optgroup": ({"option", "optgroup"}, {"select"}),
    "a": ({"a"}, {"table", "td", "th", "caption"}),
    "button": ({"button"}, {"table", "td", "th", "caption"}),
}
ABSTRACT_ROLES = set("command composite input landmark range roletype section sectionhead select structure widget "
                     "window".split())
ROLES = set(
    "alert alertdialog application article banner blockquote button caption cell checkbox code columnheader combobox "
    "complementary contentinfo definition deletion dialog directory document emphasis feed figure form generic grid "
    "gridcell group heading img insertion link list listbox listitem log main marquee math menu menubar menuitem "
    "menuitemcheckbox menuitemradio meter navigation none note option paragraph presentation progressbar radio "
    "radiogroup region row rowgroup rowheader scrollbar search searchbox separator slider spinbutton status strong "
    "subscript superscript switch tab table tablist tabpanel term textbox time timer toolbar tooltip tree treegrid "
    "treeitem image".split())  # WAI-ARIA 1.2 concrete roles, plus `image` from the 1.3 draft
ROLE_PREFIXES = ("doc-", "graphics-")  # DPUB-ARIA and Graphics-ARIA modules, accepted by prefix
NO_SEMANTICS = {"presentation", "none", "generic"}
FIELD_ROLES = {"textbox", "searchbox", "combobox", "listbox", "slider", "spinbutton"}
TOGGLE_ROLES = {"checkbox", "radio", "switch"}
COMMAND_ROLES = {"button", "link", "menuitem", "menuitemcheckbox", "menuitemradio", "tab"}
UNNAMED_INPUTS = {"hidden", "submit", "reset", "button", "image"}
LABELABLE = {"button", "input", "meter", "output", "progress", "select", "textarea"}
NATIVE_INTERACTIVE = {"button", "input", "select", "textarea", "summary", "details", "label", "option", "optgroup",
                      "area", "audio", "video", "iframe", "embed", "object", "html", "body", "form", "dialog"}
POINTER_HANDLERS = ("onclick", "ondblclick", "onmousedown", "onmouseup", "@click", "v-on:click", "(click)",
                    "ng-click", "x-on:click")
ID_REFERENCES = ("for", "aria-labelledby", "aria-describedby", "headers")
GENERIC_LINK_TEXT = {
    "click here", "click", "here", "more", "read more", "learn more", "more info", "more information", "details",
    "link", "this link", "this page", "continue", "continue reading", "go", "info"}
PLACEHOLDER_TITLES = {"untitled", "untitled document", "untitled page", "no title", "new page 1", "document"}
ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"))
HEX_COLOR = re.compile(r"#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})")
RGB_COLOR = re.compile(r"rgba?\(([^()]*)\)")
NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")
LEADING_INTEGER = re.compile(r"\s*([+-]?\d+)")
FONT_SIZE = re.compile(r"(\d+\.?\d*|\.\d+)(px|pt)")
TEMPLATE_SYNTAX = re.compile(r"\{\{|\{%|<%|\$\{")
OVERLAY_CLASSES = {"modal", "offcanvas", "dropdown-menu", "drawer", "popover"}  # rule of thumb, common UI kits
FRONT_MATTER = re.compile(r"\A\ufeff?\s*---[ \t]*\r?\n.*?^---[ \t]*$", re.DOTALL | re.MULTILINE)
UNRENDERED = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
SCRIPT_BODY = re.compile(r"<(script|style)\b.*?</\1\s*>", re.DOTALL | re.IGNORECASE)
L10N_HOOKS = ("data-l10n-id", "data-i18n", "data-i18n-key", "data-l10n", "data-translate", "i18n")


class InputError(Exception):
    pass


class Node:
    __slots__ = ("tag", "attrs", "line", "parent", "children", "foreign", "inert", "unrendered", "aria_hidden",
                 "disabled", "style")

    def __init__(self, tag, attrs, line, parent):
        self.tag, self.attrs, self.line, self.parent = tag, attrs, line, parent
        self.children = []
        self.foreign = self.inert = self.unrendered = self.aria_hidden = self.disabled = False
        self.style = None

    @property
    def exposed(self):
        """Rendered and in the accessibility tree, as far as the markup says."""
        return not (self.foreign or self.inert or self.unrendered or self.aria_hidden)


class TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, 0, None)
        self.stack = [self.root]
        self.nodes = []
        self.doctype = False
        self.xml = False

    def handle_decl(self, decl):
        if decl.strip().lower().startswith("doctype"):
            self.doctype = True

    def handle_pi(self, data):
        if data.lower().startswith("xml") and not self.nodes:
            self.xml = True

    def _imply_end(self, tag):
        if tag in IMPLIED_END:
            closes, stops = IMPLIED_END[tag]
            outermost = None
            for index in range(len(self.stack) - 1, 0, -1):
                if self.stack[index].tag in stops:
                    break
                if self.stack[index].tag in closes:
                    outermost = index
            if outermost is not None:
                del self.stack[outermost:]
        if tag in P_CLOSERS:
            for index in range(len(self.stack) - 1, 0, -1):
                if self.stack[index].tag == "p":
                    del self.stack[index:]
                    return
                if self.stack[index].tag in P_SCOPE:
                    return

    def _in_foreign(self):
        top = self.stack[-1]
        return top.foreign and top.tag != "foreignobject"

    def _open(self, tag, attrs, self_closing):
        if tag in FOREIGN_BREAKOUT:  # as in a browser, HTML content ends an unclosed svg or math
            while len(self.stack) > 1 and self._in_foreign():
                self.stack.pop()
        if not self._in_foreign():
            self._imply_end(tag)
        parent = self.stack[-1]
        values = {}
        for name, value in attrs:
            if name not in values:  # a browser keeps the first of duplicated attributes
                values[name] = value if value is not None else ""
        node = Node(tag, values, self.getpos()[0], parent)
        node.foreign = self._in_foreign() or tag in ("svg", "math")
        parent.children.append(node)
        self.nodes.append(node)
        if (node.foreign and self_closing) or (not node.foreign and tag in VOID):
            return
        self.stack.append(node)

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, True)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            current = self.stack[index]
            if current.tag == tag:
                del self.stack[index:]
                return
            if current.tag in END_SCOPE and tag not in TABLE_TAGS and tag not in ("body", "html"):
                return  # a stray end tag does not close elements outside the table cell it sits in

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def normalize(text):
    return " ".join(text.translate(ZERO_WIDTH).split())


def split_declarations(text):
    """Split a style attribute on semicolons that are not inside parentheses or quotes."""
    parts, depth, quote, current = [], 0, "", []
    for char in text:
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == ";" and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return parts


def parse_style(text):
    """Return {property: (value, important)} with the winning declaration last in order."""
    result = {}
    for part in split_declarations(re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)):
        name, separator, value = part.partition(":")
        name, value = name.strip().lower(), value.strip()
        if not separator or not name or not value:
            continue
        important = bool(re.search(r"!\s*important$", value, re.IGNORECASE))
        if important:
            value = re.sub(r"!\s*important$", "", value, flags=re.IGNORECASE).strip()
        if name in result and result[name][1] and not important:
            continue
        result.pop(name, None)
        result[name] = (value, important)
    return result


def parse_color(value):
    """Return (r, g, b) for an opaque literal hex or rgb() colour, otherwise None."""
    text = value.strip().lower()
    match = HEX_COLOR.fullmatch(text)
    if match:
        digits = match.group(1)
        if len(digits) in (3, 4):
            digits = "".join(char * 2 for char in digits)
        if len(digits) == 8 and digits[6:] != "ff":
            return None
        return tuple(int(digits[index:index + 2], 16) for index in (0, 2, 4))
    match = RGB_COLOR.fullmatch(text)
    if not match:
        return None
    parts = [part for part in re.split(r"[\s,/]+", match.group(1).strip()) if part]
    if len(parts) not in (3, 4):
        return None
    percent = [part.endswith("%") for part in parts[:3]]
    if any(percent) and not all(percent):
        return None
    channels = []
    for part in parts[:3]:
        number = part.rstrip("%")
        if not NUMBER.fullmatch(number):
            return None
        scaled = float(number) * 255 / 100 if part.endswith("%") else float(number)
        channels.append(int(min(255, max(0, scaled)) + 0.5))
    if len(parts) == 4:
        alpha = parts[3].rstrip("%")
        if not NUMBER.fullmatch(alpha) or float(alpha) < (100 if parts[3].endswith("%") else 1):
            return None
    return tuple(channels)


def relative_luminance(rgb):
    def linear(channel):
        value = channel / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    red, green, blue = (linear(channel) for channel in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first, second):
    lighter, darker = sorted((relative_luminance(first), relative_luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def integer(value):
    """Parse the way HTML parses integer attributes: leading digits count, trailing junk is ignored."""
    match = LEADING_INTEGER.match(value or "")
    return int(match.group(1)) if match else None


def role_of(node):
    """First valid, non-abstract role token, or None."""
    for token in node.attrs.get("role", "").lower().split():
        if token in ROLES or token.startswith(ROLE_PREFIXES):
            return token
    return None


def input_type(node):
    return node.attrs.get("type", "text").strip().lower() or "text"


def style_of(node):
    if node.style is None:
        node.style = parse_style(node.attrs.get("style", ""))
    return node.style


def hidden_here(node):
    """True when this element's own markup takes it out of the rendering or the accessibility tree."""
    style = style_of(node)
    return ("hidden" in node.attrs or "inert" in node.attrs
            or style.get("display", ("",))[0].lower() == "none"
            or style.get("visibility", ("",))[0].lower() in ("hidden", "collapse")
            or (node.tag == "input" and input_type(node) == "hidden"))


class Document:
    def __init__(self, builder):
        self.nodes = builder.nodes
        self.doctype = builder.doctype
        self.ids, self.labels = {}, {}
        self.covered = set()  # images whose missing alt is already reported by 003 on the link or button around them
        self.source = ""
        self.unnamed = self.unnamed_hooked = 0
        for node in self.nodes:
            parent = node.parent
            node.inert = parent.inert or (parent.tag in RAW_TEXT_CONTAINERS and not parent.foreign)
            node.unrendered = parent.unrendered or node.inert or hidden_here(node)
            node.aria_hidden = parent.aria_hidden or node.attrs.get("aria-hidden", "").strip().lower() == "true"
            node.disabled = parent.disabled or (node.tag == "fieldset" and "disabled" in node.attrs)
            if not node.inert and node.attrs.get("id"):
                self.ids.setdefault(node.attrs["id"], []).append(node)
        self.skipped = sum(1 for node in self.nodes if not node.foreign and node.tag not in ("head", "input") and (
            node.inert or node.unrendered))
        html = [node for node in self.nodes if not node.foreign and not node.inert]
        self.is_page = self.doctype or any(node.tag in ("html", "head", "body") for node in html)
        self.has_html = any(node.tag in HTML_TAGS for node in html)
        for node in html:
            if node.tag != "label":
                continue
            if "for" in node.attrs:
                target = self.first(node.attrs["for"])
            else:
                target = next((item for item in descendants(node) if labelable(item)), None)
            if target is not None and labelable(target):
                self.labels.setdefault(id(target), []).append(node)

    def first(self, ref):
        found = self.ids.get(ref)
        return found[0] if found else None


def labelable(node):
    return node.tag in LABELABLE and not (node.tag == "input" and input_type(node) == "hidden")


def descendants(node):
    """Element descendants in document order, without recursion."""
    work = [child for child in reversed(node.children) if isinstance(child, Node)]
    while work:
        current = work.pop()
        yield current
        work.extend(child for child in reversed(current.children) if isinstance(child, Node))


def raw_text(node):
    return "".join(piece for item in [node, *descendants(node)] for piece in item.children if isinstance(piece, str))


def svg_name(node):
    parts = [raw_text(child) for child in descendants(node) if child.tag in ("title", "text")]
    return normalize(" ".join(parts))


def referenced_text(node, attribute, doc):
    """Text of the elements an IDREF list points at, and the ids that do not exist."""
    texts, missing = [], []
    for ref in node.attrs.get(attribute, "").split():
        target = doc.first(ref)
        if target is None:
            missing.append(ref)
            continue
        own = normalize(target.attrs.get("aria-label", ""))
        if not own and target.tag in ("img", "area"):
            own = normalize(target.attrs.get("alt", ""))
        if not own and target.tag == "input":
            own = normalize(target.attrs.get("value", ""))
        if not own:
            own = content_text(target, doc, through_hidden=True, follow=False)[0]
        texts.append(own or normalize(target.attrs.get("title", "")))
    return normalize(" ".join(texts)), missing


def content_text(node, doc, through_hidden=False, follow=True):
    """Text alternative of an element's content. Returns (text, unknown)."""
    parts, unknown = [], False
    work = list(reversed(node.children))
    while work:
        child = work.pop()
        if isinstance(child, str):
            parts.append(child)
            continue
        if child.tag in INERT_CONTAINERS:
            continue
        hidden = hidden_here(child) or child.attrs.get("aria-hidden", "").strip().lower() == "true"
        if hidden and not through_hidden:
            continue
        if child.tag == "svg":
            parts.append(" " + (normalize(child.attrs.get("aria-label", "")) or svg_name(child)) + " ")
            continue
        if child.foreign:
            parts.append(" " + raw_text(child) + " ")
            continue
        authored = ""
        if follow and "aria-labelledby" in child.attrs:
            authored = referenced_text(child, "aria-labelledby", doc)[0]
        authored = authored or normalize(child.attrs.get("aria-label", ""))
        if authored:
            parts.append(" " + authored + " ")
            continue
        if child.tag in ("img", "area"):
            parts.append(" " + (child.attrs.get("alt") or child.attrs.get("title", "")) + " ")
            continue
        if child.tag == "input":
            kind = input_type(child)
            if kind == "image":
                parts.append(" " + child.attrs.get("alt", "") + " ")
            elif kind in ("button", "submit", "reset"):
                parts.append(" " + child.attrs.get("value", "") + " ")
            continue
        if child.tag in ("select", "textarea"):
            continue
        if "-" in child.tag or child.tag in ("slot", "object", "canvas", "iframe", "embed"):
            unknown = True
        if not child.children and child.attrs.get("title"):
            parts.append(" " + child.attrs["title"] + " ")
        if child.tag in BLOCKS:
            parts.append(" ")
        work.extend(reversed(child.children))
        if child.tag in BLOCKS:
            work.insert(len(work) - len(child.children), " ")
    return normalize("".join(parts)), unknown


def accessible_name(node, doc):
    """Return (name, unknown, missing ids). `unknown` means content the script cannot evaluate."""
    attrs, missing = node.attrs, []
    if "aria-labelledby" in attrs:
        text, missing = referenced_text(node, "aria-labelledby", doc)
        if text:
            return text, False, missing
    label = normalize(attrs.get("aria-label", ""))
    if label:
        return label, False, missing
    name, unknown = "", False
    labels = " ".join(content_text(item, doc, through_hidden=True)[0] for item in doc.labels.get(id(node), []))
    if node.tag in ("img", "area"):
        name = attrs.get("alt", "")
    elif node.tag == "input":
        kind = input_type(node)
        if kind == "image":
            name = labels or attrs.get("alt", "")
        elif kind in ("button", "submit", "reset"):
            name = labels or attrs.get("value", "")
            if not normalize(name) and kind != "button" and "value" not in attrs:
                name = kind  # the browser supplies a default label
        else:
            name = labels
    elif node.tag in ("select", "textarea", "meter", "progress", "output"):
        name = labels
    elif node.tag == "svg":
        name = svg_name(node)
    elif node.tag != "iframe":
        name, unknown = content_text(node, doc)
        name = name or labels
    name = normalize(name) or normalize(attrs.get("title", ""))
    if not name and node.tag in ("input", "textarea"):
        name = normalize(attrs.get("placeholder", "")) or normalize(attrs.get("aria-placeholder", ""))
    return name, unknown, missing


def authored_name(node, doc):
    """Name for roles that do not take it from content: aria-labelledby, aria-label, then title."""
    name, missing = "", []
    if "aria-labelledby" in node.attrs:
        name, missing = referenced_text(node, "aria-labelledby", doc)
    name = name or normalize(node.attrs.get("aria-label", "")) or normalize(node.attrs.get("title", ""))
    return name, False, missing


def finding(check, severity, node, message, fix):
    return {"id": check, "severity": severity, "where": f"line {node.line} <{node.tag}>", "message": message,
            "fix": fix, "_line": node.line, "_node": node}


def broken(missing):
    return f" (aria-labelledby points at ids that do not exist: {', '.join(missing)})" if missing else ""


def check_images(doc, out):
    for node in doc.nodes:
        if node.inert or node.unrendered or node.aria_hidden:
            continue
        role = role_of(node)
        if node.foreign and not (node.tag == "svg" and role in ("img", "image")):
            continue
        kind = None
        if node.tag == "img" and role not in ("presentation", "none") and "alt" not in node.attrs:
            kind = "img has no alt attribute"
        elif node.tag == "input" and input_type(node) == "image" and not normalize(node.attrs.get("alt", "")):
            kind = "image button has no alt text"
        elif node.tag == "area" and "href" in node.attrs and not normalize(node.attrs.get("alt", "")):
            kind = "image map area has no alt text"
        elif node.tag != "img" and role in ("img", "image"):
            kind = "element with role=img has no accessible name"
        if kind is None:
            continue
        named_by_author = node.tag not in ("img", "input", "area", "svg")
        name, _, missing = authored_name(node, doc) if named_by_author else accessible_name(node, doc)
        if name:
            continue
        out.append(finding(
            "WEB-A11Y-001", "high", node, f"{kind}{broken(missing)}, so it has no text alternative (SC 1.1.1)",
            "Add alt text that says what the image conveys or does; use alt=\"\" only when it is decoration."))


def is_field(node):
    if node.tag == "input":
        return input_type(node) not in UNNAMED_INPUTS
    return node.tag in ("select", "textarea")


def check_form_controls(doc, out):
    for node in doc.nodes:
        if not node.exposed:
            continue
        role = role_of(node)
        native = is_field(node)
        if not native and (node.tag in ("input", "button", "a") or role not in FIELD_ROLES | TOGGLE_ROLES):
            continue
        if native or role in TOGGLE_ROLES:
            name, unknown, missing = accessible_name(node, doc)
        else:  # a composite such as listbox does not take its name from its content
            name, unknown, missing = authored_name(node, doc)
        if name or unknown:
            continue
        what = f"input type={input_type(node)}" if node.tag == "input" else (
            node.tag if native else f"{node.tag} with role={role}")
        out.append(finding(
            "WEB-A11Y-002", "high", node,
            f"{what} has no accessible name{broken(missing)}: no label, aria-label, aria-labelledby or title "
            "(SC 4.1.2)",
            "Add a visible <label for> that matches the control's id, or wrap the control in a label; use aria-label "
            "only when no visible label is possible."))


def command_kind(node):
    role = role_of(node)
    if node.tag == "a" and "href" in node.attrs and role in (None, "link"):
        return "link"
    if node.tag == "button" or (node.tag == "input" and input_type(node) in ("button", "submit", "reset")):
        return "button" if role in (None, "button") else role
    if role in COMMAND_ROLES and node.tag not in ("input", "select", "textarea", "img"):
        return role
    return None


def check_commands(doc, out):
    for node in doc.nodes:
        if not node.exposed:
            continue
        kind = command_kind(node)
        if kind is None:
            continue
        name, unknown, missing = accessible_name(node, doc)
        if unknown:
            continue
        if not name:
            criterion = "SC 2.4.4 and 4.1.2" if kind == "link" else "SC 4.1.2"
            images = [item for item in descendants(node) if item.tag == "img" and "alt" not in item.attrs
                      and not (item.inert or item.unrendered or item.aria_hidden)
                      and role_of(item) not in ("presentation", "none")]
            doc.covered.update(id(item) for item in images)
            detail = (f"its only content is an image with no alt attribute (line {images[0].line}), which also "
                      f"fails SC 1.1.1 ({criterion})" if images else
                      f"no text, no image alt, no aria-label ({criterion})")
            out.append(finding(
                "WEB-A11Y-003", "high", node, f"{kind} has no accessible name{broken(missing)}: {detail}",
                "Give it visible text, or alt text on the image inside it, or an aria-label when it shows only an "
                "icon."))
        elif kind == "link" and "title" not in node.attrs and "aria-describedby" not in node.attrs:
            plain = re.sub(r"[^\w\s]", "", name.lower()).strip()
            if plain in GENERIC_LINK_TEXT:
                out.append(finding(
                    "WEB-A11Y-017", "low", node,
                    f"link text is only \"{name}\"; it names no destination (SC 2.4.4 passes only if the "
                    "surrounding sentence, list item or cell makes the purpose clear; SC 2.4.9 fails)",
                    "Put the destination or action in the link text itself."))


def check_page(doc, out):
    if not doc.is_page:
        return
    page = [node for node in doc.nodes if not node.foreign and not node.inert]
    root = next((node for node in page if node.tag == "html"), None)
    anchor = root or (page[0] if page else None)
    if anchor is None:
        return
    if root is None or not normalize(root.attrs.get("lang", "")):
        only_xml = root is not None and normalize(root.attrs.get("xml:lang", ""))
        item = finding(
            "WEB-A11Y-004", "medium", anchor,
            ("the html element has xml:lang but no lang attribute" if only_xml else
             "the html element has an empty lang attribute" if root is not None and "lang" in root.attrs else
             "the html element has no lang attribute" if root is not None else
             "the page has no html start tag, so no lang attribute")
            + ", so the page language cannot be determined (SC 3.1.1)",
            "Add lang with the page's main language to the html element, for example <html lang=\"en\">.")
        if root is None:
            item["where"] = "line 1 <html>"
        out.append(item)
    titles = [node for node in page if node.tag == "title"]
    text = normalize(raw_text(titles[0])) if titles else ""
    if not titles or not text or text.lower() in PLACEHOLDER_TITLES:
        reason = ("the page has no title element" if not titles else
                  "the title element is empty" if not text else f"the title \"{text}\" is a placeholder")
        item = finding("WEB-A11Y-005", "medium", titles[0] if titles else anchor, f"{reason} (SC 2.4.2)",
                       "Add a <title> in the head that names this page's topic or purpose.")
        if not titles:
            head = next((node for node in page if node.tag == "head"), anchor)
            item["where"] = f"line {head.line} <head>"
        out.append(item)


def heading_level(node):
    role = role_of(node)
    native = re.fullmatch(r"h([1-6])", node.tag)
    if role == "heading" or (native and role is None):
        level = integer(node.attrs.get("aria-level", ""))
        if level is not None and level >= 1:
            return level
        return int(native.group(1)) if native else 2
    return None


def check_headings(doc, out):
    previous = None
    for node in doc.nodes:
        if not node.exposed:
            continue
        level = heading_level(node)
        if level is None:
            continue
        if previous is not None and level > previous + 1:
            out.append(finding(
                "WEB-A11Y-006", "low", node,
                f"heading level jumps from {previous} to {level}, so the outline skips a level (SC 1.3.1, advisory)",
                f"Use level {previous + 1} here, or restructure so headings nest without gaps."))
        previous = level


def check_duplicate_ids(doc, out):
    referenced = {}
    for node in doc.nodes:
        if node.inert:
            continue
        for attribute in ID_REFERENCES:
            if attribute == "for" and node.tag not in ("label", "output"):
                continue
            for ref in node.attrs.get(attribute, "").split():
                referenced.setdefault(ref, attribute)
    for ref, attribute in referenced.items():
        nodes = doc.ids.get(ref, [])
        if len(nodes) > 1:
            lines = ", ".join(str(node.line) for node in nodes)
            out.append(finding(
                "WEB-A11Y-007", "medium", nodes[1],
                f"id \"{ref}\" is used {len(nodes)} times (lines {lines}) and "
                f"{'a label for' if attribute == 'for' else attribute} points at it, "
                "so the label or relationship can attach to the wrong element (SC 4.1.2, 1.3.1)",
                "Make every id unique and point the reference at the intended element."))


def check_tabindex(doc, out):
    for node in doc.nodes:
        value = integer(node.attrs.get("tabindex", ""))
        if value is not None and value > 0 and not (node.foreign or node.inert or node.unrendered):
            out.append(finding(
                "WEB-A11Y-008", "low", node,
                f"tabindex=\"{value}\" pulls this element ahead of the natural tab order (SC 2.4.3 fails when the "
                "resulting order no longer matches the content)",
                "Use tabindex=\"0\" and put the element where it belongs in the source order."))


def natively_interactive(node):
    if node.tag == "a":
        return "href" in node.attrs
    return node.tag in NATIVE_INTERACTIVE


def check_click_handlers(doc, out):
    for node in doc.nodes:
        if not node.exposed or natively_interactive(node):
            continue
        handler = next((name for name in POINTER_HANDLERS if node.attrs.get(name, "").strip()), None)
        if handler is None:
            continue
        ancestor = node.parent
        while ancestor is not None and not (ancestor.tag in ("a", "button", "label", "summary")
                                            and natively_interactive(ancestor)):
            ancestor = ancestor.parent
        if ancestor is not None or any(
                natively_interactive(item) and item.tag not in ("form", "label", "details", "dialog")
                for item in descendants(node)):
            continue  # a real control inside or around it gives keyboard users a way in
        has_role = role_of(node) not in (None, *NO_SEMANTICS)
        focusable = integer(node.attrs.get("tabindex", "")) is not None
        if has_role and focusable:
            continue
        gaps = []
        if not focusable:
            gaps.append("no tabindex, so the keyboard cannot reach it (SC 2.1.1)")
        if not has_role:
            gaps.append("no role, so assistive technology does not announce a control (SC 4.1.2)")
        out.append(finding(
            "WEB-A11Y-009", "medium", node, f"{handler} on a non-interactive <{node.tag}> with " + " and ".join(gaps),
            "Use a <button> or a link. If the element must stay, add a role, tabindex=\"0\" and a key handler."))


def check_viewport(doc, out):
    for node in doc.nodes:
        if node.tag != "meta" or node.inert or node.foreign:
            continue
        if node.attrs.get("name", "").strip().lower() != "viewport":
            continue
        properties = {}
        for part in re.split(r"[,;]", node.attrs.get("content", "")):
            key, separator, value = part.partition("=")
            if separator:
                properties[key.strip().lower()] = value.strip().lower()
        problems = []
        scalable = properties.get("user-scalable")
        if scalable is not None:
            number = float(scalable) if NUMBER.fullmatch(scalable) else None
            if scalable == "no" or (number is not None and -1 < number < 1):
                problems.append(f"user-scalable={scalable}")
        maximum = properties.get("maximum-scale")
        if maximum is not None:
            number = float(maximum) if NUMBER.fullmatch(maximum) else None
            if number is not None and 0 <= number < 2:
                problems.append(f"maximum-scale={maximum}")
        if problems:
            out.append(finding(
                "WEB-A11Y-010", "high", node,
                f"viewport meta sets {' and '.join(problems)}, which stops users zooming to 200% (SC 1.4.4)",
                "Remove user-scalable=no and any maximum-scale below 2."))


def check_autoplay(doc, out):
    for node in doc.nodes:
        if node.tag not in ("audio", "video") or node.inert or node.foreign:
            continue
        if "autoplay" in node.attrs and "muted" not in node.attrs and "controls" not in node.attrs:
            out.append(finding(
                "WEB-A11Y-011", "medium", node,
                f"<{node.tag}> autoplays with sound and has neither controls nor muted (SC 1.4.2 fails if the audio "
                "runs longer than 3 seconds and the page offers no other way to pause or mute it)",
                "Drop autoplay, or add muted, or add controls so the user can stop the sound."))


def check_tables(doc, out):
    for node in doc.nodes:
        if node.tag != "table" or not node.exposed or role_of(node) in ("presentation", "none"):
            continue
        rows, widest, headers = 0, 0, False
        work = [child for child in reversed(node.children) if isinstance(child, Node)]
        cells_in_row = {}
        while work:
            current = work.pop()
            if current.tag == "table":
                continue  # a nested table is audited on its own
            if current.tag == "tr":
                rows += 1
            if current.tag in ("td", "th"):
                row = current.parent
                cells_in_row[id(row)] = cells_in_row.get(id(row), 0) + 1
                widest = max(widest, cells_in_row[id(row)])
            if current.tag == "th" or role_of(current) in ("columnheader", "rowheader") or (
                    current.tag == "td" and ("headers" in current.attrs or "scope" in current.attrs)):
                headers = True
            work.extend(child for child in reversed(current.children) if isinstance(child, Node))
        if rows >= 2 and widest >= 2 and not headers:
            out.append(finding(
                "WEB-A11Y-012", "medium", node,
                f"table with {rows} rows has only td cells and no th, so no cell is exposed as a header (SC 1.3.1 "
                "fails if this is a data table)",
                "Mark header cells with <th> (and scope where needed). If the table is only layout, add "
                "role=\"presentation\"."))


def check_iframes(doc, out):
    for node in doc.nodes:
        if node.tag != "iframe" or not node.exposed or role_of(node) in ("presentation", "none"):
            continue
        tabindex = integer(node.attrs.get("tabindex", ""))
        if tabindex is not None and tabindex < 0:
            continue
        name, _, missing = accessible_name(node, doc)
        if not name:
            out.append(finding(
                "WEB-A11Y-013", "medium", node,
                f"iframe has no title{broken(missing)}, so the frame has no accessible name (SC 4.1.2)",
                "Add a title attribute that says what the frame contains."))


def text_size(node, style):
    """True for large-scale text, False for normal, None when the inline style does not decide it."""
    if "font" in style or "font-size" not in style:
        return None
    match = FONT_SIZE.fullmatch(style["font-size"][0].strip().lower())
    if not match:
        return None
    points = float(match.group(1)) * (0.75 if match.group(2) == "px" else 1)
    if points >= 18:
        return True
    if points < 14:
        return False
    weight = style.get("font-weight", ("",))[0].strip().lower()
    if weight == "bold" or (weight.isdigit() and int(weight) >= 700):
        return True
    if (weight == "normal" or weight.isdigit()) and node.tag not in ("b", "strong", "th", "h1", "h2", "h3", "h4",
                                                                      "h5", "h6"):
        return False
    return None


def check_contrast(doc, out):
    for node in doc.nodes:
        if node.foreign or node.inert or node.unrendered or "style" not in node.attrs:
            continue
        if "disabled" in node.attrs or node.attrs.get("aria-disabled", "").strip().lower() == "true":
            continue
        if not any(isinstance(child, str) and normalize(child) for child in node.children):
            continue
        style = style_of(node)
        if "color" not in style or not ("background-color" in style or "background" in style):
            continue
        if any(name in style for name in ("opacity", "filter", "mix-blend-mode", "-webkit-text-fill-color",
                                          "background-clip", "-webkit-background-clip")):
            continue
        if style.get("background-image", ("none",))[0].strip().lower() != "none":
            continue
        layers = [name for name in style if name in ("background", "background-color")]
        if len(layers) == 2 and style["background"][1] != style["background-color"][1]:
            continue
        foreground, background = parse_color(style["color"][0]), parse_color(style[layers[-1]][0])
        if foreground is None or background is None:
            continue
        ratio = contrast_ratio(foreground, background)
        large = text_size(node, style)
        shown = f"{int(ratio * 100) / 100:.2f}:1"
        colours = f"{style['color'][0]} on {style[layers[-1]][0]}"
        fix = "Darken or lighten one of the two colours until the ratio reaches 4.5:1 (3:1 for large text)."
        if ratio < 3:
            out.append(finding(
                "WEB-A11Y-014", "high", node,
                f"inline colours {colours} give a contrast ratio of {shown}, below 3:1, the minimum for any text "
                "size (SC 1.4.3)", fix))
        elif ratio < 4.5 and large is not True:
            tail = ("below the 4.5:1 this text size needs" if large is False else
                    "below 4.5:1; that passes only if the text is large, 18pt or 14pt bold")
            out.append(finding(
                "WEB-A11Y-014", "medium", node,
                f"inline colours {colours} give a contrast ratio of {shown}, {tail} (SC 1.4.3)", fix))


def sequentially_focusable(node):
    tabindex = integer(node.attrs.get("tabindex", ""))
    if tabindex is not None:
        return tabindex >= 0
    if node.tag in ("button", "input", "select", "textarea"):
        return "disabled" not in node.attrs and not node.disabled
    if node.tag in ("a", "area"):
        return "href" in node.attrs
    if node.tag in ("audio", "video"):
        return "controls" in node.attrs
    if node.tag == "summary":
        return True
    return node.attrs.get("contenteditable", "false").strip().lower() in ("", "true", "plaintext-only")


def closed_overlay(node):
    """The aria-hidden ancestor looks like a dialog, menu or drawer that a stylesheet keeps closed."""
    owner = node
    while owner is not None and owner.attrs.get("aria-hidden", "").strip().lower() != "true":
        owner = owner.parent
    if owner is None or owner is node:
        return False
    return (role_of(owner) in ("dialog", "alertdialog") or integer(owner.attrs.get("tabindex", "")) == -1
            or bool(OVERLAY_CLASSES & set(owner.attrs.get("class", "").lower().split())))


def check_hidden_focus(doc, out):
    for node in doc.nodes:
        if not node.aria_hidden or node.unrendered or node.foreign or not sequentially_focusable(node):
            continue
        own = node.attrs.get("aria-hidden", "").strip().lower() == "true"
        if closed_overlay(node):
            out.append(finding(
                "WEB-A11Y-015", "low", node,
                f"focusable <{node.tag}> sits inside a dialog, menu or drawer marked aria-hidden=\"true\": this "
                "fails only if the container is displayed while aria-hidden, which a stylesheet usually prevents "
                "for a closed overlay (SC 4.1.2)",
                "Check the closed state in a browser: the container should be display:none or inert, and "
                "aria-hidden should be removed when it opens."))
            continue
        out.append(finding(
            "WEB-A11Y-015", "medium", node,
            f"focusable <{node.tag}> " + ("has" if own else "sits inside an element with")
            + " aria-hidden=\"true\": the keyboard reaches it but assistive technology announces nothing (SC 4.1.2)",
            "Remove aria-hidden, or take the element out of the tab order with tabindex=\"-1\", disabled, or the "
            "hidden attribute."))


def check_roles(doc, out):
    for node in doc.nodes:
        if node.inert:  # hidden content is still checked: a role typo does not depend on visibility
            continue
        value = node.attrs.get("role", "")
        tokens = value.lower().split()
        if not tokens or TEMPLATE_SYNTAX.search(value) or role_of(node) is not None:
            continue
        abstract = [token for token in tokens if token in ABSTRACT_ROLES]
        reason = (f"role=\"{value}\" is an abstract role that authors must not use" if abstract else
                  f"role=\"{value}\" is not a WAI-ARIA role")
        out.append(finding(
            "WEB-A11Y-016", "medium", node,
            f"{reason}; browsers ignore it and fall back to the element's native role (SC 4.1.2 fails when the "
            "role you meant is therefore missing)",
            "Use a defined role (check for a typo), or remove the attribute and use the matching HTML element."))


CHECKS = (check_images, check_form_controls, check_commands, check_page, check_headings, check_duplicate_ids,
          check_tabindex, check_click_handlers, check_viewport, check_autoplay, check_tables, check_iframes,
          check_contrast, check_hidden_focus, check_roles)


def manual_checks(doc):
    """What this run could not decide, chosen from what the file contains."""
    tags = {node.tag for node in doc.nodes}
    notes = [
        "Keyboard: reach and operate every control, watch the focus order and the focus indicator, look for traps "
        "(SC 2.1.1, 2.1.2, 2.4.3, 2.4.7).",
        "Accuracy: this run checks that alt text, labels, titles and link text exist, not that they are right "
        "(SC 1.1.1, 2.4.2, 2.4.4, 2.4.6).",
        "Contrast: only literal inline colour pairs were measured; measure text styled by CSS rules, text over "
        "images and control borders in a browser (SC 1.4.3, 1.4.11).",
    ]
    if "script" in tags or any("-" in tag for tag in tags):
        notes.append("Scripts or custom elements are present: content, names, roles and event handlers they add "
                     "are invisible here; audit the rendered DOM as well.")
    if tags & {"audio", "video"}:
        notes.append("Media: captions, audio description and the length of any autoplaying sound "
                     "(SC 1.2.2, 1.2.5, 1.4.2).")
    if tags & {"form", "input", "select", "textarea"}:
        notes.append("Forms: error messages, instructions and whether each visible label matches its accessible "
                     "name (SC 3.3.1, 3.3.2, 2.5.3).")
    if doc.skipped:
        notes.append(f"Hidden: {doc.skipped} elements are hidden in the markup or sit inside template, noscript, "
                     "textarea or iframe content, and were not audited; audit the state where they are shown.")
    if not doc.is_page:
        notes.append("Fragment: no doctype, html, head or body was found, so the page language (004) and title "
                     "(005) were not checked.")
        if FRONT_MATTER.match(doc.source) or UNRENDERED.search(SCRIPT_BODY.sub("", doc.source)):
            notes.append("Template: the file starts with front matter or contains {{ }} or {% %} tags, so it looks "
                         "like an unrendered template; audit the rendered page, where the layout and the values "
                         "are filled in.")
    if doc.unnamed_hooked >= 3 and doc.unnamed_hooked * 2 >= doc.unnamed:
        notes.append(f"Localisation: {doc.unnamed_hooked} of the {doc.unnamed} controls reported without a name "
                     "carry a localisation hook such as data-l10n-id or data-i18n, so their names may be filled in "
                     "at run time; audit the rendered DOM before fixing them.")
    return notes


def read_text(path):
    try:
        if path == "-":
            data = sys.stdin.buffer.read()
        else:
            with open(path, "rb") as handle:
                data = handle.read()
    except OSError as error:
        raise InputError(f"cannot read {path}: {error}")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise InputError(f"{path} starts with a UTF-16 byte order mark but is not valid UTF-16")
    if b"\x00" in data:
        raise InputError(f"{path} looks like a binary file, not HTML")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def parse(text):
    if not text.strip():
        raise InputError("the input is empty")
    builder = TreeBuilder()
    try:
        builder.feed(text)
        builder.close()
    except (AssertionError, RecursionError, ValueError) as error:
        raise InputError(f"the markup could not be parsed: {error}")
    doc = Document(builder)
    if not doc.has_html or (builder.xml and not any(node.tag == "html" for node in doc.nodes)):
        raise InputError("no HTML elements found; this does not look like an HTML file")
    return doc


def lint(text):
    """Return (findings, document) for one HTML source string."""
    doc = parse(text)
    doc.source = text
    results = []
    for check in CHECKS:
        check(doc, results)
    results = [item for item in results
               if not (item["id"] == "WEB-A11Y-001" and id(item["_node"]) in doc.covered)]
    unnamed = [item["_node"] for item in results if item["id"] in ("WEB-A11Y-002", "WEB-A11Y-003")]
    doc.unnamed = len(unnamed)
    doc.unnamed_hooked = sum(1 for node in unnamed if any(hook in node.attrs for hook in L10N_HOOKS))
    results.sort(key=lambda item: (item["_line"], item["id"], item["message"]))
    for item in results:
        del item["_line"], item["_node"]
    return results, doc


def build_report(findings, fail_on, extra):
    counts = {name: 0 for name in reversed(SEVERITIES)}
    for item in findings:
        counts[item["severity"]] += 1
    failed = fail_on != "none" and any(
        SEVERITIES.index(item["severity"]) >= SEVERITIES.index(fail_on) for item in findings)
    report = {"tool": "a11y_lint"}
    report.update(extra)
    report["summary"] = {"findings": len(findings), "by_severity": counts, "fail_on": fail_on, "failed": failed}
    report["findings"] = findings
    return report, failed


def audit(path, fail_on):
    """The report for one file, or {"file", "error"} when it cannot be used."""
    try:
        findings, doc = lint(read_text(path))
    except InputError as error:
        return {"file": path, "error": str(error)}
    extra = {"file": path, "scope": "page" if doc.is_page else "fragment", "elements": len(doc.nodes),
             "skipped_elements": doc.skipped}
    report, _ = build_report(findings, fail_on, extra)
    report["manual_checks"] = manual_checks(doc)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Audit HTML files for accessibility failures decidable from markup. Reads the files only; "
                    "loads no stylesheets, runs no scripts.")
    parser.add_argument("html", nargs="+",
                        help="path to an HTML file or a saved rendered page (or - for stdin); several paths give "
                             "one report per file under `files` and one overall summary")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    reports = [audit(path, args.fail_on) for path in args.html]
    if len(reports) == 1:
        report = reports[0]
        if "error" in report:
            print(json.dumps({"tool": "a11y_lint", "error": report["error"]}, indent=2))
            return 2
        print(json.dumps(report, indent=2))
        return 1 if report["summary"]["failed"] else 0
    counts = {name: 0 for name in reversed(SEVERITIES)}
    for report in reports:
        report.pop("tool", None)
        for name, count in report.get("summary", {}).get("by_severity", {}).items():
            counts[name] += count
    failed = any(report.get("summary", {}).get("failed") for report in reports)
    unusable = sum(1 for report in reports if "error" in report)
    summary = {"files": len(reports), "unusable": unusable, "findings": sum(counts.values()),
               "by_severity": counts, "fail_on": args.fail_on, "failed": failed}
    print(json.dumps({"tool": "a11y_lint", "summary": summary, "files": reports}, indent=2))
    return 1 if failed else 2 if unusable else 0


if __name__ == "__main__":
    sys.exit(main())
