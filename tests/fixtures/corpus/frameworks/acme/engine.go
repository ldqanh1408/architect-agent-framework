package main

import "github.com/acme/acme"

func routes(e *acme.Engine) {
	e.GET("/x", h)
}
