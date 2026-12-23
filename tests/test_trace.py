import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills/legacy-java-explainer/scripts"))
import trace as tracer  # noqa: E402
from java_source import JavaFile, mask, read_strings  # noqa: E402
from web_source import Page  # noqa: E402

SHOP = ROOT / "examples/shopdesk"


@pytest.fixture(scope="module")
def shop():
    return tracer.Tracer(SHOP).run()


def one(result, text):
    found = [t for t in result["traces"] if text in t["action"]]
    assert len(found) == 1, [t["action"] for t in result["traces"]]
    return found[0]


def names(trace):
    return [[f["name"] for f in p["frames"]] for p in trace["paths"]]


def build(tmp_path, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tracer.Tracer(tmp_path).run()


CONTROLLER = '@Controller class C {{ @RequestMapping("{0}") String go() {{ return "x"; }} }}'


# ----- the sample app -----

def test_click_reaches_sql(shop):
    t = one(shop, "Cancel order")
    assert [s["name"] for s in t["script"]] == ["cancelOrder()"]
    assert t["endpoint"] == "POST /orders/{id}/cancel"
    assert names(t) == [
        ["OrderController.cancel", "OrderServiceImpl.cancel", "JdbcOrderDao.updateStatus"],
        ["OrderController.cancel", "OrderServiceImpl.cancel", "OrderServiceImpl.releaseStock", "JdbcOrderDao.releaseStock"]]
    assert t["tables"] == ["ORDERS", "RELEASE_STOCK"]


def test_evidence_lines_are_exact(shop):
    for t in shop["traces"]:
        for p in t["paths"]:
            for f in p["frames"]:
                path, line = f["where"].rsplit(":", 1)
                assert f["name"].split(".")[1] in (SHOP / path).read_text().splitlines()[int(line) - 1]


def test_xml_wiring_picks_the_configured_dao(shop):
    assert one(shop, "Monthly report")["tables"] == ["ORDERS_ARCHIVE"]
    assert one(shop, "Search")["tables"] == ["CUSTOMERS", "ORDERS"]


def test_mybatis(shop):
    t = one(shop, "Refund")
    assert t["tables"] == ["REFUNDS"] and t["paths"][0]["sql_where"].endswith("RefundMapper.xml:4")


def test_commented_out_code_is_ignored(shop):
    text = json.dumps(shop)
    assert "Old button" not in text and "/old/refund" not in text


def test_says_where_and_why_it_stopped(shop):
    t = one(shop, "Track parcel")
    assert t["status"] == "no-endpoint" and "run time" in t["reason"]


def test_uncalled_endpoint(shop):
    assert [e["endpoint"] for e in shop["uncalled"]] == ["GET /orders/export"]


# ----- cases found in real applications -----

def test_url_helper_function_with_commas(tmp_path):
    r = build(tmp_path, {"C.java": CONTROLLER.format("/a/{x}/{y}/run"), "p.js": """
        var app = { url: { run: function (x, y) { return '/a/' + x + '/' + y + '/run'; } } };
        $('#go').one('click', function () { var u = app.url.run(1, 2); $.post(u, {}); });"""})
    assert one(r, "click #go")["endpoint"] == "ANY /a/{x}/{y}/run"


def test_request_mapping_on_plain_component(tmp_path):
    r = build(tmp_path, {"C.java": '@Component @RequestMapping("/m") class C { @RequestMapping("/go") String go() { return "x"; } }',
                         "p.jsp": '<a href="/m/go.do">Go</a>'})
    assert one(r, "Go")["endpoint"] == "ANY /m/go"


def test_wrong_verb_is_explained(tmp_path):
    r = build(tmp_path, {"C.java": '@Controller class C { @PostMapping("/save") void go() {} }', "p.jsp": '<a href="/save">Save</a>'})
    assert "only for POST" in one(r, "Save")["reason"]


def test_form_without_action_posts_to_the_page_that_shows_it(tmp_path):
    r = build(tmp_path, {"C.java": '@Controller class C { @GetMapping("/new") String a() { return "edit"; } @PostMapping("/new") void b() {} }',
                         "jsp/edit.jsp": '<form method="post"><button type="submit">Add</button></form>'})
    assert one(r, "Add")["handler"] == "C.b"


def test_two_implementations_are_both_shown(tmp_path):
    r = build(tmp_path, {
        "C.java": '@Controller class C { D d; @RequestMapping("/go") void go() { d.run(); } }',
        "D.java": "interface D { void run(); }",
        "A.java": 'class A implements D { public void run() { q("SELECT x FROM a_table WHERE 1=1"); } }',
        "B.java": 'class B implements D { public void run() { q("SELECT x FROM b_table WHERE 1=1"); } }',
        "p.jsp": '<a href="/go">Go</a>'})
    t = one(r, "Go")
    assert t["tables"] == ["A_TABLE", "B_TABLE"]
    assert {f.get("choices") for p in t["paths"] for f in p["frames"][1:]} == {2}


def test_recursion_ends(tmp_path):
    r = build(tmp_path, {"C.java": '@Controller class C { @RequestMapping("/go") void go() { a(); } void a() { b(); } void b() { a(); } }',
                         "p.js": "function f() { g(); } function g() { f(); $.get('/go'); } $('#x').click(f);"})
    assert one(r, "click #x")["status"] == "no-sql"


def test_missing_source_is_named(tmp_path):
    r = build(tmp_path, {"C.java": '@Controller class C { private StockDao dao; @RequestMapping("/go") void go() { dao.take(); } }',
                         "p.jsp": '<a href="/go">Go</a>'})
    assert one(r, "Go")["reason"] == "source not found for StockDao.take"


def test_libraries_are_skipped_and_reported(tmp_path):
    r = build(tmp_path, {"C.java": CONTROLLER.format("/go"), "web/jquery-ui-1.8/demo.html": '<a href="/go">Demo</a>',
                         "p.jsp": '<a href="/go">Go</a>'})
    assert [t["action"] for t in r["traces"]] == ["link “Go”"]
    assert "jquery-ui-1.8" in r["warnings"][0]


# ----- parsing -----

def test_masking_keeps_offsets():
    code = 'a("//not a comment"); // x "\n/* y\n */ b(\'"\');'
    assert len(mask(code)) == len(code) == len(mask(code, strings=True))
    assert "not a comment" in mask(code) and "y" not in mask(code)


def test_string_joining():
    assert list(read_strings('q("SELECT * FROM " + table(1, 2) + " WHERE id = ?", x)')) == ["SELECT * FROM {table(1, 2)} WHERE id = ?"]


def test_java_members_with_awkward_syntax():
    f = JavaFile("A.java", '''package p; class A<T extends B> extends Base<T> implements I, J {
        private static final String[] XS = { "{", "}" };
        @RequestMapping(value = {"/a", "/b"}, method = RequestMethod.GET)
        public Map<String, List<Long>> go(@RequestParam("q") final String q, Map<String, Long> m) throws E { return null; }
    }''')
    cls = f.classes[0]
    assert cls.parents == ["Base", "I", "J"] and list(cls.fields) == ["XS"]
    assert [(m.name, list(m.params)) for m in cls.methods] == [("go", ["q", "m"])]


def test_jsp_url_variable():
    page = Page("a.jsp", '<c:url value="/owners/new" var="u"/>\n<a href="${fn:escapeXml(u)}">New</a>')
    assert page.markup[0].requests[0].url == "/owners/new" and page.markup[0].where == "a.jsp:2"


# ----- command line -----

def test_table_filter_and_files(tmp_path, capsys):
    assert tracer.main([str(SHOP), "--table", "refunds", "--mermaid", "--out", str(tmp_path)]) == 0
    assert "1 actions: 1 traced to SQL" in capsys.readouterr().out
    assert "flowchart LR" in (tmp_path / "TRACES.md").read_text(encoding="utf-8")


def test_wrong_folder(tmp_path, capsys):
    assert tracer.main([str(tmp_path / "nope")]) == 2
    assert tracer.main([str(tmp_path)]) == 2
    assert "need both" in capsys.readouterr().err


def test_committed_example_is_current(tmp_path):
    tracer.main([str(SHOP), "--mermaid", "--out", str(tmp_path)])
    assert (tmp_path / "TRACES.md").read_text(encoding="utf-8") == (ROOT / "examples/output/TRACES.md").read_text(encoding="utf-8")
