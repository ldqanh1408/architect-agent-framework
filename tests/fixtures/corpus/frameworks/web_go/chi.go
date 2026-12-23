package main

import (
	"net/http"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"
)

func main() {
	r := chi.NewRouter()
	r.Use(middleware.Logger)
	r.Get("/", index)
	r.Method("PATCH", "/settings", settings)
	r.MethodFunc(http.MethodPost, "/upload", upload)
	r.HandleFunc("/ws", ws)
	r.Route("/articles", func(r chi.Router) {
		r.Get("/", listArticles)
		r.Route("/{articleID}", func(r chi.Router) {
			r.Put("/", updateArticle)
		})
	})
	admin := chi.NewRouter()
	admin.Delete("/cache", flush)
	r.Mount("/admin", admin)
	r.Mount("/reports", reportRoutes())
	http.HandleFunc("/plain", plain)
	http.ListenAndServe(":3000", r)
}

func reportRoutes() chi.Router {
	rr := chi.NewRouter()
	rr.Get("/daily", daily)
	return rr
}
