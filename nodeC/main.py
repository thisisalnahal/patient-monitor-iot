import network
import time
import json
from machine import Pin, PWM, I2C
import ssd1306
from umqtt.simple import MQTTClient


PREFIX = "smarthospital/patientmon"          
BROKER = "broker.hivemq.com"
TOPIC_CMD = PREFIX + "station/cmd"       
TOPIC_STATUS = PREFIX + "nodeC/status"    


green = Pin(25, Pin.OUT)
yellow = Pin(26, Pin.OUT)
red = Pin(27, Pin.OUT)
buzzer = PWM(Pin(14), freq=2000, duty=0)

i2c = I2C(0, scl=Pin(22), sda=Pin(21))
oled = ssd1306.SSD1306_I2C(128, 64, i2c)


status = "UNKNOWN"    
bed = "-"             
changed = True       


def on_message(topic, msg):
    global status, bed, changed
    try:
        data = json.loads(msg.decode())          
        new_status = data["status"]

        if new_status in ("NORMAL", "WARNING", "CRITICAL", "UNKNOWN"):
            status = new_status
        else:
            status = "UNKNOWN"                  

        bed = str(data.get("worst_bed", "-"))
        changed = True
        print("Got:", status, "bed", bed)
    except Exception:
        print("Bad message ignored")            


def update_outputs():
    now = time.ticks_ms()                        
    g = 0
    y = 0
    r = 0
    sound = False

    if status == "NORMAL":
        g = 1                                   
    elif status == "WARNING":
        y = 1                                    
        if now % 1000 < 300:                     
            sound = True
    elif status == "CRITICAL":
        r = 1                                    
        sound = True                             
    else:                                        
        if (now // 500) % 2 == 1:                
            y = 1
        if now % 3000 < 200:                     
            sound = True

    green.value(g)
    yellow.value(y)
    red.value(r)
    if sound:
        buzzer.duty(512)
    else:
        buzzer.duty(0)


def show_screen():
    oled.fill(0)                                
    oled.text("NURSE STATION", 0, 0)
    oled.text("Bed: " + bed, 0, 16)
    oled.text(status, 0, 30)
    if status == "UNKNOWN":
        oled.text("CHECK SENSOR", 0, 44)
    oled.show()


wifi = network.WLAN(network.STA_IF)
wifi.active(True)
wifi.connect("Wokwi-GUEST", "")
while not wifi.isconnected():
    time.sleep(0.5)
print("WiFi OK")

client = MQTTClient(PREFIX.replace("/", "_") + "nodeC", BROKER)
client.set_last_will(TOPIC_STATUS, b"offline", retain=True)  
client.set_callback(on_message)
client.connect()
client.subscribe(TOPIC_CMD)
client.publish(TOPIC_STATUS, b"online", retain=True)
print("MQTT OK")

while True:
    client.check_msg()            
    update_outputs()             
    if changed:
        show_screen()            
        changed = False
    time.sleep_ms(50)
