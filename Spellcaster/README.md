# Spellcaster: The Cursed Grimoire 🪄

**Interactive Lab Hub — Fall 2026 Final Project**  
**Team:** Jerry Lee and Yuqi Wang  
**Source code:** [Spellcaster on GitHub](https://github.com/JJL4/Interactive-Lab-Hub/tree/Fall2026/Spellcaster)  
**Project requirements:** [Course final-project instructions](https://github.com/IRL-CT/Interactive-Lab-Hub/blob/Fall2026/FinalProject.md)

<img width="4032" height="2268" alt="20261213_104557" src="https://github.com/user-attachments/assets/faaf02b4-fdba-4a56-90a2-76fc725395de" />
*Our completed treasure-chest receiver. We use the LED, servo, and music to make the gesture-controlled game feel more physical.*

## 1. Introduction — What is Spellcaster?

Spellcaster is a gesture-controlled arcade game where players use a physical wand instead of a keyboard or controller. A small motion sensor inside our 3D-printed wand measures acceleration and rotation, and a machine-learning classifier determines which spell the player attempted. The game displays a challenge on a Raspberry Pi Mini PiTFT and in the terminal. Players have a limited time to perform a gesture, earn points for successful casts, and encounter surprise combos and special cursed rounds.

We also built a separate treasure-chest receiver that reacts to recognized spells: the light turns on or off, a servo moves, and music can start or stop. The two Raspberry Pis communicate over UDP. The game can also run **without the receiver**, allowing us to demonstrate the real sensor, trained model, and Arcade interface when the receiver or network is unavailable.

**What we wanted users to experience:**
We wanted to create an experience where players could feel like they were actually casting spells rather than simply pressing buttons on a controller. By using a physical wand, we hoped to make the game more immersive and engaging, since players would have to learn different movements, react to challenges, and see their actions affect real-world objects through lights, sound, and movement.

## 2. Original concept and project plan

### Our starting idea

Our initial concept was a handheld wand that could translate distinct gestures into commands for nearby electronic devices. The plan was to collect motion data, recognize a small set of gestures, and transmit the results to another Raspberry Pi controlling lights, motion, or sound. We later realized the same system could support a more engaging user experience, so we expanded it into a game with scoring, timed rounds, combos, and curses.

**Original proposal and changes:**
<img width="1552" height="764" alt="original plan" src="https://github.com/user-attachments/assets/44a27a72-0872-4a2e-899b-94ab153dc135" />
Our original idea was to create an interactive wand that could control different devices through hand gestures, with plans to incorporate MQTT communication and voice-based spell creation using Qwen. However, as we developed the project, we decided to focus more on the physical interaction and gesture recognition rather than implementing voice commands. We also switched from MQTT to UDP communication between the two Raspberry Pis to handle commands for the LED, servo, and speaker.

As we continued testing the wand, we realized that simply controlling devices through gestures wasn't particularly engaging on its own. This inspired us to turn Spellcaster into an arcade-style game where players could learn different spells, complete challenges, and earn points based on their performance. We gradually introduced a timed scoring system, randomized spell prompts, combinations, and special cursed challenges to make the experience more interactive and enjoyable.

Our final design also incorporated a 3D-printed wand, a Mini PiTFT for real-time feedback, and a treasure chest containing the receiving hardware. Although the finished project differs from our initial proposal, we retained its central idea of using physical wand gestures to control real-world devices while expanding it into a more complete gaming experience.

### Materials

| Part | Purpose |
| --- | --- |
| Raspberry Pi 5 (wand-side computer) | Reads the IMU, runs gesture inference and the game, renders the TFT interface |
| LSM6DS3TR-C six-axis IMU | Measures three-axis acceleration and angular velocity |
| 3D-printed wand enclosure and cable | Houses the sensor and creates the physical interaction |
| Adafruit Mini PiTFT, 1.14-inch ST7789 (240 × 135) | Displays the spell, instructions, timer, and score |
| Second Raspberry Pi | Receives spell commands and controls hardware effects |
| Qwiic Button LED | Light effect for Lumos and Nox |
| Pi Servo HAT and small servo | Animates the chest mechanism for Alohomora |
| Speaker / USB audio output | Plays and stops looping WAV audio |
| 3D-printed chest enclosure, wiring, and power | Houses and connects the physical receiver |

### Development timeline

| Period | Main milestone |
| --- | --- |
| Nov 9–15 | Proposed initial concept, selected hardware and gestures, planned the prototype |
| Nov 16–22 | Connected the IMU; collected recordings and trained an initial gesture classifier |
| Nov 23–30 | Linked wand-side predictions to a second Pi; explored LED, servo, and audio controls |
| Dec 1–7 | Integrated the wand and display into a playable Arcade game; revised timing and feedback |
| Dec 7–13 | Improved the printed-wand dataset, added combos and curses, debugged TFT and receiver behavior, documented the final system |
| Dec 14 | Final documentation due |

**Fallback plan:** If the receiving Pi cannot be reached, `--no-receiver` runs the game with live IMU recognition and terminal/TFT feedback. If the wand is unavailable for an interface-only demonstration, `--demo` accepts keyboard input. These fallback modes do **not** demonstrate the receiver hardware.

## 3. Original sketches and early brainstorming

Idea/Sketch #1
<img width="1009" height="678" alt="sketch1" src="https://github.com/user-attachments/assets/eec43061-5a13-4481-9ddf-409bcc003ac5" />

Idea/Sketch #2
<img width="1009" height="678" alt="sketch2" src="https://github.com/user-attachments/assets/831c149d-b167-4011-ab31-897613d6c8b3" />

Idea/Sketch #3
<img width="1009" height="678" alt="sketch3" src="https://github.com/user-attachments/assets/0ca29e1c-038b-4365-9106-9424dd672bce" />

Idea/Sketch #4
We wanted to add custom spells by also utilizing a microphone and Qwen, but we realized that goal was too ambitious based off the limited time we had.

Our early concepts focused primarily on using a physical wand to control external devices through gesture recognition. We explored how an IMU could be incorporated into a wand-shaped enclosure and how different gestures could trigger lights, servo movement, and audio. We also considered adding voice commands so users could create their own spells.

As development progressed, we shifted our focus toward making the interaction more enjoyable and accessible to first-time users. This led us to expand the original gesture-control concept into an arcade game with a scoring system, timed challenges, combos, and special events.

## 4. Design and development process
**Technical IMU recognition video:** **https://drive.google.com/file/d/1Uds_OA0w3v5fIUQPZ8Ie5yPq4GEZ-xsY/view?usp=sharing**

We did not arrive at the final Arcade in one attempt. We started with the sensing and device-control loop, then iterated on the interface after discovering that accurate gesture detection alone did not automatically make a fun or fair game.

### Step 1 — Reading the IMU and collecting gestures

We used the LSM6DS3TR-C accelerometer and gyroscope, connected over I2C, to record the wand's movement. Each training trial covers about two seconds and includes acceleration (`ax`, `ay`, `az`) and gyroscope (`gx`, `gy`, `gz`) samples. We collected examples of six motion labels: `lumos`, `nox`, `alohomora`, `right`, `left`, and `idle`.

Our [`record_gestures.py`](record_gestures.py) script saves labeled recordings to [`gesture_data.csv`](gesture_data.csv). The [`train_gestures.py`](train_gestures.py) script converts each complete recording to 80 statistical features and trains a Random Forest classifier with 350 trees. The trained model is stored in [`spellcaster_model.joblib`](spellcaster_model.joblib) and tested using [`predict_live.py`](predict_live.py).

### Step 2 — Making the wand control something physical

We used UDP messages to send recognized commands from the wand Pi to a receiver Pi. The receiver controls the Qwiic Button LED, the Pi Servo HAT, and looping WAV audio. This gave each gesture an observable result instead of only displaying a classification label.

Lumos lights the chest; Nox turns the light off; Alohomora toggles its servo movement; Sonorus starts music; Silencio stops it.

**Challenge we encountered:** During our early tests, continuous gesture recognition made it difficult for players to reposition the wand before attempting another spell. This sometimes caused incorrect predictions or unwanted movements to be detected. We introduced round-based gesture detection with preparation and recovery periods, giving both the player and the system time to reset before each attempt. This made gameplay more consistent and improved the overall experience.

### Step 3 — Building the physical wand and treasure chest

We moved the sensor into a 3D-printed wand enclosure and built a matching treasure-chest prop to house the output hardware. The wand has a printed handle and tip and is tethered by a sensor cable, so we kept the gesture repertoire small and avoided large or aggressive movements. The treasure chest combines an illuminated front LED with a lid-mounted servo mechanism and internal control electronics.

<img width="2268" height="4032" alt="20261213_094407" src="https://github.com/user-attachments/assets/0d6bdf4c-89d9-44be-a8c4-1c693428f85f" />
*The completed wand with a printed handle and yellow tip that extends out of frame.*

<img width="2268" height="4032" alt="20261213_094429" src="https://github.com/user-attachments/assets/fd6eb368-8c8a-4d98-8374-76cd2639e53e" />
*The wand during assembly, showing the internal sensor-mounting area and wiring.*

<img width="2268" height="4032" alt="20261213_094901" src="https://github.com/user-attachments/assets/d41ddb30-fc22-4d81-8903-47290199a72a" />
*Inside the receiver: Raspberry Pi, control electronics, wiring, and connections to the prop.*

<img width="2268" height="4032" alt="20261213_094857" src="https://github.com/user-attachments/assets/af3f359d-9727-4d47-ae00-c48a33f7838b" />
*Servo mounting and linkage on the chest lid.*

**Design files:**

We created 3D models for both the Spellcaster wand and treasure chest using Blender. The designs went through several revisions to accommodate the IMU sensor, Raspberry Pi, LED, and servo mechanism. Our CAD files include the printable STL components, Blender source models, assembly instructions, and 3MF files for 3D printing. They are available in the 01_Final folder.

Final wand design includes the upper and lower handle, wand shaft, sliding IMU cover, Blender assembly model, and printing instructions. Final treasure chest design includes the chest body, lid, servo tray, star-shaped pointer, hinge axle, Blender model, and assembly instructions. Bambu Studio 3MF files include print-ready layouts for the blue chest components and yellow pointer. We also experimented with multiple earlier wand and chest designs before arriving at these final CAD revisions. The included assembly instructions document component placement, mounting methods, and fit considerations for reproducing the enclosures.

### Step 4 — Turning device control into an Arcade game

We added spell prompts, a ten-second challenge clock, and scores. At first, rapid round transitions made the game frustrating because users had little time to reposition a physical wand. We added a preparation phase, hid the next spell until **CAST NOW**, and included a short reset phase after unsuccessful attempts. An unsuccessful recognized or unclear cast reduces the potential points for that round.

We also discovered that a successful combo step did not always mean the sensor was ready for the next motion. To make combo timing fair, we separated sensor re-arming from the player's timed casting window and displayed the full combo sequence with the active step highlighted.

<img width="2268" height="4032" alt="20261213_094239" src="https://github.com/user-attachments/assets/a5be261e-88e8-4ee4-9fba-1de4c58c102b" />
*The Mini PiTFT shows the current spell, movement hint, remaining time, and score.*

<img width="2268" height="4032" alt="20261213_094309" src="https://github.com/user-attachments/assets/64094c5d-d49b-42d0-8a40-46749032c497" />
*The terminal view lists the full spellbook and displays the current challenge and scoring information.*

### Step 5 — Improving recognition with the new wand

After moving the sensor into the 3D-printed handle, some gestures became less consistent, especially Alohomora (a circular movement) and Silencio (a leftward movement). We collected additional recordings using the assembled wand and retrained the classifier. Our final dataset contained 204 Alohomora trials, and the model achieved 99.3% accuracy during five-fold cross-validation across all six gesture classes.

**Evidence / result:**

To evaluate our gesture recognition system, we trained a Random Forest classifier using 706 recorded trials across six gesture classes. Each recording was processed into 80 features extracted from the IMU's acceleration and gyroscope measurements. We evaluated the model using five-fold, trial-level cross-validation.

Our final model achieved 99.3% cross-validated accuracy (701/706 trials), with only five misclassifications across the entire dataset.

During development, we encountered recognition difficulties with Alohomora and Silencio, particularly when performing gestures with the final 3D-printed wand. To address these issues, we collected additional recordings and retrained the model. Alohomora eventually became our most heavily represented gesture class, with 204 valid recorded trials.

Although the final model performed very well on our recorded dataset, occasional recognition difficulties could still occur during live gameplay, especially when users performed gestures differently from our training examples. The 99.3% accuracy represents performance on held-out recorded trials, not guaranteed accuracy for new users.

<img width="958" height="763" alt="trainingdata" src="https://github.com/user-attachments/assets/04aab42b-4e04-4108-a38e-5ccdf63ab997" />

Overall, these results demonstrated that our gesture classification approach could reliably distinguish the recorded movements, while also highlighting the importance of collecting varied training examples and evaluating recognition through real user interaction.

### Step 6 — Adding variety without new hardware

Once the basic interactions were working, we added randomly appearing combos and five cursed challenges. This increased replayability while reusing the same gesture vocabulary. We kept the game playable in a local-only mode so network problems would not block a demonstration of the actual motion recognition.

**What we would still improve:**
Although our model achieved 99.3% cross-validation accuracy, gesture recognition was not always as consistent during live gameplay, especially when different users performed movements at different speeds or angles. With more time, we would collect training data from a wider range of users and further improve the sensor recovery time between consecutive gestures to make combos feel more responsive.

We would also improve the physical design by reducing the wand's dependence on its wired connection to the Raspberry Pi. The cable occasionally restricted how freely users could move, so a wireless wand would make the experience more comfortable and immersive while reducing the risk of accidentally disconnecting the sensor.

## 5. How the final system works

```text
Player casts a gesture with the printed wand
            |
            v
LSM6DS3TR-C accelerometer + gyroscope
            |
            v
Two-second sensor capture + 80 features
            |
            v
Six-class Random Forest prediction
            |
            v
Spellcaster Arcade game engine
       /                 \
      v                   v
Mini PiTFT + terminal   UDP WAND2 packet (port 47635)
(score and prompts)          |
                             v
                     Receiver Raspberry Pi
                             |
                        LED / servo / music
```

### The six spells

| In-game spell | Training label | How to cast | Physical result |
| --- | --- | --- | --- |
| **Lumos** | `lumos` | Swing up | Light on |
| **Nox** | `nox` | Swing down | Light off |
| **Alohomora** | `alohomora` | Draw a small circle | Toggle servo motion |
| **Sonorus** | `right` | Swing right | Start looping music |
| **Silencio** | `left` | Swing left | Stop music |
| **Immobulus** | `idle` | Hold still | No receiver command |

### Game rules

**Ordinary rounds:** Players get a short preparation countdown before a surprise spell is revealed. They start with 10 seconds of casting time. A successful first cast earns **1.00 point**, then **0.75**, **0.50**, **0.25**, or **0.00** after successive misses. Players can readjust between attempts.

**Arcane combos:** A rare, multi-step sequence appears; the entire pattern is shown to the player. Each correct gesture progresses to the next step, with IMU re-arming handled between actions. A flawless completed combo earns **5 points**; one miss breaks the combo. Combo length increases with the score, from two steps at 0–5 points to a maximum of six steps.

**Five cursed rounds:** Mirror Hex (reversed directional prompt), Obliviate (memorize a sequence), Immobulus Maxima (stillness followed by a spell), Forbidden Spell (resist a forbidden cast), and Siren's Curse (play music, remain still, stop music). A flawless cursed challenge earns **3 points**.

Once eligible, special events appear randomly (default combo chance **24%** and curse chance **14%**). There is no leaderboard; play continues until the user quits.

## 6. User testing with a real participant

**Participant gameplay video:** **https://drive.google.com/file/d/1f_WK78BUrPq8az0KbhsjZyj1FCnOc0Wv/view?usp=sharing**

We recorded a person using our finished Spellcaster setup. The goal of the user test was to see whether someone could understand the spell instructions, handle the wand comfortably, and respond to timed prompts while receiving feedback from the interface and connected hardware. We also recorded a separate technical demonstration of the sensor recognizing different movements.

**Test setup:**

This setup can be used anywhere as long there's two charging ports to run both the wand and receiver. Laptop is also needed to run the command to play the game. 10-15 have played our game, we first played the game ourselves first so that we act as a tutorial on how the game is played. We tried to tell them to be not too aggressive when swinging around the wand and we warned them of the short wire connected from the IMU to the Raspberry PI. 

**Actual observations from the footage:**

| What we evaluated | What we observed |
| --- | --- |
| Did the participant understand the displayed spells? | **The participant understood the displayed spells. They did swing a bit aggressively and does blame the short wire connecting from the IMMU to the Raspberry PI, but over time they did adjust their swings.** |
| Which moves were easy and which were difficult? | **The obviously easiest spell was the one without moving. The next easiest was the up swing. The hardest ones that had the most issue was the circle and swing down spell, probably because it was trained off of Jerry's data and that the circle spell does intertwine with the swing right or left spell.** |
| Were countdowns, retries, and scores clear? | **All three were made clear albeit the tiny screen did make it hard to understand at first, but over time they understood how the system worked.** |
| Did the receiver react when expected? | **There was never any issue with this system throughout all participants playing and this participant interaacting with it.** |
| Did the person comment on the experience or suggest changes? | **A longer wire and a bigger display with a better tutorial would really help.** |

The recording was taken when the product was in its last iteration. No more changes were made before or after the recording.

## 7. Recreating Spellcaster from scratch

All required application scripts and trained data are available in this repository. The following instructions cover both Raspberry Pis and should allow someone to run the project without relying on our prior installation steps.

### Hardware connections

**Power configuration:** 

Both Raspberry Pis were powered separately through USB-C connections, requiring two available power sources. The wand-side Raspberry Pi powered the IMU and Mini PiTFT through their connections, while the receiver Raspberry Pi managed the LED, servo, and speaker.

The servo motor was connected to channel 0 of the SparkFun Pi Servo HAT rather than directly to the Raspberry Pi's GPIO pins. The HAT provided the servo's control connection, allowing the receiver to operate the chest mechanism when Alohomora was recognized

**Physical assembly:**

We used 3D-printed enclosures for both the wand and treasure chest. The IMU was placed inside the wand's handle and secured with tape, with its four-wire I2C cable extending outside the wand to connect to the Raspberry Pi. The Mini PiTFT was mounted directly onto the sender Raspberry Pi.

For the receiver, we placed the second Raspberry Pi, SparkFun Pi Servo HAT, and connecting wires inside the treasure chest. The small servo motor was secured to the underside of the chest lid using tape, with its rotating arm connected to the external yellow mechanism. The LED was positioned toward the front of the chest, while the speaker provided audio feedback.

We did not use a breadboard. Instead, we relied on Qwiic/I2C cables, plug-in connectors, and the Raspberry Pi's GPIO header to connect the components. This kept the assembly relatively compact and allowed the electronics to fit inside the printed enclosures.

Our system uses two Raspberry Pis: one processes wand movements and runs the game, while the other receives commands and activates the physical components inside the treasure chest.

| Component | Connection | Purpose |
|---|---|---|
| LSM6DS3TR-C IMU | Sender Pi I2C (`0x6A`) | Records wand acceleration and rotation |
| Mini PiTFT | Sender Pi SPI: GPIO5 (CS), GPIO25 (DC), GPIO22 (backlight) | Displays the game |
| Qwiic Button LED | Receiver Pi I2C (`0x6F`) | Controls chest lighting |
| Pi Servo HAT | Receiver Pi I2C (`0x40`) | Controls servo movement |
| Servo motor | Pi Servo HAT, channel 0 | Animates the treasure chest |
| USB speaker | Receiver Pi USB/audio output | Plays music |
| Raspberry Pi communication | UDP port `47635` | Sends commands between devices |


### Wand Pi: install and launch

Clone our repository and activate a project-specific environment:

```bash
git clone --branch Fall2026 https://github.com/JJL4/Interactive-Lab-Hub.git
cd Interactive-Lab-Hub/Spellcaster
sudo apt update
sudo apt install -y python3-venv python3-pip i2c-tools
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Enable SPI and I2C using `sudo raspi-config` if they are not enabled. The TFT uses the Lab 2 GPIO5 chip-select wiring. While the game runs, [`piscreen_handoff.py`](piscreen_handoff.py) temporarily pauses `piscreen.service`; this requires suitable service permissions. The normal TFT screen is restored on typical game exit.

Check the sensor:

```bash
python test.py          # Live accelerometer and gyro readings (Ctrl+C to stop)
sudo i2cdetect -y 1    # Look for 6a
```

### Receiver Pi: install and launch

On the *other* Pi, set up the project and the speaker device:

```bash
git clone --branch Fall2026 https://github.com/JJL4/Interactive-Lab-Hub.git
cd Interactive-Lab-Hub/Spellcaster
sudo apt update
sudo apt install -y python3-venv python3-pip i2c-tools alsa-utils
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python -m pip install -r requirements-receiver.txt
aplay -L
python led_receiver.py --audio music.wav
```

The receiver script needs the Qwiic Button, servo HAT, and WAV file. If the audio output is different from the configured default, pass `--audio-device` with the working ALSA device. Keep **only one** `led_receiver.py` instance running on UDP port 47635.

### Play the game

On the wand Pi (in the `Spellcaster/` directory, with `.venv` active):

```bash
# Complete game with the connected treasure chest
python imu_sender.py --receiver RECEIVER_IP --mode game

# Real wand / ML / TFT, but without connected physical effects
python imu_sender.py --mode game --no-receiver

# Keyboard-only test of game logic and display
python spellcaster_game.py --demo
```

Use `hostname -I` on the receiver to determine its current IP. Stop the game with `Ctrl+C` (keyboard demo: `q`). For a single received command test, use `python imu_sender.py --receiver RECEIVER_IP --test up`.

### Recording and retraining gestures

```bash
python record_gestures.py   # Append examples to gesture_data.csv
python train_gestures.py    # Retrain the six-class model
python predict_live.py     # Test predictions without device activation
```

The final source files are [`imu_sender.py`](imu_sender.py), [`spellcaster_game.py`](spellcaster_game.py), [`piscreen_handoff.py`](piscreen_handoff.py), [`led_receiver.py`](led_receiver.py), [`record_gestures.py`](record_gestures.py), [`train_gestures.py`](train_gestures.py), and [`predict_live.py`](predict_live.py). The training data, saved model, and `music.wav` are in the same folder. A saved `joblib` model should only be loaded from a trusted source.

### Troubleshooting

- **No receiver acknowledgment:** check receiver IP, both devices' network reachability, and whether port 47635 already has a listener (`sudo ss -lunp | grep 47635`).
- **TFT is frozen:** confirm GPIO5 CS and check for a competing `piscreen.service`. If the screen does not restore on exit, run `sudo systemctl start piscreen.service`.
- **No music:** verify `music.wav`, `aplay -L`, and the `--audio-device` selection.
- **Misrecognized movement:** use `predict_live.py`, record further examples with the current physical handle, retrain, and restart the game.
- **Virtual environment issues:** use the local `Spellcaster/.venv`, not the old environment from the repository root.

## 8. Team contributions and acknowledgments

| Member | Actual work and evidence |
| --- | --- |
| Jerry Lee | **IMU/ML implementation, game code, integration, tests, documentation** |
| Yuqi Wang | **3D design in CAD/STL, enclosure, receiver wiring, software, testing** |

We used Python and libraries including Adafruit CircuitPython, scikit-learn, pandas, NumPy, Pillow, and SparkFun Qwiic tooling. ChatGPT also helped with the CAD/STL files.

**Development assistance:** ChatGPT was used during portions of planning, debugging, coding, and drafting. We tested the final system ourselves and remain responsible for the claims, photographs, and observations in this README.
