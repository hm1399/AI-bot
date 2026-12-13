# AI Desk Helper

[![CI](https://github.com/hm1399/AI-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/hm1399/AI-bot/actions/workflows/ci.yml)

AI-Bot is a hardware-plus-software desktop assistant built around an **ESP32-S3 device**, a **Python `aiohttp` backend**, and a **Flutter desktop control app**.

Active runtime paths in this repository:

- `firmware/arduino/demo/` — ESP32-S3 robot firmware (USB CDC pairing, NVS config store, capacitive touch & gesture input, ST7789 face display, MAX98357A PCM playback)
- `server/` — Python `aiohttp` runtime, `app-v1` REST + WebSocket APIs, voice pipeline, planning/reminder engine, computer-control approval service, and agent loop
- `app/` — Flutter desktop operator workspace

## What Is Implemented

### Flutter App (`app/`)

Multi-page desktop operator workspace backed by the `app-v1` HTTP and WebSocket contract:

- **Connect**: backend connection form, HTTPS/WSS toggle, and desktop USB CDC serial pairing flow for the ESP32-S3 robot
- **Home**: runtime overview, quick actions, device status, queue state, todo/calendar summaries, and capability snapshots
- **Chat**: session-based chat, scene/persona switching, voice trigger entry points, and session management
- **Agenda**: month calendar plus day schedule for agenda-facing events and reminder slots
- **Tasks**: planning workbench for tasks, events, reminders, conflicts, and timeline editing
- **Control**: device controls, reminder and notification panels, physical interaction history, and human-in-the-loop computer-action approvals
- **Settings**: theme mode, LLM settings, voice/device options, runtime flags, and scene/persona settings
- **Demo mode**: standalone offline preview backed by `DemoServiceBundle`

### Python Backend (`server/`)

Async `aiohttp` backend providing:

- `app-v1` REST APIs for bootstrap, settings, sessions, chat messages, tasks, events, reminders, planning, runtime state, computer control, device pairing, and capabilities
- WebSocket event streaming at `/ws/app/v1/events` with `last_event_id` incremental replay
- Device WebSocket channel at `/ws/device` with priority-reserved bus queues and lane-isolated outbound routing (`device_voice`, `desktop_voice`, `app_realtime`, `external_channels`)
- Embedded desktop microphone capture (`DesktopVoiceService`) alongside device binary PCM uplink support
- Nanobot-derived agent runtime backed by LiteLLM-compatible providers
- Dual JSON/JSONL + SQLite WAL workspace persistence under `server/workspace/`
- Allowlisted, risk-tiered host computer control with human-in-the-loop confirmation
- Optional weather, web search, MCP server wiring, cron scheduler, and WhatsApp bridge

### Firmware & Hardware (`firmware/`, `原理图设计/`, `硬件设计文件/`, `images/`)

- `firmware/arduino/demo/`: active ESP32-S3 firmware with NVS transactional rollback (`device_config_store`), 5-second physical press authorization for USB CDC serial pairing (`serial_pairing`), dynamic-baseline capacitive touch debouncing/barge-in, and local avatar rendering (`face_display`)
- `firmware/arduino/diagnostics/`: hardware bring-up and diagnostic sketches
- Hardware design artifacts and visual records:
  - `原理图设计/` — module-by-module schematic guides
  - `硬件设计文件/` — EasyEDA Pro (`.epro2`) project and PCB files
  - `元件资料区/` — component datasheets
  - `images/` — schematic diagrams (`原理图v1.0/`, `原理图v2.0/`), PCB routing layouts (`布线v1.0/`, `布线v2.0/`), and board soldering photos (`焊板/`)

## System Architecture

```text
ESP32-S3 device (firmware/arduino/demo/)
  ├── USB CDC JSON pairing (5s physical touch auth -> NVS)
  ├── Touch PTT / gestures + telemetry -> /ws/device
  └── Receives 16kHz PCM audio + face/subtitle events <- /ws/device

Python backend (server/)
  ├── Voice path: ESP32 touch trigger -> host DesktopVoiceService mic capture
  │   (also supports direct device PCM audio uplink) -> SenseVoice ASR -> Edge-TTS PCM
  ├── Agent loop (LiteLLM + planning + risk-tiered computer_control)
  └── Priority-reserved MessageBus + 4-lane UnifiedOutboundRouter

Flutter app (app/)
  └── HTTP (/api/app/v1/*) + WebSocket (/ws/app/v1/events) control & approval UI
```

## Tech Stack

- **App**: Flutter, Hook Riverpod, GoRouter, `http`, `web_socket_channel`, `flutter_libserialport`
- **Backend**: Python 3, `aiohttp`, LiteLLM, FunASR / SenseVoice, `edge-tts`, `miniaudio`, SQLite WAL
- **Firmware**: ESP32-S3 (Arduino), `TFT_eSPI`, `WebSocketsClient`, `ArduinoJson`, `ESP_I2S`
- **Optional Bridge**: Node.js 20+, TypeScript, Baileys WhatsApp bridge (`server/bridge/`)

## Repository Layout

| Path | Purpose |
| --- | --- |
| `app/` | Flutter desktop app for monitoring, pairing, planning, and control |
| `server/` | Python `aiohttp` backend, agent runtime, voice pipeline, and APIs |
| `firmware/` | ESP32-S3 demo firmware and hardware bring-up diagnostics |
| `manager.sh` | macOS local dev, service management, and build script |
| `原理图设计/`, `硬件设计文件/`, `元件资料区/`, `images/` | Hardware schematics, EasyEDA PCB files, datasheets, and PCB/board images |
| `CHANGELOG.md` | Project engineering log |

## Security & Runtime Defaults

`server/config.yaml` ships with safe local defaults:

- `server.host: 127.0.0.1`, `server.port: 8765` (change to `0.0.0.0` only when connecting an ESP32 over LAN, and set both `APP_AUTH_TOKEN` and `DEVICE_AUTH_TOKEN` in `server/.env`)
- `server.cors_allowed_origins: []` (allows loopback origins only by default; external browser origins are rejected unless explicitly allowlisted)
- `tools.restrict_to_workspace: true` and `tools.exec.enabled: false` (keeps host automation inside the allowlisted `computer_control` approval boundary)
- Copy `server/.env.example` to `server/.env` to supply secrets (`OPENROUTER_API_KEY`, `APP_AUTH_TOKEN`, `DEVICE_AUTH_TOKEN`, `OPENWEATHERMAP_API_KEY`, `BRAVE_API_KEY`)

## Quick Start

### macOS Manager Flow (Recommended on macOS)

```bash
cp server/.env.example server/.env
./manager.sh doctor
./manager.sh update
./manager.sh dev
```

Useful commands: `./manager.sh app-dev`, `./manager.sh server-dev`, `./manager.sh backend-restart`, `./manager.sh logs server`, `./manager.sh stop`, `./manager.sh build-macos`.

### Manual Backend Startup

```bash
cp server/.env.example server/.env
cd server
python3 -m venv .venv
. .venv/bin/activate
# Full installation (with local SenseVoice ASR & desktop mic)
pip install -r requirements.txt

# Or lightweight core-only install (tests / text-only mode with asr.enabled=false)
pip install -r requirements-core.txt

python main.py
```

Key endpoints:

- Health: `http://127.0.0.1:8765/api/health`
- App bootstrap: `http://127.0.0.1:8765/api/app/v1/bootstrap`
- App events WebSocket: `ws://127.0.0.1:8765/ws/app/v1/events`
- Device WebSocket: `ws://127.0.0.1:8765/ws/device`

### Manual Flutter App Startup

```bash
cd app
flutter pub get
flutter run -d macos   # or -d windows / -d linux
```

## Testing

```bash
# Backend unit tests
cd server
.venv/bin/python -m unittest discover tests

# Flutter tests
cd app
flutter test
```

## License

MIT — see [LICENSE](LICENSE).
