package com.example.shopdesk.service;

import com.example.shopdesk.dao.OrderDao;
import com.example.shopdesk.dao.RefundMapper;
import java.util.List;
import java.util.Map;

public class OrderServiceImpl implements OrderService {

    private OrderDao orderDao;
    private RefundMapper refundMapper;

    public void setOrderDao(OrderDao orderDao) {
        this.orderDao = orderDao;
    }

    public List<Map<String, Object>> search(String text) {
        return orderDao.find(text);
    }

    public void cancel(long id) {
        orderDao.updateStatus(id, "CANCELLED");
        releaseStock(id);
    }

    public void refund(long id) {
        refundMapper.insertRefund(id);
    }

    private void releaseStock(long id) {
        orderDao.releaseStock(id);
    }
}
