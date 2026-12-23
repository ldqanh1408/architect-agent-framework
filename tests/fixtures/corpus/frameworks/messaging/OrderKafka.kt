import org.springframework.kafka.annotation.KafkaHandler
import org.springframework.kafka.annotation.KafkaListener
import org.springframework.kafka.core.KafkaTemplate

class OrderKafka(private val kafkaTemplate: KafkaTemplate<String, String>) {
    @KafkaListener(topics = ["orders.kt"])
    fun onOrder(payload: String) {
        kafkaTemplate.send("orders.kt.done", payload)
    }

    @KafkaListener(topicPattern = "billing\\..*")
    fun onBilling(payload: String) {
    }
}

@KafkaListener(topics = ["shipping.events"])
class ShippingKafka {
    @KafkaHandler
    fun handle(payload: String) {
    }
}
