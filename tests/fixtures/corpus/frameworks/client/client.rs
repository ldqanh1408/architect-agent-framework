use reqwest::Client;

async fn run(target: &str) {
    let client = Client::new();
    reqwest::get("https://billing.example.test").await;
    client.post(target).send().await;
    client.delete("/orders").send().await;
    cache.get("/ignore");
}
