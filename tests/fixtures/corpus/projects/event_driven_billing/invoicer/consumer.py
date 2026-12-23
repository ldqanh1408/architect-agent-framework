"""Consumes order.placed events and publishes invoice.created events."""

from kafka import KafkaConsumer, KafkaProducer

consumer = KafkaConsumer("order.placed", group_id="invoicer")
producer = KafkaProducer()

for message in consumer:
    producer.send("invoice.created", message.value)
