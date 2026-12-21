"""Offline tests for the operator-pages templates (standard library; one optional Node.js run).

Static checks read the two HTML templates, their example data and the completeness checker. The render tests run each template's own
script under Node.js against a tiny DOM stand-in, so they are skipped when `node` is not installed. They show
that the scripts draw the documented data and refuse unsafe input; they do not show how any client or phone
renders the page or whether a client lets the page copy to the clipboard.
"""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import unittest
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

from test_skill_packages import ROOT, TmpCase

SKILL = ROOT / "operator-pages"
TEMPLATES = SKILL / "templates"
PAGES = {"decision": TEMPLATES / "decision.html", "status": TEMPLATES / "status.html"}
EXAMPLES = {name: TEMPLATES / f"{name}.example.json" for name in PAGES}
PLACEHOLDER = '{"template":"REPLACE_ME"}'
FONTS = "https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@600;700&family=Instrument+Sans:wght@400..600&display=swap"
SVG_NS = "http://www.w3.org/2000/svg"

_spec = importlib.util.spec_from_file_location("check_page", SKILL / "scripts" / "check_page.py")
check_page = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_page)


class _Scan(HTMLParser):
    """Collects what the page contract talks about: the title, meta tags and script blocks."""

    def __init__(self):
        super().__init__()
        self.title, self.metas, self.scripts, self.links, self._in = "", [], [], [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.metas.append(a)
        elif tag == "link":
            self.links.append(a)
        elif tag in ("title", "script"):
            self._in = (tag, a, [])

    def handle_data(self, data):
        if self._in:
            self._in[2].append(data)

    def handle_endtag(self, tag):
        if self._in and self._in[0] == tag:
            text = "".join(self._in[2])
            if tag == "title":
                self.title = text
            else:
                self.scripts.append((self._in[1], text))
            self._in = None


def scan(path):
    parser = _Scan()
    parser.feed(path.read_text(encoding="utf8"))
    return parser


def css_vars(text, selector):
    block = re.search(selector + r"\s*\{([^}]*)\}", text)
    assert block, selector
    return set(re.findall(r"(--[a-z-]+)\s*:", block.group(1)))


def keys_of(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from keys_of(v)
    elif isinstance(value, list):
        for v in value:
            yield from keys_of(v)


def luminance(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def token_values(text, selector):
    block = re.search(selector + r"\s*\{([^}]*)\}", text)
    return dict(re.findall(r"(--[a-z0-9-]+)\s*:\s*(#[0-9A-Fa-f]{6})", block.group(1)))


def fill(name, data, title="Kopie zapasowe"):
    """The page as the skill tells the assistant to build it: placeholder replaced, every < escaped, title set."""
    html = PAGES[name].read_text(encoding="utf8")
    payload = (data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)).replace("<", chr(92) + "u003c")
    return re.sub(r"<title>.*?</title>", lambda m: f"<title>{title}</title>", html.replace(PLACEHOLDER, payload), count=1)


class TemplateContractTest(unittest.TestCase):
    def test_each_template_follows_the_artifact_page_contract(self):
        for name, path in PAGES.items():
            with self.subTest(name):
                text = path.read_text(encoding="utf8")
                page = scan(path)
                self.assertTrue(2 <= len(page.title.split()) <= 4, page.title)
                self.assertNotIn(":", page.title)
                self.assertIn('lang="pl"', text)
                self.assertTrue(any(m.get("name") == "viewport" and "width=device-width" in m.get("content", "") for m in page.metas))
                self.assertNotIn("viewport-fit", text)
                search = [m.get("content", "") for m in page.metas if m.get("name") == "claude:search"]
                self.assertEqual(len(search), 1)
                self.assertTrue(0 < len(search[0]) < 600)
                # colour tokens on :root, redefined for dark mode under both guarded selectors, with the same token set
                light = css_vars(text, r":root")
                self.assertTrue(light)
                self.assertEqual(css_vars(text, r':root:not\(\[data-theme="light"\]\)'), light)
                self.assertEqual(css_vars(text, r':root\[data-theme="dark"\]'), light)
                self.assertIn("@media (prefers-color-scheme: dark)", text)
                self.assertRegex(text, r"body\s*\{[^}]*background:")
                # phone width: a 16px gutter and long words that wrap instead of widening the page
                self.assertRegex(text, r"main\s*\{[^}]*padding:\s*16px 16px")
                self.assertIn("overflow-wrap: anywhere", text)
        self.assertIn("prefers-reduced-motion", PAGES["decision"].read_text(encoding="utf8"))

    def test_text_colour_pairs_keep_the_contrast_the_design_promises_in_both_themes(self):
        pairs = [("ink", "paper"), ("ink", "sheet"), ("ink", "pick-wash"), ("ink-2", "paper"), ("ink-2", "sheet"), ("ink-2", "pick-wash"),
                 ("ink-2", "costly-wash"), ("pick", "sheet"), ("pick", "paper"), ("pick", "pick-wash"), ("on-pick", "pick"), ("sheet", "ink"),
                 ("easy", "easy-wash"), ("costly", "costly-wash"), ("none", "none-wash"), ("none", "sheet"), ("costly", "paper")]
        for name, path in PAGES.items():
            text = path.read_text(encoding="utf8")
            for theme, selector in (("light", r":root"), ("dark", r':root\[data-theme="dark"\]')):
                tokens = token_values(text, selector)
                for fg, bg in pairs:
                    with self.subTest(f"{name} {theme} {fg} on {bg}"):
                        self.assertGreaterEqual(contrast(tokens["--" + fg], tokens["--" + bg]), 4.5)

    def test_each_template_loads_only_the_one_fonts_stylesheet(self):
        for name, path in PAGES.items():
            with self.subTest(name):
                text = path.read_text(encoding="utf8")
                page = scan(path)
                self.assertEqual([(l.get("rel"), l.get("href")) for l in page.links], [("stylesheet", FONTS)])
                self.assertEqual(sorted(set(re.findall(r"https?://[^\s\"'<>)]+", text))), sorted({FONTS, SVG_NS}))
                self.assertNotIn("@import", text)
                self.assertFalse([a for a, _ in page.scripts if "src" in a], "no external script")
                self.assertEqual(len(re.findall(r"<script\b", text)), 2)
                self.assertIn("system-ui", text, "the page must still look right when the fonts do not load")

    def test_each_template_holds_one_json_data_block_with_the_placeholder(self):
        for name, path in PAGES.items():
            with self.subTest(name):
                blocks = [(a, t) for a, t in scan(path).scripts if a.get("type") == "application/json"]
                self.assertEqual(len(blocks), 1)
                attrs, body = blocks[0]
                self.assertEqual(attrs.get("id"), "data")
                self.assertEqual(body, PLACEHOLDER)

    def test_scripts_insert_data_as_text_and_links_only_over_https_or_to_a_checked_page_anchor(self):
        for name, path in PAGES.items():
            with self.subTest(name):
                code = [t for a, t in scan(path).scripts if a.get("type") != "application/json"][0]
                for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "setTimeout(", "fetch(", "XMLHttpRequest", "localStorage"):
                    self.assertNotIn(banned, code, banned)
                self.assertEqual(len(re.findall(r"\.href\s*=", code)), 1, "one place may set a link target")
                self.assertRegex(code, r"/\^https:\\/\\//i\.test\(url\)")
                self.assertIn("textContent", code)
        code = [t for a, t in scan(PAGES["decision"]).scripts if a.get("type") != "application/json"][0]
        self.assertIn(r'/^[a-z0-9-]+$/.test(id) ? link("#d-" + id', code)

    def test_decision_script_keeps_state_across_a_reload_without_browser_storage(self):
        code = [t for a, t in scan(PAGES["decision"]).scripts if a.get("type") != "application/json"][0]
        self.assertIn("globalThis.claude?.hot?.snapshot", code)
        self.assertIn("hot.ready(start)", code)


class ExamplesAndDocsTest(unittest.TestCase):
    def test_examples_are_valid_and_every_key_is_drawn_and_documented(self):
        skill_md = (SKILL / "SKILL.md").read_text(encoding="utf8")
        for name, path in EXAMPLES.items():
            with self.subTest(name):
                data = json.loads(path.read_text(encoding="utf8"))
                code = [t for a, t in scan(PAGES[name]).scripts if a.get("type") != "application/json"][0]
                for key in sorted(set(keys_of(data))):
                    self.assertRegex(code, rf"\b{key}\b", f"{key} is not used by the {name} script")
                    self.assertRegex(skill_md, rf"\b{key}\b", f"{key} is not documented in SKILL.md")

    def test_example_links_are_https(self):
        for name, path in EXAMPLES.items():
            with self.subTest(name):
                for url in re.findall(r'"(?:url)"\s*:\s*"([^"]*)"', path.read_text(encoding="utf8")):
                    self.assertTrue(url.startswith("https://"), url)

    def test_skill_documents_every_enumerated_value_the_scripts_know(self):
        skill_md = (SKILL / "SKILL.md").read_text(encoding="utf8")
        for value in ("easy", "costly", "none", "unknown", "skips", "excludes", "done", "doing", "blocked", "waiting", "REPLACE_ME", "check_page.py"):
            self.assertIn(value, skill_md, value)

    def test_skill_tells_writers_to_escape_a_less_than_sign_with_the_real_escape(self):
        # The escape is built from a character code so no tool that decodes escapes can turn it into a bare "<".
        skill_md = (SKILL / "SKILL.md").read_text(encoding="utf8")
        self.assertIn("write every `<` as `" + chr(92) + "u003c`", skill_md)

    def test_skill_sets_no_cap_on_decisions_or_data_size(self):
        skill_md = (SKILL / "SKILL.md").read_text(encoding="utf8").lower()
        for phrase in ("at most six", "six decisions", "14 kb", "soft ceiling"):
            self.assertNotIn(phrase, skill_md, phrase)

    def test_example_decision_data_is_consistent(self):
        data = json.loads(EXAMPLES["decision"].read_text(encoding="utf8"))
        options = {d["id"]: {o["id"] for o in d["options"]} for d in data["decisions"]}
        self.assertEqual(len(options), len(data["decisions"]), "decision ids are unique")
        for decision in data["decisions"]:
            advice = decision["advice"]["option"]
            self.assertTrue(advice is None or advice in options[decision["id"]])
            for option in decision["options"]:
                if "criteria" in decision:
                    self.assertEqual(len(option["values"]), len(decision["criteria"]))
        for link in data["links"]:
            self.assertIn(link["if"][1], options[link["if"][0]])
            if link["kind"] == "excludes":
                self.assertIn(link["then"][1], options[link["then"][0]])
            else:
                self.assertIn(link["then"][0], options)
        self.assertEqual({l["kind"] for l in data["links"]}, {"skips", "excludes"})

    def test_skill_is_listed_in_the_root_documents(self):
        for doc in ("README.md", "INSTALLATION.md"):
            self.assertIn("operator-pages", (ROOT / doc).read_text(encoding="utf8"), doc)


class CheckPageTest(TmpCase):
    def decision(self):
        return json.loads(EXAMPLES["decision"].read_text(encoding="utf8"))

    def errors(self, html):
        return [m for level, m in check_page.check(html) if level == "ERROR"]

    def test_the_shipped_examples_pass_with_no_finding(self):
        self.assertEqual(check_page.check(fill("decision", self.decision())), [])
        self.assertEqual(check_page.check(fill("status", json.loads(EXAMPLES["status"].read_text(encoding="utf8")), "Migracja usług")), [])

    def test_unfilled_template_and_default_title_are_reported(self):
        self.assertEqual(self.errors(PAGES["decision"].read_text(encoding="utf8")), ["data block: the placeholder is still there"])
        self.assertIn("title: still the default; set a name for this page", self.errors(fill("decision", self.decision(), "Decyzja do podjęcia")))

    def test_raw_less_than_sign_and_bad_json_and_bad_links_are_reported(self):
        data = self.decision()
        data["lead"] = "a < b"
        raw = fill("decision", data).replace(chr(92) + "u003c", "<")
        self.assertIn("data block: contains a raw <; write it as " + chr(92) + "u003c", self.errors(raw))
        self.assertTrue(any("invalid JSON" in e for e in self.errors(fill("decision", "{not json"))))
        data = self.decision()
        data["link"]["url"] = "http://example.org/x"
        data["decisions"][0]["sources"][0]["url"] = "javascript:alert(1)"
        found = self.errors(fill("decision", data))
        self.assertEqual(len([e for e in found if "must start with https://" in e]), 2)

    def test_missing_and_inconsistent_fields_are_reported(self):
        cases = {
            "decisions[0].options[0].then: missing": lambda d: d["decisions"][0]["options"][0].pop("then"),
            "decisions[0].options[1].values: one entry per criterion (3), text or null when unknown": lambda d: d["decisions"][0]["options"][1]["values"].pop(),
            "decisions[0].advice.option: not an option id of this decision": lambda d: d["decisions"][0]["advice"].update(option="nie-ma"),
            "decisions[0].advice.why: missing": lambda d: d["decisions"][0]["advice"].update(why=[]),
            "decisions[0].advice.why: must be a list of text": lambda d: d["decisions"][0]["advice"].update(why="Jedna racja jako tekst."),
            "decisions[0].options[0].pros: must be a list of text": lambda d: d["decisions"][0]["options"][0].update(pros="Jedna zaleta jako tekst."),
            "decisions[0].options[1].cons: must be a list of text": lambda d: d["decisions"][0]["options"][1].update(cons=["ok", 5]),
            "decisions[0].options[2].pick_if: missing": lambda d: d["decisions"][0]["options"][2].pop("pick_if"),
            "decisions[0].options[0].what: missing": lambda d: d["decisions"][0]["options"][0].update(what=["lista"]),
            "decisions[1].criteria: must be a list of text": lambda d: d["decisions"][1].update(criteria="Cena"),
            "decisions[2].unknown: must be a list of text": lambda d: d["decisions"][2].update(unknown="Nie wiadomo."),
            "decisions[0].options[0].values: one entry per criterion (3), text or null when unknown": lambda d: d["decisions"][0]["options"][0].update(values="0 zł"),
            "decisions[2].options[1].id: undecided is reserved for the page's own row": lambda d: d["decisions"][2]["options"][1].update(id="undecided"),
            "decisions[0].options[0].pros: missing": lambda d: d["decisions"][0]["options"][0].pop("pros"),
            "decisions[0].sources: a full decision needs at least one source": lambda d: d["decisions"][0].pop("sources"),
            "decisions[2].options[0].what: missing": lambda d: d["decisions"][2]["options"][0].update(undo={"level": "costly", "how": "x"}),
            "decisions[2].options[0].undo.how: missing": lambda d: d["decisions"][2]["options"][0].update(undo={"level": "costly"}),
            "decisions[0].options[0].undo.level: easy, costly, none or unknown": lambda d: d["decisions"][0]["options"][0].update(undo={"level": "latwo", "how": "x"}),
            "links[1].then: unknown decision or option id": lambda d: d["links"][1].update(then=["nie-ma"]),
            "links[0].if: unknown decision or option id": lambda d: d["links"][0].update(**{"if": ["szyfrowanie", "nie-ma"]}),
            "decisions[1].id: duplicate": lambda d: d["decisions"][1].update(id="miejsce"),
            "assumed[0].because: missing": lambda d: d["assumed"][0].pop("because"),
            "links[2].if: decision dostawca can itself be skipped; a link may not start from a skippable decision": lambda d: d["links"].append({"kind": "excludes", "if": ["dostawca", "a"], "then": ["szyfrowanie", "nie"], "text": "y"}),
            "decisions[0].options[0].undo: must be an object with level and how": lambda d: d["decisions"][0]["options"][0].update(undo="easy"),
            "risks: must be a list of text": lambda d: d.update(risks="Jedno ryzyko jako tekst."),
            "steps: must be a list": lambda d: d.update(steps="Zrób to."),
            "steps[0].who: missing": lambda d: d["steps"][0].pop("who"),
            "steps[1]: not an object": lambda d: d["steps"].__setitem__(1, "Zrób to."),
            "steps[0].you: true or false": lambda d: d["steps"][0].update(you="tak"),
            "assumed: must be a list": lambda d: d.update(assumed={"text": "x", "because": "y"}),
            "links: must be a list": lambda d: d.update(links="skips"),
            "links[0].text: missing": lambda d: d["links"][0].pop("text"),
            "links[1].kind: skips or excludes": lambda d: d["links"][1].update(kind="wipes"),
            "details[0].text: missing": lambda d: d["details"][0].pop("text"),
            "link.url: missing": lambda d: d["link"].pop("url"),
            "link: must be an object with label and url": lambda d: d.update(link="https://example.org/x"),
            "decisions[0].sources: must be a list": lambda d: d["decisions"][0].update(sources="Cennik"),
            "decisions[0].dropped[0].why: missing": lambda d: d["decisions"][0]["dropped"][0].pop("why"),
            "decisions: at least one, as a list": lambda d: d.update(decisions="x"),
            "updated: use YYYY-MM-DD HH:MM": lambda d: d.update(updated="2026-11-24"),
            "lead: missing": lambda d: d.pop("lead"),
        }
        for expected, mutate in cases.items():
            with self.subTest(expected):
                data = self.decision()
                mutate(data)
                self.assertIn(expected, self.errors(fill("decision", data)))

    def test_unknown_reversibility_warns_but_does_not_fail(self):
        data = self.decision()
        data["decisions"][0]["options"][0]["undo"] = {"level": "unknown", "how": "Do ustalenia."}
        findings = check_page.check(fill("decision", data))
        self.assertEqual([lv for lv, _ in findings], ["WARNING"])

    def test_a_light_decision_may_carry_a_source_and_an_unclear_return_makes_it_full(self):
        data = self.decision()
        data["decisions"][2]["sources"] = [{"label": "Dokumentacja, 2026-11-20", "url": "https://example.org/dok"}]
        self.assertEqual(check_page.check(fill("decision", data)), [])
        data["decisions"][2]["options"][0]["undo"] = {"level": "unknown"}
        found = self.errors(fill("decision", data))
        self.assertIn("decisions[2].criteria: a full decision needs two to seven criteria, found 0", found)

    def test_there_is_no_cap_on_decisions_or_size_only_a_note(self):
        data = self.decision()
        data["decisions"] = [dict(data["decisions"][2], id=f"d{i}") for i in range(12)]
        data["links"] = []
        data["decisions"][0]["why"] = "x" * 20000
        findings = check_page.check(fill("decision", data))
        self.assertEqual([lv for lv, _ in findings], ["NOTE"])
        path = self.tmp / "page.html"
        path.write_text(fill("decision", data), encoding="utf8")
        self.assertEqual(subprocess.run([sys.executable, "-I", str(SKILL / "scripts" / "check_page.py"), str(path)], capture_output=True, text=True).returncode, 0)

    def test_command_line_exits_one_on_an_error_and_two_without_a_file(self):
        path = self.tmp / "page.html"
        path.write_text(PAGES["decision"].read_text(encoding="utf8"), encoding="utf8")
        script = str(SKILL / "scripts" / "check_page.py")
        self.assertEqual(subprocess.run([sys.executable, "-I", script, str(path)], capture_output=True, text=True).returncode, 1)
        self.assertEqual(subprocess.run([sys.executable, "-I", script], capture_output=True, text=True).returncode, 2)

    def test_status_items_need_a_known_state_and_every_field(self):
        data = json.loads(EXAMPLES["status"].read_text(encoding="utf8"))
        data["items"][0]["state"] = "stuck"
        data["items"][1].pop("who")
        found = self.errors(fill("status", data, "Migracja usług"))
        self.assertEqual(found, ["items[0].state: done, doing, blocked or waiting", "items[1].who: missing"])


HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const [pagePath, dataPath, actionsJson, hotJson] = process.argv.slice(2);
class El {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.listeners = {}; this.className = ""; this.value = ""; this.checked = false; this.style = {}; this.parent = null; }
  appendChild(c) { this.children.push(c); c.parent = this; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  get textContent() { return this.children.map(c => c.textContent).join(""); }
  set textContent(v) { this.children = v === "" ? [] : [{ textContent: String(v) }]; }
  set innerHTML(v) { throw new Error("innerHTML is not allowed"); }
  focus() {} select() {} setSelectionRange() {}
  scrollIntoView() { scrolled.push(this.id || this.tag); }
  fire(t) { (this.listeners[t] || []).forEach(f => f({ target: this })); }
  walk(fn) { fn(this); this.children.forEach(c => c.walk && c.walk(fn)); }
}
const scrolled = [];
const app = new El("main"), dataEl = new El("script");
dataEl.textContent = fs.readFileSync(dataPath, "utf8");
let copied = null, snapshot = null;
const document = {
  getElementById: id => (id === "app" ? app : dataEl),
  createElement: t => new El(t),
  createElementNS: (ns, t) => { if (ns !== "http://www.w3.org/2000/svg") throw new Error("namespace"); return new El(t); },
  execCommand: () => false,
};
const navigator = { clipboard: { writeText: t => { copied = t; return Promise.resolve(); } } };
const context = { document, navigator };
if (hotJson) context.claude = { hot: { snapshot: f => { snapshot = f; }, ready: fn => fn(JSON.parse(hotJson)) } };
vm.runInNewContext(fs.readFileSync(pagePath, "utf8"), context);
const found = { a: [], radio: [], textarea: [], button: [], rows: [] };
app.walk(n => {
  if (n.tag === "a") found.a.push(n.href);
  if (n.tag === "input" && n.type === "radio") found.radio.push(n);
  if (n.tag === "textarea") found.textarea.push(n);
  if (n.tag === "button") found.button.push(n);
});
const box = found.textarea[0];
const view = () => ({ text: app.textContent, sentence: box ? box.value : null, copied, scrolled: scrolled.slice() });
(async () => {
  const out = { links: found.a, radios: found.radio.length, start: view(), steps: [] };
  for (const a of JSON.parse(actionsJson || "[]")) {
    if (a.pick) { const r = found.radio.find(n => n.id === a.pick); r.checked = true; r.fire("change"); }
    if (a.row) found.radio.find(n => n.id === a.row).parent.parent.fire("click");
    if (a.copy) found.button[0].fire("click");
    await new Promise(r => setImmediate(r));
    out.steps.push(view());
  }
  out.snapshot = snapshot ? snapshot() : null;
  console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed: the render tests were not run")
class TemplateRenderTest(TmpCase):
    def render(self, name, data, actions=None, hot=None):
        code = [t for a, t in scan(PAGES[name]).scripts if a.get("type") != "application/json"][0]
        (self.tmp / "page.js").write_text(code, encoding="utf8")
        (self.tmp / "harness.cjs").write_text(HARNESS, encoding="utf8")
        payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        (self.tmp / "data.json").write_text(payload, encoding="utf8")
        argv = [shutil.which("node"), str(self.tmp / "harness.cjs"), str(self.tmp / "page.js"), str(self.tmp / "data.json"), json.dumps(actions or [])]
        if hot is not None:
            argv.append(json.dumps(hot))
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf8", cwd=self.tmp, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def example(self, name):
        return json.loads(EXAMPLES[name].read_text(encoding="utf8"))

    def page_links(self, out):
        return [h for h in out["links"] if not h.startswith("#d-")]

    ADVISED = "Kopie zapasowe: 1 Miejsce kopii: Dysk plus chmura; 2 Dostawca chmury: Dostawca A; 3 Szyfrowanie: Tak, szyfrujemy"

    def test_placeholder_and_broken_json_show_a_message_instead_of_a_page(self):
        for name in PAGES:
            with self.subTest(name):
                self.assertIn("Szablon bez danych", self.render(name, PLACEHOLDER)["start"]["text"])
                self.assertIn("Błędne dane JSON", self.render(name, "{not json")["start"]["text"])

    def test_decision_page_draws_every_section_and_returns_the_advice_as_a_sentence(self):
        data = self.example("decision")
        out = self.render("decision", data, [{"copy": True}])
        text = out["start"]["text"]
        for needle in ("W skrócie", "Porównanie", "Opcje", "Za", "Przeciw", "Jeśli to wybierzesz", "Powrót", "Wybierz, jeśli", "Powiązania", "Czego nie wiadomo",
                       "Źródła i odrzucone warianty", "Odrzucone warianty", "Przyjmuję bez pytania", "Co dalej po Twojej odpowiedzi", "Ryzyka", "Twoja odpowiedź",
                       "Szczegóły", "Kopiuj odpowiedź", "Twój krok", "Radzę", "Nie decyduję teraz", "Łatwo cofnąć", "Cofnięcie kosztuje", "Nie da się cofnąć",
                       "brak danych", "Wybrane 3 z 3", "3 jak radzę"):
            self.assertIn(needle, text, needle)
        for decision in data["decisions"]:
            self.assertIn(decision["name"], text)
            for option in decision["options"]:
                self.assertIn(option["name"], text)
            for crit in decision.get("criteria", []):
                self.assertIn(crit, text)
        self.assertEqual(out["start"]["sentence"], self.ADVISED)  # the advice is pre-selected
        self.assertEqual(out["steps"][0]["copied"], self.ADVISED)
        self.assertEqual(self.page_links(out), ["https://example.org/cennik-a", "https://example.org/cennik-a", "https://example.org/cennik-b", "https://example.org/propozycja"])
        self.assertEqual(sorted(h for h in out["links"] if h.startswith("#d-")), ["#d-dostawca", "#d-miejsce", "#d-szyfrowanie"])

    def test_a_pick_changes_the_sentence_the_overview_and_the_bar(self):
        out = self.render("decision", self.example("decision"), [{"pick": "r-1-tylko-chmura"}, {"row": "r-2-b"}, {"pick": "r-3-undecided"}])
        first, second, third = out["steps"]
        self.assertEqual(first["sentence"], self.ADVISED.replace("Dysk plus chmura", "Tylko chmura"))
        for needle in ("Decyzja 1: wybrano Tylko chmura", "2 jak radzę, 1 inaczej", "Twój wybór", "Nie do cofnięcia: decyzja 1"):
            self.assertIn(needle, first["text"], needle)
        self.assertIn("2 Dostawca chmury: Dostawca B", second["sentence"], "a tap on the row picks the option")
        self.assertIn("3 Szyfrowanie: jeszcze nie decyduję, potrzebuję więcej danych", third["sentence"])
        self.assertIn("Do wyjaśnienia", third["text"])
        self.assertIn("1 do wyjaśnienia", third["text"])

    def test_a_skips_link_marks_the_decision_and_writes_nie_dotyczy(self):
        out = self.render("decision", self.example("decision"), [{"pick": "r-1-tylko-dysk"}])
        step = out["steps"][0]
        self.assertIn("2 Dostawca chmury: nie dotyczy", step["sentence"])
        self.assertIn("Nie dotyczy przy tym wyborze", step["text"])
        self.assertIn("Wybrane 2 z 2", step["text"])

    def test_an_excludes_conflict_is_reported_and_the_option_stays_selectable(self):
        out = self.render("decision", self.example("decision"), [{"pick": "r-3-nie"}, {"pick": "r-1-tylko-chmura"}])
        before, after = out["steps"]
        self.assertNotIn("wykluczają się", before["text"])
        self.assertIn("Wybory 3 i 1 wykluczają się", after["text"])
        self.assertIn("1 Miejsce kopii: Tylko chmura", after["sentence"])
        self.assertIn("Bez szyfrowania kopia tylko w chmurze", after["text"])

    def test_nothing_selected_blocks_the_copy_and_says_where(self):
        data = self.example("decision")
        data["decisions"][1]["advice"]["option"] = None
        out = self.render("decision", data, [{"copy": True}, {"pick": "r-2-undecided"}, {"copy": True}])
        blocked, _, copied = out["steps"]
        self.assertIn("2 Dostawca chmury: (wybierz)", out["start"]["sentence"])
        self.assertIsNone(blocked["copied"])
        self.assertIn("Wybierz opcję w decyzji 2", blocked["text"])
        self.assertEqual(blocked["scrolled"], ["d-dostawca"])
        self.assertIn("jeszcze nie decyduję", copied["copied"])
        self.assertIn("Nie mam tu rady", out["start"]["text"])

    def test_advice_that_names_no_option_is_flagged_and_nothing_is_selected(self):
        data = self.example("decision")
        data["decisions"][1]["advice"]["option"] = "nie-ma"
        out = self.render("decision", data)
        self.assertIn("Rada nie pasuje do żadnej opcji", out["start"]["text"])
        self.assertIn("2 Dostawca chmury: (wybierz)", out["start"]["sentence"])
        self.assertIn("Do wyboru: decyzja 2", out["start"]["text"])

    def test_a_null_value_is_drawn_as_missing_data(self):
        data = self.example("decision")
        del data["decisions"][1]["options"][1]["then"]
        text = self.render("decision", data)["start"]["text"]
        self.assertEqual(text.count("brak danych"), 2, "the null value and the missing consequence")

    def test_the_selection_is_restored_after_a_reload_and_offered_for_saving(self):
        out = self.render("decision", self.example("decision"), hot={"miejsce": "tylko-chmura", "szyfrowanie": "undecided", "dostawca": "nie-ma"})
        self.assertEqual(out["start"]["sentence"], "Kopie zapasowe: 1 Miejsce kopii: Tylko chmura; 2 Dostawca chmury: Dostawca A; 3 Szyfrowanie: jeszcze nie decyduję, potrzebuję więcej danych")
        self.assertEqual(out["snapshot"], {"miejsce": "tylko-chmura", "dostawca": "a", "szyfrowanie": "undecided"})

    def test_null_entries_in_the_arrays_are_skipped_instead_of_stopping_the_page(self):
        data = self.example("decision")
        for key in ("options", "dropped", "sources"):
            data["decisions"][0][key].insert(1, None)
        for key in ("decisions", "links", "assumed", "steps", "details", "risks"):
            data[key].insert(1, None)
        out = self.render("decision", data)
        self.assertIn("Szczegóły", out["start"]["text"])
        self.assertEqual(out["start"]["sentence"], self.ADVISED)

    def test_unsafe_values_stay_text_and_only_https_links_are_drawn(self):
        hostile = "<img src=x onerror=alert(1)>"
        decision = self.example("decision")
        decision["title"] = hostile
        decision["link"] = {"label": "x", "url": "javascript:alert(1)"}
        decision["decisions"][0]["options"][0]["name"] = hostile
        decision["decisions"][0]["id"] = "bad id<"
        decision["decisions"][0]["sources"] = [{"label": "x", "url": "http://example.org/plain"}]
        decision["links"] = []
        decision["decisions"][1]["sources"] = []
        out = self.render("decision", decision)
        self.assertIn(hostile, out["start"]["text"])
        self.assertEqual(self.page_links(out), [])
        self.assertNotIn("#d-bad", "".join(out["links"]), "an id outside a-z0-9- never becomes an anchor")
        status = self.example("status")
        status["items"][0]["name"] = hostile
        status["items"][0]["url"] = "http://example.org/plain"
        status["items"][1]["url"] = "javascript:alert(1)"
        out = self.render("status", status)
        self.assertIn(hostile, out["start"]["text"])
        self.assertEqual(out["links"], [])

    def test_status_page_puts_waiting_first_groups_open_rows_and_folds_the_finished(self):
        data = self.example("status")
        text = self.render("status", data)["start"]["text"]
        self.assertLess(text.index("Czeka na Ciebie"), text.index("W toku"))
        self.assertLess(text.index("W toku"), text.index("Gotowe (1)"))
        self.assertLess(text.index("Zablokowane"), text.index("Poczta"), "blocked rows come before the ones in progress")
        for needle in ("Aktualizacja: 2026-11-24 09:30", "Usługi", "1 z 4 gotowych", "Zdecyduj, czy wyłączyć stary serwer", "Otwórz", "Asystent, zmiana 2026-11-24"):
            self.assertIn(needle, text, needle)
        self.assertEqual(self.render("status", data)["links"], ["https://example.org/serwer-plikow"])

    def test_status_page_shows_the_age_of_the_update(self):
        data = self.example("status")
        data["updated"] = date.today().isoformat() + " 08:00"
        self.assertIn(", dziś", self.render("status", data)["start"]["text"])
        data["updated"] = (date.today() - timedelta(days=5)).isoformat() + " 08:00"
        self.assertIn(", 5 dni temu", self.render("status", data)["start"]["text"])

    def test_status_page_with_no_waiting_items_says_so_and_shows_three_with_a_pointer_to_the_rest(self):
        data = self.example("status")
        for item in data["items"]:
            item["state"] = "doing"
        self.assertIn("Nic nie czeka na Ciebie.", self.render("status", data)["start"]["text"])
        data["items"] = [{"name": f"Pozycja {i}", "state": "waiting", "next": "Zrób to.", "who": "Ty", "changed": "2026-11-24"} for i in range(5)]
        text = self.render("status", data)["start"]["text"]
        self.assertIn("Jeszcze 2 niżej na liście.", text)
        for i in range(5):
            self.assertIn(f"Pozycja {i}", text)


if __name__ == "__main__":
    unittest.main()
