import httpx
import requests
import urllib.request

def run(target):
    requests.get("https://billing.example.test")
    requests.request("PATCH", url=target)
    session = requests.Session()
    session.post("/relative")
    api = httpx.Client(base_url="https://shipping.example.test/v2")
    api.get("/orders")
    httpx.get(target)
    urllib.request.urlopen("https://reports.example.test")
    urllib.request.urlopen(urllib.request.Request(target, method="DELETE"))
    cache.get("/no")
