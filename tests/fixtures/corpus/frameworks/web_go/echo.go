package main

import (
	"net/http"

	"github.com/labstack/echo/v4"
)

func main() {
	e := echo.New()
	e.GET("/users/:id", getUser)
	e.POST("/users", saveUser)
	e.Any("/any", anything)
	e.Match([]string{"PUT", http.MethodPatch}, "/users/:id", updateUser)
	g := e.Group("/admin")
	g.DELETE("/users/:id", deleteUser)
	e.Group("/v2").TRACE("/debug", debug)
	e.Static("/static", "assets")
	e.Logger.Fatal(e.Start(":1323"))
}
