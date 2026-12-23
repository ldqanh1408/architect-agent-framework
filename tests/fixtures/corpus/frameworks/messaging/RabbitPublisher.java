import org.springframework.amqp.core.AmqpTemplate;
import org.springframework.amqp.rabbit.annotation.Exchange;
import org.springframework.amqp.rabbit.annotation.Queue;
import org.springframework.amqp.rabbit.annotation.QueueBinding;
import org.springframework.amqp.rabbit.annotation.RabbitListener;
import org.springframework.amqp.rabbit.core.RabbitTemplate;

public class RabbitPublisher {
    private final RabbitTemplate rabbitTemplate;
    private final AmqpTemplate amqpTemplate;

    public RabbitPublisher(RabbitTemplate rabbitTemplate, AmqpTemplate amqpTemplate) {
        this.rabbitTemplate = rabbitTemplate;
        this.amqpTemplate = amqpTemplate;
    }

    @RabbitListener(queues = "orders.q")
    public void onOrder(String body) {
        rabbitTemplate.convertAndSend("orders.rk", body);
        amqpTemplate.convertAndSend("orders.ex", "orders.created", body);
    }

    @RabbitListener(bindings = @QueueBinding(value = @Queue("bound.q"), exchange = @Exchange("bound.ex")))
    public void onBound(String body) {
    }
}
