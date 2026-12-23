import java.net.URI;
import java.net.http.HttpRequest;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.service.annotation.GetExchange;
import org.springframework.web.service.annotation.HttpExchange;

class Clients {
    void run(String target) {
        RestTemplate template = new RestTemplate();
        template.getForObject("https://billing.example.test", String.class);
        template.postForObject(target, null, String.class);
        RestClient rest = RestClient.create("https://rest.example.test/v1");
        rest.get().uri("/orders").retrieve();
        rest.post().uri(target).retrieve();
        WebClient web = WebClient.builder().baseUrl("https://web.example.test/v2").build();
        web.get().uri("/users").retrieve();
        web.patch().uri(target).retrieve();
        HttpRequest.newBuilder(URI.create("https://jdk.example.test")).POST(HttpRequest.BodyPublishers.noBody()).build();
        HttpRequest.newBuilder().uri(URI.create(target)).build();
        cache.getForObject("/ignore", String.class);
    }
}

@HttpExchange("/shipping")
interface Shipping {
    @GetExchange("/orders")
    void list();
    @HttpExchange(method = "PUT", url = Paths.TARGET)
    void update();
}
