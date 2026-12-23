# Pi setup from scratch — smart speaker (rpi-mic)

This document is a complete, reproducible build for a **fresh 64-bit
Raspberry Pi OS (trixie, Lite)**. The target hardware is the Raspberry Pi 3
Model B + ReSpeaker 2-Mic HAT (KS0314). Everything below is the *validated
minimal path*. No seeed-voicecard repo, no dkms, and no patches are needed.

(How this was learned is recorded in `docs/migration-64bit-checklist.md`. The
seeed overlay's old-style phandles break on 2026 firmware. The kernel-bundled
`wm8960-soundcard` overlay works without modification.)

## 1. Flash [manual]

- **Raspberry Pi OS Lite (64-bit)** is flashed with Raspberry Pi Imager.
- The Imager settings (gear icon) are configured:
  - hostname: `rpi-mic`
  - user: `<user>` + password
  - SSH is enabled with public-key auth (`~/.ssh/<pi-key>.pub` is added)
  - Wi-Fi credentials are added if Wi-Fi is used

## 2. First login, sudo, apt [ssh from the Mac]

```bash
ssh-keygen -R pi-speaker.local   # only if this IP was used before (host key changes)
ssh -t <user>@pi-speaker.local 'echo "<user> ALL=(ALL) NOPASSWD: ALL" | \
    sudo tee /etc/sudoers.d/010-<user>-nopasswd > /dev/null && \
    sudo chmod 440 /etc/sudoers.d/010-<user>-nopasswd'
```

(The Mac's `~/.ssh/config` should have the `pi-speaker` Host alias. Its exact
shape is found in the repo history.)

```bash
ssh pi-speaker
sudo apt update && sudo apt install -y gcc python3-dev libffi-dev pkg-config \
    libportaudio2 ffmpeg git
curl -LsSf https://astral.sh/uv/install.sh | sh     # uv, managed Python 3.11
```

## 3. Device tree overlay + SPI [the critical step]

The following is appended to `/boot/firmware/config.txt`:

```
dtoverlay=wm8960-soundcard
dtparam=spi=on
```

The Pi is then rebooted. The following commands verify the result:

```bash
ls /dev/spidev0.1        # LEDs (APA102) — must exist
arecord -l               # card 1: wm8960soundcard — must be listed
aplay -l | grep wm8960   # playback device on the same card
sudo dmesg | grep -c "No MCLK"   # must be 0 after a capture test
arecord -D plughw:1,0 -f S16_LE -r 16000 -c 2 -d 2 /tmp/cap.wav && \
    aplay -D plughw:1,0 /tmp/cap.wav    # loopback must work
```

The seeed-voicecard service/overlay is NOT installed (respeaker/seeed-voicecard
or the Keyestudio zip). Its runtime overlay application and old-style DTBO
phandles break the wm8960 clocks on 2026 firmware ("No MCLK configured").

## 4. Mixer (wm8960 via the generic overlay)

```bash
amixer -c 1 cset name="Capture Switch" on,on
amixer -c 1 cset name="Capture Volume" 39,39
amixer -c 1 cset name="ADC PCM Capture Volume" 195,195
amixer -c 1 cset name="Headphone Playback Volume" 127,127
# CRITICAL: the input-boost→ADC gate. Both default to OFF on a fresh card,
# and WITHOUT them the mics record digital silence (VAD/wake word hear
# nothing). Name-based cset can silently fail for these — use numids:
for n in "Left Input Mixer Boost Switch" "Right Input Mixer Boost Switch" \
         "Left Output Mixer PCM Playback Switch" "Right Output Mixer PCM Playback Switch"; do
  nid=$(amixer -c 1 contents | grep "name=.$n." | sed "s/numid=\([0-9]*\),.*/\1/")
  amixer -c 1 cset numid=$nid on
done
amixer -c 1 cset name="Left Input Boost Mixer LINPUT1 Volume" 3
amixer -c 1 cset name="Right Input Boost Mixer RINPUT1 Volume" 3
sudo rm -f /var/lib/alsa/asound.state && sudo alsactl store   # persist across reboots
```

Levels are verified by speaking 6 s at the HAT. The expected levels with
speech are: peak >10000, rms ~2800. If peak ~300 and rms ~25, the input gate
is still closed:

```bash
arecord -D plughw:1,0 -f S16_LE -r 16000 -c 2 -d 3 /tmp/level.wav
```

**Mic input routing:** the generic overlay routes LINPUT1/RINPUT1 as "Mic
Jack". If capture is digital silence (rms < ~100 with the fan on), the boost
mixer paths on the codec inputs are enabled. Details are in the
Troubleshooting section.

## 5. Deploy the project

```bash
sudo mkdir -p /opt/voice-assistant && sudo chown <user>:<user> /opt/voice-assistant
git clone https://github.com/velix/smart-speaker.git /opt/voice-assistant
cd /opt/voice-assistant
# secrets (NOT in the repo): create config.local.yaml with openwebui
# base_url + api_key, or use OPENWEBUI_BASE_URL/OPENWEBUI_API_KEY env vars
./scripts/setup-pi-tts.sh       # piper aarch64 + en_US-lessac-low voice → /opt/piper
uv sync                          # openwakeword auto-included on aarch64 linux
uv run python -m voice_assistant.leds test    # 3 LEDs cycle colors
```

## 6. systemd

```bash
sudo cp /opt/voice-assistant/voice-assistant.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now voice-assistant
sleep 15 && systemctl is-active voice-assistant
sudo journalctl -u voice-assistant -f      # expect: wake word active, GPIO17
                                           # button active, assistant up, health
curl -s http://127.0.0.1:8310/health       # {"status": "ok", ...}
```

Updates are made from the Mac. A push to GitHub is made, then
`./scripts/pi-update.sh` is run on the Pi (it pulls, runs uv sync, and
restarts the service).

## 7. Monitors

An uptime-kuma HTTP(s) monitor is set to `http://pi-speaker.local:8310/health`
(200 = capture+playback streams active, 503 = degraded).

## Troubleshooting (all hit during the 2026-10-26 migration)

- **"No MCLK configured" / capture EINVAL**: the cause is a wrong overlay
  (seeed's) or the seeed-voicecard.service, which re-applies overlays at
  runtime. The fix is to use `dtoverlay=wm8960-soundcard`. That service is
  disabled.
- **LEDs dead (`/dev/spidev0.1` missing)**: SPI is disabled.
  `dtparam=spi=on` is added.
- **gpiozero "Failed to add edge detection"**: RPi.GPIO is broken on
  64-bit/new kernels. The project depends on `lgpio` (>=0.2.2), which gpiozero
  prefers automatically.
- **openwakeword tflite crash on aarch64**: `inference_framework="onnx"` is
  used (already in wake_word.py).
- **plain `uv sync` drops openwakeword**: It is a default dep only via the
  `linux + aarch64` marker. That marker must not be removed.
- **pkill/pgrep over SSH**: details are in AGENTS.md. Patterns match the SSH
  session's own command line. systemctl or exact-name matches are used.
