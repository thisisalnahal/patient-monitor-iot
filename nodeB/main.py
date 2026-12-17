# Node B - Bed 3 (ESP32 + MicroPython, Wokwi) + fault simulator for the demo.
# Job: READ and PUBLISH only. The gateway decides.
#   potentiometer -> simulated heart rate, DHT22 -> temperature, button -> nurse call
#   second button "Fault Sim" -> each press switches to the next fault scenario
import json
import time
import network
import dht
from machine import Pin, ADC
from umqtt.simple import MQTTClient

WIFI_SSID = "Wokwi-GUEST"
WIFI_PASSWORD = ""

MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
CLIENT_ID = "esp32-nodeB-bed3"

# Must be IDENTICAL in all four projects and UNIQUE to your team.
TOPIC_PREFIX = "smarthospital/patientmon"
TOPIC_VITALS = TOPIC_PREFIX + "/bed/3/vitals"
TOPIC_CALL = TOPIC_PREFIX + "/bed/3/call"
TOPIC_STATUS = TOPIC_PREFIX + "/nodeB/status"

BED_ID = 3
PUBLISH_INTERVAL_MS = 2000      # vitals every 2 s
DEBOUNCE_MS = 300
CALL_MIN_GAP_MS = 1000          # max 1 call message per second

# Hardware
pot_adc = ADC(Pin(34))
pot_adc.atten(ADC.ATTN_11DB)
dht_sensor = dht.DHT22(Pin(15))
call_btn = Pin(12, Pin.IN, Pin.PULL_UP)       # nurse call, bed 3
fault_btn = Pin(14, Pin.IN, Pin.PULL_UP)      # press = next fault scenario

# Fault scenarios for the demo (press the "Fault Sim" button to cycle):
#   none      -> normal readings
#   stop_pub  -> stop sending      (gateway: UNKNOWN after 6 s)
#   hr_999    -> impossible heart rate 999   (gateway: UNKNOWN, value rejected)
#   dht_fail  -> temperature = null          (gateway: UNKNOWN)
FAULT_MODES = ("none", "stop_pub", "hr_999", "dht_fail")
fault_index = 0


def map_adc_to_hr(raw_val):
    """ADC 0..4095 -> 30..200 bpm (same formula as Node A)."""
    raw_val = max(0, min(4095, raw_val))
    return int(30 + (raw_val / 4095) * (200 - 30))


def read_temperature():
    """Temperature in C or None if the sensor fails (never a fake normal value)."""
    try:
        dht_sensor.measure()
        return round(float(dht_sensor.temperature()), 1)
    except Exception:
        return None


def connect_wifi():
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if not wlan.isconnected():
        print("Connecting to Wi-Fi:", WIFI_SSID)
        wlan.connect(WIFI_SSID, WIFI_PASSWORD)
        while not wlan.isconnected():
            time.sleep_ms(200)
    print("Wi-Fi connected. IP:", wlan.ifconfig()[0])


def connect_mqtt():
    client = MQTTClient(CLIENT_ID, MQTT_BROKER, port=MQTT_PORT, keepalive=30)
    client.set_last_will(TOPIC_STATUS, b"offline", retain=True)
    client.connect()
    client.publish(TOPIC_STATUS, b"online", retain=True)
    print("MQTT connected, nodeB status = online")
    return client


def publish_vitals(client):
    mode = FAULT_MODES[fault_index]
    if mode == "stop_pub":
        print("[DEMO FAULT] not publishing -> gateway should show UNKNOWN after 6 s")
        return
    hr = map_adc_to_hr(pot_adc.read())
    temp = read_temperature()
    if mode == "hr_999":
        hr = 999
    elif mode == "dht_fail":
        temp = None
    msg = json.dumps({"bed_id": BED_ID, "hr": hr, "temp": temp})
    client.publish(TOPIC_VITALS, msg.encode())
    print("Published vitals:", msg, "| fault mode:", mode)


def publish_call_event(client):
    msg = json.dumps({"bed_id": BED_ID, "pressed": 1})
    client.publish(TOPIC_CALL, msg.encode())
    print("Published call button event:", msg)


def main():
    global fault_index
    connect_wifi()
    client = connect_mqtt()

    last_vitals = time.ticks_ms()
    call_state = call_btn.value()
    call_change = 0
    last_call = -CALL_MIN_GAP_MS
    fault_state = fault_btn.value()
    fault_change = 0

    while True:
        now = time.ticks_ms()
        try:
            # call button
            v = call_btn.value()
            if v != call_state and time.ticks_diff(now, call_change) >= DEBOUNCE_MS:
                call_change = now
                call_state = v
                if v == 0 and time.ticks_diff(now, last_call) >= CALL_MIN_GAP_MS:
                    last_call = now
                    publish_call_event(client)

            # fault button: each press = next scenario
            f = fault_btn.value()
            if f != fault_state and time.ticks_diff(now, fault_change) >= DEBOUNCE_MS:
                fault_change = now
                fault_state = f
                if f == 0:
                    fault_index = (fault_index + 1) % len(FAULT_MODES)
                    print(">>> FAULT MODE:", FAULT_MODES[fault_index])

            # vitals
            if time.ticks_diff(now, last_vitals) >= PUBLISH_INTERVAL_MS:
                last_vitals = now
                publish_vitals(client)

        except OSError as e:
            print("MQTT error:", e, "- reconnecting")
            time.sleep(2)
            try:
                connect_wifi()
                client = connect_mqtt()
            except OSError:
                pass

        time.sleep_ms(50)


main()
