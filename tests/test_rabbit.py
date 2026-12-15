import sys
import types
import unittest


# A stand-in for pika, so the tests need neither the library nor a broker
class Broker:
    def __init__(self):
        self.connections = []
        self.queues = {}
        self.down = False
        self.fail_publishes = 0
        self.acked = []


broker = Broker()


class FakeChannel:
    def __init__(self, connection):
        self.connection = connection
        self.declared = []

    @property
    def is_closed(self):
        return not self.connection.is_open

    def queue_declare(self, queue, durable=False):
        self.declared.append((queue, durable))
        broker.queues.setdefault(queue, [])

    def basic_publish(self, exchange, routing_key, body):
        if broker.fail_publishes:
            broker.fail_publishes -= 1
            raise RuntimeError("connection reset")
        broker.queues[routing_key].append(body)

    def basic_get(self, queue):
        if not broker.queues[queue]:
            return None, None, None
        body = broker.queues[queue].pop(0)
        return types.SimpleNamespace(delivery_tag=len(broker.acked) + 1), None, body

    def basic_ack(self, delivery_tag):
        broker.acked.append(delivery_tag)


class FakeConnection:
    def __init__(self):
        self.is_open = True
        self.channels = []

    def channel(self):
        channel = FakeChannel(self)
        self.channels.append(channel)
        return channel

    def close(self):
        self.is_open = False


def blocking_connection(params):
    if broker.down:
        raise OSError("broker is down")
    connection = FakeConnection()
    broker.connections.append(connection)
    return connection


fake_pika = types.ModuleType('pika')
fake_pika.URLParameters = lambda url: types.SimpleNamespace(url=url, socket_timeout=None)
fake_pika.BlockingConnection = blocking_connection
sys.modules['pika'] = fake_pika

from common.rabbit import RabbitQueue  # noqa: E402


class RabbitQueueTest(unittest.TestCase):
    def setUp(self):
        broker.__init__()
        self.queue = RabbitQueue('q', url='amqp://example/%2f')

    def test_connects_lazily_and_declares_the_queue(self):
        self.assertEqual(len(broker.connections), 0)
        self.queue.publish('one')
        self.assertEqual(len(broker.connections), 1)
        # RabbitMQ 4 refuses queues that aren't durable (or exclusive)
        self.assertEqual(broker.connections[0].channels[0].declared, [('q', True)])
        self.assertEqual(broker.queues['q'], ['one'])

    def test_reuses_one_connection(self):
        self.queue.publish('one')
        self.queue.publish('two')
        self.queue.get()
        self.assertEqual(len(broker.connections), 1)

    def test_reconnects_when_the_connection_was_dropped(self):
        self.queue.publish('one')
        broker.connections[0].is_open = False
        self.queue.publish('two')
        self.assertEqual(len(broker.connections), 2)
        self.assertEqual(broker.queues['q'], ['one', 'two'])

    def test_retries_a_failed_publish_once_on_a_new_connection(self):
        self.queue.publish('one')
        broker.fail_publishes = 1
        self.queue.publish('two')
        self.assertEqual(len(broker.connections), 2)
        self.assertFalse(broker.connections[0].is_open)
        self.assertEqual(broker.queues['q'], ['one', 'two'])

    def test_gives_up_after_the_second_failure(self):
        broker.fail_publishes = 2
        with self.assertRaises(RuntimeError):
            self.queue.publish('one')
        self.assertEqual(broker.queues['q'], [])
        # and recovers once the broker is back
        self.queue.publish('two')
        self.assertEqual(broker.queues['q'], ['two'])

    def test_publish_raises_when_the_broker_is_down(self):
        broker.down = True
        with self.assertRaises(OSError):
            self.queue.publish('one')

    def test_get_returns_nothing_from_an_empty_queue(self):
        method_frame, _, body = self.queue.get()
        self.assertIsNone(method_frame)
        self.assertIsNone(body)

    def test_get_and_ack(self):
        self.queue.publish('one')
        method_frame, _, body = self.queue.get()
        self.assertEqual(body, 'one')
        self.queue.ack(method_frame.delivery_tag)
        self.assertEqual(broker.acked, [method_frame.delivery_tag])

    def test_close_closes_the_connection_and_a_later_call_reconnects(self):
        self.queue.publish('one')
        self.queue.close()
        self.assertFalse(broker.connections[0].is_open)
        self.queue.close()  # closing twice is fine
        self.queue.publish('two')
        self.assertEqual(len(broker.connections), 2)


if __name__ == '__main__':
    unittest.main()
