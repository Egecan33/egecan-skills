"""Tests for the html-accessibility-audit script.

Every check id has a failing control (the id is reported) and a passing
control (it is not). False-positive traps, parser edge cases, the contrast
arithmetic, CLI exit codes and the sample commands shown in SKILL.md are
covered as well.
"""

import ast
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "html-accessibility-audit"
SCRIPT = SKILL / "scripts" / "a11y_lint.py"
BANNED_IMPORTS = {
    "subprocess", "socket", "ssl", "urllib.request", "http.client", "ftplib", "smtplib", "telnetlib",
    "asyncio", "multiprocessing", "ctypes", "shutil", "tempfile", "webbrowser",
}
BANNED_OS = {"system", "popen", "remove"}


def load():
    # Keep the skill folder free of __pycache__: it is copied as it is.
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("web_a11y_lint", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


a11y_lint = load()


def findings(text):
    return a11y_lint.lint(text)[0]


def ids(text):
    return sorted(item["id"][-3:] for item in findings(text))


def run_cli(*args, stdin=None, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=cwd,
                          capture_output=True, timeout=60)


def page(body, head="<title>Tea prices</title>", attrs=' lang="en"'):
    return f"<!doctype html>\n<html{attrs}>\n<head>{head}</head>\n<body>\n{body}\n</body>\n</html>\n"


# check id: (failing input, passing input)
CONTROLS = {
    "WEB-A11Y-001": ('<img src="tin.jpg">', '<img src="tin.jpg" alt="Tin of oolong">'),
    "WEB-A11Y-002": ('<input type="text" name="q">', '<label for="q">Search</label><input type="text" id="q">'),
    "WEB-A11Y-003": ('<button><svg viewBox="0 0 1 1"><path d="M0 0"/></svg></button>',
                     '<button aria-label="Close"><svg viewBox="0 0 1 1"><path d="M0 0"/></svg></button>'),
    "WEB-A11Y-004": (page("<p>Tea</p>", attrs=""), page("<p>Tea</p>")),
    "WEB-A11Y-005": (page("<p>Tea</p>", head=""), page("<p>Tea</p>")),
    "WEB-A11Y-006": ("<h1>Teas</h1><h3>Oolong</h3>", "<h1>Teas</h1><h2>Oolong</h2>"),
    "WEB-A11Y-007": ('<label for="n">Name</label><input id="n"><input id="n" aria-label="Other">',
                     '<label for="n">Name</label><input id="n"><input id="m" aria-label="Other">'),
    "WEB-A11Y-008": ('<a href="/sale" tabindex="2">Sale</a>', '<a href="/sale" tabindex="0">Sale</a>'),
    "WEB-A11Y-009": ('<div onclick="go()">Open</div>', '<div onclick="go()" role="button" tabindex="0">Open</div>'),
    "WEB-A11Y-010": ('<p>t</p><meta name="viewport" content="width=device-width, user-scalable=no">',
                     '<p>t</p><meta name="viewport" content="width=device-width, initial-scale=1">'),
    "WEB-A11Y-011": ('<video src="a.mp4" autoplay></video>', '<video src="a.mp4" autoplay muted></video>'),
    "WEB-A11Y-012": ("<table><tr><td>Tea</td><td>Price</td></tr><tr><td>Oolong</td><td>12</td></tr></table>",
                     "<table><tr><th>Tea</th><th>Price</th></tr><tr><td>Oolong</td><td>12</td></tr></table>"),
    "WEB-A11Y-013": ('<iframe src="/map"></iframe>', '<iframe src="/map" title="Map"></iframe>'),
    "WEB-A11Y-014": ('<p style="color:#999;background-color:#fff">Tea</p>',
                     '<p style="color:#595959;background-color:#fff">Tea</p>'),
    "WEB-A11Y-015": ('<div aria-hidden="true"><a href="/x">Offers</a></div>',
                     '<div aria-hidden="true"><a href="/x" tabindex="-1">Offers</a></div>'),
    "WEB-A11Y-016": ('<nav role="navigaton">x</nav>', '<nav role="navigation">x</nav>'),
    "WEB-A11Y-017": ('<a href="/guide">click here</a>', '<a href="/guide">Read the brewing guide</a>'),
}

# (name, input, exact list of reported check numbers). Empty list: a false-positive trap.
CASES = [
    # 001 images
    ("decorative roles and aria-hidden", '<img src="a" role="presentation"><img src="b" role="none">'
                                         '<img src="c" aria-hidden="true">', []),
    ("empty alt is decoration", '<img src="a" alt=""><img src="b" alt>', []),
    ("title names an img without alt", '<img src="a" title="Sales chart">', []),
    ("hidden tracking pixels", '<img src="p.gif" style="display:none"><img src="q.gif" hidden>', []),
    ("noscript pixel", '<p>t</p><noscript><img src="p.gif"><iframe src="x"></iframe></noscript>', []),
    ("uppercase markup", '<IMG SRC="a" ALT="Dog">', []),
    ("first duplicate attribute wins", '<img alt="A" alt="">', []),
    ("picture", '<picture><source srcset="a.webp"><img src="a.png" alt="A"></picture>', []),
    ("image button", '<input type="image" src="go.png"><input type="image" src="go.png" alt="Go">', ["001"]),
    ("image map area", '<map name="m"><area href="/a" coords="0,0,1,1"><area href="/b" alt="B"></map>', ["001"]),
    ("role img takes no name from content", '<div role="img">chart</div><span role="img" aria-label="Smile">:)</span>',
     ["001"]),
    ("svg role img", '<p>t</p><svg role="img"><path d="M0 0"/></svg><svg role="img"><title>Logo</title></svg>',
     ["001"]),
    ("svg named by its own title id", '<p>t</p><svg role="img" aria-labelledby="t"><title id="t">Logo</title></svg>',
     []),
    # 002 form controls
    ("hidden input", '<form><input type="hidden" name="token" value="x"></form>', []),
    ("wrapping label", "<label>Name <input></label>", []),
    ("wrapping label with no text", '<label><input type="checkbox"></label>', ["002"]),
    ("option text is not label text", "<label><select><option>Small</option></select></label>", ["002"]),
    ("label for wrong id", '<label for="m">Name</label><input id="n">', ["002"]),
    ("label hidden by css still names", '<label for="q" style="display:none">Search</label><input id="q">', []),
    ("empty label used as css toggle", '<input type="checkbox" id="c"><label for="c"></label>', ["002"]),
    ("bare text next to a radio", '<input type="radio" name="x" value="1"> Yes', ["002"]),
    ("title names a control", '<input title="Search">', []),
    ("placeholder counts as a name", '<input placeholder="Search">', []),
    ("blank aria-label", '<input aria-label="  ">', ["002"]),
    ("aria-labelledby resolves", '<span id="a">Name</span><input aria-labelledby="a">', []),
    ("aria-labelledby to a missing id", '<input aria-labelledby="nope">', ["002"]),
    ("aria-labelledby with one live id", '<span id="a">Name</span><input aria-labelledby="nope a">', []),
    ("aria-labelledby to hidden text", '<a href="/c" aria-labelledby="c1"></a><span id="c1" hidden>Cart</span>', []),
    ("select and textarea", '<label for="s">Size</label><select id="s"><option>S</option></select>'
                            '<textarea aria-label="Note"></textarea>', []),
    ("textarea content is text", "<label>Note <textarea><img src=x><input></textarea></label>", []),
    ("div textbox takes no name from content", '<div role="textbox" contenteditable="true">draft</div>', ["002"]),
    ("button with switch role", '<button role="switch" aria-checked="true">Dark mode</button>', []),
    # 003 buttons and links
    ("input buttons with values", '<input type="submit" value="Send"><input type="button" value="Go">'
                                  '<input type="reset">', []),
    ("submit default label", '<input type="submit">', []),
    ("button input without value", '<input type="button">', ["003"]),
    ("submit with empty value", '<input type="submit" value="">', ["003"]),
    ("decorative image beside link text", '<a href="/"><img src="h.png" alt=""> Home</a>', []),
    ("image is the link name", '<button><img src="s.png" alt="Save"></button>', []),
    ("image link without alt is one finding", '<a href="/x"><img src="a.png"></a>', ["003"]),
    ("non-breaking space only", "<button>&nbsp;</button>", ["003"]),
    ("zero-width space only", "<button>&#8203;</button>", ["003"]),
    ("hidden icon plus screen-reader text", '<button><i aria-hidden="true">x</i><span class="sr">Close</span></button>',
     []),
    ("only aria-hidden text", '<button><span aria-hidden="true">x</span></button>', ["003"]),
    ("custom element content is unknown", '<button><my-icon name="x"></my-icon></button>', []),
    ("anchor without href", '<a id="top"></a><a name="x"></a><p>t</p>', []),
    ("svg title names a button", '<button><svg><title>Close</title><path d="M0 0"/></svg></button>', []),
    ("svg text names a link", '<a href="/"><svg><text>Home</text></svg></a>', []),
    ("links inside svg are not audited", '<p>t</p><svg><a href="/x"><path d="M0 0"/></a></svg>', []),
    ("title names a button or link", '<button title="Close"></button><a href="/" title="Home"><i class="i"></i></a>',
     []),
    ("title on the icon inside", '<a href="/"><i class="i" title="Home"></i></a>', []),
    ("role button on a without href", '<a role="button" tabindex="0">Open</a><a role="button" tabindex="0"></a>',
     ["003"]),
    ("second a closes the first", '<a href="/1"><a href="/2">Two</a>', ["003"]),
    ("iframe fallback content", '<iframe title="Map" src="m"><img src=x><a href="/m"></a></iframe>', []),
    ("inert subtree", "<p>t</p><div inert><button></button><img src=x></div>", []),
    ("two fields in one label", "<label>Range <input><input></label>", ["002"]),
    ("label named by an image", '<input type="checkbox" id="a"><label for="a"><img src="x" alt="Agree"></label>', []),
    ("legend does not name a radio", '<fieldset><legend>Size</legend><input type="radio" name="s"> S</fieldset>',
     ["002"]),
    ("aria-labelledby to an image", '<img id="i" src="x" alt="Agree"><input type="checkbox" aria-labelledby="i">', []),
    ("aria-labelledby to itself", '<button id="b" aria-labelledby="b">Save</button>', []),
    ("aria-labelledby cycle ends", '<button id="a" aria-labelledby="b"></button><span id="b" aria-labelledby="a"></span>',
     ["003"]),
    ("meter and progress are not fields", '<meter value="0.5"></meter><progress></progress>', []),
    ("button with an empty-alt image", '<button><img src="x" alt=""></button>', ["003"]),
    ("whitespace alt in a link", '<a href="/x"><img src="a.png" alt=" "></a>', ["003"]),
    ("symbol-only names are names", "<button>\u2715</button><a href=\"/x\">&rarr;</a>", []),
    ("nested controls are both reported", '<a href="/x"><button></button></a>', ["003", "003"]),
    ("page hidden before hydration", '<html lang="en"><head><title>T</title></head><body style="display:none">'
                                     '<img src="x"><button></button></body></html>', []),
    # 004 and 005 page level
    ("fragment gets no page checks", "<div><h2>Card</h2><p>t</p></div>", []),
    ("page with nothing", "<html><body><p>t</p></body></html>", ["004", "005"]),
    ("xml:lang alone", '<html xml:lang="en"><head><title>T</title></head><body></body></html>', ["004"]),
    ("empty lang", '<html lang=""><head><title>T</title></head></html>', ["004"]),
    ("whitespace title", '<html lang="en"><head><title> </title></head></html>', ["005"]),
    ("svg title is not the page title", page("<svg><title>Icon</title></svg>", head=""), ["005"]),
    ("uppercase page", "<!DOCTYPE HTML><HTML LANG=\"tr\"><HEAD><TITLE>Sayfa</TITLE></HEAD><BODY></BODY></HTML>", []),
    # 006 headings
    ("going back up may skip", "<h1>a</h1><h2>b</h2><h3>c</h3><h2>d</h2><h3>e</h3><h4>f</h4><h2>g</h2>", []),
    ("aria-level", '<h1>a</h1><div role="heading" aria-level="2">b</div><h3>c</h3>', []),
    ("hidden heading", "<h1>a</h1><h4 hidden>x</h4><h2>b</h2>", []),
    ("heading with another role", '<h1>a</h1><h4 role="presentation">x</h4><h2>b</h2>', []),
    # 007 duplicate ids
    ("unreferenced duplicate", '<div id="a"></div><div id="a"></div><p>t</p>', []),
    ("second duplicate loses its label", '<label for="a">A</label><input id="a"><div><input id="a"></div>',
     ["002", "007"]),
    # 008 tabindex
    ("zero, negative and broken tabindex", '<div tabindex="0" role="button" aria-label="x"></div>'
                                           '<div tabindex="-1">y</div><div tabindex="abc">z</div>', []),
    ("tabindex with trailing junk or sign", '<a href="/s" tabindex="2px">Sale</a><a href="/t" tabindex="+3">Tea</a>',
     ["008", "008"]),
    # 009 click handlers
    ("empty handler", '<div onclick="">x</div><div onclick>y</div>', []),
    ("framework click attributes", '<div (click)="go()">x</div>\n<div @click="go">y</div>', ["009", "009"]),
    ("clickable inside aria-hidden is a focus problem", '<div onclick="f()" tabindex="0" role="button" '
                                                        'aria-hidden="true">x</div>', ["015"]),
    ("role without tabindex", '<div onclick="f()" role="button">Go</div>', ["009"]),
    ("native controls", '<button onclick="f()">Go</button><a href="/" onclick="f()">Home page</a>'
                        '<label onclick="f()">x</label>', []),
    ("card with a real link inside", '<div onclick="go()"><h2>T</h2><a href="/t">Read the story</a></div>', []),
    ("span inside a button", '<button><span onclick="f()">Go</span></button>', []),
    ("a without href", '<a onclick="f()">Open</a>', ["009"]),
    ("presentational backdrop", '<div role="presentation" onclick="closeIt()"></div>', ["009"]),
    ("jsx-style attribute", "<div onClick={go}>x</div>", ["009"]),
    ("unclosed p before the div", '<p>one<div onclick="f()">two</div>', ["009"]),
    # 010 viewport
    ("scale of exactly 2", '<p>t</p><meta name="viewport" content="maximum-scale=2.0">', []),
    ("negative maximum-scale is dropped", '<p>t</p><meta name="viewport" content="maximum-scale=-1">', []),
    ("generous viewport", '<p>t</p><meta name="viewport" content="width=device-width, maximum-scale=5, '
                          'user-scalable=yes">', []),
    ("user-scalable=0 and name case", '<p>t</p><meta name="VIEWPORT" content="user-scalable=0">', ["010"]),
    ("semicolon separators", '<p>t</p><meta name="viewport" content="width=device-width; maximum-scale=1.0">',
     ["010"]),
    ("viewport inside a template", '<p>t</p><template><meta name="viewport" content="user-scalable=no"></template>',
     []),
    ("two viewport metas", '<p>t</p><meta name="viewport" content="user-scalable=no">\n'
                           '<meta name="viewport" content="maximum-scale=1">', ["010", "010"]),
    # 011 autoplay
    ("muted or controls", "<video autoplay muted></video><audio controls autoplay></audio><video></video>", []),
    ("hidden audio still plays", '<audio autoplay hidden src="a.mp3"></audio>', ["011"]),
    # 012 tables
    ("layout table with role", '<table role="presentation"><tr><td>a</td><td>b</td></tr>'
                               "<tr><td>c</td><td>d</td></tr></table>", []),
    ("single row", "<table><tr><td>a</td><td>b</td></tr></table>", []),
    ("single column", "<table><tr><td>a</td></tr><tr><td>b</td></tr></table>", []),
    ("implied end tags with th", "<table><tr><th>a<th>b<tr><td>c<td>d</table>", []),
    ("implied end tags without th", "<table><tr><td>a<td>b<tr><td>c<td>d</table>", ["012"]),
    ("thead made of td", "<table><thead><tr><td>A</td><td>B</td></tr></thead>"
                         "<tbody><tr><td>1</td><td>2</td></tr></tbody></table>", ["012"]),
    ("header roles on cells", '<table><tr><td role="columnheader">A</td><td role="columnheader">B</td></tr>'
                              "<tr><td>1</td><td>2</td></tr></table>", []),
    ("th of a nested table does not count", "<table><tr><td><table><tr><th>h</th><th>i</th></tr>"
                                            "<tr><td>1</td><td>2</td></tr></table></td><td>x</td></tr>"
                                            "<tr><td>a</td><td>b</td></tr></table>", ["012"]),
    ("caption without th", "<table><caption>P</caption><tr><td>a</td><td>b</td></tr>"
                           "<tr><td>c</td><td>d</td></tr></table>", ["012"]),
    # 013 iframes
    ("hidden or unfocusable frames", '<p>t</p><iframe src="x" style="display: none"></iframe>'
                                     '<iframe src="y" hidden></iframe><iframe src="z" tabindex="-1"></iframe>', []),
    ("aria-label on iframe", '<iframe src="x" aria-label="Advert"></iframe>', []),
    ("empty iframe title", '<iframe src="x" title=""></iframe>', ["013"]),
    # 014 contrast
    ("black on white", '<p style="color:#000;background-color:#fff">t</p>', []),
    ("#777 on white fails 4.5", '<p style="color:#777;background-color:#fff">t</p>', ["014"]),
    ("#767676 on white passes", '<p style="color:#767676;background:#fff">t</p>', []),
    ("only one colour given", '<p style="color:#eee">t</p><p style="background-color:#111">t</p>', []),
    ("named colour", '<p style="color:white;background-color:#fff">t</p>', []),
    ("css variable", '<p style="color:var(--ink);background-color:#fff">t</p>', []),
    ("alpha colour", '<p style="color:rgba(255,255,255,0.5);background-color:#fff">t</p>'
                     '<p style="color:#fff8;background-color:#fff">t</p>', []),
    ("opaque 8-digit hex", '<p style="color:#ffffffff;background-color:#fff">t</p>', ["014"]),
    ("rgb functions", '<p style="color:rgb(255, 255, 255);background-color:rgb(250 250 250)">t</p>', ["014"]),
    ("rgb percentages", '<p style="color:rgb(100%,100%,100%);background-color:rgb(100% 100% 100% / 100%)">t</p>',
     ["014"]),
    ("text only in children", '<div style="color:#fff;background-color:#fff"><p>t</p></div>', []),
    ("background image in shorthand", '<p style="color:#fff;background:#fff url(a.png)">t</p>', []),
    ("background-image property", '<p style="color:#fff;background-color:#fff;background-image:url(a.png)">t</p>', []),
    ("semicolon inside url()", '<p style="background-image:url(data:image/png;base64,AA==);color:#fff;'
                               'background-color:#fff">t</p>', []),
    ("opacity", '<p style="color:#fff;background-color:#fff;opacity:.5">t</p>', []),
    ("large text passes at 3:1", '<p style="color:#888;background-color:#fff;font-size:24px">t</p>', []),
    ("large text below 3:1", '<p style="color:#ccc;background-color:#fff;font-size:40px">t</p>', ["014"]),
    ("14pt bold is large", '<p style="color:#888;background-color:#fff;font-size:14pt;font-weight:700">t</p>', []),
    ("14pt normal is not", '<p style="color:#888;background-color:#fff;font-size:14pt;font-weight:400">t</p>',
     ["014"]),
    ("relative font size is unknown", '<p style="color:#888;background-color:#fff;font-size:2em">t</p>', ["014"]),
    ("important beats later", '<p style="color:#000 !important;color:#fff;background-color:#fff">t</p>', []),
    ("later shorthand wins", '<p style="background-color:#000;background:#fff;color:#fff">t</p>', ["014"]),
    ("mixed importance is not guessed", '<p style="background:#000 !important;background-color:#fff;color:#fff">t</p>',
     []),
    ("hidden text", '<p hidden style="color:#fff;background-color:#fff">t</p>', []),
    ("disabled control", '<button disabled style="color:#aaa;background-color:#fff">Save</button>', []),
    ("aria-hidden text is still visible", '<span aria-hidden="true" style="color:#fff;background-color:#fff">x</span>',
     ["014"]),
    ("whitespace is not text", '<p style="color:#fff;background-color:#fff"> &nbsp; </p>', []),
    ("important without a space", '<p style="color:#000!important;color:#fff;background-color:#fff">t</p>', []),
    ("legacy font colour is not read", '<font color="#ccc">t</font>', []),
    # 015 aria-hidden
    ("capitals", '<DIV ARIA-HIDDEN="TRUE"><BUTTON>x</BUTTON></DIV>', ["015"]),
    ("not focusable inside aria-hidden", '<div aria-hidden="true"><button tabindex="-1">x</button>'
                                         '<button disabled>y</button><a>z</a><input type="hidden"></div>', []),
    ("aria-hidden false", '<div aria-hidden="false"><button>x</button></div>', []),
    ("aria-hidden on the button itself", '<button aria-hidden="true">x</button>', ["015"]),
    ("disabled fieldset", '<div aria-hidden="true"><fieldset disabled><input aria-label="x"></fieldset></div>', []),
    ("editable region", '<div aria-hidden="true" contenteditable>t</div>', ["015"]),
    ("hidden link is not also a vague link", '<div aria-hidden="true"><a href="/x" tabindex="-1">here</a></div>', []),
    # 016 roles
    ("fallback role list", '<div role="foo button" tabindex="0">x</div>', []),
    ("role in capitals", '<div role="Button" tabindex="0">x</div>', []),
    ("abstract role", '<div role="widget">x</div>', ["016"]),
    ("nonstandard text role", '<span role="text">a</span>', ["016"]),
    ("module prefix and empty role", '<section role="doc-chapter" aria-label="c">x</section><div role="">y</div>', []),
    ("template expression", '<div role="{{ role }}">x</div>', []),
    # 017 link text
    ("aria-label gives the purpose", '<a href="/g" aria-label="Brewing guide">click here</a>', []),
    ("punctuation is ignored", '<a href="/g">Read more &raquo;</a>', ["017"]),
    ("longer text is fine", '<a href="/g">Click here to read the guide</a>', []),
    ("words split across blocks", '<a href="/x"><div>Click</div><div>here</div></a>', ["017"]),
    ("generic word inside a real name", '<a href="/x">More about oolong</a>', []),
    # parser
    ("html content ends an unclosed svg", '<svg><path d="M0 0"><p>t</p><img src="x">', ["001"]),
    ("html inside foreignObject", '<p>t</p><svg><foreignObject><img src="x"></foreignObject></svg>', ["001"]),
    ("self-closed iframe swallows the rest, as in a browser", '<p>t</p><iframe src="x" title="m" /><img src="y">', []),
    ("unclosed template", '<p>t</p><template><img src="y">', []),
    ("math", "<p>t <math><mi>x</mi></math></p>", []),
    ("stray less-than signs", '<p>a < b</p><img src=x alt="a<b">', []),
    ("template content", '<p>x</p><template><img src="x"><input><a href="#"></a></template>', []),
    ("script content", '<p>x</p><script>var s = "<img src=x><input>";</script>', []),
    ("comments", "<p>t</p><!-- <img src=x> --><!--[if IE]><img src=y><![endif]-->", []),
    ("unclosed tags at end of file", '<div><p>text<img src=x alt=ok><a href="/x">go home<div', []),
    ("stray end tags", "</div></p></span><p>text</p></body></html></div><img src=x alt=a>", []),
    ("self-closing div", '<div/><a href="/x">Home</a>', []),
    ("processing instruction", '<?php echo "x"; ?><p>t</p>', []),
    ("p inside li with implied ends", '<ul><li><p>a<li><a href="/x"></a></ul>', ["003"]),
    ("details and summary", "<details><summary>More</summary><p>t</p></details>", []),
]


class ControlTests(unittest.TestCase):
    def test_every_documented_check_has_a_control_pair(self):
        documented = set(re.findall(r"WEB-A11Y-\d{3}", a11y_lint.__doc__))
        self.assertEqual(set(CONTROLS), documented)
        self.assertEqual(len(documented), 17)

    def test_failing_and_passing_controls(self):
        for check, (bad, good) in sorted(CONTROLS.items()):
            with self.subTest(check=check, control="failing"):
                self.assertIn(check, {item["id"] for item in findings(bad)})
            with self.subTest(check=check, control="passing"):
                self.assertNotIn(check, {item["id"] for item in findings(good)})

    def test_adversarial_cases_report_exactly_the_expected_checks(self):
        self.assertGreaterEqual(len(CASES), 100)
        for name, text, expected in CASES:
            with self.subTest(case=name):
                self.assertEqual(ids(text), expected)

    def test_finding_shape_and_criterion_in_every_message(self):
        seen = set()
        for bad, _ in CONTROLS.values():
            for item in findings(bad):
                seen.add(item["id"])
                self.assertEqual(list(item), ["id", "severity", "where", "message", "fix"])
                self.assertIn(item["severity"], ("high", "medium", "low", "info"))
                self.assertRegex(item["where"], r"^line \d+ <[a-z0-9:-]+>$")
                self.assertRegex(item["message"], r"SC \d\.\d\.\d")
                self.assertTrue(item["fix"])
        self.assertEqual(seen, set(CONTROLS))

    def test_messages_name_the_documented_criterion(self):
        expected = {
            "001": "1.1.1", "002": "4.1.2", "003": "4.1.2", "004": "3.1.1", "005": "2.4.2", "006": "1.3.1",
            "007": "4.1.2", "008": "2.4.3", "009": "2.1.1", "010": "1.4.4", "011": "1.4.2", "012": "1.3.1",
            "013": "4.1.2", "014": "1.4.3", "015": "4.1.2", "016": "4.1.2", "017": "2.4.4",
        }
        for check, (bad, _) in CONTROLS.items():
            item = next(entry for entry in findings(bad) if entry["id"] == check)
            with self.subTest(check=check):
                self.assertIn("SC " + expected[check[-3:]], item["message"].replace("SC 2.4.4 and", "SC"))
        link = findings('<a href="/x"></a>')[0]
        self.assertIn("SC 2.4.4 and 4.1.2", link["message"])


class DetailTests(unittest.TestCase):
    def test_line_numbers_survive_crlf_and_bom(self):
        text = '﻿<!doctype html>\r\n<html lang="en">\r\n<head><title>T</title></head>\r\n<body><img src="x">'
        raw = text.encode("utf-8")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "page.html"
            path.write_bytes(raw)
            report = json.loads(run_cli(str(path)).stdout)
        self.assertEqual([item["where"] for item in report["findings"]], ["line 4 <img>"])

    def test_missing_labelledby_ids_are_named(self):
        message = findings('<input aria-labelledby="gone also-gone">')[0]["message"]
        self.assertIn("gone, also-gone", message)

    def test_duplicate_id_message_lists_lines(self):
        item = findings('<label for="a">A</label>\n<input id="a">\n<input id="a" title="t">')[0]
        self.assertEqual(item["where"], "line 3 <input>")
        self.assertIn("lines 2, 3", item["message"])

    def test_click_handler_message_says_what_is_missing(self):
        both = findings('<div onclick="f()">x</div>')[0]["message"]
        self.assertIn("SC 2.1.1", both)
        self.assertIn("SC 4.1.2", both)
        role_only = findings('<div onclick="f()" role="button">x</div>')[0]["message"]
        self.assertIn("SC 2.1.1", role_only)
        self.assertNotIn("SC 4.1.2", role_only)
        tabindex_only = findings('<div onclick="f()" tabindex="0">x</div>')[0]["message"]
        self.assertIn("SC 4.1.2", tabindex_only)
        self.assertNotIn("SC 2.1.1", tabindex_only)

    def test_viewport_message_lists_both_problems(self):
        message = findings('<p>t</p><meta name="viewport" content="maximum-scale=1, user-scalable=no">')[0]["message"]
        self.assertIn("user-scalable=no", message)
        self.assertIn("maximum-scale=1", message)

    def test_page_without_html_tag_still_gets_page_checks(self):
        result = findings("<!doctype html>\n<title>Teas</title>\n<p>t</p>")
        self.assertEqual([(item["id"][-3:], item["where"]) for item in result], [("004", "line 1 <html>")])

    def test_placeholder_titles(self):
        for title in ("Untitled Document", "untitled", "New Page 1"):
            with self.subTest(title=title):
                self.assertEqual(ids(page("<p>t</p>", head=f"<title>{title}</title>")), ["005"])
        self.assertEqual(ids(page("<p>t</p>", head="<title>Untitled Goose Recipes</title>")), [])

    def test_abstract_role_message(self):
        self.assertIn("abstract", findings('<div role="landmark">x</div>')[0]["message"])
        self.assertIn("not a WAI-ARIA role", findings('<div role="buton">x</div>')[0]["message"])

    def test_role_list_matches_the_specification_counts(self):
        # WAI-ARIA 1.2 defines 94 roles, 12 of them abstract; `image` is the one extra synonym accepted.
        self.assertEqual(len(a11y_lint.ABSTRACT_ROLES), 12)
        self.assertEqual(len(a11y_lint.ROLES - {"image"}), 82)
        self.assertFalse(a11y_lint.ROLES & a11y_lint.ABSTRACT_ROLES)

    def test_generic_link_with_title_or_description_is_left_alone(self):
        self.assertEqual(ids('<a href="/g" title="Brewing guide">more</a>'), [])
        self.assertEqual(ids('<p id="d">Guide</p><a href="/g" aria-describedby="d">more</a>'), [])

    def test_deep_nesting_does_not_crash(self):
        depth = 5000
        self.assertEqual(ids("<div>" * depth + '<img src="x">' + "</div>" * depth), ["001"])
        self.assertEqual(ids("<button>" + "<span>" * depth + "x" + "</span>" * depth + "</button>"), [])
        self.assertEqual(ids('<a href="/x">' + "<b>" * depth + "</b>" * depth + "</a>"), ["003"])

    def test_large_page_stays_fast_and_ordered(self):
        block = '<div><a href="/x"></a><img src="a"><label>N<input></label></div>\n'
        result = findings(page(block * 3000))
        self.assertEqual(len(result), 6000)
        lines = [int(item["where"].split()[1]) for item in result]
        self.assertEqual(lines, sorted(lines))

    def test_lint_is_deterministic(self):
        text = (SKILL / "assets" / "page.bad.html").read_text(encoding="utf-8")
        self.assertEqual(findings(text), findings(text))


class ContrastTests(unittest.TestCase):
    def test_known_ratios(self):
        ratio = a11y_lint.contrast_ratio
        self.assertAlmostEqual(ratio((0, 0, 0), (255, 255, 255)), 21.0, places=9)
        self.assertAlmostEqual(ratio((255, 255, 255), (0, 0, 0)), 21.0, places=9)
        self.assertAlmostEqual(ratio((0x77, 0x77, 0x77), (255, 255, 255)), 4.48, places=2)
        self.assertAlmostEqual(ratio((0x76, 0x76, 0x76), (255, 255, 255)), 4.54, places=2)
        self.assertAlmostEqual(ratio((0x59, 0x59, 0x59), (255, 255, 255)), 7.0, places=1)
        self.assertAlmostEqual(ratio((255, 0, 0), (255, 255, 255)), 4.0, places=1)
        self.assertEqual(ratio((18, 52, 86), (18, 52, 86)), 1.0)

    def test_relative_luminance_endpoints_and_coefficients(self):
        luminance = a11y_lint.relative_luminance
        self.assertEqual(luminance((0, 0, 0)), 0.0)
        self.assertAlmostEqual(luminance((255, 255, 255)), 1.0, places=9)
        self.assertAlmostEqual(luminance((255, 0, 0)), 0.2126, places=9)
        self.assertAlmostEqual(luminance((0, 255, 0)), 0.7152, places=9)
        self.assertAlmostEqual(luminance((0, 0, 255)), 0.0722, places=9)

    def test_colour_parsing(self):
        parse = a11y_lint.parse_color
        self.assertEqual(parse("#FFF"), (255, 255, 255))
        self.assertEqual(parse(" #0a0B0c "), (10, 11, 12))
        self.assertEqual(parse("#000f"), (0, 0, 0))
        self.assertEqual(parse("rgb(1, 2, 3)"), (1, 2, 3))
        self.assertEqual(parse("RGB(1 2 3 / 1)"), (1, 2, 3))
        self.assertEqual(parse("rgba(300, -5, 127.6, 1.0)"), (255, 0, 128))
        self.assertEqual(parse("rgb(50%, 0%, 100%)"), (128, 0, 255))
        for value in ("#ff", "#12345", "#0008", "#00000080", "red", "transparent", "hsl(0 0% 0%)", "var(--x)",
                      "rgb(0, 0)", "rgb(0, 0, 0, 0.5)", "rgb(0 0 0 / 50%)", "rgb(10%, 20, 30)",
                      "rgb(calc(1 + 2), 0, 0)", "currentColor", "#fff url(a.png)", ""):
            with self.subTest(value=value):
                self.assertIsNone(parse(value))

    def test_severity_and_wording_follow_the_ratio(self):
        low = findings('<p style="color:#999;background-color:#fff">t</p>')[0]
        self.assertEqual(low["severity"], "high")
        self.assertIn("2.84:1", low["message"])
        middle = findings('<p style="color:#777;background-color:#fff">t</p>')[0]
        self.assertEqual(middle["severity"], "medium")
        self.assertIn("4.47:1", middle["message"])  # truncated, never rounded up to a passing figure
        self.assertIn("only if the text is large", middle["message"])
        small = findings('<p style="color:#777;background-color:#fff;font-size:12px">t</p>')[0]
        self.assertIn("this text size needs", small["message"])

    def test_style_parsing(self):
        style = a11y_lint.parse_style("COLOR: #000 ! important; color:#fff; /* c;d */ background : url(a;b) ;;x")
        self.assertEqual(style["color"], ("#000", True))
        self.assertEqual(style["background"], ("url(a;b)", False))
        self.assertEqual(list(style), ["color", "background"])


class InputTests(unittest.TestCase):
    def test_unusable_text_raises_input_error(self):
        for name, text in (
                ("empty", ""), ("whitespace", "  \n\t "), ("json", '{"a": 1, "b": [1, 2]}'),
                ("markdown", "# Title\n\nSome *text* where a < b and c > d.\n"),
                ("python", "def f(x):\n    return x < 3 and x > 1\n"),
                ("xml feed", '<?xml version="1.0"?><rss><channel><title>x</title><link>y</link></channel></rss>'),
                ("svg file", '<svg xmlns="http://www.w3.org/2000/svg"><a href="x"><path/></a></svg>'),
                ("unknown tags only", "<foo><bar>x</bar></foo>")):
            with self.subTest(case=name):
                with self.assertRaises(a11y_lint.InputError):
                    a11y_lint.lint(text)

    def test_doctype_with_no_elements_is_unusable(self):
        with self.assertRaises(a11y_lint.InputError):
            a11y_lint.lint("<!doctype html><!-- nothing here -->")

    def test_skipped_elements_are_counted_and_announced(self):
        hidden = '<html lang="en"><head><title>T</title></head><body hidden><img src="x"><button></button></body></html>'
        result, doc = a11y_lint.lint(hidden)
        self.assertEqual(result, [])
        self.assertEqual(doc.skipped, 3)
        self.assertIn("Hidden: 3 elements", " ".join(a11y_lint.manual_checks(doc)))
        _, doc = a11y_lint.lint('<p>t</p><template><img src="x"></template><input type="hidden"><i aria-hidden="true"></i>')
        self.assertEqual(doc.skipped, 1)
        _, doc = a11y_lint.lint(page("<p>t</p>"))
        self.assertEqual(doc.skipped, 0)
        self.assertNotIn("Hidden", " ".join(a11y_lint.manual_checks(doc)))

    def test_integer_attributes_parse_like_html(self):
        parse = a11y_lint.integer
        self.assertEqual([parse(value) for value in ("3", " 4 ", "+5", "-1", "2px", "1.9", "", "abc", "px2", None)],
                         [3, 4, 5, -1, 2, 1, None, None, None, None])

    def test_xhtml_with_xml_declaration_is_accepted(self):
        text = '<?xml version="1.0"?>\n<html lang="en"><head><title>T</title></head><body><p>t</p></body></html>'
        self.assertEqual(ids(text), [])

    def test_malformed_markup_never_raises(self):
        for text in ('<img src="x alt="y"><p>t</p>', "<div <p>t</p>", "<p>t</p><", "<p>t</p><!-- never closed",
                     "<p>t</p><script>if (a < b) {", "<a href=>x</a>", "<p>&notanentity; &#xZZ; &#99999999;</p>",
                     "<table><td>a<table><td>b</table><td>c", "<select><option>a<option>b<optgroup><option>c",
                     "<p style='color:#;background-color:rgb(;'>t</p>", "<svg><p>t</p></svg><p>u</p>",
                     "<p>\x01\x02 control characters</p>", "</html><html><html><body><body><p>t</p>"):
            with self.subTest(text=text):
                self.assertIsInstance(findings(text), list)

    def test_scope_and_manual_checks(self):
        _, fragment = a11y_lint.lint("<div><p>t</p></div>")
        self.assertFalse(fragment.is_page)
        notes = " ".join(a11y_lint.manual_checks(fragment))
        self.assertIn("Fragment", notes)
        self.assertNotIn("Media", notes)
        self.assertNotIn("Forms", notes)
        self.assertNotIn("Scripts", notes)
        _, full = a11y_lint.lint(page('<form><input aria-label="q"></form><video></video><script>x()</script>'))
        self.assertTrue(full.is_page)
        notes = " ".join(a11y_lint.manual_checks(full))
        for word in ("Keyboard", "Accuracy", "Contrast", "Scripts", "Media", "Forms"):
            self.assertIn(word, notes)
        self.assertNotIn("Fragment", notes)


class CliTests(unittest.TestCase):
    def write(self, folder, name, data):
        path = Path(folder) / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return str(path)

    def test_exit_codes_and_fail_on(self):
        with tempfile.TemporaryDirectory() as folder:
            high = self.write(folder, "high.html", '<img src="x">')
            medium = self.write(folder, "medium.html", '<iframe src="x"></iframe>')
            low = self.write(folder, "low.html", "<h1>a</h1><h3>b</h3>")
            clean = self.write(folder, "clean.html", "<p>t</p>")
            expected = [
                (high, [], 1), (high, ["--fail-on", "none"], 0), (medium, [], 0), (medium, ["--fail-on", "medium"], 1),
                (low, ["--fail-on", "medium"], 0), (low, ["--fail-on", "low"], 1), (low, ["--fail-on", "info"], 1),
                (clean, ["--fail-on", "info"], 0),
            ]
            for path, flags, code in expected:
                with self.subTest(file=Path(path).name, flags=flags):
                    result = run_cli(path, *flags)
                    self.assertEqual(result.returncode, code, result.stderr)
                    report = json.loads(result.stdout)
                    self.assertEqual(report["summary"]["failed"], code == 1)
                    self.assertEqual(result.stderr, b"")

    def test_unusable_input_exits_2_with_json_error(self):
        with tempfile.TemporaryDirectory() as folder:
            cases = {
                "missing": str(Path(folder) / "nope.html"),
                "directory": folder,
                "empty": self.write(folder, "empty.html", ""),
                "whitespace": self.write(folder, "blank.html", " \n\n"),
                "binary": self.write(folder, "image.html", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"),
                "json": self.write(folder, "data.html", '{"html": false}'),
                "text": self.write(folder, "notes.html", "plain notes, 1 < 2\n"),
            }
            for name, path in cases.items():
                with self.subTest(case=name):
                    result = run_cli(path)
                    self.assertEqual(result.returncode, 2)
                    report = json.loads(result.stdout)
                    self.assertEqual(set(report), {"tool", "error"})
                    self.assertNotIn(b"Traceback", result.stderr)

    def test_usage_error_and_help(self):
        self.assertEqual(run_cli().returncode, 2)
        self.assertEqual(run_cli("x.html", "--fail-on", "critical").returncode, 2)
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"--fail-on", result.stdout)

    def test_stdin(self):
        result = run_cli("-", stdin=b'<button></button>')
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertEqual(report["file"], "-")
        self.assertEqual(report["scope"], "fragment")
        self.assertEqual([item["id"] for item in report["findings"]], ["WEB-A11Y-003"])

    def test_non_utf8_file_is_read_not_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.write(folder, "latin.html", '<p>caf\xe9</p><img src="x">'.encode("cp1252"))
            result = run_cli(path)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["summary"]["findings"], 1)

    def test_output_is_deterministic_indented_json(self):
        sample = str(SKILL / "assets" / "page.bad.html")
        first, second = run_cli(sample).stdout, run_cli(sample).stdout
        self.assertEqual(first, second)
        self.assertTrue(first.startswith(b'{\n  "tool": "a11y_lint"'))
        report = json.loads(first)
        self.assertEqual(list(report), ["tool", "file", "scope", "elements", "skipped_elements", "summary",
                                        "findings", "manual_checks"])
        self.assertEqual(report["summary"]["findings"], len(report["findings"]))
        self.assertEqual(sum(report["summary"]["by_severity"].values()), len(report["findings"]))

    def test_script_leaves_no_files_behind(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.write(folder, "page.html", "<p>t</p>")
            run_cli(path, cwd=folder)
            self.assertEqual([item.name for item in Path(folder).iterdir()], ["page.html"])


class SkillContractTests(unittest.TestCase):
    def test_no_banned_imports_or_calls(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        self.assertTrue(ast.get_docstring(tree))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                imported.add(node.module)
                imported.update(f"{node.module}.{alias.name}" for alias in node.names)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, {"eval", "exec", "compile", "__import__"})
                if node.func.id == "open":
                    mode = node.args[1].value if len(node.args) > 1 else "r"
                    self.assertFalse(set(mode) & set("wax+"), "the script must not open files for writing")
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                self.assertNotIn(node.attr, BANNED_OS)
        self.assertFalse(imported & BANNED_IMPORTS, imported & BANNED_IMPORTS)
        self.assertNotIn("os", imported)
        for name in imported:
            self.assertIn(name.split(".")[0], sys.stdlib_module_names)

    def test_frontmatter_and_budgets(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertEqual(lines[0], "---")
        end = lines.index("---", 1)
        self.assertEqual([line.split(":")[0] for line in lines[1:end]], ["name", "description"])
        self.assertEqual(lines[1], "name: html-accessibility-audit")
        description = lines[2][len("description: "):]
        self.assertLessEqual(len(description.split()), 45)
        self.assertLessEqual(len(description), 320)
        self.assertNotIn(": ", description)
        self.assertNotIn(" #", description)
        self.assertRegex(description, r"\. Use .+; not for .+\.$")
        body = "\n".join(lines[end + 1:])
        self.assertLessEqual(len(body.split()), 600)
        for heading in ("## Workflow", "## Run it", "## Judgement calls", "## Deliver", "## Boundaries"):
            self.assertIn(heading, body)
        self.assertIn("(references/sources.md)", lines[-1])
        for reference in (SKILL / "references").glob("*.md"):
            with self.subTest(reference=reference.name):
                self.assertLessEqual(len(reference.read_text(encoding="utf-8").split()), 900)

    def test_skill_md_mentions_every_check_and_no_unknown_one(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        mentioned = set(re.findall(r"\*\*(\d{3})\*\*", text))
        self.assertEqual(mentioned, {check[-3:] for check in CONTROLS})
        table = (SKILL / "references" / "checks.md").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"^\| (\d{3}) \|", table, re.MULTILINE)), mentioned)

    def test_sources_are_dated_and_inside_the_skill(self):
        text = (SKILL / "references" / "sources.md").read_text(encoding="utf-8")
        entries = [line for line in text.splitlines() if line.startswith("- [")]
        self.assertGreaterEqual(len(entries), 15)
        for line in entries:
            with self.subTest(line=line[:40]):
                self.assertRegex(line, r"^- \[[^\]]+\]\(https://[^)\s]+\)")
                self.assertTrue(line.endswith("Checked 2026-12-06."))
        self.assertIn("## Rules of thumb, not sourced", text)

    def test_skill_md_sample_commands_run_with_documented_exit_codes(self):
        pattern = re.compile(r"^(python3 scripts/\S+\.py[^#\n]*?)\s+# exit (\d)\s*$", re.MULTILINE)
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        commands = pattern.findall(text)
        self.assertEqual(len(commands), 2)
        undocumented = [line for line in text.splitlines()
                        if line.startswith("python3 scripts/") and not pattern.match(line)]
        self.assertEqual(undocumented, [])
        for command, expected in commands:
            with self.subTest(command=command):
                arguments = shlex.split(command)[1:]
                result = subprocess.run([sys.executable, *arguments], cwd=SKILL, capture_output=True, text=True,
                                        timeout=60)
                self.assertEqual(result.returncode, int(expected), result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["summary"]["failed"], expected == "1")

    def test_samples_show_what_the_docs_claim(self):
        bad = json.loads(run_cli(str(SKILL / "assets" / "page.bad.html")).stdout)
        self.assertEqual({item["id"] for item in bad["findings"]}, set(CONTROLS))
        self.assertEqual(bad["scope"], "page")
        good = json.loads(run_cli(str(SKILL / "assets" / "page.good.html"), "--fail-on", "info").stdout)
        self.assertEqual(good["findings"], [])
        self.assertFalse(good["summary"]["failed"])

    def test_samples_are_synthetic(self):
        private = re.compile(r"/(?:Users|home)/[A-Za-z0-9_.-]+/|[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|https?://")
        for sample in (SKILL / "assets").iterdir():
            with self.subTest(sample=sample.name):
                self.assertIsNone(private.search(sample.read_text(encoding="utf-8")))


class TrialRegressionTests(unittest.TestCase):
    """Found by running the script on real pages (W3C BAD, pdf.js, admin templates)."""

    def write(self, folder, name, data):
        path = Path(folder) / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return str(path)

    def only(self, text, check):
        found = [item for item in findings(text) if item["id"] == check]
        self.assertEqual(len(found), 1, findings(text))
        return found[0]

    def test_closed_overlay_patterns_downgrade_015_to_low(self):
        closed = [
            '<div class="modal" tabindex="-1" role="dialog" aria-hidden="true"><button type="button">Cancel</button></div>',
            '<div role="alertdialog" aria-hidden="true"><a href="/x">Leave</a></div>',
            '<div tabindex="-1" aria-hidden="true"><div><button>Save</button></div></div>',
            '<ul class="dropdown-menu" aria-hidden="true"><li><a href="/a">Account</a></li></ul>',
            '<div class="offcanvas offcanvas-start" aria-hidden="true"><button>Close</button></div>',
        ]
        for text in closed:
            with self.subTest(text=text):
                item = self.only(text, "WEB-A11Y-015")
                self.assertEqual(item["severity"], "low")
                self.assertIn("only if", item["message"])
                self.assertIn("SC 4.1.2", item["message"])

    def test_plain_aria_hidden_container_keeps_015_medium(self):
        for text in ('<div aria-hidden="true"><a href="/x">Offers</a></div>',
                     '<button aria-hidden="true">x</button>',
                     '<div class="modal-footer-note" aria-hidden="true"><a href="/x">Offers</a></div>'):
            with self.subTest(text=text):
                self.assertEqual(self.only(text, "WEB-A11Y-015")["severity"], "medium")

    def test_empty_lang_has_its_own_message(self):
        empty = self.only(page("<p>Tea</p>", attrs=' lang=""'), "WEB-A11Y-004")
        self.assertIn("empty lang attribute", empty["message"])
        self.assertNotIn("has no lang attribute", empty["message"])
        missing = self.only(page("<p>Tea</p>", attrs=""), "WEB-A11Y-004")
        self.assertIn("has no lang attribute", missing["message"])

    def test_image_only_link_is_one_finding(self):
        self.assertEqual(ids('<a href="/x"><img src="a.png"></a>'), ["003"])
        self.assertEqual(ids('<button><img src="a.png"></button>'), ["003"])
        item = self.only('<a href="/x"><img src="a.png"></a>', "WEB-A11Y-003")
        self.assertIn("no alt attribute", item["message"])
        self.assertIn("1.1.1", item["message"])

    def test_missing_alt_is_still_reported_when_the_link_has_a_name(self):
        self.assertEqual(ids('<a href="/x"><img src="a.png"> Home</a>'), ["001"])
        self.assertEqual(ids('<a href="/x" aria-label="Home"><img src="a.png"></a>'), ["001"])
        self.assertEqual(ids('<p><img src="a.png"></p><a href="/x"><img src="b.png"></a>'), ["001", "003"])

    def test_invalid_role_is_reported_inside_hidden_content(self):
        for text in ('<div hidden><div role="landmark">x</div></div>',
                     '<div aria-hidden="true"><span role="buton">x</span></div>',
                     '<div style="display:none"><nav role="navigaton">x</nav></div>'):
            with self.subTest(text=text):
                self.assertEqual(ids(text), ["016"])
        self.assertEqual(ids('<template><div role="buton">x</div></template><p>t</p>'), [])
        self.assertEqual(ids('<div hidden><div role="navigation">x</div></div>'), [])

    def test_several_files_give_per_file_results_and_one_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            high = self.write(folder, "high.html", '<img src="x">')
            clean = self.write(folder, "clean.html", "<p>t</p>")
            medium = self.write(folder, "medium.html", '<iframe src="x"></iframe>')
            result = run_cli(high, clean, medium)
            self.assertEqual(result.returncode, 1, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual([item["file"] for item in report["files"]], [high, clean, medium])
            self.assertEqual([item["summary"]["findings"] for item in report["files"]], [1, 0, 1])
            self.assertIn("manual_checks", report["files"][0])
            self.assertEqual(report["summary"]["files"], 3)
            self.assertEqual(report["summary"]["findings"], 2)
            self.assertEqual(report["summary"]["by_severity"]["high"], 1)
            self.assertEqual(report["summary"]["by_severity"]["medium"], 1)
            self.assertTrue(report["summary"]["failed"])
            self.assertEqual(report["summary"]["unusable"], 0)
            self.assertEqual(run_cli(clean, medium).returncode, 0)
            self.assertEqual(run_cli(clean, medium, "--fail-on", "medium").returncode, 1)

    def test_several_files_with_an_unusable_one(self):
        with tempfile.TemporaryDirectory() as folder:
            high = self.write(folder, "high.html", '<img src="x">')
            clean = self.write(folder, "clean.html", "<p>t</p>")
            empty = self.write(folder, "empty.html", "")
            result = run_cli(clean, empty)
            self.assertEqual(result.returncode, 2)
            report = json.loads(result.stdout)
            self.assertEqual(set(report["files"][1]), {"file", "error"})
            self.assertEqual(report["summary"]["unusable"], 1)
            self.assertEqual(run_cli(high, empty).returncode, 1)
            self.assertEqual(result.stderr, b"")

    def test_single_file_output_shape_is_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            report = json.loads(run_cli(self.write(folder, "one.html", "<p>t</p>")).stdout)
            self.assertEqual(list(report), ["tool", "file", "scope", "elements", "skipped_elements", "summary",
                                            "findings", "manual_checks"])
            self.assertNotIn("files", report["summary"])

    def test_utf16_with_a_bom_is_decoded(self):
        text = page('<img src="tin.jpg">')
        with tempfile.TemporaryDirectory() as folder:
            for name, data in (("le.html", b"\xff\xfe" + text.encode("utf-16-le")),
                               ("be.html", b"\xfe\xff" + text.encode("utf-16-be"))):
                with self.subTest(name=name):
                    result = run_cli(self.write(folder, name, data))
                    self.assertEqual(result.returncode, 1, result.stdout)
                    report = json.loads(result.stdout)
                    self.assertEqual([item["id"] for item in report["findings"]], ["WEB-A11Y-001"])
                    self.assertEqual(report["scope"], "page")
            broken = self.write(folder, "odd.html", b"\xff\xfe<\x00p\x00>\x00x")
            self.assertEqual(run_cli(broken).returncode, 2)
            self.assertNotIn(b"Traceback", run_cli(broken).stderr)

    def template_note(self, text):
        _, doc = a11y_lint.lint(text)
        return [note for note in a11y_lint.manual_checks(doc) if note.startswith("Template")]

    def test_unrendered_template_fragment_gets_a_note(self):
        front_matter = "---\nlayout: tutorial\ntitle: Quick start\n---\n<p>Map</p>\n<div id=\"map\"></div>\n"
        jinja = '<ul>{% for tea in teas %}<li>{{ tea.name }}</li>{% endfor %}</ul>'
        for text in (front_matter, jinja, "﻿" + front_matter):
            with self.subTest(text=text[:20]):
                note = self.template_note(text)
                self.assertEqual(len(note), 1)
                self.assertIn("rendered", note[0])

    def test_rendered_pages_get_no_template_note(self):
        for text in (page("<p>Tea</p>"), "<p>Prices {in braces} and 50% off</p>",
                     page('<p>t</p><script>var t = "{{ not markup }}";</script>'),
                     "<p>one</p>\n<hr>\n---\n<p>two</p>",
                     page("<p>{{ tea.name }}</p>")):
            with self.subTest(text=text[:30]):
                self.assertEqual(self.template_note(text), [])

    def localisation_note(self, text):
        _, doc = a11y_lint.lint(text)
        return [note for note in a11y_lint.manual_checks(doc) if note.startswith("Localisation")]

    def test_empty_names_with_localisation_hooks_get_a_note(self):
        hooked = ('<button data-l10n-id="a"></button><button data-l10n-id="b"></button>'
                  '<input data-i18n="c"><a href="/d" data-l10n-id="d"></a>')
        note = self.localisation_note(hooked)
        self.assertEqual(len(note), 1)
        self.assertIn("rendered DOM", note[0])
        self.assertEqual(ids(hooked), ["002", "003", "003", "003"])

    def test_no_localisation_note_without_the_pattern(self):
        plain = "<button></button><button></button><input><a href='/d'></a>"
        few = '<button data-l10n-id="a"></button><button></button><button></button><button></button><input>'
        named = '<button data-l10n-id="a">Open</button><button data-l10n-id="b">Close</button>' \
                '<button data-l10n-id="c">Save</button>'
        for text in (plain, few, named):
            with self.subTest(text=text[:30]):
                self.assertEqual(self.localisation_note(text), [])


if __name__ == "__main__":
    unittest.main()
