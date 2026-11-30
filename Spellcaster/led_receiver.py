#!/usr/bin/env python3
"""Receive Spellcaster UDP messages for a Qwiic Button and Pi Servo pHAT.

CIRCLE and SERVO toggle a small servo sweep and flash the button LED twice.
The ACK confirms acceptance, not completed movement or flashes.
The servo HAT is initialized only on the first circle and uses channel 0 by
default. Its driver sets a shared 50 Hz frequency when constructed.
"""
import argparse
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import threading

PAIR = b'e441c96926024a43'
PORT = 47635
MESSAGE = re.compile(rb'WAND2 ' + PAIR + rb' ([0-9a-f]{32}) ([1-9][0-9]{0,18}) (UP|DOWN|CIRCLE|SERVO|LEFT|RIGHT)')
MAX_SEQ = (1 << 63) - 1
DEFAULT_AUDIO_DEVICE = 'plughw:CARD=UACDemoV10,DEV=0'


class AudioPlayer:
    """Keep one WAV looping on the configured sound device until stopped."""

    def __init__(self, filename, executable='aplay', device=DEFAULT_AUDIO_DEVICE,
                 popen=subprocess.Popen, available=shutil.which):
        self.filename = Path(filename)
        self.executable = executable
        self.device = device
        self.popen = popen
        self.available = available
        self.cv = threading.Condition()
        self.playing = False
        self.closed = False
        self.process = None
        self.generation = 0
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def _run(self):
        while True:
            with self.cv:
                self.cv.wait_for(lambda: self.closed or self.playing)
                if self.closed:
                    return
                command = [self.available(self.executable), '-q']
                if self.device:
                    command.extend(['-D', self.device])
                command.append(str(self.filename))
                try:
                    self.process = self.popen(command, stdin=subprocess.DEVNULL)
                except (OSError, TypeError) as error:
                    self.playing = False
                    print(f'Audio playback failed: {error}', file=sys.stderr, flush=True)
                    continue
                process = self.process
                generation = self.generation
            try:
                code = process.wait()
            except (OSError, subprocess.SubprocessError) as error:
                code = -1
                print(f'Audio playback failed: {error}', file=sys.stderr, flush=True)
            with self.cv:
                if self.process is process:
                    self.process = None
                    if self.playing and code and generation == self.generation:
                        self.playing = False
                        print(f'Audio playback exited with status {code}', file=sys.stderr, flush=True)

    def start(self):
        with self.cv:
            if self.closed or not self.available(self.executable) or not self.filename.is_file():
                print(f'Audio unavailable: {self.executable} or {self.filename}', file=sys.stderr, flush=True)
                return False
            if not self.playing:
                self.generation += 1
                self.playing = True
            self.cv.notify_all()
            return True

    def stop(self):
        with self.cv:
            self.playing = False
            self.generation += 1
            if self.process is not None and self.process.poll() is None:
                try:
                    self.process.terminate()
                except ProcessLookupError:
                    pass
            return True

    def close(self):
        self.stop()
        with self.cv:
            self.closed = True
            self.cv.notify_all()
        self.worker.join(timeout=2)
        if self.worker.is_alive():
            with self.cv:
                if self.process is not None and self.process.poll() is None:
                    self.process.kill()
            self.worker.join()


class ServoMotion:
    """Single worker owns the HAT. Stop keeps the last commanded position."""
    def __init__(self, channel=0, bus_factory=None, hat_factory=None,
                 low=40, high=50, interval=0.04):
        if not 0 <= channel <= 15 or not 0 <= low < high <= 90 or interval < 0.04:
            raise ValueError('Invalid servo channel, limits, or interval')
        self.channel, self.low, self.high, self.interval = channel, low, high, interval
        self.bus_factory, self.hat_factory = bus_factory, hat_factory
        self.cv = threading.Condition()
        self.running = False
        self.closed = False
        self.failed = False
        self.worker = None
        self.bus = None

    def toggle(self):
        with self.cv:
            if self.failed or self.closed:
                return False
            self.running = not self.running
            if self.worker is None:
                self.worker = threading.Thread(target=self._run, daemon=True)
                self.worker.start()
            self.cv.notify_all()
            return True

    def _run(self):
        try:
            if self.bus_factory is None:
                import qwiic_i2c
                self.bus_factory = qwiic_i2c.getI2CDriver
            if self.hat_factory is None:
                import pi_servo_hat
                self.hat_factory = pi_servo_hat.PiServoHat
            self.bus = self.bus_factory()
            if self.bus is None or not self.bus.isDeviceConnected(0x40):
                raise RuntimeError('Pi Servo HAT not found at 0x40')
            self.bus.writeByte(0x40, 0x09 + 4 * self.channel, 0x10)
            hat = self.hat_factory()  # Sets shared PCA9685 frequency to 50 Hz.
            hat.PCA9685.set_invrt_bit(0)
            hat.PCA9685.set_outdrv_bit(1)
            hat.PCA9685.set_och_bit(0)
            hat.wake()  # Do not call restart(): that issues a general-call reset.
            position = (self.low + self.high) // 2
            direction = -1
            centered = False
            while True:
                with self.cv:
                    while not self.closed and not self.running:
                        self.cv.wait()
                    if self.closed:
                        return
                    # Holding the condition across the write makes a completed
                    # stop command prevent any later servo write.
                    hat.move_servo_position(self.channel, position, swing=90)
                    if not centered:
                        centered = True
                    else:
                        if position <= self.low:
                            direction = 1
                        elif position >= self.high:
                            direction = -1
                    position += direction
                    self.cv.wait(timeout=self.interval)
        except Exception as error:
            with self.cv:
                self.failed = True
                self.running = False
            print(f'Servo stopped: {error}', file=sys.stderr, flush=True)
        finally:
            if self.bus is not None:
                try:
                    self.bus.writeByte(0x40, 0x09 + 4 * self.channel, 0x10)
                except Exception as error:
                    print(f'Could not disable servo channel: {error}', file=sys.stderr, flush=True)

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify_all()
        if self.worker is not None:
            self.worker.join()


class Receiver:
    def __init__(self, button, motion, blink_interval=0.22, audio=None):
        self.button, self.motion = button, motion
        self.audio = audio
        if not button.begin():
            raise RuntimeError('Qwiic Button at 0x6f did not respond')
        button.LED_off()
        self.led_on = False
        self.latched_on = False
        self.blink_interval = blink_interval
        self.led_cv = threading.Condition()
        self.blink_pending = 0
        self.closed = False
        self.blink_worker = threading.Thread(target=self._blink_loop, daemon=True)
        self.blink_worker.start()
        # Each session's highest sequence is retained for the receiver lifetime.
        # Old sequence numbers cannot replay even after another session appears.
        self.sessions = {}

    def _set_led(self, target):
        # Called with led_cv held so only one thread writes the LED at a time.
        if self.led_on == target:
            return
        self.led_on = None
        if target:
            self.button.LED_on(255)
        else:
            self.button.LED_off()
        self.led_on = target

    def _blink_loop(self):
        with self.led_cv:
            while not self.closed:
                self.led_cv.wait_for(lambda: self.closed or self.blink_pending > 0)
                if self.closed:
                    break
                for inverse in (True, False, True, False):
                    if self.closed:
                        break
                    target = not self.latched_on if inverse else self.latched_on
                    try:
                        self._set_led(target)
                    except Exception as error:
                        print(f'LED flash failed: {error}', file=sys.stderr, flush=True)
                    self.led_cv.wait_for(lambda: self.closed, timeout=self.blink_interval)
                if not self.closed:
                    # UP/DOWN can change the desired steady state at any phase.
                    try:
                        self._set_led(self.latched_on)
                    except Exception as error:
                        print(f'LED restore failed: {error}', file=sys.stderr, flush=True)
                self.blink_pending -= 1
            try:
                self._set_led(self.latched_on)
            except Exception as error:
                print(f'LED restore failed on shutdown: {error}', file=sys.stderr, flush=True)

    def close(self):
        with self.led_cv:
            self.closed = True
            self.led_cv.notify_all()
        self.blink_worker.join()

    def process(self, packet):
        match = MESSAGE.fullmatch(packet)
        if not match:
            return None
        session, seq_text, command = match.groups()
        seq = int(seq_text)
        if seq > MAX_SEQ:
            return None
        prior = self.sessions.get(session)
        if prior and seq <= prior[0]:
            if seq == prior[0] and command == prior[1]:
                # RIGHT is a persistent state. A later heartbeat restarts the
                # loop if the underlying playback process has failed.
                if command == b'RIGHT' and (self.audio is None or not self.audio.start()):
                    return None
                return prior[2]
            return None
        action = {b'UP': b'ON', b'DOWN': b'OFF', b'CIRCLE': b'TOGGLED', b'SERVO': b'ACTIVATE',
                  b'LEFT': b'STOP', b'RIGHT': b'PLAY'}[command]
        try:
            if command in (b'CIRCLE', b'SERVO'):
                if not self.motion.toggle():
                    return None
                with self.led_cv:
                    self.blink_pending += 1
                    self.led_cv.notify()
                print('Circle accepted: servo toggled and two LED flashes queued', flush=True)
            elif command in (b'LEFT', b'RIGHT'):
                if self.audio is None:
                    print('Audio player not configured.', file=sys.stderr, flush=True)
                    return None
                ok = self.audio.start() if command == b'RIGHT' else self.audio.stop()
                if not ok:
                    return None
                print(f'Audio {action.decode()}', flush=True)
            else:
                target = command == b'UP'
                with self.led_cv:
                    self.latched_on = target
                    changed = self.led_on != target
                    self._set_led(target)
                if changed:
                    print(f'LED {action.decode()}', flush=True)
        except Exception as error:
            print(f'Command failed: {error}', file=sys.stderr, flush=True)
            return None
        ack = b' '.join((b'ACK2', PAIR, session, seq_text, action))
        self.sessions[session] = (seq, command, ack)
        return ack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=PORT)
    parser.add_argument('--servo-channel', type=int, default=0)
    parser.add_argument('--servo-low', type=int, default=40)
    parser.add_argument('--servo-high', type=int, default=50)
    parser.add_argument('--audio-device', default=DEFAULT_AUDIO_DEVICE,
                        help='ALSA device name passed to aplay')
    parser.add_argument('--audio-player', default='aplay',
                        help='ALSA player executable')
    parser.add_argument('--audio', type=Path, default=Path(__file__).resolve().with_name('music.wav'),
                        help='WAV file to loop when RIGHT arrives')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('port must be between 1 and 65535')
    r = None
    audio = None
    try:
        motion = ServoMotion(args.servo_channel, low=args.servo_low, high=args.servo_high)
    except ValueError as error:
        parser.error(str(error))
    try:
        import qwiic_button
        audio = AudioPlayer(args.audio, executable=args.audio_player,
                            device=args.audio_device)
        r = Receiver(qwiic_button.QwiicButton(address=0x6F), motion, audio=audio)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((args.bind, args.port))
            print(f'Listening on {args.bind}:{args.port}; LED off; servo inactive', flush=True)
            while True:
                packet, sender = sock.recvfrom(1024)
                reply = r.process(packet)
                if reply is not None:
                    try:
                        sock.sendto(reply, sender)
                    except OSError as error:
                        print(f'ACK send failed: {error}', file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        print('\nReceiver stopped.')
    except (OSError, RuntimeError, ImportError) as error:
        print(f'Receiver stopped: {error}', file=sys.stderr)
        return 1
    finally:
        if r is not None:
            r.close()
        motion.close()
        if audio is not None:
            audio.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
