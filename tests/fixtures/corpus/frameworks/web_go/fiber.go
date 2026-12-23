package main

import (
	"github.com/gofiber/fiber/v2"
)

func main() {
	app := fiber.New()
	app.Get("/", home)
	app.All("/proxy", proxy)
	app.Add(fiber.MethodHead, "/ping", ping)
	app.Add([]string{"GET", "POST"}, "/multi", multi)
	api := app.Group("/api")
	v1 := api.Group("/v1")
	v1.Post("/orders", createOrder)
	app.Route("/test", func(router fiber.Router) {
		router.Get("/foo", foo)
	})
	app.Listen(":3000")
}
