use reqwest::Client;

fn run(cache: Cache) {
    cache.get("/ordinary");
    cache.request(Method::GET, "/ordinary");
}
