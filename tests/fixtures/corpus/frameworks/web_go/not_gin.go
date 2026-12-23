package main

import (
	"github.com/acme/router"
)

// The call shapes of Gin, chi, Echo, Fiber and net/http on a router that is none of them: nothing is read.
func main() {
	r := router.Default()
	r.GET("/health", health)
	r.Get("/users", users)
	r.Handle("GET", "/items", items)
	r.HandleFunc("GET /x", x)
	v1 := r.Group("/v1")
	v1.POST("/login", login)
	r.Route("/articles", func(r router.Router) {
		r.Get("/", list)
	})
}
