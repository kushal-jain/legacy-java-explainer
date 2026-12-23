# Click-to-SQL map: shopdesk

Read 8 Java classes, 2 pages and scripts, 5 endpoints.

| Result | Actions |
|---|---|
| Traced to SQL | 4 |
| Reached a controller, no SQL found | 0 |
| Stopped before a controller | 1 |

This comes from reading source code, not from running it. Check a link before you change code because of it.

## src/main/webapp/WEB-INF/jsp/orders.jsp

```text
submit form “Search”    orders.jsp:8
  → GET /app/orders/search    orders.jsp:8
  → GET /orders/search
    → OrderController.search    OrderController.java:17
      → OrderServiceImpl.search    OrderServiceImpl.java:17
        → JdbcOrderDao.find    JdbcOrderDao.java:13
          ⛁ SELECT o.id, c.name FROM orders o JOIN customers c ON c.id = o.customer_id WHERE c.name LIKE ?    JdbcOrderDao.java:14
```

```mermaid
flowchart LR
  n0["submit form “Search”"]
  n1["GET /app/orders/search"]
  n2["OrderController.search"]
  n3["OrderServiceImpl.search"]
  n4["JdbcOrderDao.find"]
  n5["SELECT o.id, c.name FROM orders o JOIN customers c ON c.id = o.custom…"]
  n0 --> n1
  n1 --> n2
  n2 --> n3
  n3 --> n4
  n4 --> n5
```

```text
click “Refund”    orders.jsp:12
  → refund()    orders.js:20
  → POST /app/orders/refund    orders.js:21
  → POST /orders/refund
    → OrderController.refund    OrderController.java:31
      → OrderServiceImpl.refund    OrderServiceImpl.java:26
        → RefundMapper.insertRefund    RefundMapper.java:4
          ⛁ INSERT INTO refunds (order_id, created_at) VALUES (#{orderId}, NOW())    RefundMapper.xml:4
```

```mermaid
flowchart LR
  n0["click “Refund”"]
  n1["refund()"]
  n2["POST /app/orders/refund"]
  n3["OrderController.refund"]
  n4["OrderServiceImpl.refund"]
  n5["RefundMapper.insertRefund"]
  n6["INSERT INTO refunds (order_id, created_at) VALUES ( {orderId}, NOW())"]
  n0 --> n1
  n1 --> n2
  n2 --> n3
  n3 --> n4
  n4 --> n5
  n5 --> n6
```

```text
link “Monthly report”    orders.jsp:13
  → GET /app/report.do    orders.jsp:13
  → ANY /report.do
    → ReportController.handleRequestInternal    ReportController.java:18
      → ArchiveOrderDao.find    ArchiveOrderDao.java:8
        ⛁ SELECT * FROM orders_archive WHERE order_year = ?    ArchiveOrderDao.java:9
```

```mermaid
flowchart LR
  n0["link “Monthly report”"]
  n1["GET /app/report.do"]
  n2["ReportController.handleRequestInternal"]
  n3["ArchiveOrderDao.find"]
  n4["SELECT * FROM orders_archive WHERE order_year = ?"]
  n0 --> n1
  n1 --> n2
  n2 --> n3
  n3 --> n4
```

```text
link “Track parcel”    orders.jsp:14
  → GET {*}    orders.jsp:14
  ✗ stopped: the URL is built at run time
```

## src/main/webapp/js/orders.js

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

```mermaid
flowchart LR
  n0["click “Cancel order” ( cancelBtn)"]
  n1["cancelOrder()"]
  n2["POST /app/orders/{*}/cancel"]
  n3["OrderController.cancel"]
  n4["OrderServiceImpl.cancel"]
  n5["JdbcOrderDao.updateStatus"]
  n6["UPDATE orders SET status = ? WHERE id = ?"]
  n7["OrderServiceImpl.releaseStock"]
  n8["JdbcOrderDao.releaseStock"]
  n9["{call release_stock(?)}"]
  n0 --> n1
  n1 --> n2
  n2 --> n3
  n3 --> n4
  n4 --> n5
  n5 --> n6
  n4 --> n7
  n7 --> n8
  n8 --> n9
```

## Endpoints with no caller found

They may still be used by other systems, bookmarks or scripts this tool could not read.

- `GET /orders/export` (src/main/java/com/example/shopdesk/web/OrderController.java:37)
