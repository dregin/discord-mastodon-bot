"""A rabbitmq queue that keeps one connection open and reconnects when it has been dropped."""
import logging

import pika

from common.config import RABBITMQ_URL


class RabbitQueue:
    # Not thread safe: use it from one place, one call at a time
    def __init__(self, queue, url=RABBITMQ_URL):
        self.queue = queue
        self.params = pika.URLParameters(url)
        self.params.socket_timeout = 5
        self.connection = None
        self.channel = None

    def _ensure_connected(self):
        if self.channel is None or self.channel.is_closed:
            self.close()
            self.connection = pika.BlockingConnection(self.params)
            self.channel = self.connection.channel()
            # RabbitMQ 4 no longer allows transient queues that aren't exclusive, so the queue has to be durable
            self.channel.queue_declare(queue=self.queue, durable=True)

    def close(self):
        # Closing the connection also puts any unacked message back on the queue
        try:
            if self.connection is not None and self.connection.is_open:
                self.connection.close()
        except Exception as e:
            logging.debug(f"Ignoring error while closing the rabbitmq connection: {e}")
        self.connection = None
        self.channel = None

    def publish(self, body):
        # The connection may have been closed while idle, so reconnect and try once more
        for attempt in (1, 2):
            try:
                self._ensure_connected()
                self.channel.basic_publish(exchange='', routing_key=self.queue, body=body)
                return
            except Exception:
                self.close()
                if attempt == 2:
                    raise

    def get(self):
        # Returns (method_frame, header_frame, body), where method_frame is None if the queue is empty
        self._ensure_connected()
        return self.channel.basic_get(self.queue)

    def ack(self, delivery_tag):
        self.channel.basic_ack(delivery_tag)
