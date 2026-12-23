package com.example.orders;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/orders")
public class OrderController {

    @GetMapping
    public List<Order> list() {
        return List.of();
    }

    @GetMapping("/{id}")
    public Order get(@PathVariable long id) {
        return null;
    }

    @PostMapping(value = "/", consumes = "application/json")
    public Order create(@RequestBody Order order) {
        return order;
    }

    @PutMapping(path = {"/{id}", "/{id}/replace"})
    public Order replace(@PathVariable long id) {
        return null;
    }

    @DeleteMapping(Paths.ONE)
    public void delete(@PathVariable long id) {
    }

    @RequestMapping(value = "/{id}/status", method = {RequestMethod.GET, RequestMethod.HEAD})
    public String status(@PathVariable long id) {
        return "";
    }

    @RequestMapping("/any")
    public String any() {
        return "";
    }

    @RequestMapping(value = "/{id}", method = RequestMethod.PATCH)
    public Order patch(@PathVariable long id) {
        return null;
    }

    public String helper() {
        return "";
    }
}
