import com.example.custom.KafkaListener

class NotMessaging(private val sender: CustomSender) {
    @KafkaListener(topics = ["fake.orders"])
    fun onFake(payload: String) {
        sender.send("fake.out", payload)
        sender.convertAndSend("fake.rk", payload)
        sender.convertAndSend("fake.ex", "fake.rk", payload)
    }
}
