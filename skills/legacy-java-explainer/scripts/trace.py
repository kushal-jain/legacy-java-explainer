#!/usr/bin/env python3
"""Trace what a click in a legacy Spring + JSP + jQuery app does, down to the SQL.

Usage: python trace.py PROJECT [--find TEXT] [--table NAME] [--out DIR] [--json]

Reads source files only. It never runs, builds or changes the project.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from java_source import JavaProject  # noqa: E402
from web_source import UNKNOWN, Page  # noqa: E402

SKIP_DIRS = {".git", ".svn", ".idea", "target", "build", "bin", "node_modules", "bower_components", "test", "tests"}
LIBRARIES = re.compile(r"^(vendors?|plugins?|libs?|third[-_]?party|ueditor|ckeditor|tinymce|kindeditor|(jquery|bootstrap|easyui|"
                       r"layui|echarts|highcharts|extjs|dojo)([-_.\d].*)?)$", re.I)
PAGES = (".jsp", ".jspf", ".tag", ".html", ".htm", ".js")
MAX_BYTES, MAX_DEPTH, MAX_PATHS = 2_000_000, 12, 40


class Tracer:
    def __init__(self, root):
        self.root = Path(root)
        self.java, self.pages = JavaProject(), []
        self._load()
        self.java.link()
        self.endpoints = self.java.endpoints()
        self.used = set()

    def _load(self):
        for folder, dirs, names in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            here = Path(folder).relative_to(self.root).as_posix()
            if "/java/" not in f"/{here}/":
                bundled = [d for d in dirs if LIBRARIES.match(d)]
                dirs[:] = [d for d in dirs if d not in bundled]
                self.java.warnings += [f"{here}/{d}/: skipped as a third-party library".removeprefix("./") for d in bundled]
            for name in sorted(names):
                path, low = Path(folder) / name, name.lower()
                if not low.endswith(PAGES + (".java", ".xml")) or path.is_symlink():
                    continue
                if low.endswith(".js") and re.search(r"[.-]min\.js$|^(jquery|bootstrap|angular|react)[\w.-]*\.js$", low):
                    continue
                rel = path.relative_to(self.root).as_posix()
                if path.stat().st_size > MAX_BYTES:
                    self.java.warnings.append(f"{rel}: skipped, larger than {MAX_BYTES // 1_000_000} MB")
                    continue
                data = path.read_bytes()
                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = data.decode("latin-1")
                if low.endswith(".java"):
                    self.java.add_java(rel, text)
                elif low.endswith(".xml"):
                    self.java.add_xml(rel, text)
                else:
                    self.pages.append(Page(rel, text))

    # ----- browser side -----

    def _pages_for(self, page):
        """The page itself plus the scripts and fragments it includes."""
        found, queue = [], [page]
        while queue:
            p = queue.pop(0)
            if p not in found:
                found.append(p)
                queue += [q for q in self.pages if q.path.rsplit("/", 1)[-1] in p.includes]
        return found

    def _function(self, name, page):
        def named(pages):
            return [(p, r) for p in pages for r in p.regions if r.kind == "function" and r.label == name]
        near = named(self._pages_for(page))
        if near:
            return near[0]
        anywhere = named(self.pages)
        return anywhere[0] if len(anywhere) == 1 else None

    def _requests(self, page, requests, calls, seen=()):
        """Every request reachable from an event, with the functions on the way."""
        out = [(r, []) for r in requests if not re.match(r"(https?:)?//", r.url)]
        for name in dict.fromkeys(calls):
            if name.startswith("#form:"):
                form = next((p.forms[name[6:]] for p in self._pages_for(page) if name[6:] in p.forms), None)
                out += [(form, [])] if form else []
                continue
            hit = self._function(name, page)
            if not hit or hit[1] in seen or len(seen) > 8:
                continue
            owner, fn = hit
            step = {"layer": "script", "name": f"{fn.label}()", "where": fn.where}
            out += [(r, [step] + via) for r, via in self._requests(owner, fn.requests, fn.calls, (*seen, fn))]
        return out

    def triggers(self):
        for page in self.pages:
            for t in page.markup:
                yield page, t.label, t.where, self._requests(page, t.requests, t.calls)
            for r in page.regions:
                if r.kind != "function":
                    yield page, self._name(page, r.label), r.where, self._requests(page, r.requests, r.calls)

    def _name(self, page, label):
        """Add the button text when the button is on a page that includes this script."""
        m = re.fullmatch(r"(\w+) #([\w-]+)", label)
        if m:
            for p in self.pages:
                if m.group(2) in p.elements and page in self._pages_for(p):
                    return f"{m.group(1)} “{p.elements[m.group(2)]}” (#{m.group(2)})"
        return label

    # ----- matching a request to an endpoint -----

    @staticmethod
    def _parts(url):
        path = re.split(r"[?#;]", url.replace("//", "/"))[0]
        return [s for s in path.strip("/").split("/") if s]

    @staticmethod
    def _fit(have, want):
        """Specificity of a match between request and endpoint segments, or None."""
        score = 0
        if want and want[-1] == "**":
            if len(have) < len(want) - 1:
                return None
            have, want = have[:len(want) - 1], want[:-1]
        if len(have) != len(want):
            return None
        for h, w in zip(have, want):
            if "{" in w and not w.startswith("{*"):
                shape = re.sub(r"\\\{[^{}]*\\\}", ".+", re.escape(w))
                if h != UNKNOWN and not re.fullmatch(shape, h):
                    return None
                score += 1
            elif w == "*":
                score += 1
            elif h == w or re.sub(r"\.(do|html?|json|action)$", "", h) == w:
                score += 3
            elif "*" in w and re.fullmatch(re.escape(w).replace(r"\*", ".*"), h):
                score += 2
            elif UNKNOWN in h and h != UNKNOWN and re.fullmatch(re.escape(h).replace(re.escape(UNKNOWN), ".+"), w):
                score += 1
            else:
                return None
        return score

    def _shown_at(self, page):
        """Endpoints whose controller shows this page."""
        stem = re.sub(r"\.\w+$", "", page.path)
        return [e for e in self.endpoints
                if any(stem.endswith("/" + v.split(":")[-1].strip("/")) for v in e["views"] if v.strip("/"))]

    def match(self, page, request):
        """(endpoints, reason when there is none)"""
        if request.own_page:
            hits = self._shown_at(page)
            if not hits:
                return [], "the form has no action in the markup; a script may set or send it"
            urls = list(dict.fromkeys(e["path"] for e in hits))
            found = []
            for url in urls:
                for e in self._best(self._parts(url), request.verb, exact=url)[0]:
                    if e not in found:
                        found.append(e)
            return found, "" if found else f"no handler accepts {request.verb} for {', '.join(urls)}"
        have = self._parts(request.url)
        if have and all(p == UNKNOWN for p in have):
            return [], "the URL is built at run time"
        best, other_verb = self._best(have, request.verb)
        if best:
            return best, ""
        for prefix in self.java.prefixes:
            cut = self._parts(prefix)
            if have[:len(cut)] == cut:
                best, _ = self._best(have[len(cut):], request.verb)
                if best:
                    return best, ""
        if have and not request.url.startswith("/"):
            for shown in self._shown_at(page):              # relative to the URL that shows the page
                best, _ = self._best(self._parts(shown["path"])[:-1] + have, request.verb)
                if best:
                    return best, ""
            hits = [e for e in self.endpoints if len(self._parts(e["path"])) > len(have) and self._accepts(e, request.verb)
                    and self._fit(have, self._parts(e["path"])[-len(have):]) is not None]
            if len({e["path"] for e in hits}) == 1:
                return hits, ""
            if hits:
                return [], "the URL is relative and could be " + ", ".join(sorted({e["path"] for e in hits})[:4])
        if re.search(r"\.(jsp|html?)$", re.split(r"[?#]", request.url)[0]):
            return [], "this opens a page file directly, not a controller"
        return [], other_verb or "no controller mapping was found for this URL"

    @staticmethod
    def _accepts(endpoint, verb):
        return not endpoint["verbs"] or verb in endpoint["verbs"]

    def _best(self, have, verb, exact=None):
        scored = []
        for e in self.endpoints:
            score = 99 if exact and e["path"] == exact else self._fit(have, self._parts(e["path"]))
            if score is not None:
                scored.append((score, e))
        allowed = [(s, e) for s, e in scored if self._accepts(e, verb)]
        if allowed:
            top = max(s for s, _ in allowed)
            return [e for s, e in allowed if s == top], ""
        if scored:
            verbs = sorted({v for _, e in scored for v in e["verbs"]})
            return [], f"the URL exists, but only for {', '.join(verbs)}, not {verb}"
        return [], ""

    # ----- server side -----

    def server_paths(self, method, layer="controller", seen=()):
        """[(frames, sql row or None)] from a method down to the database."""
        frame = {"layer": layer, "name": method.label, "where": method.where}
        out = [([frame], row) for row in self.java.database(method)]
        gaps = []
        if method.end and len(seen) < MAX_DEPTH:
            for line, targets, missing in self.java.calls(method):
                if missing:
                    gaps.append(missing)
                for target in targets:
                    if target is method or target in seen:
                        continue
                    note = {"choices": len(targets)} if len(targets) > 1 else {}
                    below, more = self.server_paths(target, "code", (*seen, method))
                    gaps += more
                    for frames, row in below:
                        head = {**frames[0], **note, "called_at": line}
                        out.append(([frame, head] + frames[1:], row))
                    if len(out) > MAX_PATHS * 4:
                        break
        return out, gaps

    def run(self):
        traces = []
        for page, label, where, requests in self.triggers():
            for request, via in requests:
                endpoints, reason = self.match(page, request)
                base = {"page": page.path, "action": label, "where": where, "script": via,
                        "request": f"{request.verb} {request.url or '(own page)'}", "request_where": request.where}
                if not endpoints:
                    traces.append({**base, "endpoint": None, "status": "no-endpoint", "reason": reason, "paths": [], "tables": []})
                for e in endpoints:
                    self.used.add((e["path"], e["where"]))
                    paths, gaps, seen = [], [], set()
                    for handler, layer in [(h, "runs first") for h in e["setup"]] + [(h, "controller") for h in e["handlers"]]:
                        found, more = self.server_paths(handler, layer)
                        gaps += more
                        for frames, row in found:
                            key = (tuple(f["name"] for f in frames), row[0])
                            if key not in seen:
                                seen.add(key)
                                paths.append({"frames": frames, "sql": row[0], "tables": row[1], "sql_where": row[2]})
                    reason = ""
                    if not paths:
                        reason = ("source not found for " + ", ".join(dict.fromkeys(gaps))) if gaps else "no database access was found"
                    onward = [v[9:] for v in e["views"] if v.startswith("redirect:")]
                    if not paths and onward:
                        reason += f"; it can redirect to {', '.join(onward)}"
                    if len(paths) > MAX_PATHS:
                        reason = f"showing {MAX_PATHS} of {len(paths)} paths"
                    traces.append({**base, "endpoint": f"{'/'.join(e['verbs']) or 'ANY'} {e['path']}",
                                   "handler": e["handlers"][0].label, "handler_where": e["where"],
                                   "status": "sql" if paths else "no-sql", "reason": reason, "paths": paths[:MAX_PATHS],
                                   "tables": sorted({t for p in paths for t in p["tables"]})})
        unique = {json.dumps([t["page"], t["where"], t["action"], t["request_where"], t["endpoint"]]): t for t in traces}
        uncalled = [{"endpoint": f"{'/'.join(e['verbs']) or 'ANY'} {e['path']}", "where": e["where"]}
                    for e in self.endpoints if (e["path"], e["where"]) not in self.used]
        return {"traces": list(unique.values()), "uncalled": uncalled, "warnings": self.java.warnings,
                "counts": {"java_classes": sum(len(f.classes) for f in self.java.files), "pages": len(self.pages),
                           "endpoints": len(self.endpoints)}}


# ---------- output ----------

def md(text, limit=300):
    text = re.sub(r"\s+", " ", str(text)).replace("`", "'")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def short(where):
    return where.rsplit("/", 1)[-1]


def ladder(t):
    """One action as indented text. Full paths are in traces.json."""
    lines = [f"{md(t['action'])}    {short(t['where'])}"]
    lines += [f"  → {s['name']}    {short(s['where'])}" for s in t["script"]]
    lines.append(f"  → {md(t['request'])}    {short(t['request_where'])}")
    if not t["endpoint"]:
        return lines + [f"  ✗ stopped: {md(t['reason'])}"]
    lines.append(f"  → {md(t['endpoint'])}")
    shown = []
    for path in t["paths"]:
        for depth, f in enumerate(path["frames"]):
            if [x["name"] for x in path["frames"][:depth + 1]] in shown:
                continue
            shown.append([x["name"] for x in path["frames"][:depth + 1]])
            notes = [n for n in ("runs before the handler" if f["layer"] == "runs first" else "",
                                 f"1 of {f['choices']} implementations" if "choices" in f else "") if n]
            lines.append("  " + "  " * (depth + 1) + f"→ {f['name']}    {short(f['where'])}" + (f"    ({'; '.join(notes)})" if notes else ""))
        lines.append("  " + "  " * (len(path["frames"]) + 1) + f"⛁ {md(path['sql'])}    {short(path['sql_where'])}")
    if not t["paths"]:
        lines.append(f"    → {t['handler']}    {short(t['handler_where'])}")
    if t["reason"]:
        lines.append(f"  {'✗ stopped' if not t['paths'] else 'note'}: {md(t['reason'])}")
    return lines


def mermaid(t):
    ids, lines = {}, ["```mermaid", "flowchart LR"]

    def node(text):
        safe = re.sub(r"[\"<>`#;&]", " ", md(text, 70))
        if safe not in ids:
            ids[safe] = f"n{len(ids)}"
            lines.append(f'  {ids[safe]}["{safe}"]')
        return ids[safe]
    front = [t["action"]] + [s["name"] for s in t["script"]] + [t["request"]]
    edges = list(zip(front, front[1:]))
    for p in t["paths"]:
        chain = [t["request"]] + [f["name"] for f in p["frames"]] + [p["sql"]]
        edges += zip(chain, chain[1:])
    for a, b in dict.fromkeys((node(a), node(b)) for a, b in edges):
        lines.append(f"  {a} --> {b}")
    return lines + ["```"]


def report(result, title, draw):
    traces, count = result["traces"], Counter(t["status"] for t in result["traces"])
    c = result["counts"]
    out = [f"# Click-to-SQL map: {md(title)}", "",
           f"Read {c['java_classes']} Java classes, {c['pages']} pages and scripts, {c['endpoints']} endpoints.", "",
           "| Result | Actions |", "|---|---|",
           f"| Traced to SQL | {count['sql']} |",
           f"| Reached a controller, no SQL found | {count['no-sql']} |",
           f"| Stopped before a controller | {count['no-endpoint']} |", "",
           "This comes from reading source code, not from running it. Check a link before you change code because of it.", ""]
    for page in dict.fromkeys(t["page"] for t in traces):
        out += [f"## {md(page)}", ""]
        for t in [t for t in traces if t["page"] == page]:
            out += ["```text", *ladder(t), "```", ""]
            if draw and t["paths"]:
                out += mermaid(t) + [""]
    if result["uncalled"]:
        out += ["## Endpoints with no caller found", "",
                "They may still be used by other systems, bookmarks or scripts this tool could not read.", ""]
        out += [f"- `{md(e['endpoint'])}` ({e['where']})" for e in result["uncalled"]] + [""]
    if result["warnings"]:
        out += ["## Files not read", ""] + [f"- {md(w)}" for w in result["warnings"]] + [""]
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Trace clicks in a legacy Spring + JSP + jQuery app down to the SQL.")
    parser.add_argument("project", help="folder containing the source code")
    parser.add_argument("--find", metavar="TEXT", help="only actions whose label, page or request contains TEXT")
    parser.add_argument("--table", metavar="NAME", help="only actions that touch this database table")
    parser.add_argument("--out", metavar="DIR", help="write TRACES.md and traces.json to DIR")
    parser.add_argument("--mermaid", action="store_true", help="add diagrams to TRACES.md")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    args = parser.parse_args(argv)
    if not Path(args.project).is_dir():
        print(f"error: {args.project} is not a folder", file=sys.stderr)
        return 2
    result = Tracer(args.project).run()
    if not result["counts"]["java_classes"] or not result["counts"]["pages"]:
        print("error: need both .java files and pages (.jsp, .html or .js) under this folder", file=sys.stderr)
        return 2
    if args.find or args.table:
        text, table = (args.find or "").lower(), (args.table or "").upper()
        result["traces"] = [t for t in result["traces"]
                            if text in f"{t['action']} {t['page']} {t['request']}".lower()
                            and (not table or table in [x.rsplit(".", 1)[-1] for x in t["tables"]] + t["tables"])]
        result["uncalled"] = []
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "traces.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (out / "TRACES.md").write_text(report(result, Path(args.project).resolve().name, args.mermaid), encoding="utf-8")
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    if not args.out or args.find or args.table:
        for t in result["traces"]:
            print("\n".join(ladder(t)) + "\n")
    count = Counter(t["status"] for t in result["traces"])
    print(f"{len(result['traces'])} actions: {count['sql']} traced to SQL, {count['no-sql']} reached a controller only, "
          f"{count['no-endpoint']} stopped earlier")
    if args.out:
        print(f"Written to {args.out}/")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        sys.exit(main())
    except BrokenPipeError:          # output piped to head or less
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
