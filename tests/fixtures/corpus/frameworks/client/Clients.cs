using System;
using System.Net.Http;
class Clients {
    void Run(IHttpClientFactory factory, string target) {
        var client = new HttpClient { BaseAddress = new Uri("https://billing.example.test/v1/") };
        client.GetAsync("/orders");
        client.GetStringAsync("open-orders");
        var named = factory.CreateClient("primary");
        named.SendAsync(new HttpRequestMessage(HttpMethod.Post, target));
        cache.GetAsync("/ignore");
    }
}
