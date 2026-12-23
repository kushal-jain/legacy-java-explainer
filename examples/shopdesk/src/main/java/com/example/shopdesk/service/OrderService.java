package com.example.shopdesk.service;

import java.util.List;
import java.util.Map;

public interface OrderService {
    List<Map<String, Object>> search(String text);
    void cancel(long id);
    void refund(long id);
}
