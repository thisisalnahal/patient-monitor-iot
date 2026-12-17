# mqtt_layer.py - everything about MQTT for the Gateway.
#
#  * parse_* / validation helpers : turn raw bytes into safe values (pure code)
#  * Outbox                       : at most 1 message per second per topic
#  * MqttLayer                    : the real connection (umqtt.simple on the ESP32)
#
# The callback never publishes. It only stores data; the main loop publishes.

import json
import math

from config import (
    BROKER, PORT, PREFIX, MAX_PAYLOAD_BYTES, MIN_PUBLISH_GAP_MS, MQTT_PING_MS,
)

try:                                  # MicroPython
    from time import ticks_ms, ticks_diff, ticks_add
except ImportError:                   # normal Python (tests)
    import time

    def ticks_ms():
        return int(time.monotonic() * 1000)

    def ticks_diff(a, b):
        return a - b

    def ticks_add(a, b):
        return a + b


# ---- topic helpers -----------------------------------------------------------
def topic(suffix):
    return PREFIX + "/" + suffix


T_SUB = [
    topic("bed/+/vitals"),
    topic("bed/+/call"),
    topic("+/status"),            # nodeA/status, nodeB/status, nodeC/status
    topic("cmd/limits"),
    topic("cmd/ack"),
    topic("cmd/reset"),
]
T_STATION = topic("station/cmd")
T_RESULT = topic("cmd/result")
T_REPORT = topic("report")
T_LIMITS = topic("limits")
T_LOG = topic("gateway/log")
T_GW_STATUS = topic("gateway/status")


def bed_status_topic(bed_id):
    return topic("bed/%d/status" % bed_id)


# ---- parsing + validation ---------------------------------------------------------
def decode_json(payload):
    """bytes -> (data, error). Exactly one of the two is None."""
    if len(payload) > MAX_PAYLOAD_BYTES:
        return None, "payload too large"
    try:
        return json.loads(payload.decode("utf-8")), None
    except Exception:
        return None, "invalid JSON"


def as_number(value):
    """Return value if it is a real number, otherwise None (null, text, NaN, bool...)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def bed_from_topic(text, bed_ids):
    try:
        bed_id = int(text)
    except ValueError:
        return None
    return bed_id if bed_id in bed_ids else None


def parse_vitals(payload, bed_id):
    """-> (hr, temp, error).  hr/temp are None when null or invalid.

    error is set when the whole message must be rejected (broken JSON, wrong
    shape, or a message that claims to be from a different bed).
    """
    data, err = decode_json(payload)
    if err:
        return None, None, err
    if not isinstance(data, dict) or ("hr" not in data and "temp" not in data):
        return None, None, "missing hr/temp fields"
    claimed = data.get("bed_id")
    if claimed is not None and claimed != bed_id:
        return None, None, "bed_id %s does not match topic bed %d" % (claimed, bed_id)
    return as_number(data.get("hr")), as_number(data.get("temp")), None


def parse_call(payload, bed_id):
    """-> (pressed, error)"""
    data, err = decode_json(payload)
    if err:
        return False, err
    if not isinstance(data, dict) or not data.get("pressed"):
        return False, "bad call payload"
    claimed = data.get("bed_id")
    if claimed is not None and claimed != bed_id:
        return False, "bed_id does not match topic bed"
    return True, None


def parse_node_status(payload):
    """b'online' / b'offline' (plain or JSON) -> 'online' / 'offline' / None"""
    try:
        text = payload.decode("utf-8").strip()
    except Exception:
        return None
    if text.startswith("{"):
        data, err = decode_json(payload)
        text = str(data.get("status", "")) if isinstance(data, dict) else ""
    text = text.strip().strip('"').lower()
    return text if text in ("online", "offline") else None


# ---- rate-limited outbox -------------------------------------------------------
class Outbox:
    """Holds messages until they may be sent: max 1 per second per topic.

    coalesce=True  : a newer message replaces the waiting one (state topics)
    coalesce=False : messages queue up, max 5 waiting (results / log lines)
    """

    def __init__(self, gap_ms=MIN_PUBLISH_GAP_MS):
        self.gap = gap_ms
        self.pending = {}        # topic -> list of (payload, retain)
        self.last_sent = {}      # topic -> ms

    def queue(self, topic_name, payload, retain=False, coalesce=True):
        items = self.pending.setdefault(topic_name, [])
        if coalesce:
            del items[:]
        elif len(items) >= 5:
            del items[0]
        items.append((payload, retain))

    def due(self, now):
        """Pop and return every message that is allowed to go out now."""
        out = []
        for name in list(self.pending):
            items = self.pending[name]
            if not items:
                continue
            last = self.last_sent.get(name)
            if last is None or ticks_diff(now, last) >= self.gap:
                payload, retain = items.pop(0)
                self.last_sent[name] = now
                out.append((name, payload, retain))
        return out


# ---- the real MQTT connection --------------------------------------------------
class MqttLayer:
    def __init__(self, client_id, on_message):
        self.client_id = client_id
        self.on_message = on_message
        self.client = None
        self.last_ping = ticks_ms()

    def connect(self):
        from umqtt.simple import MQTTClient       # only exists on the ESP32
        client = MQTTClient(self.client_id, BROKER, port=PORT, keepalive=30)
        client.set_last_will(T_GW_STATUS, b"offline", retain=True)
        client.set_callback(self.on_message)
        client.connect()
        client.publish(T_GW_STATUS, b"online", retain=True)
        for t in T_SUB:
            client.subscribe(t)
        self.client = client
        self.last_ping = ticks_ms()
        print("[mqtt] connected, subscribed to", len(T_SUB), "topics")

    def poll(self):
        """Receive pending messages (callbacks run here) and keep the link alive."""
        self.client.check_msg()
        now = ticks_ms()
        if ticks_diff(now, self.last_ping) >= MQTT_PING_MS:
            self.client.ping()
            self.last_ping = now

    def send(self, messages):
        for name, payload, retain in messages:
            if isinstance(payload, str):
                payload = payload.encode()
            self.client.publish(name, payload, retain=retain)
