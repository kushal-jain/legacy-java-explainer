"""Find what a user can do on a page and which request it sends."""
from __future__ import annotations

import re
from bisect import bisect_left
from dataclasses import dataclass, field

from java_source import close, mask, split_args, squeeze

EVENTS = "click|dblclick|submit|change|blur|focus|keyup|keydown|keypress|mousedown|mouseup"
CONTEXT = re.compile(r"context_?path|getContextPath|\b(?:ctx|root|base|base_?path|base_?url|app_?path|app_?root)\b", re.I)
STATIC = re.compile(r"\.(css|js|png|jpe?g|gif|svg|ico|woff2?|pdf)$", re.I)
UNKNOWN = "{*}"


@dataclass
class Request:
    verb: str
    url: str
    where: str
    own_page: bool = False


@dataclass
class Region:
    """A stretch of script: an event handler, a named function, or page load."""
    kind: str
    label: str
    where: str
    start: int
    end: int
    requests: list = field(default_factory=list)
    calls: list = field(default_factory=list)      # names of functions it calls


@dataclass
class Trigger:
    page: str
    label: str
    where: str
    requests: list
    calls: list


def attr(tag, name):
    m = re.search(rf"\b{name}\s*=\s*(\"([^\"]*)\"|'([^']*)')", tag, re.I | re.S)
    return None if not m else (m.group(2) if m.group(2) is not None else m.group(3))


def expression_end(bare, start):
    """Where a JavaScript expression ends, ignoring separators inside brackets."""
    depth = 0
    for i in range(start, len(bare)):
        c = bare[i]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                return i
            depth -= 1
        elif c in ";," and depth == 0:
            return i
        elif c == "\n" and depth == 0 and bare[start:i].strip() and not bare[start:i].rstrip().endswith("+") \
                and not bare[i:].lstrip().startswith(("+", ".")):
            return i
    return len(bare)


def clean_markup(text):
    """Resolve JSP URL tags and expressions. Line numbers are preserved."""
    def keep(replacement, original):
        return replacement + "\n" * original.count("\n")
    text = re.sub(r"<%--.*?--%>|<!--.*?-->", lambda m: "\n" * m.group().count("\n"), text, flags=re.S)
    urls = {}

    def url_tag(m):
        tag = m.group()
        value, var = attr(tag, "value") or "", attr(tag, "var")
        if var:
            urls[var] = value
            return "\n" * tag.count("\n")
        return keep(value, tag)
    text = re.sub(r"<(c|spring|s):url\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*?(?:/>|>(?:(?!</\1:url>).)*?</\1:url>|>)", url_tag, text, flags=re.S)

    def expression(m):
        body = m.group(1) if m.group(1) is not None else m.group(2)
        for name in re.findall(r"\w+", body):
            if name in urls:
                return keep(urls[name], m.group())
        return keep("" if CONTEXT.search(body) else UNKNOWN, m.group())
    return re.sub(r"\$\{([^{}]*)\}|<%=(.*?)%>", expression, text, flags=re.S)


class Page:
    """One JSP, HTML or JavaScript file."""

    def __init__(self, path, text):
        self.path = path
        self.is_script = path.lower().endswith(".js")
        if self.is_script:
            self.text = script = text
        else:
            self.text = self.html = clean_markup(text)
            script = re.sub(r"[^\n]", " ", self.text)
            for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", self.text, re.S | re.I):
                script = script[:m.start(2)] + m.group(2) + script[m.end(2):]
                self.html = self.html[:m.start(2)] + re.sub(r"[^\n]", " ", m.group(2)) + self.html[m.end(2):]
        self.js = mask(script, quotes="\"'`")
        self.bare = mask(script, strings=True, quotes="\"'`")
        self.includes = [s.rsplit("/", 1)[-1].split("?")[0] for s in re.findall(r"<script\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)", self.text, re.I)]
        self.includes += [s.rsplit("/", 1)[-1] for s in re.findall(r"(?:include\s+file|jsp:include\s+page|c:import\s+url)\s*=\s*[\"']([^\"']+)", self.text)]
        self.breaks = [m.start() for m in re.finditer("\n", self.text)]
        self.elements, self.forms, self.markup = {}, {}, []
        self.regions = []
        if not self.is_script:
            self._read_markup()
        self._read_script()

    def at(self, pos):
        return f"{self.path}:{bisect_left(self.breaks, pos) + 1}"

    # ----- markup -----

    def _read_markup(self):
        quoted = r"(?:[^>\"']|\"[^\"]*\"|'[^']*')*"
        for m in re.finditer(rf"<([a-zA-Z][\w:-]*)\b({quoted})>", self.html):
            name, tag = m.group(1).lower(), m.group(2)
            if name in ("script", "style", "link"):
                continue
            ident = attr(tag, "id") or ""
            closing = self.html.find("</" + m.group(1), m.end())
            inner = self.html[m.end():closing] if 0 <= closing - m.end() < 400 else ""
            words = squeeze(re.sub(r"<[^>]*>", " ", inner)).replace(UNKNOWN, "…") if name in ("a", "button", "option", "span", "label") else ""
            words = words or attr(tag, "value") or attr(tag, "title") or ident or attr(tag, "name") or name
            label = squeeze(words.replace(UNKNOWN, "…"))[:60]
            if ident:
                self.elements[ident] = label
            if name in ("form", "form:form"):
                action = attr(tag, "action")
                verb = (attr(tag, "method") or ("post" if name == "form:form" else "get")).upper()
                request = Request(verb, action or "", self.at(m.start()), own_page=not action)
                self.forms[ident or f"@{m.start()}"] = request
                end = self.html.find("</" + m.group(1), m.end())
                form = self.html[m.end():end if end > 0 else len(self.html)]
                submit = re.search(rf"<(?:button\b{quoted}>(.*?)</button|input\b({quoted}type\s*=\s*[\"']submit[\"']{quoted}))", form, re.S | re.I)
                text = ""
                if submit:
                    text = squeeze(re.sub(r"<[^>]*>", " ", submit.group(1) or "")) or attr(submit.group(2) or "", "value") or ""
                self.markup.append(Trigger(self.path, f"submit form “{squeeze(text.replace(UNKNOWN, '…'))[:60] or ident or 'unnamed'}”",
                                           self.at(m.start()), [request], []))
            href = attr(tag, "href") if name == "a" else None
            if ":" in name and name.split(":")[0] not in ("c", "spring", "s", "form", "fmt", "fn", "jsp"):
                href = attr(tag, "url") or attr(tag, "href")         # the project's own link tags
            code = [attr(tag, "on" + e) for e in EVENTS.split("|")]
            code = [c for c in code if c]
            if href and href.lower().startswith("javascript:"):
                code.append(href[11:])
                href = None
            requests, calls = [], []
            if href and not href.startswith(("#", "http:", "https:", "mailto:", "//")) and not STATIC.search(href.split("?")[0]):
                requests.append(Request("GET", href, self.at(m.start())))
            for c in code:
                region = Region("inline", "", "", 0, len(c))
                self._scan(mask(c), mask(c, strings=True), region, [region], self.at(m.start()))
                requests += region.requests
                calls += region.calls
            if requests or calls:
                verb = "click" if code else "link"
                self.markup.append(Trigger(self.path, f"{verb} “{label}”", self.at(m.start()), requests, calls))

    # ----- script -----

    def _function_at(self, pos):
        """(body start, body end) if a function literal starts at pos."""
        m = re.compile(r"\s*(?:async\s+)?(?:function\b\s*\w*\s*(\()|(\()(?=[^()]*\)\s*=>)|(\w+)\s*=>\s*)").match(self.bare, pos)
        if not m:
            return None
        i = m.end()
        if not m.group(3):
            i = close(self.bare, m.start(1) if m.group(1) else m.start(2)) + 1
        brace = re.compile(r"\s*(?:=>\s*)?\{").match(self.bare, i)
        if not brace:
            return None
        return brace.end(), close(self.bare, brace.end() - 1)

    def _read_script(self):
        js, bare = self.js, self.bare
        for m in re.finditer(r"\bfunction\s+(\w+)\s*\(|([\w$]+)\s*[=:]\s*(?=(?:async\s+)?(?:function\b|\([^()]*\)\s*=>))", bare):
            body = self._function_at(m.start() if m.group(1) else m.end())
            if body:
                name = m.group(1) or m.group(2)
                self.regions.append(Region("function", name, self.at(m.start()), body[0], body[1]))

        def handler(pos, args_at, event, selector):
            fn = self._function_at(args_at)
            found = re.search(r"#([\w-]+)", selector)
            named = found and self.elements.get(found.group(1))
            label = f"{event} “{named}” ({selector})" if named else f"{event} {selector}"
            if fn:
                self.regions.append(Region("event", label, self.at(pos), fn[0], fn[1]))
            else:
                ref = re.compile(r"\s*([\w$.]+)\s*[,)]").match(bare, args_at)
                if ref:
                    region = Region("event", label, self.at(pos), -1, -1)
                    region.calls.append(ref.group(1).rsplit(".", 1)[-1])
                    self.regions.append(region)
        selector = r"(?:\$|jQuery)\(\s*((?:[^()'\"]|'[^']*'|\"[^\"]*\")*)\)(?:\s*\.\s*(?!on\b|bind\b|live\b|delegate\b)(?!(?:%s)\s*\()\w+\([^()]*\))*" % EVENTS
        for m in re.finditer(selector + rf"\s*\.\s*({EVENTS})\s*\(", js):
            if not re.match(r"\s*\)", js[m.end():]):
                handler(m.start(), m.end(), m.group(2), m.group(1).strip(" '\""))
        for m in re.finditer(selector + r"\s*\.\s*(on|bind|live|delegate|one)\s*\(", js):
            stop = close(bare, m.end() - 1)
            args = split_args(js[m.end():stop], bare[m.end():stop])
            if len(args) < 2:
                continue
            names = [a.strip().strip("'\"") for a in args]
            order = (names[1], names[0]) if m.group(2) == "delegate" else (names[0], names[1] if len(args) > 2 else "")
            target = order[1] or m.group(1).strip(" '\"")
            if re.match(rf"(?:{EVENTS})\b", order[0]):
                last = stop - len(args[-1])
                handler(m.start(), last, order[0].split(".")[0].split()[0], target)
        for m in re.finditer(r"([\w$.()'\"#-]+)\.addEventListener\(\s*['\"](\w+)['\"]\s*,", js):
            if re.fullmatch(EVENTS, m.group(2)):
                ident = re.search(r"getElementById\(['\"]([\w-]+)", m.group(1))
                handler(m.start(), m.end(), m.group(2), "#" + ident.group(1) if ident else m.group(1))
        load = Region("load", "page load", self.at(0), 0, len(js))
        self.regions.append(load)
        self._scan(js, bare, load, self.regions, None)

    def _owner(self, pos, regions):
        inside = [r for r in regions if r.start <= pos < r.end]
        return min(inside, key=lambda r: r.end - r.start)

    def _scan(self, js, bare, default, regions, where):
        def add(pos, verb, url):
            self._owner(pos, regions).requests.append(Request(verb.upper(), url, where or self.at(pos)))
        for m in re.finditer(r"\b(ajax|ajaxSubmit|ajaxForm)\s*\(\s*|\.\s*form\s*\(\s*['\"] *['\"]\s*,\s*", bare):
            sends_form = m.group(1) != "ajax"
            stop = close(bare, bare.index("(", m.start()))
            options = js[m.end():stop]
            opt_bare = bare[m.end():stop]
            url_at = re.search(r"\burl\s*:\s*", opt_bare)
            if url_at:
                end = url_at.end() + len(split_args(options[url_at.end():].rstrip("} \n\t"), opt_bare[url_at.end():].rstrip("} \n\t"))[0])
                expression = options[url_at.end():end]
            elif options[:1] in "\"'":
                expression = split_args(options, opt_bare)[0]
            else:
                continue
            verb = re.search(r"\b(?:type|method)['\"]?\s*:\s*['\"](\w+)", options)
            add(m.start(), verb.group(1) if verb else "POST" if sends_form else "GET", self.url(expression, js, bare, m.start(), regions))
        for m in re.finditer(r"(?:\$|jQuery)\s*\.\s*(getJSON|get|post)\s*\(|\bfetch\s*\(|\.\s*load\s*\(", bare):
            stop = close(bare, m.end() - 1)
            args = split_args(js[m.end():stop], bare[m.end():stop])
            if not args or re.match(r"\s*(function|\()", args[0]) or ("load" in m.group() and args[0].strip()[:1] not in "'\""):
                continue
            verb = "POST" if m.group(1) == "post" else "GET"
            if "fetch" in m.group():
                given = re.search(r"\bmethod\s*:\s*['\"](\w+)", js[m.end():stop])
                verb = given.group(1) if given else "GET"
            add(m.start(), verb, self.url(args[0], js, bare, m.start(), regions))
        for m in re.finditer(r"\blocation(?:\s*\.\s*href)?\s*=(?!=)\s*|\blocation\s*\.\s*(?:assign|replace)\s*\(|\bwindow\s*\.\s*open\s*\(", bare):
            stop = re.compile(r"[;\n}]|$").search(bare, m.end()).start()
            parts = split_args(js[m.end():stop].rstrip(") "), bare[m.end():stop].rstrip(") "))
            if parts:
                add(m.start(), "GET", self.url(parts[0], js, bare, m.start(), regions))
        for m in re.finditer(r"(?:\$|jQuery)\(\s*['\"]#([\w-]+)['\"]\s*\)\s*\.\s*submit\s*\(\s*\)", js):
            self._owner(m.start(), regions).calls.append("#form:" + m.group(1))
        for m in re.finditer(r"([\w$]+)\s*\(", bare):
            if not bare[:m.start()].rstrip().endswith("function"):
                self._owner(m.start(), regions).calls.append(m.group(1))

    def url(self, expression, js="", bare="", pos=0, regions=(), depth=0):
        """Best static reading of a URL expression; unknown parts become {*}."""
        parts, last, level = [], 0, 0
        shadow = mask(expression, strings=True, quotes="\"'`")
        for i, c in enumerate(shadow):
            level += (c in "([{") - (c in ")]}")
            if c == "+" and level == 0:
                parts.append(expression[last:i])
                last = i + 1
        parts.append(expression[last:])
        out = ""
        for part in (p.strip() for p in parts):
            text = re.fullmatch(r"'([^']*)'|\"([^\"]*)\"|`([^`]*)`", part, re.S)
            if text:
                out += re.sub(r"\$\{[^}]*\}", UNKNOWN, next(g for g in text.groups() if g is not None))
                continue
            value = None
            call = re.fullmatch(r"(?:[\w$]+\s*\.\s*)*([\w$]+)\s*\(.*\)", part, re.S)
            name = re.fullmatch(r"(?:[\w$]+\s*\.\s*)*([\w$]+)", part)
            if depth < 4 and call:
                fn = next((r for r in regions if r.kind == "function" and r.label == call.group(1)), None)
                back = fn and re.compile(r"\breturn\s+").search(bare, fn.start, fn.end)
                if back:
                    value = self.url(js[back.end():expression_end(bare, back.end())], js, bare, fn.start, regions, depth + 1)
            elif depth < 4 and name:
                found = [(m.start(), m.end()) for m in re.finditer(rf"\b{re.escape(name.group(1))}\s*[=:](?!=)\s*", bare)]
                earlier = [f for f in found if f[0] < pos] or found
                if earlier:
                    a = earlier[-1][1]
                    stop = expression_end(bare, a)
                    if js[a:stop].strip() != part and not re.match(r"function\b", js[a:stop]):
                        value = self.url(js[a:stop], js, bare, earlier[-1][0], regions, depth + 1)
            if value is None or value == UNKNOWN:
                value = "" if not out and CONTEXT.search(part) else UNKNOWN
            out += value
        return re.sub(r"(?:\{\*\}){2,}", UNKNOWN, out)
