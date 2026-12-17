# Patient Monitor IoT (CS412)

A simulated hospital patient monitor: **3 beds**, 3 ESP32 nodes + 1 ESP32 gateway on **Wokwi** (MicroPython), talking only through an **MQTT broker** (`broker.hivemq.com`).
Simulation only - not a medical device, no real patient data.

```
Node A (beds 1,2) --\                       /--> Node C  (nurse station: LEDs, buzzer, OLED)
                     >-- MQTT broker -- Gateway ESP32 (validate -> decide -> explain)
Node B (bed 3)    --/        |
                      Browser MQTT client (HiveMQ Web Client): limits / ack / reset
```

* **Nodes** only sense, publish and obey. **The gateway decides** (status + reason per bed).
* Statuses: `NORMAL`, `WARNING`, `CRITICAL`, `UNKNOWN` (bad / missing / stale data - never guessed as normal).

## Folder structure

```text
patient-monitor-iot/
├── gateway/          <- its OWN Wokwi project (ESP32 + MicroPython)
│   ├── main.py       Gateway class + main loop (decisions, outputs)
│   ├── rules.py      classify_bed (+ hysteresis), build_station_command
│   ├── mqtt_layer.py connection, JSON validation, 1 msg/s outbox
│   ├── commands.py   browser command validation (token, whitelist, ranges)
│   ├── history.py    last 5 readings + report sorted by severity
│   ├── config.py     all settings (PREFIX, TOKEN, limits, timing)
│   └── diagram.json
├── nodeA/  main.py diagram.json              Bed 1 + 2
├── nodeB/  main.py diagram.json              Bed 3 + fault simulator button
├── nodeC/  main.py ssd1306.py diagram.json   Nurse station
├── tests/  test_gateway.py  test_nodes_smoke.py   (run on a PC, no Wokwi needed)
├── docs/   Project_Description.html / .pdf, STEP_BY_STEP_AR.pdf
└── wokwi_links.txt
```

## Run the automatic tests (PC)

```bash
python3 tests/test_gateway.py       # 32 checks of the gateway logic
python3 tests/test_nodes_smoke.py   # nodes run with fake hardware
```

## Topics (prefix `smarthospital/patientmon/` - change it to something unique!)

| Topic | Payload | From -> To |
|---|---|---|
| `bed/{1,2,3}/vitals` | `{"bed_id":1,"hr":82,"temp":36.8}` (`null` = sensor failed) | Node A/B -> Gateway |
| `bed/{id}/call` | `{"bed_id":3,"pressed":1}` | Node A/B -> Gateway |
| `nodeA|nodeB|nodeC/status` | `online` / `offline` (retained + last-will) | nodes -> Gateway |
| `bed/{id}/status` | `{"bed_id":2,"status":"WARNING","reason":"hr 118 > 100"}` | Gateway -> browser |
| `station/cmd` | `{"status":"CRITICAL","worst_bed":3,"led":"red","buzzer":"on","summary":"1:N 2:W 3:C"}` | Gateway -> Node C |
| `report`, `limits`, `gateway/log`, `gateway/status` | sorted bed list + last 5 HR, current limits, decision log, online/offline | Gateway -> browser |
| `cmd/limits` | `{"token":"..","param":"HR_MAX","value":110}` | browser -> Gateway |
| `cmd/ack` | `{"token":"..","bed":2,"mute":true}` | browser -> Gateway |
| `cmd/reset` | `{"token":".."}` | browser -> Gateway |
| `cmd/result` | `{"command":"limits","result":"accepted","reason":"HR_MAX set to 110"}` | Gateway -> browser |

Allowed `param` values: `HR_MIN HR_MAX HR_CRIT_LOW HR_CRIT_HIGH TEMP_MIN TEMP_MAX TEMP_CRIT_LOW TEMP_CRIT_HIGH` (each with a safe range).

## Wokwi projects

See `wokwi_links.txt` (Node A, Node B, Node C, Gateway).
