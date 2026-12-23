package com.example.plain

import io.ktor.server.routing.get

@RequestMapping("/plain")
class NoSpringKt {

    @GetMapping("/x")
    fun x(): String = ""

    @RequestMapping("/y", method = [RequestMethod.POST])
    fun y(): String = ""
}
