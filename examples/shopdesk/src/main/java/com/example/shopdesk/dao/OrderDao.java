package com.example.shopdesk.dao;

import java.util.List;
import java.util.Map;

public interface OrderDao {
    List<Map<String, Object>> find(String text);
    void updateStatus(long id, String status);
    void releaseStock(long id);
}
