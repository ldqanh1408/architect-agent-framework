"""Consumes invoice.created events and publishes payment.settled events."""

from kafka import KafkaConsumer, KafkaProducer

consumer = KafkaConsumer("invoice.created", group_id="payments")
producer = KafkaProducer()
