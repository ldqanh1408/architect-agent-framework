"""GeoClient wraps the HTTP API with typed methods and retries."""


class GeoClient:
    def __init__(self, api_key: str, base_url: str = "https://api.example.test"):
        self.api_key, self.base_url = api_key, base_url

    def geocode(self, address: str) -> dict:
        raise NotImplementedError
