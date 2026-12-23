package com.example.pay

import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PostMapping
import org.springframework.web.bind.annotation.RequestMapping
import org.springframework.web.bind.annotation.RequestMethod
import org.springframework.web.bind.annotation.RestController

@RestController
@RequestMapping("/pay")
class PayController {

    @PostMapping("/{orderId}")
    fun pay(orderId: Long): String = "ok"

    @GetMapping(value = ["/receipts", "/receipts/latest"])
    fun receipts(): List<String> = emptyList()

    @GetMapping
    fun index(): String = ""

    @RequestMapping("/refund", method = [RequestMethod.POST, RequestMethod.PUT])
    fun refund(): String = ""

    @RequestMapping(path = ["/ping"], method = [RequestMethod.GET])
    fun ping(): String = "pong"
}
