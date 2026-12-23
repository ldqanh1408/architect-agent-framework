package com.example.plain;

import com.example.web.GetMapping;
import com.example.web.RequestMapping;

@RequestMapping("/plain")
public class NoSpring {

    @GetMapping("/x")
    public String x() {
        return "";
    }

    @RequestMapping(value = "/y", method = RequestMethod.POST)
    public String y() {
        return "";
    }
}
