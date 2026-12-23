import java.net.http.HttpRequest
import org.springframework.web.client.RestTemplate
import org.springframework.web.reactive.function.client.WebClient
import org.springframework.web.service.annotation.HttpExchange

fun run(cache: Plain) {
    cache.getForObject("/ordinary", String::class.java)
    cache.get().uri("/ordinary")
    Plain.newBuilder().uri("/ordinary").build()
}
@Other("/ordinary")
fun helper() {}
