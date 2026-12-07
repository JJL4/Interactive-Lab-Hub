# Spellcaster: The Cursed Grimoire 🪄

**Cornell Tech — Interactive Lab Hub, Fall 2026 final project**  
**Team:** Jerry Lee and Yuqi Wang

Spellcaster is a physical, gesture-controlled arcade game built around a 3D-printed wand, an Adafruit LSM6DS3TR-C six-axis IMU, a Raspberry Pi 5, and a Mini PiTFT. A trained **six-class Random Forest** recognizes wand motions from two-second sensor windows. The game challenges players with surprise spells, timed retries, five-point combos, and five special curses. With a second Raspberry Pi running `led_receiver.py`, correct spells also control a Qwiic Button LED, a Pi Servo HAT, and looping audio. A **receiver-free mode** allows full physical-wand gameplay on the terminal and TFT without network hardware.

This README describes the **current integrated Arcade + Combo + Five Curses build**. You do **not** need to re-run historical installer scripts after the game is installed. Check `python imu_sender.py --help` if your local build has diverged.

## Quick start — play the game

On the **wand Pi**:

```bash
cd ~/Interactive-Lab-Hub/Spellcaster
source .venv/bin/activate

# REAL game with the receiver Pi running (replace the IP)
python imu_sender.py --receiver RECEIVER_IP --mode game
```

Or play with the actual IMU, TFT, and scoring, **without the receiver**:

```bash
python imu_sender.py --mode game --no-receiver
```

Keyboard-only test (no IMU or receiver):

```bash
python spellcaster_game.py --demo
```

`Ctrl+C` ends the real game; `q` ends keyboard demo mode. The Mini PiTFT screen handoff automatically stops `piscreen.service` while the game owns the screen, then attempts to restore it on normal exit. If necessary, restore manually with `sudo systemctl start piscreen.service`.

## Spellbook

| Game name | Model class | Cast | Effect on receiver |
| --- | --- | --- | --- |
| **Lumos** | `lumos` | Swing wand **up** | LED on |
| **Nox** | `nox` | Swing wand **down** | LED off |
| **Alohomora** | `alohomora` | Draw a **small circle** | Toggle servo sweep |
| **Sonorus** | `right` | Swing wand **right** | Loop music |
| **Silencio** | `left` | Swing wand **left** | Stop music |
| **Immobulus** | `idle` | **Hold still** | No device command |

The model's original labels are intentionally retained. The game uses display names for the left/right/idle classes; it does **not** require new model classes for those names. Keep movements compact to avoid tugging the EZ/Qwiic connection in the printed wand.

## Gameplay

- **Ordinary spells:** Surprise prompt appears at **CAST NOW**, following a 3.5-second preparation period. Each round has an initial 10-second countdown. The player can readjust during a short recovery window between missed casts. Award **1.00 / 0.75 / 0.50 / 0.25 / 0.00** points depending on how many unsuccessful casts preceded success. An unclear cast counts as a miss. Immobulus is a stillness challenge.
- **Arcane combos:** Random, cable-safe sequences with their **full pattern visible** and a highlighted current step. Each step requires recognition; the IMU gets a short untimed chance to re-arm before the next step timer begins. Score **+5** only for a flawless complete combo; a failed link breaks the bonus. Combo length scales with earned points: **2 actions at 0–5 points, 3 at >5–10, 4 at >10–15**, etc., capped at six. Alohomora can appear in the combo pool, at most once per sequence.
- **Cursed Grimoire:** Five special, one-shot challenges award **+3** on flawless completion and **0** on failure. They are mutually exclusive with combos for a given round:
  - **Mirror Hex:** Cast the opposite of the displayed directional spell.
  - **Obliviate:** Memorize three displayed motions, then repeat them after the preview disappears.
  - **Immobulus Maxima:** Hold still for three seconds, then cast the instructed spell.
  - **Forbidden Spell:** If the presented spell is forbidden, stay still instead.
  - **Siren's Curse:** Sonorus → Immobulus → Silencio; with the receiver, this starts and then stops the music.

After at least three ordinary rounds, the default eligible-round probabilities are **24% combo**, **14% curse**, and **62% ordinary**. Special events reset the ordinary-round counter. All rounds repeat until the player quits. There is **no leaderboard or player account system**.

## Useful game options

```bash
# Real wand, no receiver (terminal + TFT)
python imu_sender.py --mode game --no-receiver

# Full physical demonstration — receiver must be running
python imu_sender.py --receiver RECEIVER_IP --mode game

# Terminal only if the TFT is unavailable
python imu_sender.py --mode game --no-receiver --no-display

# Force combo testing (no receiver)
python imu_sender.py --mode game --no-receiver --combo-after 0 --combo-chance 1

# Force a Mirror Hex (no receiver)
python imu_sender.py --mode game --no-receiver --combo-after 0 --combo-chance 0 --curse-chance 1 --curse-kind mirror

# Other --curse-kind values: obliviate, stasis, forbidden, siren
# Disable special events for basic gameplay
python imu_sender.py --mode game --no-receiver --combo-chance 0 --curse-chance 0

# Longer optional gap between combo steps
python imu_sender.py --mode game --no-receiver --combo-gap 1.6
```

The `--no-receiver` mode still uses the **real trained classifier** but does not open a UDP connection. Its displayed device effects are simulated, **not proof of hardware activation**. The keyboard `--demo` mode is different: it simulates gesture input and does not need the wand.

## Hardware and architecture

**Wand Pi (sender):** Raspberry Pi 5, 3D-printed wand housing, LSM6DS3TR-C IMU on I2C (normally `0x6A`), and a 240×135 Adafruit Mini PiTFT (ST7789) on SPI. The working Lab 2 TFT configuration uses **GPIO5 / `board.D5` for CS**, **GPIO25 for DC**, and **GPIO22 for backlight**—not `board.CE0`.

**Receiver Pi:** Qwiic Button/LED at address `0x6F`, Pi Servo HAT at `0x40` (default servo channel 0), and a compatible speaker/audio device. `led_receiver.py` uses **ALSA `aplay` for WAV audio**, not `ffplay`, and the servo is driven through the **Pi Servo HAT**, not a direct GPIO servo pin. The receiver responds to UDP **port 47635** using the existing WAND2 / ACK2 protocol. Both Pis must be on a network that permits device-to-device UDP traffic.

The servo should have suitable external power and common ground. Make gentle, small movements to protect the wand's cables. The current project is UDP-based, **not MQTT**.

## Install: wand Raspberry Pi

If `.venv` already works, keep it; there is no reason to rebuild it just to update documentation.

```bash
cd ~/Interactive-Lab-Hub/Spellcaster
sudo apt update
sudo apt install -y python3-venv python3-pip i2c-tools
python3 -m venv --system-site-packages .venv   # Only if not already created
source .venv/bin/activate
python -m pip install -r requirements.txt
```

For the Mini PiTFT, enable SPI under `sudo raspi-config` → Interface Options → SPI, and leave the previously configured `piscreen.service` handoff enabled. `piscreen_handoff.py` uses `sudo -n systemctl stop/start piscreen.service`; it needs appropriate service permissions on the wand Pi. If your game already pauses and restores the Lab 2 screen, do not change that configuration.

Quick IMU check:

```bash
python test.py                   # Streams accelerometer/gyro; Ctrl+C to exit
sudo i2cdetect -y 1             # Usually shows 6a
```

Quick code sanity check:

```bash
python -m py_compile imu_sender.py spellcaster_game.py piscreen_handoff.py
python imu_sender.py --help
```

## Record, train, and test the ML model

The wand dataset is **`gesture_data.csv`**, with one complete two-second trial per label/trial ID. The classifier uses **80 statistical features** and a **350-tree Random Forest**; its typical game confidence threshold is 40%.

```bash
cd ~/Interactive-Lab-Hub/Spellcaster
source .venv/bin/activate
python record_gestures.py   # Append labeled trials for all six model classes
python train_gestures.py    # Rebuild spellcaster_model.joblib; prints confusion matrix
python predict_live.py     # Manually test recognition, without actuating devices
```

When you attach a new printed handle or change IMU orientation, collect more **real-wand** trials, retrain, and restart the game to load the new model. The training data and active `.joblib` model are project assets: **do not remove them during repository cleanup**. A historical `spellcaster_model_before_right_left.joblib` can be kept as a *local ignored backup*.

## Install and run: receiver Raspberry Pi

Copy `led_receiver.py`, `music.wav`, and optionally `requirements-receiver.txt` to the receiver Pi. Use its own Python environment (not the wand Pi's virtual environment).

```bash
sudo apt update
sudo apt install -y python3-venv python3-pip i2c-tools alsa-utils
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install -r requirements-receiver.txt

# List ALSA playback devices to identify your USB speaker
aplay -L

# Start using the current audio-device setting, or override it as needed
python led_receiver.py --audio music.wav
# Example override for a particular ALSA device:
# python led_receiver.py --audio music.wav --audio-device 'plughw:CARD=UACDemoV10,DEV=0'
```

The receiver script assumes the Qwiic Button and Pi Servo HAT are attached. Its actual CLI options include `--audio`, `--audio-device`, `--audio-player`, and `--servo-channel`; **it does not use** the earlier prototype's `--servo-gpio` / `--no-led` options. Run `python led_receiver.py --help` to confirm your version. Run only one receiver process on UDP port 47635.

Device-command tests from the wand Pi (replace receiver IP):

```bash
python imu_sender.py --receiver RECEIVER_IP --test up
python imu_sender.py --receiver RECEIVER_IP --test down
python imu_sender.py --receiver RECEIVER_IP --test alohomora
python imu_sender.py --receiver RECEIVER_IP --test right
python imu_sender.py --receiver RECEIVER_IP --test left
```

The sender uses UDP acknowledgments to check network/device command acceptance. Game points are based on locally recognized gestures, **not necessarily successful physical receiver ACKs**. Check the receiver logs and hardware as part of the demonstration.

## Troubleshooting

- **Terminal works, TFT freezes or shows the old Pi stats:** confirm GPIO5 chip select and stop conflicting screen services; the integrated game should temporarily pause and restore `piscreen.service` automatically.
- **TFT header says `ARCADEOCAL`:** local-mode header text overlaps; use the latest compact header fix, rather than replacing your game with an older installer version.
- **No receiver ACK:** confirm receiver IP with `hostname -I`, check `sudo ss -lunp | grep 47635` on the receiver, and verify compatible sender/receiver versions.
- **No sound:** verify `music.wav`, `alsa-utils`, `aplay -L`, and selected ALSA output. The receiver expects a WAV.
- **Gesture misclassified:** repeat `python predict_live.py`, add labeled trials, retrain and restart game. A 40% model confidence threshold is not 40% accuracy.
- **Screen service isn't restored:** `sudo systemctl start piscreen.service` on the wand Pi.
- **Git push says `fetch first`:** `git fetch origin Fall2026`, inspect incoming commits, then `git pull --rebase origin Fall2026`; resolve conflicts before pushing. Never force-push to fix this blindly.

## Project layout and repository hygiene

```text
Interactive-Lab-Hub/
  Spellcaster/
    README.md
    requirements.txt
    requirements-receiver.txt
    .gitignore
    imu_sender.py
    spellcaster_game.py
    piscreen_handoff.py
    led_receiver.py
    record_gestures.py
    train_gestures.py
    predict_live.py
    test.py
    gesture_data.csv
    spellcaster_model.joblib
    music.wav
    .venv/                 # local only; not tracked
    .local_archive/        # prior installers, tests, ZIPs; local only
```

Old installation ZIPs, versioned `spellcaster_game_*` copies, patch directories, and one-off READMEs are not runtime dependencies once the integrated game is working. Archive them locally and exclude them from Git. Keep local version-control backups in `.local_archive` or another ignored directory. Do **not** upload access tokens, virtual environments, or personal secrets.

## Demo / course documentation

Show the six gestures, two-second ML recognition, physical receiver effects, a random combo or curse, and a receiver-free demonstration. Record the sensor-to-model-to-UDP-to-actuator architecture, physical build photos, meaningful user testing, confusion/failure cases, and contributions from both teammates. This README describes the implementation; it is not a claim that hardware reliability has been independently validated.
