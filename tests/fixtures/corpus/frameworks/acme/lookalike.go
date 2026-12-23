package main

import "github.com/acme/acmex"

func routes(e *acmex.Engine) {
	e.GET("/x", h)
}
