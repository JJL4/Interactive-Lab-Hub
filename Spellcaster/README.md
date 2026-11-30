# Spellcaster 🪄

**Interactive Lab Hub — Final Project**  
**Team:** Jerry Lee and Yuqi Wang

Spellcaster is a Raspberry Pi–based gesture-controlled device. An **LSM6DS3TR-C 6-DoF IMU** captures three-axis acceleration and gyroscope data; a **Random Forest classifier** interprets two-second gesture recordings. A sender transmits commands over UDP to a second Raspberry Pi running the device receiver, which controls an LED, a servo, and looping audio.

## Gestures and actions

| Gesture (ML label) | Action |
| --- | --- |
| `lumos` | LED ON |
| `nox` | LED OFF |
| `alohomora` | Activate servo; move to 90°, hold briefly, return to 0° |
| `right` | Start looping audio |
| `left` | Stop audio |
| `idle` | Do nothing |

The ML sender currently uses a **40% minimum model score** with no extra runner-up margin. This is a permissive demo threshold, **not** a measure of real-world classification accuracy. Test with low-power devices only and validate gestures with real users before demonstrating unattended control.

## Hardware

- Raspberry Pi 5 for the wand/sender
- Adafruit **LSM6DS3TR-C**, attached through the Mini PiTFT STEMMA QT / Qwiic I2C connection, detected at **`0x6A`**
- Adafruit Mini PiTFT display (available in the build; not required for the scripts below)
- Receiver Raspberry Pi on the same reachable network, with any desired LED, positional servo, and speaker
- Properly powered servo with a **common ground** to the Pi; do not connect a motor directly to a GPIO power pin

The two-Pi application currently uses **UDP port `47635`** and a matching sender/receiver command protocol. This is *not yet MQTT*, even though MQTT was included in the original proposal.

## Project files

```text
Interactive-Lab-Hub/
└── Spellcaster/
    ├── README.md
    ├── requirements.txt
    ├── test.py
    ├── record_gestures.py
    ├── train_gestures.py
    ├── predict_live.py
    ├── imu_sender.py
    ├── led_receiver.py
    ├── gesture_data.csv
    ├── spellcaster_model.joblib
    ├── spellcaster_model_before_right_left.joblib  # backup, if present
    └── .venv/  # local only; Git ignored
```

## 1. Set up a new Python environment (wand Pi)

Run on the Raspberry Pi that reads the IMU:

```bash
cd ~/Interactive-Lab-Hub/Spellcaster
sudo apt update
sudo apt install -y python3-venv python3-pip i2c-tools
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

**Important:** The environment is `Spellcaster/.venv`, not the previous `Interactive-Lab-Hub/.venv`. Keep the old environment as a backup until this one is confirmed working.

If Blinka offers to install Raspberry Pi 5 platform dependencies when imported, allow it; it may need `gpiod`, Raspberry Pi PWM, and Pi 5 NeoPixel support.

Every time you open a new terminal for the wand:

```bash
cd ~/Interactive-Lab-Hub/Spellcaster
source .venv/bin/activate
```

Verify the I2C sensor:

```bash
sudo i2cdetect -y 1
python - <<'PY'
import board
from adafruit_lsm6ds.lsm6ds3trc import LSM6DS3TRC
sensor = LSM6DS3TRC(board.I2C(), address=0x6A)
print('Acceleration:', sensor.acceleration)
print('Gyroscope:', sensor.gyro)
PY
```

Look for address `6a` in `i2cdetect`; expect six numerical readings in the Python output.

## 2. Record gesture training data

```bash
cd ~/Interactive-Lab-Hub/Spellcaster
source .venv/bin/activate
python record_gestures.py
```

Choose the gesture using the menu: **1 Lumos, 2 Nox, 3 Alohomora, 4 Idle, 5 Right, 6 Left**. Each attempt records two seconds of six-axis IMU measurements and **appends to the existing `gesture_data.csv`**. Keep the sensor fixed to the same handle and start each cast from a consistent orientation. For new Right and Left gestures, aim for **20–30 trials each**, plus varied Idle examples. The training script requires at least **five complete trials of every class**.

## 3. Train the gesture classifier

```bash
python train_gestures.py
```

The trainer uses an 80-feature representation per two-second gesture trial and a 350-tree Random Forest. It reports five-fold, trial-level cross-validation and saves `spellcaster_model.joblib`. On the first retraining with the expanded classes, the previous model is backed up as `spellcaster_model_before_right_left.joblib` if no such backup exists.

The reported evaluation score is **not** an independent user-testing or across-session accuracy estimate. A model trained in a new environment may be more compatible with the installed scikit-learn version than an old saved joblib model.

## 4. Test local predictions

```bash
python predict_live.py
```

This records one gesture at a time and prints class scores; it **does not control physical devices**. The live predictor's warning threshold may differ from the sender's actual **40% acceptance threshold**; follow the sender settings for actuation.

## 5. Set up the receiving Pi

Copy `led_receiver.py` into `~/Interactive-Lab-Hub/Spellcaster/` on the *receiving* Raspberry Pi. On that Pi:

```bash
cd ~/Interactive-Lab-Hub/Spellcaster
sudo apt update
sudo apt install -y ffmpeg python3-gpiozero python3-lgpio
```

Start the receiver using your actual audio file path and servo signal GPIO. The example below assumes an LED on BCM GPIO17 and a positional servo signal on BCM GPIO18:

```bash
python3 led_receiver.py --audio /home/pi/Music/audio.mp3 --servo-gpio 18
```

If that receiving Pi has **no LED**, add `--no-led`:

```bash
python3 led_receiver.py --no-led --audio /home/pi/Music/audio.mp3 --servo-gpio 18
```

Omit `--servo-gpio` only if no servo is connected; Alohomora will then **not** be acknowledged. Omit `--audio` only if no audio feature is needed; Right/Left will then **not** be acknowledged. Ensure the audio output device is configured (USB, HDMI, or Bluetooth on Raspberry Pi 5). `ffmpeg` supplies `ffplay`, which the receiver uses for looping audio.

Only **one** process can listen on UDP port `47635` at a time. To test protocol handling without motors, LEDs, or audio:

```bash
python3 led_receiver.py --dry-run --no-led
```

## 6. Test the network from the wand Pi

On the sender, use the **current** IP address of the receiving Pi (earlier it was `10.56.130.19`; this may change):

```bash
python imu_sender.py --receiver 10.56.130.19 --test up
python imu_sender.py --receiver 10.56.130.19 --test down
python imu_sender.py --receiver 10.56.130.19 --test alohomora
python imu_sender.py --receiver 10.56.130.19 --test right
python imu_sender.py --receiver 10.56.130.19 --test left
```

With the receiver running and each feature configured, each command should show `ACKNOWLEDGED`. If not, verify the receiving Pi's IP with `hostname -I` and check the receiver listener with `sudo ss -lunp | grep 47635` on that Pi. Campus Wi-Fi may restrict peer-to-peer device communication.

## 7. Cast real spells

The original, one-at-a-time ML mode (press Enter to record):

```bash
python imu_sender.py --receiver 10.56.130.19 --mode ml --min-confidence 0.40
```

Hands-free ML mode (motion starts a two-second recording; Random Forest chooses the class):

```bash
python imu_sender.py --receiver 10.56.130.19 --mode auto --min-confidence 0.40 --debug
```

`--mode flick` still exists, but uses the separate old rule-based vertical detector. It does **not** recognize Right/Left from the trained model. Stop the sender with `Ctrl+C`.

## Troubleshooting

- **`ModuleNotFoundError: board`** — activate `Spellcaster/.venv` and install `requirements.txt`.
- **IMU not found** — check the Qwiic cable, I2C enablement, `sudo i2cdetect -y 1`, sensor identity, and expected `0x6A` address.
- **Old joblib fails to load** — use your trusted recorded CSV to retrain under the new environment with `python train_gestures.py`.
- **Low classification scores** — collect additional labeled trials using the same gesture timing/orientation; don't judge reliability from training accuracy alone.
- **`No receiver ACK`** — ensure the current receiver is running on the correct IP/port; verify that `--audio` and `--servo-gpio` are configured for the commands you expect to acknowledge.
- **No sound despite ACK** — check the receiver Pi's speaker route, audio file existence, and `ffplay` installation.
- **Git pushing rejected (`fetch first`)** — reconcile newer remote commits before pushing; do **not** force-push a shared class repository.

## Git / sharing

Add an ignore rule in the **repository root** `.gitignore`:

```gitignore
Spellcaster/.venv/
**/__pycache__/
*.pyc
```

Then from the repository root, after resolving any pending Git merge/rebase issues:

```bash
cd ~/Interactive-Lab-Hub
git status
git add Spellcaster/README.md Spellcaster/requirements.txt .gitignore
git commit -m "Document Spellcaster setup and dependencies"
git push origin Fall2026
```

Do not upload local environments, passwords, private keys, or cloud credentials. Inspect `git status` before staging additional changes.

## Demo and documentation

For the course deliverables, record progress photos/video, team contributions, a diagram of the full sensor → classifier → UDP → actuator pipeline, at least one user-testing session, identified failure cases, and changes made after testing. Keep a reproducible record of the hardware pinout, software environment, and audio test configuration.
