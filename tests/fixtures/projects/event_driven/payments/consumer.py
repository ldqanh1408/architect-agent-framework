"""Consumes invoice.created events, calls external payment gateway, and publishes payment.settled."""

import httpx
from kafka import KafkaConsumer, KafkaProducer

consumer = KafkaConsumer("invoice.created", group_id="payments")
producer = KafkaProducer()

for message in consumer:
    httpx.post("https://gateway.partner.test/v1/settle", content=message.value, timeout=2.0)
    producer.send("payment.settled", message.value)
