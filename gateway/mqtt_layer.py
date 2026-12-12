import json
import math
import random
import threading
import time

import paho.mqtt.client as mqtt

from config import BROKER, PORT, TOPIC_PREFIX, STALE_AFTER_SEC


NODE_BEDS = {"nodeA": (1, 2), "nodeB": (3,)}

MIN_PUBLISH_GAP = 1.0

TOPIC_SUB_VITALS = f"{TOPIC_PREFIX}/bed/+/vitals"
TOPIC_SUB_CALL = f"{TOPIC_PREFIX}/bed/+/call"
TOPIC_SUB_STATUS = f"{TOPIC_PREFIX}/+/status"
TOPIC_STATION_CMD = f"{TOPIC_PREFIX}/cmd/station"


def bed_status_topic(bed_id):
    return f"{TOPIC_PREFIX}/bed/{bed_id}/status"


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return value


class MqttLayer:
    def __init__(self, beds):
        self.beds = beds
        self.node_online = {}
        self._pending = {}
        self._last_sent = {}
        self._last_bed_status = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.client = self._make_client()

    def _make_client(self):
        client_id = f"gateway-patientmon-{random.randint(0, 99999)}"
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        except AttributeError:
            client = mqtt.Client(client_id=client_id)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        return client

    def start(self):
        self.client.connect_async(BROKER, PORT, keepalive=30)
        self.client.loop_start()
        threading.Thread(target=self._sender_loop, daemon=True).start()
        print(f"[mqtt] connecting to {BROKER}:{PORT} ...")

    def stop(self):
        self._stop.set()
        self.client.loop_stop()
        self.client.disconnect()

    def _on_connect(self, client, userdata, flags, rc, properties=None):
        failed = rc.is_failure if hasattr(rc, "is_failure") else rc != 0
        if failed:
            print(f"[mqtt] connect failed: {rc}")
            return
        print("[mqtt] connected")
        for topic in (TOPIC_SUB_VITALS, TOPIC_SUB_CALL, TOPIC_SUB_STATUS):
            client.subscribe(topic)
            print(f"[mqtt] subscribed: {topic}")

    def _on_disconnect(self, client, userdata, *args):
        print("[mqtt] disconnected (will auto-reconnect)")

    def _on_message(self, client, userdata, msg):
        try:
            self._route(msg.topic, msg.payload)
        except Exception as e:
            print(f"[mqtt] error handling {msg.topic}: {e}")

    def _route(self, topic, payload):
        prefix = TOPIC_PREFIX + "/"
        if not topic.startswith(prefix):
            return
        parts = topic[len(prefix):].split("/")

        if len(parts) == 3 and parts[0] == "bed":
            bed_id = self._bed_id(parts[1])
            if bed_id is None:
                print(f"[mqtt] unknown bed in topic: {topic}")
                return
            if parts[2] == "vitals":
                self._handle_vitals(bed_id, payload)
            elif parts[2] == "call":
                self._handle_call(bed_id, payload)
        elif len(parts) == 2 and parts[1] == "status":
            self._handle_node_status(parts[0], payload)

    def _bed_id(self, text):
        try:
            bed_id = int(text)
        except ValueError:
            return None
        return bed_id if bed_id in self.beds else None

    @staticmethod
    def _parse_json(payload):
        try:
            return json.loads(payload.decode("utf-8"))
        except ValueError:
            return None

    def _handle_vitals(self, bed_id, payload):
        data = self._parse_json(payload)
        if not isinstance(data, dict) or ("hr" not in data and "temp" not in data):
            print(f"[mqtt] bad vitals for bed {bed_id}: {payload[:60]!r}")
            return
        bed = self.beds[bed_id]
        bed["hr"] = _number(data.get("hr"))
        bed["temp"] = _number(data.get("temp"))
        bed["last_seen"] = time.time()

    def _handle_call(self, bed_id, payload):
        data = self._parse_json(payload)
        if isinstance(data, dict) and data.get("pressed"):
            self.beds[bed_id]["call"] = 1
        else:
            print(f"[mqtt] bad call payload for bed {bed_id}: {payload[:60]!r}")

    def _handle_node_status(self, node, payload):
        text = payload.decode("utf-8", errors="replace").strip()
        data = self._parse_json(payload)
        if isinstance(data, dict):
            text = str(data.get("status", ""))
        status = text.strip().strip('"').lower()
        if status not in ("online", "offline"):
            print(f"[mqtt] bad status from {node}: {payload[:60]!r}")
            return
        self.node_online[node] = (status == "online")
        print(f"[mqtt] {node} is {status}")
        if status == "offline":
            for bed_id in NODE_BEDS.get(node, ()):
                if bed_id in self.beds:
                    self.beds[bed_id]["last_seen"] = 0.0

    def is_stale(self, bed_id, now=None):
        now = time.time() if now is None else now
        last = self.beds[bed_id]["last_seen"]
        return last == 0.0 or (now - last) > STALE_AFTER_SEC

    def clear_call(self, bed_id):
        self.beds[bed_id]["call"] = 0

    def _queue(self, topic, payload, retain=False):
        with self._lock:
            self._pending[topic] = (payload, retain)

    def publish_station_cmd(self, cmd):
        out = dict(cmd)
        out["status"] = cmd.get("level", "UNKNOWN")
        out["worst_bed"] = cmd.get("bed", "-")
        self._queue(TOPIC_STATION_CMD, json.dumps(out), retain=False)

    def publish_bed_status(self):
        for bed_id, bed in self.beds.items():
            current = (bed["state"], bed["reason"])
            if self._last_bed_status.get(bed_id) == current:
                continue
            self._last_bed_status[bed_id] = current
            payload = json.dumps({"state": bed["state"], "reason": bed["reason"]})
            self._queue(bed_status_topic(bed_id), payload, retain=True)

    def _sender_loop(self):
        while not self._stop.is_set():
            if self.client.is_connected():
                now = time.time()
                due = []
                with self._lock:
                    for topic, (payload, retain) in list(self._pending.items()):
                        if now - self._last_sent.get(topic, 0.0) >= MIN_PUBLISH_GAP:
                            due.append((topic, payload, retain))
                            del self._pending[topic]
                            self._last_sent[topic] = now
                for topic, payload, retain in due:
                    self.client.publish(topic, payload, qos=1 if retain else 0, retain=retain)
            time.sleep(0.1)


if __name__ == "__main__":
    demo_beds = {
        i: {"hr": None, "temp": None, "call": 0, "last_seen": 0.0,
            "state": "UNKNOWN", "reason": "no data"}
        for i in (1, 2, 3)
    }
    layer = MqttLayer(demo_beds)
    layer.start()
    try:
        while True:
            time.sleep(2)
            for i, b in demo_beds.items():
                print(i, b["hr"], b["temp"], "call=", b["call"],
                      "stale=", layer.is_stale(i))
            print("nodes:", layer.node_online)
    except KeyboardInterrupt:
        layer.stop()