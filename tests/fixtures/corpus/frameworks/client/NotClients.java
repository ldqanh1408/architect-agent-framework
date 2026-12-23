import java.net.http.HttpRequest;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.reactive.function.client.WebClient;
import org.springframework.web.service.annotation.HttpExchange;

class NotClients {
    void run(Plain cache) {
        cache.getForObject("/ordinary", String.class);
        cache.get().uri("/ordinary");
        Plain.newBuilder().uri("/ordinary").build();
    }
    @Other("/ordinary")
    void helper() {}
}
