<%@ taglib prefix="c" uri="http://java.sun.com/jsp/jstl/core" %>
<html>
<head>
  <script src="${pageContext.request.contextPath}/js/orders.js"></script>
</head>
<body>
  <%-- <button onclick="removedLongAgo()">Old button</button> --%>
  <form id="searchForm" action="<c:url value='/app/orders/search'/>" method="get">
    <input name="q"/> <input type="submit" value="Search"/>
  </form>
  <button id="cancelBtn">Cancel order</button>
  <button id="refundBtn" onclick="refund(${order.id})">Refund</button>
  <a href="${pageContext.request.contextPath}/app/report.do">Monthly report</a>
  <a href="${order.trackingUrl}">Track parcel</a>
</body>
</html>
