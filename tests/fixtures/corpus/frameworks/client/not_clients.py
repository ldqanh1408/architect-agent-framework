import httpx
import requests
import urllib.request

def run(cache):
    cache.get("/ordinary")
    cache.request("POST", "/ordinary")
    cache.urlopen("https://not-a-call.example.test")
