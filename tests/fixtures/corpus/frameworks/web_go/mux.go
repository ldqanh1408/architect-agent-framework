package main

import (
	"net/http"
)

var shared = http.NewServeMux()

func main() {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /items/{id}", getItem)
	mux.HandleFunc("POST /items", createItem)
	mux.Handle("/static/", http.FileServer(http.Dir("public")))
	mux.HandleFunc("example.com/{$}", home)
	shared.HandleFunc("DELETE /items/{id}", deleteItem)
	http.HandleFunc("/healthz", healthz)
	http.Handle("GET /files/{path...}", files)
	mux.HandleFunc(pattern, dynamic)
	other.HandleFunc("/not-a-mux", h)
	http.ListenAndServe(":8080", mux)
}

func register(m *http.ServeMux) {
	m.HandleFunc("PUT /items/{id}", putItem)
}
