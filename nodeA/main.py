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

TOPIC_PREFIX = "smarthospital/patientmon"

TOPIC_STATUS = f"{TOPIC_PREFIX}/nodeA/status"
TOPIC_VITALS_1 = f"{TOPIC_PREFIX}/bed/1/vitals"
TOPIC_VITALS_2 = f"{TOPIC_PREFIX}/bed/2/vitals"
TOPIC_CALL_1 = f"{TOPIC_PREFIX}/bed/1/call"
TOPIC_CALL_2 = f"{TOPIC_PREFIX}/bed/2/call"

# غيّرها إلى True فقط وقت اختبار حالة UNKNOWN عند فشل قراءة DHT22
FORCE_DHT_FAIL = False

# تهيئة الـ Potentiometers (ADC) لمحاكاة النبض
pot1 = ADC(Pin(34))
pot2 = ADC(Pin(35))
pot1.atten(ADC.ATTN_11DB)
pot2.atten(ADC.ATTN_11DB)

# تهيئة حساسات الحرارة DHT22
dht1 = dht.DHT22(Pin(5))
dht2 = dht.DHT22(Pin(4))

# تهيئة أزرار النداء (Pull-up: الضغط يعطي 0)
btn1 = Pin(12, Pin.IN, Pin.PULL_UP)
btn2 = Pin(13, Pin.IN, Pin.PULL_UP)


def adc_to_hr(raw_value):
    # تحويل قراءة ADC (0..4095) إلى نطاق نبض 30..200 bpm
    clamped = max(0, min(4095, raw_value))
    return int(30 + (clamped / 4095) * (200 - 30))


def read_temp_safe(sensor):
    # قراءة DHT22 داخل try/except وإرجاع None عند الفشل ليظهر null في JSON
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
    # ضبط Last Will قبل الاتصال
    client.set_last_will(TOPIC_STATUS, b"offline", retain=True)
    client.connect()
    # نشر حالة الاتصال عند النجاح
    client.publish(TOPIC_STATUS, b"online", retain=True)
    print("MQTT connected and nodeA status = online")
    return client


def main():
    connect_wifi()
    client = connect_mqtt()

    last_publish = time.ticks_ms()
    publish_interval_ms = 2000  # كل ثانيتين

    last_btn1_val = btn1.value()
    last_btn2_val = btn2.value()
    last_btn1_time = 0
    last_btn2_time = 0
    debounce_ms = 250

    while True:
        now = time.ticks_ms()

        # 1) فحص زرار Bed 1 مع debounce
        val1 = btn1.value()
        if val1 != last_btn1_val and time.ticks_diff(now, last_btn1_time) > debounce_ms:
            last_btn1_time = now
            last_btn1_val = val1
            if val1 == 0:
                payload = json.dumps({"pressed": 1})
                client.publish(TOPIC_CALL_1, payload.encode())
                print("Bed 1 call pressed ->", payload)

        # 2) فحص زرار Bed 2 مع debounce
        val2 = btn2.value()
        if val2 != last_btn2_val and time.ticks_diff(now, last_btn2_time) > debounce_ms:
            last_btn2_time = now
            last_btn2_val = val2
            if val2 == 0:
                payload = json.dumps({"pressed": 1})
                client.publish(TOPIC_CALL_2, payload.encode())
                print("Bed 2 call pressed ->", payload)

        # 3) نشر vitals للسريرين كل ثانيتين
        if time.ticks_diff(now, last_publish) >= publish_interval_ms:
            last_publish = now

            hr1 = adc_to_hr(pot1.read())
            temp1 = read_temp_safe(dht1)
            vitals1 = json.dumps({"hr": hr1, "temp": temp1})
            client.publish(TOPIC_VITALS_1, vitals1.encode())

            hr2 = adc_to_hr(pot2.read())
            temp2 = read_temp_safe(dht2)
            vitals2 = json.dumps({"hr": hr2, "temp": temp2})
            client.publish(TOPIC_VITALS_2, vitals2.encode())

            print("Published:", TOPIC_VITALS_1, vitals1, "|", TOPIC_VITALS_2, vitals2)

        time.sleep(0.02)


main()