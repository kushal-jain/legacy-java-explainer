package com.example.shopdesk.web;

import com.example.shopdesk.service.OrderService;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Controller;
import org.springframework.ui.Model;
import org.springframework.web.bind.annotation.*;

@Controller
@RequestMapping("/orders")
public class OrderController {

    @Autowired
    private OrderService orderService;

    @RequestMapping(value = "/search", method = RequestMethod.GET)
    public String search(@RequestParam("q") String q, Model model) {
        model.addAttribute("orders", orderService.search(q));
        return "orders";
    }

    @RequestMapping(value = "/{id}/cancel", method = RequestMethod.POST)
    @ResponseBody
    public String cancel(@PathVariable("id") long id) {
        orderService.cancel(id);
        return "ok";
    }

    @RequestMapping(value = "/refund", method = RequestMethod.POST)
    @ResponseBody
    public String refund(@RequestParam("id") long id) {
        orderService.refund(id);
        return "ok";
    }

    @RequestMapping(value = "/export", method = RequestMethod.GET)
    public void export() {
        orderService.search("");
    }
}
