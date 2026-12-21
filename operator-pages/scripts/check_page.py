#!/usr/bin/env python3
"""Completeness gate for a filled operator page (decision or status), run before publishing.

Usage: python3 -I check_page.py FILE.html
Reads the working file, never the network. Prints one line per finding and exits 1 on any ERROR;
WARNING and NOTE lines never change the exit status. The page itself does not validate its data:
it only shows a gap as "brak danych". This script is the one place that decides whether the data is complete.
"""
import json
import re
import sys

DEFAULT_TITLES = {"Decyzja do podjęcia", "Status prac"}
ID_RE = re.compile(r"^[a-z0-9-]+$")
UPDATED_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
LEVELS = {"easy", "costly", "none", "unknown"}
STATES = {"done", "doing", "blocked", "waiting"}
NOTE_BYTES = 14 * 1024


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, dict)) and not v)


def _urls(value, path, out):
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "url" and not _blank(v) and not (isinstance(v, str) and v.startswith("https://")):
                out.append(f"{path}.url: a link must start with https://")
            _urls(v, f"{path}.{k}", out)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _urls(v, f"{path}[{i}]", out)


def _text(obj, key, where, out):
    pre = f"{where}." if where else ""
    if not (isinstance(obj.get(key), str) and obj[key].strip()):
        out.append(("ERROR", f"{pre}{key}: missing"))


def _texts(obj, key, where, out, required):
    """A list of non-blank text. Absent is an error only when required."""
    pre = f"{where}." if where else ""
    v = obj.get(key)
    if not required and (v is None or v == []):
        return
    if _blank(v):
        out.append(("ERROR", f"{pre}{key}: missing"))
    elif not isinstance(v, list) or any(not (isinstance(i, str) and i.strip()) for i in v):
        out.append(("ERROR", f"{pre}{key}: must be a list of text"))


def _items(obj, key, where, fields, out, required=False):
    """A list of objects that each need the given non-blank text fields. Absent is an error only when required."""
    pre = f"{where}." if where else ""
    v = obj.get(key)
    if not required and (v is None or v == []):
        return []
    if _blank(v):
        out.append(("ERROR", f"{pre}{key}: missing"))
        return []
    if not isinstance(v, list):
        out.append(("ERROR", f"{pre}{key}: must be a list"))
        return []
    for k, item in enumerate(v):
        if not isinstance(item, dict):
            out.append(("ERROR", f"{pre}{key}[{k}]: not an object"))
        else:
            for f in fields:
                _text(item, f, f"{pre}{key}[{k}]", out)
    return [i for i in v if isinstance(i, dict)]


def _decision(d, n, out):
    where = f"decisions[{n}]"
    for key in ("id", "name", "question", "why"):
        _text(d, key, where, out)
    for key in ("background", "unknown"):
        _texts(d, key, where, out, False)
    did = d.get("id")
    if isinstance(did, str) and not ID_RE.match(did):
        out.append(("ERROR", f"{where}.id: use lowercase letters, digits and hyphens"))
    options = d.get("options") if isinstance(d.get("options"), list) else []
    criteria = d.get("criteria") if isinstance(d.get("criteria"), list) else []
    levels = [o["undo"].get("level") for o in options if isinstance(o, dict) and isinstance(o.get("undo"), dict)]
    levels += ["missing"] * sum(1 for o in options if isinstance(o, dict) and not isinstance(o.get("undo"), dict))
    full = bool(criteria) or any(lv != "easy" for lv in levels)
    _texts(d, "criteria", where, out, False)
    if not 2 <= len(options) <= 5:
        out.append(("ERROR", f"{where}.options: two to five options, found {len(options)}"))
    if full and not 2 <= len(criteria) <= 7:
        out.append(("ERROR", f"{where}.criteria: a full decision needs two to seven criteria, found {len(criteria)}"))
    if full and _blank(d.get("sources")):
        out.append(("ERROR", f"{where}.sources: a full decision needs at least one source"))
    seen = set()
    for j, o in enumerate(options):
        w = f"{where}.options[{j}]"
        if not isinstance(o, dict):
            out.append(("ERROR", f"{w}: not an object"))
            continue
        for key in ("id", "name", "then"):
            _text(o, key, w, out)
        if isinstance(o.get("id"), str):
            if o["id"] == "undecided":
                out.append(("ERROR", f"{w}.id: undecided is reserved for the page's own row"))
            if not ID_RE.match(o["id"]):
                out.append(("ERROR", f"{w}.id: use lowercase letters, digits and hyphens"))
            if o["id"] in seen:
                out.append(("ERROR", f"{w}.id: duplicate in this decision"))
            seen.add(o["id"])
        if not isinstance(o.get("undo"), dict):
            out.append(("ERROR", f"{w}.undo: must be an object with level and how"))
        undo = o.get("undo") if isinstance(o.get("undo"), dict) else {}
        level = undo.get("level")
        if not isinstance(level, str) or level not in LEVELS:
            out.append(("ERROR", f"{w}.undo.level: easy, costly, none or unknown"))
        elif level == "unknown":
            out.append(("WARNING", f"{w}.undo.level: unknown; find out how to go back or say so in unknown[]"))
        if (full or level != "easy") and not (isinstance(undo.get("how"), str) and undo["how"].strip()):
            out.append(("ERROR", f"{w}.undo.how: missing"))
        if full:
            for key in ("what", "pick_if"):
                _text(o, key, w, out)
            for key in ("pros", "cons"):
                _texts(o, key, w, out, True)
                if isinstance(o.get(key), list) and len(o[key]) > 4:
                    out.append(("ERROR", f"{w}.{key}: at most four"))
            values = o.get("values")
            if not isinstance(values, list) or len(values) != len(criteria) or any(v is not None and not isinstance(v, str) for v in values):
                out.append(("ERROR", f"{w}.values: one entry per criterion ({len(criteria)}), text or null when unknown"))
    advice = d.get("advice") if isinstance(d.get("advice"), dict) else None
    if advice is None:
        out.append(("ERROR", f"{where}.advice: missing"))
    else:
        if advice.get("option") is not None and not (isinstance(advice["option"], str) and advice["option"] in seen):
            out.append(("ERROR", f"{where}.advice.option: not an option id of this decision"))
        _texts(advice, "why", f"{where}.advice", out, True)
    _items(d, "dropped", where, ("name", "why"), out)
    _items(d, "sources", where, ("label",), out)


def _decision_page(data, out):
    for key in ("lead", "reply"):
        _text(data, key, "", out)
    decisions = data.get("decisions") if isinstance(data.get("decisions"), list) else []
    if not decisions:
        out.append(("ERROR", "decisions: at least one, as a list"))
    ids = {}
    for n, d in enumerate(decisions):
        if not isinstance(d, dict):
            out.append(("ERROR", f"decisions[{n}]: not an object"))
            continue
        did = d.get("id") if isinstance(d.get("id"), str) else None
        if did in ids:
            out.append(("ERROR", f"decisions[{n}].id: duplicate"))
        opts = d.get("options") if isinstance(d.get("options"), list) else []
        ids[did] = {o.get("id") for o in opts if isinstance(o, dict) and isinstance(o.get("id"), str)}
        _decision(d, n, out)
    _items(data, "links", "", ("text",), out)
    valid = []
    for k, link in enumerate(data.get("links") if isinstance(data.get("links"), list) else []):
        where = f"links[{k}]"
        if not isinstance(link, dict):
            continue
        if link.get("kind") not in ("skips", "excludes"):
            out.append(("ERROR", f"{where}.kind: skips or excludes"))
            continue
        want = 1 if link["kind"] == "skips" else 2
        ok = True
        for side, size in (("if", 2), ("then", want)):
            ref = link.get(side)
            if not isinstance(ref, list) or len(ref) != size:
                out.append(("ERROR", f"{where}.{side}: expected {size} ids"))
                ok = False
            elif not all(isinstance(r, str) for r in ref) or ref[0] not in ids or (size == 2 and ref[1] not in ids[ref[0]]):
                out.append(("ERROR", f"{where}.{side}: unknown decision or option id"))
                ok = False
        if ok:
            valid.append((k, link))
    skipped = {link["then"][0] for _, link in valid if link["kind"] == "skips"}
    for k, link in valid:
        if link["if"][0] in skipped:
            out.append(("ERROR", f"links[{k}].if: decision {link['if'][0]} can itself be skipped; a link may not start from a skippable decision"))
    _items(data, "assumed", "", ("text", "because"), out)
    _items(data, "steps", "", ("who", "text"), out)
    for k, step in enumerate(data.get("steps") if isinstance(data.get("steps"), list) else []):
        if isinstance(step, dict) and "you" in step and not isinstance(step["you"], bool):
            out.append(("ERROR", f"steps[{k}].you: true or false"))
    _items(data, "details", "", ("title", "text"), out)
    _texts(data, "risks", "", out, False)
    link = data.get("link")
    if link is not None:
        if not isinstance(link, dict):
            out.append(("ERROR", "link: must be an object with label and url"))
        else:
            _text(link, "label", "link", out)
            _text(link, "url", "link", out)


def _status_page(data, out):
    if not isinstance(data.get("items"), list):
        out.append(("ERROR", "items: must be a list"))
        return
    for k, it in enumerate(data["items"]):
        where = f"items[{k}]"
        if not isinstance(it, dict):
            out.append(("ERROR", f"{where}: not an object"))
            continue
        for key in ("name", "state", "next", "who", "changed"):
            if _blank(it.get(key)) and not (key == "next" and it.get("state") == "done"):
                out.append(("ERROR", f"{where}.{key}: missing"))
        if not isinstance(it.get("state"), str) or it["state"] not in STATES:
            out.append(("ERROR", f"{where}.state: done, doing, blocked or waiting"))


def check(html):
    """Returns a list of (level, message) findings for the filled page text."""
    out = []
    m = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)
    if not m:
        return [("ERROR", "data block: not found")]
    raw = m.group(1)
    if "REPLACE_ME" in raw:
        return [("ERROR", "data block: the placeholder is still there")]
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    if not title or title.group(1).strip() in DEFAULT_TITLES:
        out.append(("ERROR", "title: still the default; set a name for this page"))
    elif ":" in title.group(1):
        out.append(("ERROR", "title: no colon"))
    if "<" in raw:
        out.append(("ERROR", "data block: contains a raw <; write it as \\u003c"))
    try:
        data = json.loads(raw)
    except ValueError as e:
        return out + [("ERROR", f"data block: invalid JSON ({e})")]
    if not isinstance(data, dict):
        return out + [("ERROR", "data block: not an object")]
    for key in ("title", "updated"):
        if _blank(data.get(key)):
            out.append(("ERROR", f"{key}: missing"))
    if isinstance(data.get("updated"), str) and not UPDATED_RE.match(data["updated"]):
        out.append(("ERROR", "updated: use YYYY-MM-DD HH:MM"))
    urls = []
    _urls(data, "", urls)
    out += [("ERROR", u.lstrip(".")) for u in urls]
    if "items" in data:
        _status_page(data, out)
    else:
        _decision_page(data, out)
    size = len(raw.encode("utf8"))
    if size > NOTE_BYTES:
        out.append(("NOTE", f"data block is {size // 1024} KB; informational only, nothing is capped"))
    return out


def main(argv):
    if len(argv) != 2:
        print("usage: check_page.py FILE.html", file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding="utf8") as f:
            findings = check(f.read())
    except OSError as e:
        print(f"cannot read {argv[1]}: {e.strerror}", file=sys.stderr)
        return 2
    for level, msg in findings:
        print(f"{level} {msg}")
    errors = sum(1 for lv, _ in findings if lv == "ERROR")
    print(f"{errors} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
