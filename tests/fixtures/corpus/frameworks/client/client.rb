require "net/http"
require "uri"
def run(target)
  Net::HTTP.get(URI("https://billing.example.test"))
  Net::HTTP.start("config.example.test") do |transport|
    transport.post("/orders", "test")
    transport.get(target)
  end
  cache.get("/ignore")
end
