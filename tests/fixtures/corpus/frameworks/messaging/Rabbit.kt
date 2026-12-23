import org.springframework.amqp.rabbit.annotation.Exchange
import org.springframework.amqp.rabbit.annotation.Queue
import org.springframework.amqp.rabbit.annotation.QueueBinding
import org.springframework.amqp.rabbit.annotation.RabbitListener
import org.springframework.amqp.rabbit.core.RabbitTemplate

class Rabbit(private val rabbitTemplate: RabbitTemplate) {
    @RabbitListener(queues = ["orders.kt.q"])
    fun onOrder(body: String) {
        rabbitTemplate.convertAndSend("orders.kt.rk", body)
        rabbitTemplate.convertAndSend("orders.ex", "orders.kt.created", body)
    }

    @RabbitListener(bindings = [QueueBinding(value = Queue("bound.kt.q"), exchange = Exchange("bound.ex"))])
    fun onBound(body: String) {
    }
}
