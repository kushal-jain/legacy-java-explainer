# Legacy Java Explainer

What does this button actually do? Point it at an old Spring, JSP and jQuery app
and it traces the click through the JavaScript, controller, service and DAO, down
to the SQL. Every step comes with a file and line number.

It reads source code only. You don't have to build the app, run it or connect to
a database, and nothing is uploaded by the script.

## What you get

Asking about the "Cancel order" button in the [sample app](examples/shopdesk):

```text
click “Cancel order” (#cancelBtn)    orders.js:4
  → cancelOrder()    orders.js:11
  → POST /app/orders/{*}/cancel    orders.js:12
  → POST /orders/{id}/cancel
    → OrderController.cancel    OrderController.java:24
      → OrderServiceImpl.cancel    OrderServiceImpl.java:21
        → JdbcOrderDao.updateStatus    JdbcOrderDao.java:20
          ⛁ UPDATE orders SET status = ? WHERE id = ?    JdbcOrderDao.java:9
        → OrderServiceImpl.releaseStock    OrderServiceImpl.java:30
          → JdbcOrderDao.releaseStock    JdbcOrderDao.java:24
            ⛁ {call release_stock(?)}    JdbcOrderDao.java:25
```

It can draw the same trace:

```mermaid
flowchart LR
  a["click Cancel order"] --> b["cancelOrder()"] --> c["POST /app/orders/{*}/cancel"]
  c --> d["OrderController.cancel"] --> e["OrderServiceImpl.cancel"]
  e --> f["JdbcOrderDao.updateStatus"] --> g["UPDATE orders SET status = ?"]
  e --> h["OrderServiceImpl.releaseStock"] --> i["JdbcOrderDao.releaseStock"] --> j["call release_stock"]
```

When it can't follow a link, it says where it stopped and why. See the
[full report for the sample app](examples/output/TRACES.md).

## Use it with Claude Code

Install it once, from inside Claude Code:

```
/plugin marketplace add kushal-jain/legacy-java-explainer
/plugin install legacy-java-explainer@legacy-java-explainer
```

Start a new session in your project folder, then ask in plain words:

> What happens when a user clicks "Cancel order"?

> We need to add a column to the ORDERS table. Which screens are affected?

> I'm new to this codebase. Which screens are there, and which tables do they use?

Claude runs the tracer, checks the steps in the code, carries on by hand where the
tool stopped and explains the result.

## Use it from the command line

You need Python 3.10 or later. There is nothing else to install, and no Claude
account is needed.

**1. Get the code and try the sample app**

```bash
git clone https://github.com/kushal-jain/legacy-java-explainer.git
cd legacy-java-explainer
python3 skills/legacy-java-explainer/scripts/trace.py examples/shopdesk --find "cancel order"
```

**2. Find every screen that touches a table**

```bash
python3 skills/legacy-java-explainer/scripts/trace.py examples/shopdesk --table ORDERS
```

**3. Map your own app**

```bash
python3 skills/legacy-java-explainer/scripts/trace.py /path/to/your/app --out click-map
```

`click-map/TRACES.md` lists every action by page, plus endpoints for which no
caller was found. `click-map/traces.json` has the same data with full file paths.

| Option | What it does |
|---|---|
| `--find TEXT` | Only actions whose label, page or request contains the text |
| `--table NAME` | Only actions that touch this table |
| `--out DIR` | Write `TRACES.md` and `traces.json` |
| `--mermaid` | Add diagrams to `TRACES.md` |
| `--json` | Print JSON |

## What it understands

| Layer | Supported |
|---|---|
| Page | Links, forms, `onclick`, JSTL and Spring URL tags, the project's own link tags |
| Script | jQuery events and ajax calls, form plugins, `fetch`, URLs built by helper functions |
| Controller | Spring annotations, `SimpleUrlHandlerMapping`, bean-name URLs, servlet prefixes |
| Wiring | Interfaces, inheritance, Spring XML `<property ref>` |
| Database | JDBC strings and constants, MyBatis XML and annotations, JPA and Hibernate calls, Spring Data |

## Accuracy

I checked every trace for two public apps by hand, against their source:

| App | First run, before the tool had seen it | Now |
|---|---|---|
| [TyCoding/ssm](https://github.com/TyCoding/ssm) | 22/22 | 22/22 |
| [codingXiaxw/seckill](https://github.com/codingXiaxw/seckill) | 0/4 | 4/4 |

Seckill failed at first because of two bugs, which are now fixed and tested. "Now"
is therefore a regression check, not a prediction for your app. Run it yourself
with `python3 evals/run.py`.

"Correct" means the right endpoint and the right set of tables. Larger, messier apps
will have more stopped traces.

## Limits

- Struts, JSF, GWT, Angular and React are not supported.
- HTML built inside JavaScript strings is not read, and neither are URLs passed
  into shared ajax wrapper functions.
- Interceptors, filters, AOP, scheduled jobs, database triggers and the inside of
  stored procedures are not traced.
- If several classes implement an interface and the wiring isn't clear, it shows
  them all, marked "1 of 2 implementations".
- "No caller found" does not mean unused.
- Folders that look like third-party libraries are skipped and listed in the report.

## Development

```bash
pip install pytest
pytest
```

MIT licensed.
