package outgoing

import "net/http"

func run(cache *Cache) {
    cache.Get("/ordinary")
    cache.NewRequest("GET", "/ordinary", nil)
}
