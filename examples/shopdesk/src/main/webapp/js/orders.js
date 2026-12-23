var ctx = window.contextPath;

$(document).ready(function () {
  $('#cancelBtn').click(function () {
    if (confirm("Cancel this order? It can't be undone")) {
      cancelOrder($(this).data('id'));
    }
  });
});

function cancelOrder(id) {
  $.ajax({
    url: ctx + '/app/orders/' + id + '/cancel',
    type: 'POST',
    success: function () { location.reload(); }
  });
}

// function refund(id) { $.post('/app/old/refund'); }
function refund(id) {
  $.post(ctx + '/app/orders/refund', { id: id }, function (r) { alert(r.message); });
}
