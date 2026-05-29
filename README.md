<p align="center">
  <img src="docs/banner.svg" alt="plantpulse: SCADA simulator, alarm manager and historian" width="100%">
</p>

<h1 align="center">plantpulse</h1>

<p align="center">
  A simulated pumping station with a real operator screen, ISA-18.2 alarms and a time-series historian.
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-5b7583" alt="MIT License"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-5b7583" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/FastAPI-WebSockets-5b7583" alt="FastAPI and WebSockets">
  <img src="https://img.shields.io/badge/React-TypeScript-5b7583" alt="React and TypeScript">
  <img src="https://img.shields.io/badge/SCADA-MQTT%20%7C%20Modbus--TCP-5b7583" alt="SCADA: MQTT and Modbus-TCP">
</p>

![plantpulse demo](docs/demo.gif)

plantpulse is inspired by Ignition and similar SCADA packages, and small enough to read in an
afternoon. It runs a separator, a surge tank, an export pump and a gas compressor, and lets you
break them. Use it to learn how the pieces of a control system fit together, or as a live data
source for MQTT, Modbus or dashboard work when there is no plant at hand.

It is a simulator. Do not connect it to real equipment.

## Features

- **Process simulator.** Mass balance, pump curves, motor heating and valve travel, scanned at
  10 Hz. Three PID loops with bumpless AUTO/MANUAL transfer, transmitter noise, and an emergency
  shutdown that latches until it is reset.
- **Five faults.** Seal leak, pump cavitation, sensor drift, stuck valve and high-pressure surge,
  each with a severity. They develop over time and show up in several tags at once.
- **ISA-18.2 alarms.** HI-HI, HI, LO and LO-LO limits with deadband and on-delay, acknowledgement
  with operator ID and note, timed shelving with a reason, and suppression while the ESD is
  tripped. Every alarm carries the operator response.
- **Historian.** SQLite with deadband compression, trends over 1 m to 24 h, CSV and JSON export,
  and an audit log of every operator action. Recording gaps are drawn as gaps.
- **Operator HMI.** A live P&ID, trends, alarm table, loop faceplates and a fault drawer. It
  follows ISA-101: the plant is grey, and colour means alarm. Priority is also shown by shape and
  number, so it does not depend on colour vision. If the link drops, the screen says so.
- **Protocol bridges.** REST and WebSocket always on, MQTT and Modbus-TCP when you ask for them.

![The HMI during a pressure surge, with one alarm acknowledged](docs/hmi.png)

## Quick Start

You need Python 3.9+ and Node 22.13+.

```bash
git clone https://github.com/IlyaSukhanov04/plantpulse.git
cd plantpulse

pip install -e .
cd frontend && npm install && npm run build && cd ..

python -m plantpulse
```

Open <http://127.0.0.1:8000>. The first start writes 15 minutes of simulated history, so the trends
are not empty. API docs are at <http://127.0.0.1:8000/docs>.

**Try this:** open *Fault injection*, set *High-pressure surge* to 85 % and inject it. Line pressure
climbs through HI and HI-HI, and the pump slows down to its minimum. Acknowledge the alarm with a
note, then clear the fault. At 100 % the station trips instead.

To turn on the bridges:

```bash
pip install -e ".[mqtt]"
python -m plantpulse --mqtt-host localhost --modbus-port 5020
```

For frontend work, run `npm run dev` in `frontend/` next to the backend and open
<http://localhost:5173>.

### Options

| Option | Environment variable | Default | |
| --- | --- | --- | --- |
| `--host`, `--port` | | `127.0.0.1`, `8000` | HTTP address |
| `--db` | `PLANTPULSE_DB_PATH` | `plantpulse.db` | Historian file |
| `--backfill` | `PLANTPULSE_BACKFILL_S` | `900` | Seconds of history for a new database |
| `--seed` | `PLANTPULSE_SEED` | random | Repeatable noise |
| `--mqtt-host`, `--mqtt-port` | `PLANTPULSE_MQTT_HOST`, `_MQTT_PORT` | off, `1883` | MQTT bridge |
| `--modbus-port` | `PLANTPULSE_MODBUS_PORT` | off | Modbus-TCP server |
| | `PLANTPULSE_MODBUS_HOST` | `127.0.0.1` | Modbus bind address |
| | `PLANTPULSE_MQTT_SITE` | `station-01` | Site name in MQTT topics |
| | `PLANTPULSE_MQTT_USERNAME`, `_MQTT_PASSWORD` | | Broker login |
| | `PLANTPULSE_SCAN_HZ`, `_STREAM_HZ` | `10`, `2` | PLC scan and WebSocket rates |
| | `PLANTPULSE_RETENTION_DAYS` | `7` | Age at which history is deleted |

There is no login. Operator IDs are taken on trust and recorded, which is why everything binds to
localhost by default. Put it behind something that authenticates before you expose it.

## Architecture

```mermaid
flowchart LR
  subgraph sim [PLC simulator]
    process[Process model] <--> plc[PLC scan: PID, ESD]
    faults[Faults] --> process
  end
  plc --> tags[(Tag engine)]
  tags --> alarms[Alarm engine]
  tags --> historian[(SQLite historian)]
  alarms --> historian
  tags --> api[REST and WebSocket]
  alarms --> api
  historian --> api
  tags <--> bridges[MQTT, Modbus-TCP]
  api <--> hmi[React HMI]
```

Each scan runs in a fixed order: sensors, ESD interlocks, control loops, process model, then alarms
and the historian. Writes from the HMI, MQTT and Modbus go through the same checks and land in the
same audit log.

| Path | |
| --- | --- |
| `plantpulse/sim` | Process physics, PID, faults and the PLC scan |
| `plantpulse/tags.py` | Tag catalogue and current values |
| `plantpulse/alarms` | Alarm state machine and the default alarm set |
| `plantpulse/historian` | Compression, downsampling and the SQLite store |
| `plantpulse/bridges` | MQTT adapter and Modbus-TCP server |
| `plantpulse/station.py` | Ties the above together and audits operator actions |
| `plantpulse/api` | FastAPI routes and the live stream |
| `frontend/src` | HMI |

### Alarm states

```mermaid
stateDiagram-v2
  NORMAL --> UNACK_ACTIVE: limit crossed for the on-delay
  UNACK_ACTIVE --> ACK_ACTIVE: acknowledge
  UNACK_ACTIVE --> UNACK_CLEARED: back past the deadband
  UNACK_CLEARED --> UNACK_ACTIVE: limit crossed again
  UNACK_CLEARED --> NORMAL: acknowledge
  ACK_ACTIVE --> NORMAL: back past the deadband
```

An alarm that clears before anyone saw it stays on the list until it is acknowledged.

## Protocol & Tag Reference

### Tags

| Tag | Unit | Range | Modbus register | Scale |
| --- | --- | --- | --- | --- |
| `TANK_01_LEVEL` | % | 0–100 | 0 | ×100 |
| `PUMP_A_RPM` | rpm | 0–3600 | 1 | ×1 |
| `PUMP_A_CURRENT` | A | 0–80 | 2 | ×100 |
| `LINE_PRESSURE_KPA` | kPa | 0–1200 | 3 | ×10 |
| `FLOW_RATE_LPM` | L/min | 0–2000 | 4 | ×10 |
| `VALVE_INLET_POS` | % | 0–100 | 5 | ×100 |
| `MOTOR_TEMP_C` | °C | 0–150 | 6 | ×100 |
| `ESD_INTERLOCK` | 1 = tripped | 0–1 | 7 | ×1 |
| `INLET_FLOW_LPM` | L/min | 0–3000 | 8 | ×10 |
| `SEP_PRESSURE_KPA` | kPa | 0–700 | 9 | ×10 |
| `COMP_K1_SPEED` | % | 0–100 | 10 | ×100 |

Writable tags:

| Tag | | Range | Modbus register | Scale |
| --- | --- | --- | --- | --- |
| `TANK_01_LEVEL_SP` | LIC-101 setpoint, % | 15–85 | 100 | ×100 |
| `LINE_PRESSURE_SP` | PIC-201 setpoint, kPa | 300–800 | 101 | ×10 |
| `SEP_PRESSURE_SP` | PIC-301 setpoint, kPa | 250–450 | 102 | ×10 |
| `VALVE_INLET_CMD` | LIC-101 output, % | 0–100 | 103 | ×100 |
| `PUMP_A_RPM_CMD` | PIC-201 output, rpm | 0–3600 | 104 | ×1 |
| `COMP_K1_CMD` | PIC-301 output, % | 0–100 | 105 | ×100 |
| `LIC_101_MODE`, `PIC_201_MODE`, `PIC_301_MODE` | 1 = AUTO, 0 = MANUAL | 0–1 | 106–108 | ×1 |

Outputs can be written only while their loop is in MANUAL.

The ESD trips at a line pressure of 950 kPa, a tank level of 97 % or 5 %, or a motor temperature of
105 °C. It resets only after the cause is gone.

### REST and WebSocket

| | |
| --- | --- |
| `GET /api/tags`, `/api/tags/{tag}` | Values, quality and definitions |
| `POST /api/tags/{tag}/write` | `{"value": 60, "operator": "OP-01"}` |
| `GET /api/loops` | Controller setpoints, outputs and modes |
| `GET /api/esd`, `POST /api/esd/trip`, `/reset` | Emergency shutdown |
| `GET /api/alarms?active=true` | Alarm list |
| `POST /api/alarms/{id}/ack`, `/shelve`, `/unshelve` | Operator actions; `/api/alarms/ack-all` for all |
| `PATCH /api/alarms/{id}/config` | Setpoint, deadband, on-delay, priority, enabled |
| `GET /api/alarms/events` | Alarm journal |
| `GET /api/historian/trend?tag=…&window=15m` | `1m` `5m` `15m` `1h` `8h` `24h`, optional `resolution` |
| `GET /api/historian/export?tag=…&format=csv` | CSV or JSON |
| `GET /api/historian/audit` | Who did what, and when |
| `GET /api/faults`, `POST` and `DELETE /api/faults/{fault}` | `seal_leak` `pump_cavitation` `sensor_drift` `valve_stuck` `pressure_surge` |
| `WS /ws/tags` | All tags twice a second, plus alarms when they change |

```bash
curl -X POST http://127.0.0.1:8000/api/faults/pressure_surge \
  -H "Content-Type: application/json" \
  -d '{"severity": 0.85, "operator": "OP-01"}'
```

### Modbus-TCP

Function codes 03, 06 and 16 on holding registers. Addresses are zero-based, values are unsigned
16-bit: register value = tag value × scale. A rejected write returns a Modbus exception.

### MQTT

| Topic | |
| --- | --- |
| `plantpulse/<site>/status` | `online` or `offline`, retained, with a last will |
| `plantpulse/<site>/tags/<TAG>` | Published on change, retained |
| `plantpulse/<site>/alarms` | Alarm events |
| `plantpulse/<site>/cmd/<TAG>` | Send `{"value": 60, "operator": "OP-01"}` |
| `plantpulse/<site>/cmd/<TAG>/result` | Accepted or rejected, and why |

Retained commands are ignored, so a restart cannot replay an old setpoint change.

## Testing

```bash
pip install -e ".[dev,mqtt]"
python -m pytest
ruff check .

cd frontend
npm test
```

Backend tests drive the plant on a simulated clock, so minutes of process time run in moments.

The animation at the top is drawn by `scripts/render_demo.py` from a run of the actual simulator and
alarm engine. The still below the feature list is a screenshot of the HMI.

## License

[MIT](LICENSE)
