#!/usr/bin/env python3
"""Spellcaster Arcade: teach, prepare, cast, celebrate, repeat forever.

This is a DROP-IN replacement for spellcaster_game.py, not a new ML pipeline.
Uses the existing six-class 80-feature Random Forest, I2C IMU and UDP sender.

Real: python imu_sender.py --receiver RECEIVER_IP --mode game
Demo: python spellcaster_game.py --demo
Demo controls: 1-6 cast spells, SPACE skip tutorial, q quit.
"""
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass, field
import os
from pathlib import Path
import random
import select
import socket
import sys
import time

from piscreen_handoff import manage_piscreen

# Shown on the terminal and TFT. ML labels and UDP commands DO NOT change.
# (Display name, hardware effect, how to physically cast)
SPELLS = {
    'lumos': ('LUMOS', 'LED ON', 'SWING UP'),
    'nox': ('NOX', 'LED OFF', 'SWING DOWN'),
    'alohomora': ('ALOHOMORA', 'SERVO TOGGLE', 'DRAW A CIRCLE'),
    'right': ('SONORUS', 'MUSIC ON', 'SWING RIGHT'),
    'left': ('SILENCIO', 'MUSIC OFF', 'SWING LEFT'),
    'idle': ('IMMOBILUS', 'NO MAGIC', 'HOLD STILL'),
}
KEYS = {'1': 'lumos', '2': 'nox', '3': 'alohomora', '4': 'right', '5': 'left', '6': 'idle'}
INTRO_SECONDS = 6.0       # Initial first-time-player instruction screen
READY_SECONDS = 3.5       # Rest and steady the wand BEFORE every round
ROUND_SECONDS = 10.0      # Full 10 seconds start AFTER the ready countdown
RESULT_SECONDS = 1.8      # Hold success/failure result on screen
RETRY_SECONDS = 1.35      # Pause after unclear/wrong cast; reposition and re-arm
MIN_RECAST_TIME = 2.6    # After recovery, allow >= full ML window + reaction
IDLE_HOLD_SECONDS = 2.5  # Stay motionless to cast IMMOBILUS, no gesture needed
SCORE_STEPS = (1.0, 0.75, 0.50, 0.25, 0.0)
# Rare, one-shot combo events. Adjust these without touching the ML model.
COMBO_CHANCE = .24          # A combo roll after at least 3 standard rounds.
CURSE_CHANCE = .14          # Rare, exclusive 14% curse chance per eligible round.
COMBO_MIN_NORMAL = 3
COMBO_INTRO_SECONDS = 2.4  # Dramatic reveal, first target still hidden.
COMBO_CAST_SECONDS = 7.0   # EACH spell gets its own clock (2s ML capture).
COMBO_LINK_SECONDS = 0.0   # Optional slow mode, if requested with --combo-gap.
COMBO_REARM_GRACE_SECONDS = 2.8  # Max untimed sensor-settle grace after a correct link.
COMBO_REARM_MIN_SECONDS = .16  # Prevent interpreting one continuous movement as two casts.
COMBO_RESULT_SECONDS = 2.7
COMBO_REWARD_QUARTERS = 20 # +5.00 points only if all links are completed.
CURSE_REWARD_QUARTERS = 12 # +3.00 points for a clean completed curse.
MAX_COMBO_STEPS = 6         # Keep high-score combos playable.


def combo_length(score: float) -> int:
    """At most 5 pts -> 2 casts; 5.25-10 -> 3; 10.25-15 -> 4, etc.

    Score is earned in 0.25 point increments. Limit long sequences to six
    because the physical wand has a tether and hand fatigue matters.
    """
    return min(MAX_COMBO_STEPS, max(2, math.ceil(max(0., score) / 5.) + 1))


def safe_combo_sequence(rng: random.Random, count: int) -> list[str]:
    """Generate cable-safe combos with occasional Alohomora circles.

    Circle combos contain at most ONE circle, never repeat a circular motion,
    and use opposite short flicks or a stillness hold to reduce wand travel.
    Set SPELLCASTER_CIRCLE_CHANCE=1 for a guaranteed circle in every combo,
    or =0 to use only the original flick/idle patterns.
    """
    if not 2 <= count <= MAX_COMBO_STEPS:
        raise ValueError(f'Combo length must be 2..{MAX_COMBO_STEPS}')

    try:
        chance = float(os.environ.get('SPELLCASTER_CIRCLE_CHANCE', '0.40'))
        if not math.isfinite(chance):
            chance = 0.40
    except ValueError:
        chance = 0.40
    chance = max(0.0, min(1.0, chance))

    vertical = [('lumos', 'nox'), ('nox', 'lumos')]
    horizontal = [('right', 'left'), ('left', 'right')]
    first_axis_vertical = bool(rng.randrange(2))
    first = rng.choice(vertical if first_axis_vertical else horizontal)

    if rng.random() < chance:
        # Beginner 2-link combo: one small circular cast and a stillness hold.
        if count == 2:
            return (['alohomora', 'idle'] if rng.randrange(2)
                    else ['idle', 'alohomora'])
        # Start with one opposite-direction pair to make the hand motion natural.
        seq = list(first) + ['alohomora']
        if count in (4, 6):
            seq.append('idle')   # Deliberate stillness after the circle.
        if len(seq) < count:
            other = rng.choice(horizontal if first_axis_vertical else vertical)
            seq.extend(other[i % 2] for i in range(count - len(seq)))
        return seq

    # Original opposing-flick generator remains available unchanged.
    add_idle = count >= 3 and rng.random() < .28
    flicks = count - int(add_idle)
    sequence = [first[i % 2] for i in range(flicks)]
    if flicks >= 4 and rng.random() < .5:
        other = rng.choice(horizontal if first_axis_vertical else vertical)
        sequence = list(first) + [other[i % 2] for i in range(flicks - 2)]
    if add_idle:
        slots = list(range(2, len(sequence) + 1, 2))
        sequence.insert(rng.choice(slots), 'idle')
    return sequence



# All curses reuse the tested combo step/re-arm engine, but have distinct rules,
# colors, scoring, and on-screen instructions. No new IMU classes are added.
MIRROR_PAIRS = {
    'lumos': 'nox', 'nox': 'lumos',
    'right': 'left', 'left': 'right',
}
CURSE_KINDS = ('mirror', 'obliviate', 'stasis', 'forbidden', 'siren')
CURSE_NAMES = {
    'mirror': 'MIRROR HEX',
    'obliviate': 'OBLIVIATE',
    'stasis': 'IMMOBILUS MAXIMA',
    'forbidden': 'FORBIDDEN SPELL',
    'siren': "SIREN'S CURSE",
}
CURSE_RULES = {
    'mirror': 'CAST THE OPPOSITE OF THE SHOWN SPELL',
    'obliviate': 'MEMORIZE 3 MOVES; THE PATTERN VANISHES',
    'stasis': 'FREEZE 3s, THEN CAST THE SHOWN SPELL',
    'forbidden': 'IF PROMPT = FORBIDDEN, HOLD STILL',
    'siren': 'MUSIC ON, FREEZE, MUSIC OFF',
}
OBLIVIATE_PREVIEW_SECONDS = 4.5
STASIS_HOLD_SECONDS = 3.0


def new_curse(rng: random.Random, kind: str = 'random') -> tuple[str, list[str], str]:
    """Return kind, required ML/sensor labels, and the on-screen puzzle cue.

    All sequences are limited to steady holding or short directions. No new
    machine-learning classes, sudden turns, or large tethered-wand movements.
    """
    if kind == 'random':
        kind = rng.choice(CURSE_KINDS)
    if kind not in CURSE_KINDS:
        raise ValueError(f'Unknown curse type: {kind}')
    directions = tuple(MIRROR_PAIRS)
    if kind == 'mirror':
        decoy = rng.choice(directions)
        return kind, [MIRROR_PAIRS[decoy]], decoy
    if kind == 'obliviate':
        pair = rng.choice((('lumos', 'nox'), ('nox', 'lumos'),
                           ('right', 'left'), ('left', 'right')))
        other_axis = ('right', 'left') if pair[0] in ('lumos', 'nox') else ('lumos', 'nox')
        return kind, [*pair, rng.choice(other_axis)], ''
    if kind == 'stasis':
        return kind, ['idle', rng.choice(directions)], ''
    if kind == 'forbidden':
        forbidden = rng.choice(directions)
        prompt = forbidden if rng.random() < 0.5 else rng.choice(tuple(
            x for x in directions if x != forbidden))
        required = 'idle' if prompt == forbidden else prompt
        return kind, [required], f'{forbidden}|{prompt}'
    # The receiver hears both commands. Freeze prevents a rushed motion.
    return kind, ['right', 'idle', 'left'], ''


def curse_step_visible(state: 'GameState', index: int) -> bool:
    """Obliviate shows its sequence during preview only; never leak future moves."""
    return not (state.is_curse and state.curse_kind == 'obliviate'
                and state.phase != 'combo_intro' and index >= state.combo_completed)


def curse_intro_message(state: 'GameState') -> str:
    if state.curse_kind == 'mirror':
        return 'INVERT ' + SPELLS[state.curse_decoy][0]
    if state.curse_kind == 'forbidden':
        return ('FORBIDDEN ' + SPELLS[state.curse_decoy][0] + '\nPROMPT ' +
                SPELLS[state.curse_prompt][0])
    return CURSE_RULES.get(state.curse_kind, 'CURSED MAGIC')


def title_for(streak: int) -> str:
    if streak >= 12:
        return 'ARCHMAGE'
    if streak >= 7:
        return 'SPELLMASTER'
    if streak >= 3:
        return 'APPRENTICE+'
    return 'APPRENTICE'


@dataclass
class GameState:
    now: float
    round_number: int = 0
    target: str = ''
    started: float = 0.0
    deadline: float = 0.0
    misses: int = 0
    score_quarters: int = 0
    finished_rounds: int = 0
    successes: int = 0
    perfects: int = 0
    streak: int = 0
    best_streak: int = 0
    last_message: str = 'LEARN THE SPELLS!'
    last_cast: str = '---'
    confidence: float = 0.0
    phase: str = 'intro'          # intro -> ready -> active -> retry/ result -> ready...
    phase_until: float = 0.0
    result_until: float = 0.0
    phase_left: float = INTRO_SECONDS
    deck: list[str] = field(default_factory=list)
    previous_target: str = ''
    rng: random.Random = field(default_factory=random.Random)
    countdown: float = ROUND_SECONDS
    idle_progress: float = 0.0  # Completion of IMMOBILUS hold; 0-1
    # Bonus challenge state: choose targets only at CAST NOW, never during PREPARE.
    combo_chance: float = COMBO_CHANCE
    # Zero for direct GameState tests/backwards compatibility; real game sets .24.
    curse_chance: float = 0.0
    curse_kind_option: str = 'random'
    is_curse: bool = False
    curse_kind: str = ''
    curse_decoy: str = ''
    curse_prompt: str = ''
    cleanup_siren: bool = False
    siren_music_active: bool = False
    combo_link_seconds: float = COMBO_LINK_SECONDS
    local_only: bool = False
    last_effect: str = "---"
    combo_min_normal: int = COMBO_MIN_NORMAL
    normal_since_combo: int = 0
    is_combo: bool = False
    combo_sequence: list[str] = field(default_factory=list)
    combo_index: int = 0
    combo_total: int = 0
    combo_completed: int = 0
    combo_won: bool = False
    combo_rearm_started: float = 0.0

    def __post_init__(self):
        self.phase_until = self.now + INTRO_SECONDS

    @property
    def score(self) -> float:
        return self.score_quarters / 4.0

    @property
    def available_points(self) -> float:
        return ((CURSE_REWARD_QUARTERS if self.is_curse else COMBO_REWARD_QUARTERS) / 4.0
                if self.is_combo and self.phase != 'combo_result'
                else SCORE_STEPS[min(self.misses, 4)])

    def _draw(self) -> str:
        if not self.deck:
            self.deck = list(SPELLS)
            self.rng.shuffle(self.deck)
            if len(self.deck) > 1 and self.deck[-1] == self.previous_target:
                self.deck[0], self.deck[-1] = self.deck[-1], self.deck[0]
        target = self.deck.pop()
        self.previous_target = target
        return target

    def next_round(self, now: float) -> None:
        """Start a blind preparation phase; no spell or combo order is shown."""
        self.round_number += 1
        # Exactly one of normal / combo / curse is chosen. Default eligible odds
        # are 24% combo, 14% curse, 62% ordinary spell (never both).
        eligible = self.normal_since_combo >= self.combo_min_normal
        roll = self.rng.random() if eligible else 1.0
        self.is_curse = eligible and self.combo_chance <= roll < self.combo_chance + self.curse_chance
        self.is_combo = eligible and roll < self.combo_chance + self.curse_chance
        if self.is_combo:
            self.normal_since_combo = 0
        else:
            self.normal_since_combo += 1
        self.curse_kind = ''
        self.curse_decoy = ''
        self.curse_prompt = ''
        self.cleanup_siren = False
        self.siren_music_active = False
        self.combo_sequence = []
        self.combo_index = 0
        self.combo_completed = 0
        self.combo_total = 0
        self.combo_won = False
        self.target = ''
        self.misses = 0
        self.confidence = 0.0
        self.idle_progress = 0.0
        self.last_cast = '---'
        self.last_message = 'RESET YOUR STANCE. STEADY WAND.'
        self.countdown = ROUND_SECONDS
        self.phase = 'ready'
        self.phase_until = now + READY_SECONDS
        self.phase_left = READY_SECONDS

    def start_casting(self, now: float) -> None:
        # A combo's existence is a surprise until the normal READY phase ends.
        if self.is_combo:
            self.phase = 'combo_intro'
            self.phase_until = now + COMBO_INTRO_SECONDS
            self.phase_left = COMBO_INTRO_SECONDS
            if self.is_curse:
                self.curse_kind, self.combo_sequence, clue = new_curse(
                    self.rng, self.curse_kind_option)
                if self.curse_kind == 'forbidden':
                    self.curse_decoy, self.curse_prompt = clue.split('|', 1)
                else:
                    self.curse_decoy = clue
                self.combo_total = len(self.combo_sequence)
                intro_time = (OBLIVIATE_PREVIEW_SECONDS if self.curse_kind == 'obliviate'
                              else 3.3)
                self.phase_until = now + intro_time
                self.phase_left = intro_time
                self.last_message = f'{CURSE_NAMES[self.curse_kind]}! +3 OR NOTHING!'
            else:
                self.combo_total = combo_length(self.score)
                # Reveal the full safe combo sequence only after PREPARE.
                self.combo_sequence = safe_combo_sequence(self.rng, self.combo_total)
                self.last_message = 'STUDY THE FULL COMBO! +5 OR NOTHING!'
            self.target = ''
            return
        # Reveal ordinary spell ONLY when the 10-second cast timer begins.
        self.target = self._draw()
        self.phase = 'active'
        self.started = now
        self.deadline = now + ROUND_SECONDS
        self.countdown = ROUND_SECONDS
        self.phase_left = ROUND_SECONDS
        self.last_message = 'CAST NOW!'
        self.idle_progress = 0.0

    def start_combo_step(self, now: float) -> None:
        # The full sequence is already visible from the combo intro onward.
        if not self.combo_sequence:
            self.combo_sequence = safe_combo_sequence(self.rng, self.combo_total)
        self.target = self.combo_sequence[self.combo_index]
        self.phase = 'combo_active'
        self.started = now
        self.deadline = now + COMBO_CAST_SECONDS
        self.countdown = COMBO_CAST_SECONDS
        self.phase_left = COMBO_CAST_SECONDS
        self.last_message = (f'{"CURSE" if self.is_curse else "COMBO"} '
                             f'LINK {self.combo_index + 1}/{self.combo_total}: CAST NOW!')
        self.idle_progress = 0.0

    def advance_combo_if_ready(self, now: float, ready: bool) -> bool:
        """Advance instantly when the wand is *actually* armed, not at link success.

        The previous ML window consumes about two seconds. Starting the next
        seven-second clock before the IMU settles unfairly steals cast time.
        A minimal .16s quiet handoff prevents treating the same movement as
        two separate casts; otherwise no forced gap is imposed.
        """
        if (self.phase == 'combo_rearm' and ready and
                now - self.combo_rearm_started >= COMBO_REARM_MIN_SECONDS):
            self.start_combo_step(now)
            self.last_message = f'LINK {self.combo_completed}/{self.combo_total} CLEAR! NEXT: CAST NOW!'
            return True
        return False

    def finish_combo(self, now: float, won: bool, reason: str = '') -> None:
        self.finished_rounds += 1
        self.combo_won = won
        if self.is_curse and self.curse_kind == 'siren' and not won and self.siren_music_active:
            self.cleanup_siren = True
            self.siren_music_active = False
        self.phase = 'combo_result'
        self.phase_until = now + COMBO_RESULT_SECONDS
        self.phase_left = COMBO_RESULT_SECONDS
        self.countdown = 0.0
        self.idle_progress = 0.0
        if won:
            reward = CURSE_REWARD_QUARTERS if self.is_curse else COMBO_REWARD_QUARTERS
            self.score_quarters += reward
            self.successes += 1
            self.perfects += 1
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
            self.last_message = ('CURSE DISPELLED! +3.00' if self.is_curse
                                 else 'LEGENDARY COMBO! +5.00')
        else:
            self.streak = 0
            self.last_message = (reason or ('CURSE BROKEN' if self.is_curse else 'COMBO BROKEN')) + '! +0.00'

    def expire_if_due(self, now: float) -> bool:
        if self.phase not in ('active', 'combo_active'):
            return False
        self.countdown = max(0.0, self.deadline - now)
        self.phase_left = self.countdown
        if now < self.deadline:
            return False
        if self.phase == 'combo_active':
            self.finish_combo(now, False, 'CURSE TIME UP' if self.is_curse else 'COMBO TIME UP')
        else:
            self.finished_rounds += 1
            self.streak = 0
            self.phase = 'result'
            self.phase_until = now + RESULT_SECONDS
            self.phase_left = RESULT_SECONDS
            self.last_message = 'TIME UP! +0.00'
        return True

    def begin_retry(self, now: float, message: str) -> None:
        """Pause scoring/time while the player resets the wand for another try."""
        self.countdown = max(0.0, self.deadline - now)
        self.phase = 'retry'
        self.phase_until = now + RETRY_SECONDS
        self.phase_left = RETRY_SECONDS
        self.last_message = message
        self.idle_progress = 0.0

    def cast(self, label: str, confidence: float, now: float) -> str | None:
        """Normal rounds: failures cost 0.25 with recovery and retries.

        Combo rounds: one wrong, unclear, or late cast ends the entire bonus;
        every *correct* link immediately returns its ML label for UDP dispatch.
        """
        self.expire_if_due(now)
        if self.phase not in ('active', 'combo_active'):
            return None
        label = str(label).lower()
        self.last_cast = SPELLS[label][0] if label in SPELLS else label.upper()
        self.confidence = confidence

        if self.phase == 'combo_active':
            if label != self.target:
                self.finish_combo(now, False,
                    'UNCLEAR SPELL' if label == 'unrecognized' else 'WRONG SPELL')
                return None
            # A correctly completed step always fires its physical receiver action
            # right away, not only after the 5-point combo has been won.
            successful_spell = self.target
            if self.is_curse and self.curse_kind == 'siren':
                if successful_spell == 'right':
                    self.siren_music_active = True
                elif successful_spell == 'left':
                    self.siren_music_active = False
            self.combo_completed += 1
            if self.combo_completed == self.combo_total:
                self.finish_combo(now, True)
            else:
                self.combo_index += 1
                if self.combo_link_seconds > 0:
                    # Optional relaxed mode: retain the original recovery pause.
                    self.phase = 'combo_link'
                    self.phase_until = now + self.combo_link_seconds
                    self.phase_left = self.combo_link_seconds
                    self.target = self.combo_sequence[self.combo_index]
                    self.last_message = f'LINK {self.combo_completed}/{self.combo_total} CLEAR! RESET WAND.'
                else:
                    # No arbitrary interval. Reveal the next instruction now,
                    # but pause the timer until the IMU has settled and re-armed.
                    self.phase = 'combo_rearm'
                    self.combo_rearm_started = now
                    self.phase_until = now + COMBO_REARM_GRACE_SECONDS
                    self.phase_left = COMBO_REARM_GRACE_SECONDS
                    self.target = self.combo_sequence[self.combo_index]
                    self.countdown = COMBO_CAST_SECONDS
                    self.last_message = (f'LINK {self.combo_completed}/{self.combo_total} CLEAR! '
                                         'STEADY WAND TO START NEXT!')
            return successful_spell

        if label != self.target:
            self.misses += 1
            if label == 'unrecognized':
                reason = 'UNCLEAR CAST'
            elif label == 'moving' and self.target == 'idle':
                reason = 'MOVED DURING IMMOBILUS'
            elif label == 'idle':
                reason = 'NO SPELL DETECTED'
            else:
                reason = 'WRONG SPELL'
            self.begin_retry(now, f'{reason}! NEXT +{self.available_points:.2f}')
            return None

        quarters = max(0, 4 - self.misses)
        self.score_quarters += quarters
        self.finished_rounds += 1
        self.successes += 1
        self.streak += 1
        self.best_streak = max(self.streak, self.best_streak)
        if self.misses == 0:
            self.perfects += 1
        self.last_message = f'{"PERFECT!" if not self.misses else "SPELL HIT!"} +{quarters / 4:.2f}'
        self.phase = 'result'
        self.phase_until = now + RESULT_SECONDS
        self.phase_left = RESULT_SECONDS
        self.countdown = 0.0
        self.idle_progress = 0.0
        return self.target

    def skip_intro(self, now: float) -> None:
        if self.phase == 'intro':
            self.next_round(now)

    def update(self, now: float) -> None:
        if self.phase == 'intro':
            self.phase_left = max(0.0, self.phase_until - now)
            if now >= self.phase_until:
                self.next_round(now)
        elif self.phase == 'ready':
            self.phase_left = max(0.0, self.phase_until - now)
            if now >= self.phase_until:
                self.start_casting(now)
        elif self.phase in ('active', 'combo_active'):
            self.expire_if_due(now)
        elif self.phase == 'retry':
            self.phase_left = max(0.0, self.phase_until - now)
            if now >= self.phase_until:
                # The round's normal 10s budget pauses during recovery.
                # Guarantee time for one full 2s ML recast after any recovery.
                self.countdown = max(self.countdown, MIN_RECAST_TIME)
                self.phase = 'active'
                self.deadline = now + self.countdown
                self.last_message = 'RE-ARMED - CAST AGAIN!'
                self.idle_progress = 0.0
        elif self.phase == 'combo_intro':
            self.phase_left = max(0.0, self.phase_until - now)
            if now >= self.phase_until:
                self.start_combo_step(now)
        elif self.phase == 'combo_rearm':
            self.phase_left = max(0.0, self.phase_until - now)
            # Safety net: never strand gameplay if no stable-wand event arrives.
            # The 7-second cast timer begins after this grace period, even when
            # the player has not yet rested long enough to arm the ML trigger.
            if now >= self.phase_until:
                self.start_combo_step(now)
                self.last_message = 'RE-ARM TIME OVER: CAST NOW!'
        elif self.phase == 'combo_link':
            self.phase_left = max(0.0, self.phase_until - now)
            if now >= self.phase_until:
                self.start_combo_step(now)
        elif self.phase in ('result', 'combo_result'):
            self.phase_left = max(0.0, self.phase_until - now)
            if now >= self.phase_until:
                self.next_round(now)


def curse_visible_instruction(state: GameState) -> tuple[str, str]:
    """What to show players during active curse steps (no hidden-answer leaks)."""
    if state.curse_kind == 'mirror':
        return ('INVERT ' + SPELLS[state.curse_decoy][0], 'CAST THE OPPOSITE')
    if state.curse_kind == 'obliviate':
        return (f'SPELL {state.combo_index + 1}/{state.combo_total}', 'CAST FROM MEMORY')
    if state.curse_kind == 'forbidden':
        return ('PROMPT ' + SPELLS[state.curse_prompt][0],
                'AVOID ' + SPELLS[state.curse_decoy][0] + ' / FREEZE IF SHOWN')
    if state.curse_kind in ('stasis', 'siren'):
        return (SPELLS[state.target][0], 'HOLD STILL' if state.target == 'idle'
                else SPELLS[state.target][2])
    return ('---', '---')


def _safe_font(size: int):
    from PIL import ImageFont
    for name in ('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
                 '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'):
        if os.path.isfile(name):
            return ImageFont.truetype(name, size)
    return ImageFont.load_default()


class MiniTFT:
    """Use the exact known-good Lab 2 Mini PiTFT pinout on Raspberry Pi 5."""
    def __init__(self, profile: str = '240x135'):
        import board
        import digitalio
        from adafruit_rgb_display import st7789
        from PIL import Image, ImageDraw

        self.profile = profile
        self.width, self.height = (240, 135) if profile == '240x135' else (240, 240)
        self.rotation = 90 if profile == '240x135' else 180
        self.cs = digitalio.DigitalInOut(board.D5)   # NOT CE0: see Lab 2 screen_test.py
        self.dc = digitalio.DigitalInOut(board.D25)
        self.backlight = None
        if profile == '240x135':
            kwargs = dict(width=135, height=240, x_offset=53, y_offset=40)
        else:
            kwargs = dict(width=240, height=240, x_offset=0, y_offset=80)
        self.display = st7789.ST7789(board.SPI(), cs=self.cs, dc=self.dc,
                                     rst=None, baudrate=24000000, **kwargs)
        self.image = Image.new('RGB', (self.width, self.height), '#0e1024')
        self.draw = ImageDraw.Draw(self.image)
        self.font_small = _safe_font(11 if self.height == 135 else 14)
        self.font_label = _safe_font(13 if self.height == 135 else 17)
        self.font_big = _safe_font(26 if self.height == 135 else 32)
        self.font_score = _safe_font(14 if self.height == 135 else 20)
        try:
            self.backlight = digitalio.DigitalInOut(board.D22)
            self.backlight.switch_to_output(value=True)
        except (OSError, RuntimeError, ValueError):
            self.backlight = None

    def center(self, text: str, y: int, font, color: str) -> None:
        box = self.draw.textbbox((0, 0), text, font=font)
        self.draw.text(((self.width - (box[2] - box[0])) // 2, y),
                       text, font=font, fill=color)

    def render_combo(self, state: GameState) -> None:
        """Show *all* combo links, highlighting the current step and clears.

        This purposely uses one simple row of compact labels on the 240x135
        display so that even six-action combos fit without scrolling.
        """
        w, h = self.width, self.height
        compact = h == 135
        d = self.draw
        d.rectangle((0, 0, w, h), fill='#290e19' if state.is_curse else '#180c2a')
        d.rectangle((0, 0, w, 19 if compact else 29), fill='#841e40' if state.is_curse else '#4a1658')
        d.text((7, 3), 'CURSED TRIAL +3' if state.is_curse else 'ARCANE CHAIN +5',
               font=self.font_small, fill='#fff092')
        d.text((w-47, 3), f'{state.combo_completed}/{state.combo_total}',
               font=self.font_small, fill='#b6fef1')
        sequence = state.combo_sequence
        if sequence:
            gap = 3
            bar_top = 23 if compact else 42
            bar_height = 20 if compact else 34
            block_w = (w - 14 - gap * (len(sequence)-1)) // len(sequence)
            chips = {'lumos':'UP', 'nox':'DOWN', 'right':'RIGHT',
                     'left':'LEFT', 'idle':'STILL', 'alohomora':'CIRC'}
            for i, key in enumerate(sequence):
                x = 7 + i * (block_w + gap)
                complete = i < state.combo_completed
                active = i == state.combo_index and state.phase != 'combo_result'
                bg = '#267d66' if complete else '#dfaf3e' if active else '#40304f'
                fg = '#ffffff' if complete else '#181029' if active else '#c4bad6'
                d.rectangle((x, bar_top, x + block_w - 1, bar_top + bar_height),
                            fill=bg, outline='#fff5b7' if active else bg, width=1)
                tag = ('OK' if complete else
                       '???' if not curse_step_visible(state, i) else
                       'HEX' if state.is_curse and state.curse_kind == 'mirror' else
                       'TRAP' if state.is_curse and state.curse_kind == 'forbidden' else
                       chips[key])
                font = self.font_small
                bbox = d.textbbox((0,0), tag, font=font)
                if bbox[2]-bbox[0] > block_w-2:
                    tag = {'DOWN':'DN', 'RIGHT':'RT', 'LEFT':'LT',
                           'STILL':'ST', 'CIRC':'CR'}.get(tag, tag)
                    bbox = d.textbbox((0,0), tag, font=font)
                d.text((x + max(1,(block_w - (bbox[2]-bbox[0]))//2),
                        bar_top + (3 if compact else 8)), tag, font=font, fill=fg)

        if state.phase == 'combo_result':
            name = (('DISPELLED! +3' if state.combo_won else 'CURSE BROKEN')
                    if state.is_curse else
                    ('LEGENDARY! +5' if state.combo_won else 'COMBO BROKEN'))
            instruction = ('CURSE CLEARED' if state.combo_won and state.is_curse else
                           'FULL CHAIN CLEARED' if state.combo_won else
                           'ONE MISS = NO BONUS')
            color = '#7ef5ba' if state.combo_won else '#ff958c'
            info = f'NEXT ROUND {state.phase_left:.1f}s'
        elif state.phase == 'combo_intro':
            name = CURSE_NAMES[state.curse_kind] if state.is_curse else 'MEMORIZE THE CHAIN'
            instruction = (curse_intro_message(state).replace('\n', ' | ')
                           if state.is_curse else 'FULL PATTERN ABOVE')
            color = '#ffdd83'
            info = f'BEGINS IN {state.phase_left:.1f}s'
        else:
            spec = SPELLS[state.target] if state.target in SPELLS else ('---','','')
            shown, instruction = (curse_visible_instruction(state) if state.is_curse else
                                  (spec[0], spec[2]))
            name = ('NOW: ' if state.phase=='combo_active' else 'NEXT: ') + shown
            color = '#ffdd83'
            if state.phase == 'combo_rearm':
                info = f'LINK OK! HOLD STILL {state.phase_left:.1f}s'
            elif state.phase == 'combo_link':
                info = f'LINK OK! RESET {state.phase_left:.1f}s'
            else:
                info = (f'HOLD {int(state.idle_progress*100)}%   {state.countdown:.1f}s'
                        if state.target == 'idle' else f'CAST NOW  {state.countdown:.1f}s')
        y0 = 48 if compact else 94
        self.center(name[:25], y0, self.font_label, color)
        self.center(instruction[:32], y0 + (18 if compact else 30),
                    self.font_small, '#a7eefa')
        self.center(info[:34], y0 + (33 if compact else 58),
                    self.font_small, '#fff1b5')
        bar_y = 101 if compact else 177
        d.rectangle((8, bar_y, w-8, bar_y+6), fill='#3a2d4b')
        if state.phase == 'combo_active':
            fraction = state.countdown / COMBO_CAST_SECONDS
        elif state.phase == 'combo_rearm':
            fraction = state.phase_left / COMBO_REARM_GRACE_SECONDS
        elif state.phase == 'combo_intro':
            fraction = state.phase_left / (OBLIVIATE_PREVIEW_SECONDS if state.is_curse and
                                          state.curse_kind == 'obliviate' else
                                          3.3 if state.is_curse else COMBO_INTRO_SECONDS)
        elif state.phase == 'combo_link':
            fraction = state.phase_left / max(.01, state.combo_link_seconds)
        else:
            fraction = state.phase_left / COMBO_RESULT_SECONDS
        d.rectangle((8,bar_y,8+int((w-16)*max(0,min(1,fraction))),bar_y+6),
                    fill='#ffd169')
        d.text((8, 111 if compact else 200), f'SCORE {state.score:.2f}',
               font=self.font_small, fill='#fff1b5')
        d.text((w-68, 111 if compact else 200), 'LOCAL' if state.local_only else 'LIVE',
               font=self.font_small, fill='#b2f5dd')
        footer = (f'LINK {state.combo_completed}/{state.combo_total} CLEARED'
                  if state.phase != 'combo_result' else
                  (f'BONUS +{3 if state.is_curse else 5} EARNED' if state.combo_won else 'BONUS +0'))
        self.center(footer, 123 if compact else 229, self.font_small, '#c8bbdc')
        self.display.image(self.image, self.rotation)

    def render(self, state: GameState, demo: bool = False) -> None:
        if state.phase.startswith('combo_'):
            return self.render_combo(state)
        w, h = self.width, self.height
        d = self.draw
        combo = state.phase.startswith('combo_')
        palette = ('#280d42', '#45104d') if combo else ('#101126', '#30224e')
        d.rectangle((0, 0, w, h), fill=palette[0])
        d.rectangle((0, 0, w - 1, 19), fill=palette[1])
        if combo:
            # Animated neon border and sparkle field: zero extra dependencies.
            tick = int(time.monotonic() * 1.6)  # gentle shimmer, no strobe
            accent = ('#ffdd57', '#ff6bdc', '#60f3fa')[tick % 3]
            d.rectangle((1, 1, w - 2, h - 2), outline=accent, width=2)
            for k in range(9):
                x = 12 + ((k * 71 + tick * (k % 3 + 1) * 11) % (w - 24))
                y = 23 + ((k * 29 + tick * 7) % max(1, h - 48))
                d.line((x-2, y, x+2, y), fill=accent, width=1)
                d.line((x, y-2, x, y+2), fill=accent, width=1)
            d.text((8, 2), '*** ARCANE COMBO ***', font=self.font_small, fill='#fff1a8')
            d.text((w - 64, 2), f'{state.combo_completed}/{state.combo_total}',
                   font=self.font_small, fill='#ffffff')
        else:
            d.text((7, 2), 'SPELLCASTER' if state.local_only else 'SPELLCASTER ARCADE', font=self.font_small, fill='#f6e5ff')
            d.text((w - 56, 2), f'#{state.round_number:03d}',
                   font=self.font_small, fill='#f3d86a')
        if state.local_only:
            # Small persistent status marker; don't obscure the combo count.
            d.text((w - 101, 2), 'LOCAL', font=self.font_small, fill='#88f5d4')

        if state.phase == 'intro':
            y = 21 if h == 135 else 38
            self.center('LEARN YOUR SPELLS', y, self.font_label, '#f9d76d')
            y += 16 if h == 135 else 25
            for label in SPELLS:
                name, _, hint = SPELLS[label]
                d.text((9, y), f'{name:<11} {hint}', font=self.font_small, fill='#dce7fa')
                y += 12 if h == 135 else 23
            self.center(f'GAME STARTS IN {state.phase_left:.0f}s',
                        116 if h == 135 else 201, self.font_small, '#8eefd0')
            self.display.image(self.image, self.rotation)
            return

        secret = state.phase in ('ready', 'combo_intro', 'combo_link')
        if secret:
            if state.phase == 'combo_intro':
                name, effect, hint = '5 POINTS!', 'ONE MISS = GAME OVER', 'CHAIN INCOMING'
            elif state.phase == 'combo_link':
                name, effect, hint = 'LINKED!', 'NEXT SPELL: ???', 'RESET YOUR WAND'
            else:
                name, effect, hint = '???', 'MYSTERY SPELL', 'HOLD WAND STILL'
        elif state.phase == 'combo_result':
            name, effect, hint = ('LEGENDARY!', '+5.00 POINTS', 'COMBO CLEARED') if state.combo_won else \
                                 ('BROKEN!', '+0.00 POINTS', 'COMBO FAILED')
        else:
            name, effect, hint = SPELLS[state.target]
        name_font = self.font_label if len(name) >= 11 else self.font_big
        self.center(name, 23 if h == 135 else 41, name_font,
                    '#fff174' if combo else '#f9d76d')
        self.center(hint, 54 if h == 135 else 81, self.font_label, '#9defff')
        self.center(effect, 70 if h == 135 else 107, self.font_small, '#d0c6e7')

        if state.phase == 'ready':
            msg, color = f'GET READY {state.phase_left:.1f}s', '#87bcff'
        elif state.phase == 'active':
            msg = (f'HOLD STILL {int(state.idle_progress*100)}% {state.countdown:.1f}s'
                   if state.target == 'idle' else f'CAST NOW! {state.countdown:.1f}s')
            color = '#7bedc0'
        elif state.phase == 'retry':
            msg, color = f'RESET WAND {state.phase_left:.1f}s', '#ffb87a'
        elif state.phase == 'combo_intro':
            msg, color = f'COMBO STARTS {state.phase_left:.1f}s', '#ff73dc'
        elif state.phase == 'combo_active':
            msg = (f'FREEZE {int(state.idle_progress*100)}%  {state.countdown:.1f}s'
                   if state.target == 'idle' else
                   f'CAST {state.combo_index+1}/{state.combo_total}  {state.countdown:.1f}s')
            color = '#ffec84'
        elif state.phase == 'combo_link':
            msg, color = f'RELOAD WAND {state.phase_left:.1f}s', '#ffba85'
        else:
            msg, color = state.last_message, '#ffb87a' if not state.combo_won else '#7bedc0'
        self.center(msg[:30], 84 if h == 135 else 141, self.font_small, color)

        bar_y = 98 if h == 135 else 171
        d.rectangle((8, bar_y, w-8, bar_y+6), fill='#37334c')
        if state.phase == 'ready':
            progress = state.phase_left / READY_SECONDS
        elif state.phase in ('active', 'combo_active'):
            progress = state.countdown / (COMBO_CAST_SECONDS if combo else ROUND_SECONDS)
        elif state.phase == 'retry':
            progress = state.phase_left / RETRY_SECONDS
        elif state.phase == 'combo_intro':
            progress = state.phase_left / COMBO_INTRO_SECONDS
        elif state.phase == 'combo_link':
            progress = state.phase_left / max(0.01, state.combo_link_seconds)
        elif state.phase in ('result', 'combo_result'):
            progress = state.phase_left / (COMBO_RESULT_SECONDS if combo else RESULT_SECONDS)
        else:
            progress = 0
        progress = max(0., min(1., progress))
        d.rectangle((8, bar_y, 8 + int((w-16)*progress), bar_y+6),
                    fill='#ff68c1' if combo else '#5be3b5')
        d.text((8, 107 if h == 135 else 193), f'PTS {state.score:.2f}',
               font=self.font_score, fill='#f9d76d')
        d.text((148, 107 if h == 135 else 193),
               f'BONUS +5' if combo else f'STR x{state.streak}',
               font=self.font_small, fill='#9adfff')
        footer = (f'COMBO {state.combo_completed}/{state.combo_total} | ONE CHANCE' if combo
                  else f'+{state.available_points:.2f} POSSIBLE | MISS {state.misses}'
                  if state.phase == 'active' else
                  'HOLD STILL UNTIL CAST NOW' if state.phase == 'ready' else
                  'REPOSITION, THEN HOLD STILL' if state.phase == 'retry' else
                  'REST WAND, NEXT SPELL SOON')
        if state.local_only:
            last = state.last_effect.split(': ', 1)[-1] if state.last_effect != '---' else 'WAITING'
            footer = 'LOCAL ONLY: ' + last
        self.center(footer[:39], 121 if h == 135 else 224,
                    self.font_small, '#bab5d8')
        self.display.image(self.image, self.rotation)

    def close(self) -> None:
        # Release TFT pins before piscreen.service is restored by the wrapper.
        for attr in ('backlight', 'cs', 'dc'):
            pin = getattr(self, attr, None)
            if pin is not None:
                try:
                    pin.deinit()
                except Exception:
                    pass


class TerminalUI:
    def __init__(self):
        self.tty = sys.stdout.isatty()
        self.last_signature = None

    def render(self, state: GameState, demo: bool = False) -> None:
        sig = (state.round_number, state.target, state.phase,
               int(state.phase_left*5), state.misses, state.last_message,
               state.last_cast, state.score_quarters, state.combo_completed,
               state.combo_index, state.combo_won)
        if not self.tty and sig == self.last_signature:
            return
        self.last_signature = sig
        if self.tty:
            sys.stdout.write('\033[2J\033[H')
        moves = '\n'.join(
            f'    {i}. {SPELLS[key][0]:<12} {SPELLS[key][2]:<15} -> {SPELLS[key][1]}'
            for i, key in enumerate(SPELLS, start=1))
        if state.phase == 'intro':
            stage = f'WELCOME - LEARN YOUR MOVES ({state.phase_left:.1f}s)'
            prompt = 'Hold the wand still between casts.'
        elif state.phase == 'ready':
            stage = f'ROUND {state.round_number}: PREPARE ({state.phase_left:.1f}s)'
            prompt = 'The next event is SECRET until the countdown ends.'
        elif state.phase == 'active':
            stage = f'ROUND {state.round_number}: CAST NOW! ({state.countdown:.1f}s)'
            prompt = 'Freeze for IMMOBILUS; otherwise cast one full 2s ML window.'
        elif state.phase == 'retry':
            stage = f'ROUND {state.round_number}: RESET ({state.phase_left:.1f}s)'
            prompt = f'Timer paused at {state.countdown:.1f}s. Readjust and try again.'
        elif state.phase == 'combo_intro':
            stage = (f'***** {CURSE_NAMES[state.curse_kind]} +3.00 *****'
                     if state.is_curse else
                     f'***** ARCANE COMBO!  +5.00 POINTS!  ({state.phase_left:.1f}s) *****')
            prompt = (CURSE_RULES[state.curse_kind] + ' | ONE MISTAKE = ZERO BONUS!'
                      if state.is_curse else
                      f'{state.combo_total} CONTROLLED MOVES; FULL PATTERN BELOW. ONE MISS BREAKS THE COMBO!')
        elif state.phase == 'combo_active':
            stage = (f'***** {"CURSE" if state.is_curse else "COMBO"} '
                     f'{state.combo_index+1}/{state.combo_total}: CAST NOW! ({state.countdown:.1f}s) *****')
            prompt = 'GENTLE CAST. THE CLOCK RUNS ONLY WHEN YOU CAN BEGIN!'
        elif state.phase == 'combo_rearm':
            stage = (f'***** LINK {state.combo_completed}/{state.combo_total} CLEARED! '
                     f'ARM NEXT ({state.phase_left:.1f}s) *****')
            prompt = 'NEXT SPELL SHOWN. HOLD WAND STILL BRIEFLY TO START ITS CLOCK.'
        elif state.phase == 'combo_link':
            stage = f'***** COMBO LINK {state.combo_completed}/{state.combo_total} CLEARED! *****'
            prompt = f'RESET WAND ({state.phase_left:.1f}s); NEXT SPELL IS SHOWN BELOW.'
        elif state.phase == 'combo_result':
            stage = (('***** CURSE DISPELLED +3.00! *****' if state.combo_won else
                      '***** CURSE BROKEN +0.00 *****') if state.is_curse else
                     ('***** LEGENDARY COMBO +5.00! *****' if state.combo_won else
                      '***** COMBO BROKEN +0.00 *****'))
            prompt = 'Return to standard spellcasting after this result.'
        else:
            stage = f'ROUND {state.round_number}: RESULT ({state.phase_left:.1f}s)'
            prompt = 'Relax and reset your grip.'
        if state.phase == 'ready':
            name, effect, hint = ('???', 'MYSTERY', 'HOLD STILL')
        elif state.phase == 'combo_intro' and state.combo_sequence:
            name, effect, hint = ((CURSE_NAMES[state.curse_kind], 'ONE MISS = ZERO',
                                   curse_intro_message(state)) if state.is_curse else
                                  ('CHAIN PREVIEW', 'STUDY ALL SPELLS', 'FULL COMBO BELOW'))
        elif state.phase in ('active','retry','result','combo_active','combo_rearm','combo_link') and state.target in SPELLS:
            if state.is_curse:
                name, hint = curse_visible_instruction(state)
                effect = 'CURSE LINK'
            else:
                name, effect, hint = SPELLS[state.target]
        elif state.phase == 'combo_result':
            name, effect, hint = (('CURSE DISPELLED' if state.combo_won else 'CURSE FAILED',
                                   '+3 POINTS' if state.combo_won else '+0 POINTS', '---')
                                  if state.is_curse else
                                  ('COMBO COMPLETE' if state.combo_won else 'COMBO FAILED',
                                   'BONUS', '---'))
        else:
            name, effect, hint = ('---','','')
        if state.phase == 'ready':
            fraction = state.phase_left / READY_SECONDS
        elif state.phase == 'active':
            fraction = state.countdown / ROUND_SECONDS
        elif state.phase == 'combo_active':
            fraction = state.countdown / COMBO_CAST_SECONDS
        elif state.phase == 'retry':
            fraction = state.phase_left / RETRY_SECONDS
        elif state.phase == 'combo_intro':
            fraction = state.phase_left / (OBLIVIATE_PREVIEW_SECONDS if state.is_curse and
                                          state.curse_kind == 'obliviate' else
                                          3.3 if state.is_curse else COMBO_INTRO_SECONDS)
        elif state.phase == 'combo_rearm':
            fraction = state.phase_left / COMBO_REARM_GRACE_SECONDS
        elif state.phase == 'combo_link':
            fraction = state.phase_left / max(0.01, state.combo_link_seconds)
        elif state.phase == 'combo_result':
            fraction = state.phase_left / COMBO_RESULT_SECONDS
        elif state.phase == 'result':
            fraction = state.phase_left / RESULT_SECONDS
        else:
            fraction = 1
        progress = '#' * int(max(0.,min(1.,fraction))*24)
        if state.phase.startswith('combo_') and state.combo_sequence:
            pattern = '\n'.join(
                f'    [{"OK" if i < state.combo_completed else ">>" if i == state.combo_index and state.phase != "combo_result" else "  "}] '
                f'{i+1}. {"MEMORY SPELL" if not curse_step_visible(state, i) else "MIRROR THE PROMPT" if state.is_curse and state.curse_kind == "mirror" else "FORBIDDEN TRAP" if state.is_curse and state.curse_kind == "forbidden" else SPELLS[spell][0]:<18} - '
                f'{"RECALL IT" if not curse_step_visible(state, i) else "CAST OPPOSITE" if state.is_curse and state.curse_kind == "mirror" else SPELLS[spell][2]}'
                for i, spell in enumerate(state.combo_sequence))
            bonus = (f'{"CURSE TRIAL" if state.is_curse else "FULL COMBO PATTERN"} '
                     f'({state.combo_completed}/{state.combo_total} cleared):\n'
                     f'{pattern}\n  REWARD: +{3 if state.is_curse else 5} ONLY IF PERFECT\n')
        else:
            bonus = ''

        frame = '=' if not state.phase.startswith('combo_') else '*'
        msg = f"""
  +{frame*65}+
  |                       SPELLCASTER ARCADE                       |
  +{frame*65}+
  YOUR SPELLBOOK:
{moves}

  {stage}
  REQUESTED: {name}  |  HOW: {hint}  |  EFFECT: {effect}
  [{progress:<24}]  {prompt}

  {bonus}  {state.last_message}
  LAST RECOGNIZED: {state.last_cast} ({state.confidence:.0%})
  OUTPUT: {state.last_effect}  |  {'LOCAL - NO RECEIVER' if state.local_only else 'LIVE RECEIVER'}
  SCORE: {state.score:.2f}  |  STREAK: {state.streak}  |  BEST: {state.best_streak}
  COMPLETED: {state.finished_rounds}  |  PERFECT CASTS: {state.perfects}
  RANK: {title_for(state.streak)}

  STANDARD: 10s; miscasts -0.25; recovery pauses timer.
  COMBO: full pattern shown; sensor re-arms between links; one miss ends bonus.
  CURSE: Mirror / Obliviate / Immobulus / Forbidden / Siren. +3 flawless.
  {'DEMO: keys 1-6 cast, SPACE skip intro, q quit' if demo else 'CAST WHEN PROMPTED | Ctrl+C quits'}
"""
        if self.tty and state.phase.startswith('combo_'):
            # ANSI arcade-purple for terminals with color; no extra library.
            msg = ('\033[1;31m' if state.is_curse else '\033[1;35m') + msg + '\033[0m'
        sys.stdout.write(msg)
        sys.stdout.flush()


class KeyboardDemo:
    def __init__(self):
        self.fd = None
        self.restore = None

    def __enter__(self):
        if sys.stdin.isatty():
            import termios
            import tty
            self.fd = sys.stdin.fileno()
            self.restore = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
        return self

    def __exit__(self, *_):
        if self.fd is not None:
            import termios
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.restore)

    def poll(self) -> str | None:
        if select.select([sys.stdin], [], [], 0)[0]:
            ch = os.read(sys.stdin.fileno(), 1).decode('utf8', errors='ignore')
            if ch == 'q':
                raise KeyboardInterrupt
            if ch == ' ':
                return '__skip_intro__'
            return KEYS.get(ch)
        return None


class MLReader:
    """Motion starts one 2s model window; does not classify using thresholds."""
    def __init__(self, args):
        import joblib
        import pandas as pd
        from train_gestures import extract_features
        from imu_sender import find_sensor
        bundle = joblib.load(Path(__file__).with_name('spellcaster_model.joblib'))
        self.model = bundle['model']
        self.columns = bundle['columns']
        self.seconds = float(bundle['window_seconds'])
        if not set(SPELLS).issubset(set(self.model.classes_)):
            missing = sorted(set(SPELLS) - set(self.model.classes_))
            raise RuntimeError(f'Model missing required spells: {missing}. Retrain from gesture_data.csv.')
        self.extract_features = extract_features
        self.pd = pd
        self.bus, self.sensor = find_sensor()
        self.min_confidence = args.min_confidence
        self.min_margin = args.min_margin
        self.motion_accel = args.motion_accel
        self.motion_gyro = args.motion_gyro
        self.rearm = args.rearm
        self.state = 'arming'
        self.quiet_since = None
        self.started_at = 0
        self.rows = []
        self.idle_since = None
        self.idle_motion_since = None
        self.idle_progress = 0.0

    def is_moving(self):
        from imu_sender import magnitude
        a = self.sensor.acceleration
        g = self.sensor.gyro
        return (abs(magnitude(a) - 9.81) > self.motion_accel or
                magnitude(g) > self.motion_gyro)

    def poll_idle(self, now: float, hold_seconds: float = IDLE_HOLD_SECONDS) -> tuple[str, float] | None:
        """Hold still for 2.5s, because motion-triggered ML cannot fire on stillness.

        This is a sensor stillness challenge, not a model classification. A
        brief movement burst (~0.15s) must persist before we count a miscast.
        """
        moving = self.is_moving()
        if moving:
            self.idle_since = None
            self.idle_progress = 0.0
            if self.idle_motion_since is None:
                self.idle_motion_since = now
            elif now - self.idle_motion_since >= 0.15:
                self.idle_motion_since = None
                return ('moving', 1.0)
        else:
            self.idle_motion_since = None
            if self.idle_since is None:
                self.idle_since = now
            self.idle_progress = min(1.0, max(0.0, (now - self.idle_since) / hold_seconds))
            if self.idle_progress >= 1.0:
                return ('idle', 1.0)
        return None

    def poll(self, now: float) -> tuple[str, float] | None:
        from imu_sender import magnitude
        accel = self.sensor.acceleration
        gyro = self.sensor.gyro
        moving = abs(magnitude(accel) - 9.81) > self.motion_accel or magnitude(gyro) > self.motion_gyro
        if moving:
            self.quiet_since = None
        elif self.quiet_since is None:
            self.quiet_since = now
        settled = self.quiet_since is not None and now - self.quiet_since >= self.rearm
        if self.state == 'arming' and settled:
            self.state = 'ready'
        if self.state == 'ready' and moving:
            self.state = 'recording'
            self.started_at = now
            self.rows = []
        if self.state != 'recording':
            return None
        ax, ay, az = accel
        gx, gy, gz = gyro
        self.rows.append({'time_s': now - self.started_at,
                          'ax': ax, 'ay': ay, 'az': az, 'gx': gx, 'gy': gy, 'gz': gz})
        if now - self.started_at < self.seconds:
            return None
        rows = self.rows
        self.rows = []
        self.state = 'arming'
        if len(rows) < 30:
            return ('unrecognized', 0.0)
        X = self.pd.DataFrame([self.extract_features(self.pd.DataFrame(rows))],
                              columns=self.columns)
        scores = self.model.predict_proba(X)[0]
        ranked = sorted(zip(self.model.classes_, scores), key=lambda item: -item[1])
        label, conf = ranked[0]
        margin = conf - ranked[1][1] if len(ranked) > 1 else 1.0
        if conf < self.min_confidence or margin < self.min_margin:
            return ('unrecognized', float(conf))
        return (str(label), float(conf))

    def reset_after_round(self):
        # Erase the previous gesture as soon as PREPARE begins.
        self.state = 'arming'
        self.rows = []
        self.quiet_since = None
        self.idle_since = None
        self.idle_motion_since = None
        self.idle_progress = 0.0

    def prepare(self, now: float):
        """Arm while the player gets ready; never record or predict here.

        Having observed a steady wand before the GO signal lets an immediate
        Alohomora circle or flick register on the first real movement.
        """
        from imu_sender import magnitude
        accel = self.sensor.acceleration
        gyro = self.sensor.gyro
        moving = abs(magnitude(accel) - 9.81) > self.motion_accel or magnitude(gyro) > self.motion_gyro
        if moving:
            self.state = 'arming'
            self.quiet_since = None
        else:
            if self.quiet_since is None:
                self.quiet_since = now
            if now - self.quiet_since >= self.rearm:
                self.state = 'ready'

    def begin_round(self):
        """Clear recordings but KEEP the readiness earned during PREPARE."""
        self.rows = []
        self.started_at = 0.0
        self.idle_since = None
        self.idle_motion_since = None
        self.idle_progress = 0.0

    def close(self):
        self.bus.deinit()


def dispatch_success(publisher, label: str, is_combo: bool = False) -> None:
    """Send each completed combo link now, never dispatch a failed cast.

    Force a new sequence number in combos even if an adjacent round happened
    to use the same LED/audio state. A servo command is already repeatable.
    IMMOBILUS has no receiver action.
    """
    from imu_sender import SPELL_ACTIONS
    action = SPELL_ACTIONS.get(label)
    if action:
        if is_combo:
            try:
                publisher.publish(action, force=True)
            except TypeError as exc:
                raise RuntimeError('Run python install_combo.py to update imu_sender.py') from exc
        else:
            publisher.publish(action)


def sync_reader_for_phase(reader, state, now, last_phase, last_combo_index):
    """Re-arm each new combo link, even when continuous links share a phase.

    This is needed because the preceding ML window can finish while the wand
    is still moving. Reset its recording state but do not delay the game: the
    next 0.2-second stable grip can re-arm it naturally.
    """
    rearming = ('ready', 'retry', 'combo_intro', 'combo_link', 'combo_rearm')
    casting = ('active', 'combo_active')
    new_combo_link = (state.is_combo and state.phase == 'combo_active'
                      and last_phase == 'combo_active'
                      and state.combo_index != last_combo_index)
    if (last_phase != state.phase and state.phase in rearming) or new_combo_link:
        reader.reset_after_round()
    if state.phase in rearming:
        reader.prepare(now)
    if (last_phase not in casting and state.phase in casting) or new_combo_link:
        reader.begin_round()
    return new_combo_link


class LocalPublisher:
    """Display-only output sink. This never opens a socket or touches the receiver."""
    def __init__(self):
        self.events = []

    def publish(self, direction, force=False):
        self.events.append(direction)


@manage_piscreen
def _main_loop(args, publisher=None):
    # imu_sender's argparse did not define --demo; default to real ML when
    # launched via python imu_sender.py --mode game.
    demo = bool(getattr(args, 'demo', False))
    terminal = TerminalUI()
    display = None
    reader = None
    state = GameState(now=time.monotonic(),
                      combo_chance=float(getattr(args, 'combo_chance', COMBO_CHANCE)),
                      curse_chance=float(getattr(args, 'curse_chance', CURSE_CHANCE)),
                      curse_kind_option=str(getattr(args, 'curse_kind', 'random')),
                      combo_link_seconds=float(getattr(args, 'combo_gap', COMBO_LINK_SECONDS)),
                      local_only=(demo or bool(getattr(args, 'no_receiver', False))),
                      combo_min_normal=int(getattr(args, 'combo_after', COMBO_MIN_NORMAL)))
    last_screen = 0.0
    last_phase = state.phase
    last_combo_index = state.combo_index
    try:
        if not getattr(args, 'no_display', False):
            try:
                display = MiniTFT(getattr(args, 'tft_size', '240x135'))
                print(f"Mini PiTFT ready ({getattr(args, 'tft_size', '240x135')}).", flush=True)
            except Exception as exc:
                print(f'Mini PiTFT unavailable: {exc}. Continuing in terminal.', file=sys.stderr)
        if not demo:
            reader = MLReader(args)
            print(f'Loaded {reader.seconds:g}s ML windows, {args.min_confidence:.0%} cutoff.', flush=True)
        with KeyboardDemo() if demo else _NoOp() as keyboard:
            while True:
                began = time.monotonic()
                state.update(began)
                # During PREPARE the wand is monitored ONLY for stillness.
                # The player begins ACTIVE already armed, so an immediate circle
                # can count without carrying the previous round's recording.
                if reader is not None:
                    sync_reader_for_phase(reader, state, began, last_phase, last_combo_index)
                # Continuous combos begin the NEXT countdown when the sensor
                # reports ready. Keyboard demo simulates the same brief re-arm.
                ready_for_next = (reader.state == 'ready' if reader is not None else True)
                if state.advance_combo_if_ready(began, ready_for_next):
                    if reader is not None:
                        reader.begin_round()
                last_phase = state.phase
                last_combo_index = state.combo_index

                prediction = None
                if demo:
                    key = keyboard.poll()  # Still allow q during intermission.
                    if key == '__skip_intro__':
                        state.skip_intro(time.monotonic())
                    elif state.phase in ('active','combo_active'):
                        prediction = (key, 1.0) if key else None
                elif state.phase in ('active','combo_active'):
                    if state.target == 'idle':
                        prediction = reader.poll_idle(
                            began, STASIS_HOLD_SECONDS if state.is_curse and
                            state.curse_kind == 'stasis' else IDLE_HOLD_SECONDS)
                        state.idle_progress = reader.idle_progress
                    else:
                        prediction = reader.poll(began)

                # Inference may take time; never award after a 10s deadline.
                current_time = time.monotonic()
                state.update(current_time)
                if prediction:
                    label, conf = prediction
                    success = state.cast(label, conf, current_time)
                    if success:
                        if publisher is not None:
                            dispatch_success(publisher, success, is_combo=state.is_combo)
                        effect = SPELLS[success][1]
                        state.last_effect = (f'LOCAL ONLY: {effect}' if state.local_only
                                             else f'COMMAND QUEUED: {effect}')

                # If a Siren trial fails after the music starts, turn it off.
                if state.cleanup_siren:
                    if publisher is not None:
                        publisher.publish('LEFT', force=True)
                    state.last_effect = ('LOCAL ONLY: MUSIC OFF (CURSE FAILED)' if state.local_only
                                         else 'COMMAND QUEUED: MUSIC OFF (CURSE FAILED)')
                    state.cleanup_siren = False

                # A retry begins only AFTER the classification result. On the
                # next loop, erase its old two-second window and start arming.
                if current_time - last_screen >= .20:
                    terminal.render(state, demo)
                    if display is not None:
                        try:
                            display.render(state, demo)
                        except Exception as exc:
                            print(f'LCD disconnected: {exc}; terminal continuing.', file=sys.stderr)
                            display.close()
                            display = None
                    last_screen = current_time
                time.sleep(max(0, 0.02 - (time.monotonic() - began)))
    finally:
        # Never leave the special Siren soundtrack running after Ctrl+C or a crash.
        # Only stop it if THIS game started it and its stop command has not run.
        if state.is_curse and state.curse_kind == 'siren' and state.siren_music_active:
            if publisher is not None:
                try:
                    publisher.publish('LEFT', force=True)
                except (OSError, RuntimeError, TypeError) as exc:
                    print(f'[SIREN] Could not queue cleanup: {exc}', file=sys.stderr)
            state.siren_music_active = False
        if reader is not None:
            reader.close()
        if display is not None:
            display.close()
        print(f'\nGAME OVER - {state.score:.2f} points, {state.successes} successful rounds, best streak {state.best_streak}.', flush=True)


class _NoOp:
    def __enter__(self):
        return None
    def __exit__(self, *_):
        return False


def run_game(sock, args):
    """Launch live-UDP or real-IMU local-only gameplay using the same game."""
    if not 0 <= float(getattr(args, 'combo_chance', COMBO_CHANCE)) <= 1:
        raise ValueError('combo-chance must be between 0 and 1')
    if not 0 <= float(getattr(args, 'curse_chance', CURSE_CHANCE)) <= 1:
        raise ValueError('curse-chance must be between 0 and 1')
    if int(getattr(args, 'combo_after', COMBO_MIN_NORMAL)) < 0:
        raise ValueError('combo-after must be at least zero')
    if not 0 <= float(getattr(args, 'combo_gap', COMBO_LINK_SECONDS)) <= 3:
        raise ValueError('combo-gap must be between 0 and 3 seconds')
    if getattr(args, 'no_receiver', False):
        print('LOCAL MODE: real IMU + ML + TFT; physical output is simulated.', flush=True)
        _main_loop(args, LocalPublisher())
        return
    from imu_sender import StatePublisher
    publisher = StatePublisher(sock)
    publisher.start()
    try:
        _main_loop(args, publisher)
    finally:
        publisher.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--receiver', help='Receiver Pi IP; required for real gestures')
    p.add_argument('--port', type=int, default=47635)
    p.add_argument('--demo', action='store_true', help='Keyboard-only demo, no IMU/network actions')
    p.add_argument('--local', dest='no_receiver', action='store_true',
                   help='Real wand and trained model, TFT + terminal; do not use any receiver')
    p.add_argument('--no-display', action='store_true', help='Terminal only')
    p.add_argument('--tft-size', choices=('240x135', '240x240'), default='240x135')
    p.add_argument('--min-confidence', type=float, default=.4)
    p.add_argument('--min-margin', type=float, default=0.0)
    p.add_argument('--motion-accel', type=float, default=1.3)
    p.add_argument('--motion-gyro', type=float, default=.65)
    p.add_argument('--rearm', type=float, default=.2)
    p.add_argument('--combo-chance', type=float, default=COMBO_CHANCE,
                   help='Probability of rare combo after eligible normal rounds (0 disables)')
    p.add_argument('--curse-chance', type=float, default=CURSE_CHANCE,
                   help='Probability of a surprise curse (default 0.14, 0 disables)')
    p.add_argument('--curse-kind', choices=('random', *CURSE_KINDS), default='random',
                   help='Force a specific curse type when one appears, for testing')
    p.add_argument('--combo-after', type=int, default=COMBO_MIN_NORMAL,
                   help='Number of regular rounds before combos can appear')
    p.add_argument('--combo-gap', type=float, default=COMBO_LINK_SECONDS,
                   help='Extra pause between successful combo steps (default 0 = continuous)')
    args = p.parse_args()
    if not 0 <= args.combo_chance <= 1 or not 0 <= args.curse_chance <= 1 or args.combo_after < 0 or not 0 <= args.combo_gap <= 3:
        p.error('combo/curse-chance must be 0..1, combo-after >= 0, combo-gap 0..3')
    if args.demo and args.no_receiver:
        p.error('Choose either --demo (keyboard) or --local (real wand).')
    if not args.demo and not args.no_receiver and not args.receiver:
        p.error('--receiver is required unless --demo or --local is set')
    try:
        if args.demo:
            _main_loop(args)
        elif args.no_receiver:
            run_game(None, args)
        else:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((args.receiver, args.port))
                run_game(sock, args)
    except KeyboardInterrupt:
        print('\nWizard retired. Until next time!')
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        print(f'Game failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
