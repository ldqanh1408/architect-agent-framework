import com.example.custom.KafkaListener;
import com.example.custom.RabbitListener;

public class NotKafka {
    private final CustomSender sender;

    public NotKafka(CustomSender sender) {
        this.sender = sender;
    }

    @KafkaListener(topics = "fake.orders")
    public void onFake(String payload) {
        sender.send("fake.out", payload);
        sender.convertAndSend("fake.rk", payload);
        sender.convertAndSend("fake.ex", "fake.rk", payload);
    }

    @RabbitListener(queues = "fake.q")
    public void onRabbit(String payload) {
    }
}
