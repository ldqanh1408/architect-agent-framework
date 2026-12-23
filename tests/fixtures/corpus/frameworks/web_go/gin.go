package main

import (
	"net/http"

	"github.com/gin-gonic/gin"
)

func main() {
	r := gin.Default()
	r.GET("/health", health)
	r.Any("/proxy", proxy)
	r.Handle(http.MethodPatch, "/items/:id", patchItem)
	r.Handle("OPTIONS", "/items", optionsItems)

	v1 := r.Group("/v1")
	{
		v1.POST("/login", login)
		admin := v1.Group("/admin")
		admin.DELETE("/users/:id", deleteUser)
	}
	register(r.Group("/api"))
	r.GET(path, dynamic)
	r.Run()
}

func register(api *gin.RouterGroup) {
	api.PUT("/orders/:id", putOrder)
}
