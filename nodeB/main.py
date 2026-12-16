import time
import json
import network
import dht
from machine import Pin, ADC
from umqtt.simple import MQTTClient

# ==========================================
# إعدادات الاتصال والـ MQTT (عدّل team_name لاسم فريقك الفريد)
# ==========================================
WIFI_SSID = "Wokwi-GUEST"
WIFI_PASSWORD = ""

MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
CLIENT_ID = "esp32-nodeB-bed3-demo"

TOPIC_PREFIX = "smarthospital/patientmon"
TOPIC_VITALS = TOPIC_PREFIX + "bed/3/vitals"
TOPIC_CALL = TOPIC_PREFIX + "bed/3/call"
TOPIC_STATUS = TOPIC_PREFIX + "nodeB/status"

BED_ID = 3
PUBLISH_INTERVAL_MS = 2000  # نشر كل ثانيتين
DEBOUNCE_MS = 250           # منع تكرار ضغطة الزر

# ==========================================
# توصيلات الهاردوير
# ==========================================
pot_adc = ADC(Pin(34))
pot_adc.atten(ADC.ATTN_11DB)

dht_sensor = dht.DHT22(Pin(15))

call_btn = Pin(12, Pin.IN, Pin.PULL_UP)       # زر نداء السرير 3
fault_switch = Pin(14, Pin.IN, Pin.PULL_UP)   # مفتاح محاكاة الأعطال

# ==========================================
# أوضاع محاكاة الأعطال للديمو
# "none"     -> قراءة طبيعية
# "stop_pub" -> إيقاف النشر مؤقتاً (> 6 ثوانٍ) لاختبار UNKNOWN
# "hr_999"   -> إرسال HR=999 لاختبار القيم غير المنطقية
# "dht_fail" -> إرسال temp=None (null) لمحاكاة فشل الحساس
# ==========================================
FAULT_MODE = "none"


def map_adc_to_hr(raw_val):
    raw_val = max(0, min(4095, raw_val))
    return int(30 + (raw_val / 4095) * (200 - 30))


def read_temperature():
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
    client = MQTTClient(
        client_id=CLIENT_ID,
        server=MQTT_BROKER,
        port=MQTT_PORT,
        keepalive=60
    )
    client.set_last_will(TOPIC_STATUS, b"offline", retain=True, qos=1)
    client.connect()
    client.publish(TOPIC_STATUS, b"online", retain=True, qos=1)
    print("Connected to MQTT Broker and published online status.")
    return client


def get_active_fault():
    if fault_switch.value() == 0:
        return "stop_pub"
    return FAULT_MODE


def publish_vitals(client):
    mode = get_active_fault()

    if mode == "stop_pub":
        print("[DEMO FAULT] Publishing paused to trigger UNKNOWN (stale > 6s)...")
        return

    hr = map_adc_to_hr(pot_adc.read())
    temp = read_temperature()

    if mode == "hr_999":
        hr = 999
    elif mode == "dht_fail":
        temp = None

    payload = {
        "bed_id": BED_ID,
        "hr": hr,
        "temp": temp,
        "fault_sim": mode if mode != "none" else None
    }

    msg = json.dumps(payload)
    client.publish(TOPIC_VITALS, msg.encode("utf-8"))
    print("Published vitals:", msg)


def publish_call_event(client):
    payload = {
        "bed_id": BED_ID,
        "pressed": 1
    }
    msg = json.dumps(payload)
    client.publish(TOPIC_CALL, msg.encode("utf-8"))
    print("Published call button event:", msg)


def main():
    connect_wifi()
    client = connect_mqtt()

    last_vitals_time = time.ticks_ms()
    last_btn_state = call_btn.value()
    last_btn_change = time.ticks_ms()

    while True:
        now = time.ticks_ms()

        current_btn_state = call_btn.value()
        if current_btn_state != last_btn_state:
            if time.ticks_diff(now, last_btn_change) >= DEBOUNCE_MS:
                last_btn_change = now
                last_btn_state = current_btn_state
                if current_btn_state == 0:
                    publish_call_event(client)

        if time.ticks_diff(now, last_vitals_time) >= PUBLISH_INTERVAL_MS:
            last_vitals_time = now
            try:
                publish_vitals(client)
            except OSError as e:
                print("MQTT publish error, reconnecting:", e)
                time.sleep(1)
                client = connect_mqtt()

        time.sleep_ms(50)


if __name__ == "__main__":
    main()
