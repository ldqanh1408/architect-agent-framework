package outgoing

import (
    "context"
    "net/http"
)

func Run(ctx context.Context, target string) {
    http.Get("https://billing.example.test")
    http.DefaultClient.Get("/configured")
    http.NewRequestWithContext(ctx, http.MethodPatch, target, nil)
    client := &http.Client{}
    client.Post("/orders", "text/plain", nil)
    cache.Get("/ignore")
}
