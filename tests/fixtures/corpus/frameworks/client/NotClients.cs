using System.Net.Http;
class NotClients {
    void Run(ICache cache) {
        cache.GetAsync("/ordinary");
        cache.SendAsync(new HttpRequestMessage());
    }
}
