package com.example.shopdesk.dao;

import java.util.List;
import java.util.Map;

public class ArchiveOrderDao extends JdbcOrderDao {

    public List<Map<String, Object>> find(String year) {
        return getJdbcTemplate().queryForList("SELECT * FROM orders_archive WHERE order_year = ?", new Object[] { year });
    }
}
