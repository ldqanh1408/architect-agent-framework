require "net/http"
cache.get("/ordinary")
Network::HTTP.get(URI("https://ordinary.example.test"))
