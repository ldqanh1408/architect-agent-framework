import org.springframework.kafka.annotation.KafkaHandler;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.core.KafkaTemplate;

public class OrderListener {
    private final KafkaTemplate<String, String> kafkaTemplate;

    public OrderListener(KafkaTemplate<String, String> kafkaTemplate) {
        this.kafkaTemplate = kafkaTemplate;
    }

    @KafkaListener(topics = {"orders", "refunds"})
    public void onOrder(String payload) {
        this.kafkaTemplate.send("orders.processed", payload);
        kafkaTemplate.send(Topics.AUDIT, payload);
    }

    @KafkaListener(topicPattern = "payments\\..*")
    public void onPayment(String payload) {
    }

    @KafkaListener(topics = Topics.DYNAMIC)
    public void onDynamic(String payload) {
    }
}

@KafkaListener(topics = "inventory.events")
class InventoryListener {
    @KafkaHandler
    public void handleRestock(String payload) {
    }
}
