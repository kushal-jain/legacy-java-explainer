package com.example.shopdesk.dao;

import java.util.List;
import java.util.Map;
import org.springframework.jdbc.core.support.JdbcDaoSupport;

public class JdbcOrderDao extends JdbcDaoSupport implements OrderDao {

    private static final String UPDATE_STATUS =
        "UPDATE orders SET status = ? " +
        "WHERE id = ?";

    public List<Map<String, Object>> find(String text) {
        String sql = "SELECT o.id, c.name FROM orders o "
            + "JOIN customers c ON c.id = o.customer_id "   // name is shown in the list
            + "WHERE c.name LIKE ?";
        return getJdbcTemplate().queryForList(sql, new Object[] { text + "%" });
    }

    public void updateStatus(long id, String status) {
        getJdbcTemplate().update(UPDATE_STATUS, new Object[] { status, id });
    }

    public void releaseStock(long id) {
        getJdbcTemplate().update("{call release_stock(?)}", new Object[] { id });
    }
}
