"""Read Java sources, Spring XML and MyBatis XML without compiling anything."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

MODIFIERS = r"(?:(?:public|protected|private|static|final|abstract|synchronized|transient|volatile|default|native|strictfp)\s+)*"
NOT_CALLS = {"if", "for", "while", "switch", "catch", "return", "new", "throw", "synchronized", "super", "this", "assert"}
SQL_START = re.compile(
    r"^\s*\(?\s*(select\s.*?\sfrom\s|insert\s+into\s|update\s+[\w.\"{}]+(?:\s+\w+)?\s+set\s|delete\s+from\s|"
    r"merge\s+into\s|with\s+\w+\s+as\s*\(|\{\s*(?:\?\s*=\s*)?call\s|call\s+\w|from\s+[A-Z]\w*)", re.I | re.S)
ORM_CALL = re.compile(
    r"\b(em|entityManager|session|currentSession|hibernateTemplate|getSession\(\)|getCurrentSession\(\)|getHibernateTemplate\(\))"
    r"\s*\.\s*(persist|merge|save|saveOrUpdate|update|delete|remove|get|load|find|loadAll|getReference)\s*\(")
SPRING_DATA = {"Repository", "CrudRepository", "JpaRepository", "PagingAndSortingRepository", "ListCrudRepository"}


def mask(text, strings=False, quotes="\"'"):
    """Blank out comments (and string contents), keeping every offset the same."""
    out, i, n = list(text), 0, len(text)

    def blank(a, b):
        for k in range(a, min(b, n)):
            if out[k] != "\n":
                out[k] = " "
    while i < n:
        two = text[i:i + 2]
        if two == "//":
            end = text.find("\n", i)
            end = n if end < 0 else end
            blank(i, end)
            i = end
        elif two == "/*":
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            blank(i, end)
            i = end
        elif text[i] in quotes:
            q = text[i]
            j = i + 1
            while j < n and text[j] != q and (text[j] != "\n" or q == "`"):
                j += 2 if text[j] == "\\" else 1
            if strings:
                blank(i + 1, j)
            i = j + 1
        else:
            i += 1
    return "".join(out)


def close(bare, start):
    """Index of the bracket matching the one at start (or the end of the text)."""
    pairs = {"(": ")", "{": "}", "[": "]"}
    opener, closer, depth = bare[start], pairs[bare[start]], 0
    for i in range(start, len(bare)):
        if bare[i] == opener:
            depth += 1
        elif bare[i] == closer:
            depth -= 1
            if depth == 0:
                return i
    return len(bare)


def split_args(code, bare):
    """Split an argument list at its top-level commas."""
    parts, depth, last = [], 0, 0
    for i, c in enumerate(bare):
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(code[last:i])
            last = i + 1
    tail = code[last:]
    return parts + [tail] if parts or tail.strip() else []


@dataclass
class Method:
    owner: "JavaClass"
    name: str
    params: dict
    returns: str
    annotations: list
    line: int
    start: int = 0
    end: int = 0          # 0 when there is no body

    @property
    def label(self):
        return f"{self.owner.name}.{self.name}"

    @property
    def where(self):
        return f"{self.owner.file.path}:{self.line}"


@dataclass
class JavaClass:
    file: "JavaFile"
    name: str
    kind: str
    annotations: list
    parents: list
    fields: dict = field(default_factory=dict)
    values: dict = field(default_factory=dict)      # field -> source text of its value(s)
    methods: list = field(default_factory=list)
    generics: str = ""

    @property
    def fqn(self):
        return f"{self.file.package}.{self.name}" if self.file.package else self.name


class JavaFile:
    def __init__(self, path, text):
        self.path = path
        self.code = mask(text)
        self.bare = mask(text, strings=True)
        m = re.search(r"^\s*package\s+([\w.]+)", self.bare, re.M)
        self.package = m.group(1) if m else ""
        self.imports = {i.rsplit(".", 1)[-1]: i for i in re.findall(r"^\s*import\s+([\w.]+)\s*;", self.bare, re.M)}
        self.classes = []
        self._members(0, len(self.bare), None)

    def line(self, pos):
        return self.code.count("\n", 0, pos) + 1

    def _members(self, i, end, owner):
        start, bare = i, self.bare
        while i < end:
            c = bare[i]
            if c == "(":
                i = close(bare, i)
            elif c == ";":
                self._member(start, i, None, owner)
                start = i + 1
            elif c == "{":
                stop = close(bare, i)
                if "=" in re.sub(r"\([^()]*\)", "", bare[start:i]):   # field with an initialiser block
                    i = stop
                else:
                    self._member(start, i, stop, owner)
                    start = stop + 1
                    i = stop
            i += 1

    def _annotations(self, start, end):
        found, i = [], start
        while True:
            m = re.compile(r"\s*(?:(?:public|protected|private|static|final|abstract)\s+)*@(?!interface\b)([\w.]+)\s*").match(self.bare, i, end)
            if not m:
                return found, i
            i, args = m.end(), ""
            if i < end and self.bare[i] == "(":
                stop = close(self.bare, i)
                args, i = self.code[i + 1:stop], stop + 1
            found.append((m.group(1).rsplit(".", 1)[-1], args))

    def _member(self, start, end, stop, owner):
        annotations, pos = self._annotations(start, end)
        head = self.bare[pos:end]
        first = pos + len(head) - len(head.lstrip())
        cls = re.search(r"(?<!@)\b(class|interface|enum|record)\s+(\w+)(.*)", head, re.S)
        if cls and stop is not None:
            tail = cls.group(3)
            names = re.sub(r"<[^<>]*(?:<[^<>]*>[^<>]*)*>", "", tail)
            parents = [p for p in re.findall(r"[\w.]+", re.sub(r"\([^()]*\)|\bpermits\b.*", "", names))
                       if p not in ("extends", "implements")]
            java = JavaClass(self, cls.group(2), cls.group(1), annotations,
                             [p.rsplit(".", 1)[-1] for p in parents], generics=tail)
            self.classes.append(java)
            self._members(end + 1, stop, java)
            return
        if owner is None:
            return
        method = re.match(rf"\s*{MODIFIERS}(?:<[^()]*?>\s*)?(?:([\w.$]+(?:\s*<[^()]*>)?(?:\[\])*)\s+)?(\w+)\s*(\()", head)
        if method and "=" not in head[:method.start(3)]:
            a = pos + method.start(3)
            b = close(self.bare, a)
            params = {}
            plain = self.bare[a + 1:b]
            while re.search(r"<[^<>]*>", plain):             # Map<String, Long> is one parameter
                plain = re.sub(r"<[^<>]*>", lambda g: " " * len(g.group()), plain)
            for part in split_args(plain, plain):
                part = re.sub(r"@\w+(?:\s*\([^()]*\))?|\bfinal\b", " ", part)
                p = re.match(r"\s*([\w.]+)(?:\s*<.*>)?[\s\[\].]*\s(\w+)\s*$", part, re.S)
                params[p.group(2) if p else f"arg{len(params)}"] = p.group(1).rsplit(".", 1)[-1] if p else ""
            owner.methods.append(Method(owner, method.group(2), params, re.sub(r"<.*", "", method.group(1) or "", flags=re.S).strip(),
                                        annotations, self.line(first), end + 1 if stop is not None else 0, stop or 0))
            return
        var = re.match(rf"\s*{MODIFIERS}([\w.]+)(?:\s*<[^;=]*>)?[\s\[\]]*\s(\w+)\s*(=)?", head)
        if var:
            owner.fields[var.group(2)] = var.group(1).rsplit(".", 1)[-1]
            if var.group(3):
                owner.values[var.group(2)] = self.code[pos + var.end():end]


def read_strings(code):
    """Yield the text of each string expression, joining 'a' + b + 'c' as a{b}c."""
    i, bare = 0, mask(code, strings=True)
    while True:
        i = bare.find('"', i)
        if i < 0:
            return
        text = ""
        while True:
            if i < len(bare) and bare[i] == '"':
                end = bare.find('"', i + 1)
                if end < 0:
                    end = len(bare)
                text += re.sub(r"\\[nrt]", " ", code[i + 1:end]).replace('\\"', '"')
                i = end + 1
            else:
                j, depth = i, 0
                while j < len(bare) and (depth or bare[j] not in "+,;)"):
                    depth += (bare[j] in "([") - (bare[j] in ")]")
                    j += 1
                text += "{" + " ".join(code[i:j].split()) + "}"
                i = j
            more = re.compile(r"\s*\+\s*").match(bare, i)
            if not more or more.end() >= len(bare):
                break
            i = more.end()
        yield text


def tables(sql, entities=None):
    """Table names in a statement; entity names in HQL/JPQL become their tables."""
    names = re.findall(r"\b(?:from|join|into|update|call)\s+([A-Za-z_][\w.$]*)", sql, re.I)
    skip = {"select", "set", "where", "values", "dual", "of"}
    return list(dict.fromkeys((entities or {}).get(n, n.upper()) for n in names if n.lower() not in skip))


def squeeze(text):
    return " ".join(text.split())


class JavaProject:
    """Everything known about the server side, with name and call resolution."""

    def __init__(self):
        self.files, self.by_name, self.children = [], {}, {}
        self.statements = {}      # "namespace.id" -> (sql, where)
        self.beans = {}           # id -> class name
        self.injected = {}        # (class fqn, field) -> bean id
        self.url_beans = []       # (url, bean id, where)
        self.prefixes = []        # DispatcherServlet mappings such as /app
        self.entity_tables = {}
        self.warnings = []

    # ----- loading -----

    def add_java(self, path, text):
        self.files.append(JavaFile(path, text))

    def add_xml(self, path, text):
        if "<!ENTITY" in text:
            self.warnings.append(f"{path}: skipped, it defines XML entities")
            return
        try:
            root = ET.fromstring(text.encode("utf-8"))
        except (ET.ParseError, ValueError, LookupError) as exc:
            self.warnings.append(f"{path}: not readable as XML ({exc})")
            return
        for el in root.iter():
            if isinstance(el.tag, str):
                el.tag = el.tag.rsplit("}", 1)[-1]

        def line(needle):
            pos = text.find(needle)
            return f"{path}:{text.count(chr(10), 0, pos) + 1 if pos >= 0 else 1}"
        if root.tag == "mapper":
            self._mybatis(root, line)
        elif root.tag == "beans":
            self._spring(root, line)
        elif root.tag == "web-app":
            names = {s.findtext("servlet-name", "").strip() for s in root.iter("servlet")
                     if "DispatcherServlet" in s.findtext("servlet-class", "")}
            for m in root.iter("servlet-mapping"):
                pattern = m.findtext("url-pattern", "").strip()
                if m.findtext("servlet-name", "").strip() in names and re.fullmatch(r"/.+/\*", pattern):
                    self.prefixes.append(pattern[:-2])
        elif root.tag == "hibernate-mapping":
            for c in root.iter("class"):
                name = c.get("name", "").rsplit(".", 1)[-1]
                self.entity_tables[name] = (c.get("table") or name).upper()

    def _mybatis(self, root, line):
        parts = {s.get("id"): s for s in root.iter("sql")}

        def text(el, depth=0):
            out = el.text or ""
            for child in el:
                if child.tag == "include" and depth < 5:
                    ref = parts.get((child.get("refid") or "").rsplit(".", 1)[-1])
                    out += text(ref, depth + 1) if ref is not None else ""
                elif child.tag != "selectKey":
                    out += {"where": " where ", "set": " set "}.get(child.tag, " ") + text(child, depth) + " "
                out += child.tail or ""
            return out
        for tag in ("select", "insert", "update", "delete"):
            for el in root.iter(tag):
                key = f"{root.get('namespace', '')}.{el.get('id')}"
                self.statements[key] = (squeeze(text(el)), line(f'id="{el.get("id")}"'))

    def _spring(self, root, line):
        for bean in root.iter("bean"):
            cls = bean.get("class", "")
            ident = bean.get("id") or bean.get("name") or cls
            self.beans[ident] = cls
            for url in re.split(r"[,;\s]+", bean.get("name") or ""):
                if url.startswith("/"):
                    self.url_beans.append((url, ident, line(url)))
            for prop in bean.findall("property"):
                ref = prop.get("ref")
                inner = prop.find("ref")
                if inner is not None:
                    ref = inner.get("bean") or inner.get("local")
                if ref:
                    self.injected[(cls, prop.get("name"))] = ref
                if cls.endswith("SimpleUrlHandlerMapping"):
                    pairs = [(p.get("key"), (p.text or "").strip()) for p in prop.iter("prop")]
                    pairs += [(e.get("key"), e.get("value-ref") or e.get("value")) for e in prop.iter("entry")]
                    raw = (prop.findtext("value") or prop.get("value") or "")
                    pairs += [tuple(x.strip() for x in row.split("=", 1)) for row in raw.splitlines() if "=" in row]
                    self.url_beans += [(u, b, line(u)) for u, b in pairs if u and b]

    def link(self):
        for f in self.files:
            for c in f.classes:
                self.by_name.setdefault(c.name, []).append(c)
        for f in self.files:
            for c in f.classes:
                for p in c.parents:
                    parent = self.find_class(p, f)
                    if parent:
                        self.children.setdefault(parent.fqn, []).append(c)
                notes = dict(c.annotations)
                if "Entity" in notes or "Table" in notes:
                    m = re.search(r"name\s*=\s*\"(\w+)\"", notes.get("Table", ""))
                    self.entity_tables[c.name] = (m.group(1) if m else c.name).upper()

    # ----- resolution -----

    def find_class(self, name, file=None):
        if not name:
            return None
        found = self.by_name.get(name.rsplit(".", 1)[-1], [])
        if "." in name:
            return next((c for c in found if c.fqn == name), None)
        if file:
            for want in (file.imports.get(name), f"{file.package}.{name}"):
                hit = next((c for c in found if want and c.fqn == want), None)
                if hit:
                    return hit
            if name in file.imports:
                return None
        return found[0] if len(found) == 1 else None

    def lineage(self, cls):
        seen, queue = [], [cls]
        while queue:
            c = queue.pop(0)
            if c and c not in seen:
                seen.append(c)
                queue += [self.find_class(p, c.file) for p in c.parents]
        return seen

    def subclasses(self, cls):
        out = []
        for c in self.children.get(cls.fqn, []):
            if c not in out:
                out += [c] + [x for x in self.subclasses(c) if x not in out]
        return out

    @staticmethod
    def _pick(cls, name, argc):
        same = [m for m in cls.methods if m.name == name]
        exact = [m for m in same if len(m.params) == argc]
        return (exact or same or [None])[0]

    def resolve(self, cls, name, argc):
        """Every method body a call might run."""
        for c in self.lineage(cls):
            m = self._pick(c, name, argc)
            if m and m.end:
                break
        else:
            m = None
        concrete = [x for x in ([m] if m else [])]
        if cls.kind == "interface" or not m or any(n == "abstract" for n, _ in cls.annotations):
            for sub in self.subclasses(cls):
                hit = next((h for h in (self._pick(c, name, argc) for c in self.lineage(sub)) if h and h.end), None)
                if hit and hit not in concrete:
                    concrete.append(hit)
        if concrete:
            return concrete
        declared = next((h for h in (self._pick(c, name, argc) for c in self.lineage(cls)) if h), None)
        return [declared] if declared else []

    def type_of(self, method, name):
        """Class of a variable, honouring Spring XML wiring."""
        code = method.owner.file.bare[method.start:method.end]
        local = re.search(rf"\b([A-Z]\w*)(?:\s*<[^;=()]*>)?\s+{re.escape(name)}\s*[=;:]", code)
        if name in method.params or local:
            return self.find_class(method.params.get(name) or local.group(1), method.owner.file), None
        for c in self.lineage(method.owner):
            if name in c.fields:
                for owner in (method.owner, c):
                    bean = self.injected.get((owner.fqn, name))
                    wired = self.find_class(self.beans.get(bean, "")) if bean else None
                    if wired:
                        return wired, None
                return self.find_class(c.fields[name], c.file), c.fields[name]
        if name[:1].isupper():
            return self.find_class(name, method.owner.file), None
        return None, None

    def calls(self, method):
        """[(line, targets, missing type name or None)] in source order."""
        file, out = method.owner.file, []
        body = file.bare[method.start:method.end]
        for m in re.finditer(r"(?:(\bnew\s+)|(?:\b(\w+)\s*(\(\s*\))?\s*\.\s*))?\b(\w+)\s*\(", body):
            fresh, receiver, getter, name = m.groups()
            if fresh or name in NOT_CALLS:
                continue
            args_at = m.end() - 1
            args = body[args_at + 1:close(body, args_at)]
            argc = len(split_args(args, args))
            missing, cls = None, None
            if receiver is None:
                before = body[:m.start()].rstrip()
                if before.endswith((".", "new")):
                    continue
                cls = method.owner
            elif receiver in ("this", "super"):
                cls = method.owner
                if receiver == "super":
                    parents = [self.find_class(p, file) for p in cls.parents]
                    cls = next((p for p in parents if p and p.kind == "class"), None)
            elif getter:
                source = next(iter(self.resolve(method.owner, receiver, 0)), None)
                cls = self.find_class(source.returns, source.owner.file) if source else None
            else:
                cls, missing = self.type_of(method, receiver)
            line = file.line(method.start + m.start(4))
            if cls:
                targets = self.resolve(cls, name, argc)
                if not targets and any(p in SPRING_DATA for c in self.lineage(cls) for p in c.parents):
                    targets = [Method(cls, name, {}, "", [], 1)]
                if targets:
                    out.append((line, targets, None))
            elif missing and re.search(r"(Dao|DAO|Repository|Service|Mapper|Manager)$", missing):
                out.append((line, [], f"{missing}.{name}"))
        return out

    # ----- database access -----

    def _sql_in(self, code):
        out = [s for s in read_strings(code) if SQL_START.match(s)]
        out += [f"INSERT INTO {t}" for t in re.findall(r"withTableName\(\s*\"([\w.]+)\"", code)]
        out += [f"CALL {t}" for t in re.findall(r"with(?:Procedure|Function)Name\(\s*\"([\w.]+)\"", code)]
        return [squeeze(s) for s in out]

    def database(self, method):
        """[(sql or description, tables, where)] used directly by this method."""
        cls, file, found = method.owner, method.owner.file, []

        def add(sql, where, names=None):
            row = (sql, names if names is not None else tables(sql, self.entity_tables), where)
            if row[0] not in [f[0] for f in found]:
                found.append(row)
        for name, args in method.annotations:
            if name in ("Select", "Insert", "Update", "Delete", "Query", "NativeQuery"):
                text = squeeze(" ".join(read_strings(args)))
                if text:
                    add(text, method.where)
        mapped = self.statements.get(f"{cls.fqn}.{method.name}")
        if mapped:
            add(*mapped)
        if not method.end:
            if not found and any(p in SPRING_DATA for c in self.lineage(cls) for p in c.parents):
                m = re.search(r"Repository\s*<\s*(\w+)", cls.generics)
                entity = m.group(1) if m else ""
                add(f"Spring Data query derived from {cls.name}.{method.name}", method.where,
                    [self.entity_tables.get(entity, entity.upper())] if entity else [])
            return found
        code, bare = file.code[method.start:method.end], file.bare[method.start:method.end]
        for sql in self._sql_in(code):
            at = code.find(sql[:12])
            add(sql, f"{file.path}:{file.line(method.start + max(at, 0))}" if at >= 0 else method.where)
        for text in read_strings(code):                       # sqlSession.selectOne("ns.id")
            hits = [k for k in self.statements if "." in text and (k == text or k.endswith("." + text))]
            if len(hits) == 1:
                add(*self.statements[hits[0]])
        for c in self.lineage(cls):                            # constants and fields set up elsewhere
            setup = dict(c.values)
            for ctor in [m for m in c.methods if m.end and (m.name == c.name or m.name.startswith(("set", "init")))]:
                body = c.file.code[ctor.start:ctor.end]
                for a in re.finditer(r"(?:this\s*\.\s*)?\b(\w+)\s*=(?!=)([^;]*)", body):
                    if a.group(1) in c.fields:
                        setup[a.group(1)] = setup.get(a.group(1), "") + " ;" + a.group(2)
            for name, value in setup.items():
                if re.search(rf"\b{re.escape(name)}\b", bare):
                    for sql in self._sql_in(value):
                        at = c.file.code.find(value.strip(" ;")[:30])
                        add(sql, f"{c.file.path}:{c.file.line(max(at, 0))}")
        for owner, const in re.findall(r"\b([A-Z]\w*)\.([A-Z][A-Z0-9_]+)\b", bare):
            c = self.find_class(owner, file)
            if c and const in c.values:
                for sql in self._sql_in(c.values[const]):
                    add(sql, f"{c.file.path}:{c.file.line(max(c.file.code.find(c.values[const]), 0))}")
        for m in ORM_CALL.finditer(bare):
            args = bare[m.end() - 1:close(bare, m.end() - 1)]
            entity = re.search(r"\b(\w+)\.class\b", args)
            name = entity.group(1) if entity else ""
            if not name:
                var = re.match(r"\(\s*(\w+)\s*$", args)
                if var:
                    kind, _ = self.type_of(method, var.group(1))
                    name = kind.name if kind else method.params.get(var.group(1), "")
            table = self.entity_tables.get(name)
            if name:
                add(f"ORM {m.group(2)} {name}", f"{file.path}:{file.line(method.start + m.start())}", [table] if table else [name.upper()])
        return found

    # ----- endpoints -----

    def endpoints(self):
        out = []
        for f in self.files:
            for c in f.classes:
                notes = [n for n, _ in c.annotations]
                # older Spring also maps any bean whose class carries @RequestMapping
                if c.kind == "interface" or not {"Controller", "RestController", "RequestMapping"} & set(notes):
                    continue
                base = next((a for n, a in c.annotations if n == "RequestMapping"), "")
                roots, root_methods = self._paths(base, c) or [""], self._verbs(base)
                setup = [m for m in c.methods if any(n == "ModelAttribute" for n, _ in m.annotations)
                         and not any(n.endswith("Mapping") for n, _ in m.annotations)]
                for m in c.methods:
                    for name, args in m.annotations:
                        verb = re.fullmatch(r"(Get|Post|Put|Delete|Patch|Request)Mapping", name)
                        if not verb:
                            continue
                        verbs = [verb.group(1).upper()] if verb.group(1) != "Request" else self._verbs(args) or root_methods
                        for root in roots:
                            for path in self._paths(args, c) or [""]:
                                full = "/" + "/".join(x.strip("/") for x in (root, path) if x.strip("/"))
                                out.append({"path": full, "verbs": verbs, "handlers": [m], "setup": setup,
                                            "where": m.where, "views": self._views(m)})
        for url, bean, where in self.url_beans:
            cls = self.find_class(self.beans.get(bean, ""))
            if not cls:
                continue
            wanted = ("handleRequest", "handleRequestInternal", "handle", "onSubmit", "processFormSubmission",
                      "formBackingObject", "referenceData", "showForm")
            handlers = [m for m in cls.methods if m.name in wanted and m.end]
            if handlers:
                out.append({"path": "/" + url.strip("/"), "verbs": [], "handlers": handlers, "setup": [],
                            "where": where, "views": [v for m in handlers for v in self._views(m)]})
        return out

    def _paths(self, args, cls):
        args = re.sub(r"\b(?:method|produces|consumes|params|headers|name)\s*=\s*(?:\{[^{}]*\}|\"[^\"]*\"|[\w./]+)", "", args)
        found = re.findall(r'"([^"]*)"', args)
        for const in re.findall(r"\b([A-Z][A-Z0-9_]+)\b", re.sub(r'"[^"]*"', "", args)):
            found += re.findall(r'^\s*"([^"]*)"', cls.values.get(const, ""))
        return found

    @staticmethod
    def _verbs(args):
        return re.findall(r"\b(GET|POST|PUT|DELETE|PATCH)\b", re.sub(r'"[^"]*"', "", args))

    def _views(self, method):
        code = method.owner.file.code[method.start:method.end]
        views = re.findall(r'return\s+"([^"]+)"', code) + re.findall(r'(?:new\s+ModelAndView\(|setViewName\()\s*"([^"]+)"', code)
        for const in re.findall(r"return\s+([A-Z][A-Z0-9_]+)\s*;", code):
            views += re.findall(r'^\s*"([^"]+)"', method.owner.values.get(const, ""))
        return list(dict.fromkeys(views))
