# Node A - Bed 1 and Bed 2 (ESP32 + MicroPython, Wokwi)
# Job: READ the sensors and PUBLISH. The gateway decides everything.
#   potentiometer  -> simulated heart rate (30..200 bpm)
#   DHT22          -> temperature
#   push button    -> nurse call
import json
import time
import dht
import network
from machine import ADC, Pin
from umqtt.simple import MQTTClient

WIFI_SSID = "Wokwi-GUEST"
WIFI_PASSWORD = ""

MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
MQTT_CLIENT_ID = "esp32-nodeA-beds12"

# Must be IDENTICAL in all four projects and UNIQUE to your team.
TOPIC_PREFIX = "smarthospital/patientmon"

TOPIC_STATUS = TOPIC_PREFIX + "/nodeA/status"
TOPIC_VITALS = {1: TOPIC_PREFIX + "/bed/1/vitals", 2: TOPIC_PREFIX + "/bed/2/vitals"}
TOPIC_CALL = {1: TOPIC_PREFIX + "/bed/1/call", 2: TOPIC_PREFIX + "/bed/2/call"}

PUBLISH_INTERVAL_MS = 2000     # vitals every 2 s  (rule: max 1 message/s per topic)
DEBOUNCE_MS = 300              # ignore contact bounce of the button
CALL_MIN_GAP_MS = 1000         # at most one call message per second per bed

# Set to True ONLY to demo a DHT22 failure (the gateway must show UNKNOWN).
FORCE_DHT_FAIL = False

# Potentiometers (ADC) = heart rate
pot = {1: ADC(Pin(34)), 2: ADC(Pin(35))}
for p in pot.values():
    p.atten(ADC.ATTN_11DB)

# DHT22 temperature sensors, one per bed
dht_sensor = {1: dht.DHT22(Pin(5)), 2: dht.DHT22(Pin(4))}

# Call buttons (pull-up: pressed = 0)
button = {1: Pin(12, Pin.IN, Pin.PULL_UP), 2: Pin(13, Pin.IN, Pin.PULL_UP)}


def adc_to_hr(raw_value):
    """Convert the ADC reading 0..4095 to a heart rate 30..200 bpm."""
    clamped = max(0, min(4095, raw_value))
    return int(30 + (clamped / 4095) * (200 - 30))


def read_temp_safe(sensor):
    """Temperature in C, or None (-> null in the JSON) when the sensor fails."""
    try:
        if FORCE_DHT_FAIL:
            raise RuntimeError("Simulated DHT22 failure")
        sensor.measure()
        return round(sensor.temperature(), 1)
    except Exception as e:
        print("DHT22 error:", e)
        return None


def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("Connecting to Wi-Fi...")
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        while not wlan.isconnected():
            time.sleep(0.2)
    print("Wi-Fi connected:", wlan.ifconfig()[0])


def connect_mqtt():
    client = MQTTClient(MQTT_CLIENT_ID, MQTT_BROKER, port=MQTT_PORT, keepalive=15)
    client.set_last_will(TOPIC_STATUS, b"offline", retain=True)   # broker says offline if we die
    client.connect()
    client.publish(TOPIC_STATUS, b"online", retain=True)
    print("MQTT connected, nodeA status = online")
    return client


def publish_vitals(client, bed):
    hr = adc_to_hr(pot[bed].read())
    temp = read_temp_safe(dht_sensor[bed])
    msg = json.dumps({"bed_id": bed, "hr": hr, "temp": temp})
    client.publish(TOPIC_VITALS[bed], msg.encode())
    print("Published", TOPIC_VITALS[bed], msg)


def main():
    connect_wifi()
    client = connect_mqtt()

    last_publish = time.ticks_ms()
    last_value = {1: button[1].value(), 2: button[2].value()}
    last_change = {1: 0, 2: 0}
    last_call = {1: -CALL_MIN_GAP_MS, 2: -CALL_MIN_GAP_MS}

    while True:
        now = time.ticks_ms()
        try:
            # 1) call buttons with debounce
            for bed in (1, 2):
                value = button[bed].value()
                if value != last_value[bed] and time.ticks_diff(now, last_change[bed]) > DEBOUNCE_MS:
                    last_change[bed] = now
                    last_value[bed] = value
                    if value == 0 and time.ticks_diff(now, last_call[bed]) >= CALL_MIN_GAP_MS:
                        last_call[bed] = now
                        msg = json.dumps({"bed_id": bed, "pressed": 1})
                        client.publish(TOPIC_CALL[bed], msg.encode())
                        print("Bed", bed, "call pressed ->", msg)

            # 2) vitals of both beds every 2 s
            if time.ticks_diff(now, last_publish) >= PUBLISH_INTERVAL_MS:
                last_publish = now
                publish_vitals(client, 1)
                publish_vitals(client, 2)

        except OSError as e:                      # connection lost -> reconnect
            print("MQTT error:", e, "- reconnecting")
            time.sleep(2)
            try:
                connect_wifi()
                client = connect_mqtt()
            except OSError:
                pass

        time.sleep(0.02)


main()
