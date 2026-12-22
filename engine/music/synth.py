"""Original synthesized music beds. No licences involved.

The seed picks one of several styles (lofi, trap, synthwave, chiptune, house, pop pluck), then a chord
progression, key, tempo and a generated melody, so two videos rarely sound alike.
ponytail: pure-stdlib synth at 22.05 kHz; swap in a provider file if a better free source shows up.
"""
import math
import random
import struct
import wave
from pathlib import Path

SR = 22050
TAU = 2 * math.pi

# Chord progressions (semitones above the key root), one chord per bar.
MINOR_PROGS = [
    [(0, 3, 7), (8, 12, 15), (3, 7, 10), (10, 14, 17)],        # i VI III VII
    [(0, 3, 7), (5, 8, 12), (10, 14, 17), (3, 7, 10)],         # i iv VII III
    [(0, 3, 7), (10, 14, 17), (8, 12, 15), (10, 14, 17)],      # i VII VI VII
    [(0, 3, 7, 10), (5, 8, 12, 15), (3, 7, 10, 14), (8, 12, 15, 19)],  # minor 7ths
]
MAJOR_PROGS = [
    [(0, 4, 7), (7, 11, 14), (9, 12, 16), (5, 9, 12)],         # I V vi IV
    [(9, 12, 16), (5, 9, 12), (0, 4, 7), (7, 11, 14)],         # vi IV I V
    [(0, 4, 7, 11), (5, 9, 12, 16), (2, 5, 9, 12), (7, 11, 14, 17)],  # maj7 jazzy
]
MINOR_PENTA, MAJOR_PENTA = [0, 3, 5, 7, 10], [0, 2, 4, 7, 9]


def hz(root, semis):
    return root * 2 ** (semis / 12)


class Mix:
    def __init__(self, seconds, rng):
        self.n, self.rng = int(SR * seconds), rng
        self.buf = [0.0] * self.n

    def add(self, start, length, fn, gain):
        s0, buf, n = int(start * SR), self.buf, self.n
        for i in range(int(length * SR)):
            j = s0 + i
            if j >= n:
                break
            buf[j] += gain * fn(i / SR)

    # --- instruments: each returns fn(t) for one note ---
    def kick(self, punch=110, decay=7):
        return lambda t: math.sin(TAU * (45 * t + punch * (1 - math.exp(-30 * t)) / 30)) * math.exp(-decay * t)

    def noise(self, decay, hp=True):
        prev, rnd = [0.0], self.rng.uniform

        def fn(t):
            x = rnd(-1, 1)
            out = x - prev[0] if hp else x
            prev[0] = x
            return out * math.exp(-decay * t)
        return fn

    def snare(self, tone=190, decay=18):
        nz = self.noise(decay, hp=False)
        return lambda t: 0.7 * nz(t) + 0.5 * math.sin(TAU * tone * t) * math.exp(-25 * t)

    def clap(self):
        nz = self.noise(20, hp=True)
        return lambda t: nz(t) * (1.0 if t > 0.02 or int(t * 300) % 2 == 0 else 0.3)

    def sub(self, f, decay=3.0, glide=0.0):
        def fn(t):
            ff = f * (1 + glide * math.exp(-12 * t))
            return math.sin(TAU * ff * t) * math.exp(-decay * t) * min(1.0, t * 300)
        return fn

    def keys(self, f, decay=2.2):  # electric-piano-ish
        return lambda t: (math.sin(TAU * f * t) + 0.3 * math.sin(TAU * 2 * f * t) * math.exp(-6 * t)
                          + 0.08 * math.sin(TAU * 7 * f * t) * math.exp(-30 * t)) * math.exp(-decay * t) * min(1.0, t * 200)

    def saw(self, f, harm=5, attack=0.0, decay=0.0, detune=1.004):
        def fn(t):
            w, w2, s = TAU * f * t, TAU * f * detune * t, 0.0
            for k in range(1, harm + 1):
                s += (math.sin(k * w) + math.sin(k * w2)) / k
            env = (min(1.0, t / attack) if attack else min(1.0, t * 300)) * (math.exp(-decay * t) if decay else 1.0)
            return 0.35 * s * env
        return fn

    def square(self, f, decay=4.0):
        def fn(t):
            w, s = TAU * f * t, 0.0
            for k in (1, 3, 5, 7):
                s += math.sin(k * w) / k
            return s * math.exp(-decay * t) * min(1.0, t * 400)
        return fn

    def tri(self, f, decay=2.0):
        return lambda t: (math.sin(TAU * f * t) - math.sin(3 * TAU * f * t) / 9) * math.exp(-decay * t) * min(1.0, t * 300)

    def bell(self, f, decay=3.5):
        return lambda t: (math.sin(TAU * f * t) + 0.4 * math.sin(TAU * 2.76 * f * t) * math.exp(-8 * t)) * math.exp(-decay * t)

    def pluck(self, f, decay=9.0):
        return lambda t: (math.sin(TAU * f * t) + 0.5 * math.sin(TAU * 4 * f * t) * math.exp(-25 * t)) * math.exp(-decay * t)


def melody(rng, scale, steps, rest=0.25):
    """Random walk over a pentatonic scale; None = rest. Repeats a 2-bar motif so it sounds composed."""
    deg, motif = rng.randrange(len(scale)), []
    for _ in range(max(1, steps // 2)):
        if rng.random() < rest:
            motif.append(None)
            continue
        deg = max(0, min(len(scale) * 2 - 1, deg + rng.choice([-2, -1, -1, 0, 1, 1, 2])))
        motif.append(scale[deg % len(scale)] + 12 * (deg // len(scale)))
    tail = motif[:]
    if tail:  # vary the answer phrase's ending
        tail[-1] = rng.choice([0, 12, None])
    return (motif + tail)[:steps]


def _lofi(m, rng, sec, intro):
    bpm = rng.randint(72, 88)
    beat = 60 / bpm
    root = rng.choice([110.0, 116.54, 123.47, 130.81, 138.59])
    prog = rng.choice(MINOR_PROGS[3:] + MAJOR_PROGS[2:])
    bar, swing = 4 * beat, beat * rng.choice([0.08, 0.12])
    crackle = m.noise(0.0)
    m.add(0, sec, lambda t: crackle(t) if rng.random() < 0.002 else 0.0, 0.5)
    mel = melody(rng, MAJOR_PENTA if 4 in prog[0] else MINOR_PENTA, 8 * int(sec / bar + 1), rest=0.45)
    for b in range(int(sec / bar) + 1):
        t0, ch = b * bar, prog[b % len(prog)]
        for s in ch:
            m.add(t0, bar, m.keys(hz(root, s), decay=0.9), 0.16)
        m.add(t0, bar, m.sub(hz(root / 2, ch[0]), decay=1.2), 0.45)
        if t0 < intro:
            continue
        for k in (0, 2.5):
            m.add(t0 + k * beat, beat, m.kick(80, 9), 0.7)
        for k in (1, 3):
            m.add(t0 + k * beat, 0.3, m.snare(170, 22), 0.25)
        for e in range(8):
            m.add(t0 + e * beat / 2 + (swing if e % 2 else 0), 0.06, m.noise(90), 0.08)
    for i, s in enumerate(mel):
        if s is not None and i * beat / 2 >= intro:
            m.add(i * beat / 2, beat, m.bell(hz(root * 2, s), 5), 0.12)


def _trap(m, rng, sec, intro):
    bpm = rng.randint(136, 150)
    beat = 60 / bpm
    root = rng.choice([41.2, 43.65, 46.25, 49.0, 51.91])
    prog = rng.choice(MINOR_PROGS[:3])
    bar = 4 * beat
    pattern = rng.choice([[0, 1.5, 3.5, 6, 7], [0, 2.75, 4, 6.5], [0, 1.5, 4, 5.5, 7.25]])  # 808 hits in 8 beats
    mel = melody(rng, MINOR_PENTA, 4 * int(sec / bar + 1), rest=0.35)
    for b in range(int(sec / bar) + 1):
        t0, ch = b * bar, prog[(b // 2) % len(prog)]
        m.add(t0, bar, m.saw(hz(root * 4, ch[0]), harm=3, attack=0.4), 0.05)
        if t0 < intro:
            continue
        for k in pattern:
            if k < 4 * (1 + b % 2) and k >= 4 * (b % 2):
                t = t0 + (k - 4 * (b % 2)) * beat
                m.add(t, beat * 1.5, m.sub(hz(root, ch[0]), decay=1.8, glide=rng.choice([0, 0, 0.5])), 0.9)
                m.add(t, 0.3, m.kick(120, 12), 0.5)
        m.add(t0 + 2 * beat, 0.35, m.clap(), 0.45)
        roll = rng.random() < 0.4
        for s in range(16):
            m.add(t0 + s * beat / 4, 0.04, m.noise(120), 0.09)
            if roll and s >= 12:
                m.add(t0 + s * beat / 4 + beat / 8, 0.03, m.noise(140), 0.07)
    for i, s in enumerate(mel):
        if s is not None and i * beat >= intro:
            m.add(i * beat, beat, m.bell(hz(root * 8, s), 4), 0.14)


def _synthwave(m, rng, sec, intro):
    bpm = rng.randint(96, 112)
    beat = 60 / bpm
    root = rng.choice([55.0, 58.27, 61.74, 65.41, 69.3])
    prog = rng.choice(MINOR_PROGS)
    bar = 4 * beat
    arp_order = rng.choice([[0, 1, 2, 1], [0, 1, 2, 3], [2, 1, 0, 1], [0, 2, 1, 2]])
    for b in range(int(sec / bar) + 1):
        t0, ch = b * bar, prog[b % len(prog)]
        for s in ch[:3]:
            m.add(t0, bar, m.saw(hz(root * 4, s), harm=4, attack=0.25), 0.05)
        for e in range(8):
            m.add(t0 + e * beat / 2, beat / 2, m.saw(hz(root, ch[0]), harm=4, decay=6), 0.32)
        for s16 in range(16):
            note = ch[arp_order[s16 % 4] % len(ch)] + (12 if s16 % 8 >= 4 else 0)
            m.add(t0 + s16 * beat / 4, beat / 4, m.square(hz(root * 8, note), 14), 0.07 if t0 >= intro else 0.04)
        if t0 < intro:
            continue
        for k in range(4):
            m.add(t0 + k * beat, beat, m.kick(100, 8), 0.75)
        for k in (1, 3):
            m.add(t0 + k * beat, 0.45, m.snare(180, 8), 0.35)


def _chiptune(m, rng, sec, intro):
    bpm = rng.randint(130, 158)
    beat = 60 / bpm
    root = rng.choice([130.81, 146.83, 164.81, 174.61, 196.0])
    major = rng.random() < 0.6
    prog = rng.choice(MAJOR_PROGS[:2] if major else MINOR_PROGS[:3])
    bar = 4 * beat
    mel = melody(rng, MAJOR_PENTA if major else MINOR_PENTA, 8 * int(sec / bar + 1), rest=0.2)
    for b in range(int(sec / bar) + 1):
        t0, ch = b * bar, prog[b % len(prog)]
        for e in range(8):
            m.add(t0 + e * beat / 2, beat / 2, m.tri(hz(root / 2, ch[0] + (7 if e % 2 else 0)), 6), 0.35)
        if t0 < intro:
            continue
        for k in (0, 2):
            m.add(t0 + k * beat, 0.2, m.kick(140, 14), 0.6)
        for k in (1, 3):
            m.add(t0 + k * beat, 0.12, m.noise(30, hp=False), 0.22)
    for i, s in enumerate(mel):
        if s is not None:
            m.add(i * beat / 2, beat / 2, m.square(hz(root * 2, s), 6), 0.12 if i * beat / 2 >= intro else 0.07)


def _house(m, rng, sec, intro):
    bpm = rng.randint(118, 126)
    beat = 60 / bpm
    root = rng.choice([55.0, 58.27, 61.74, 65.41])
    prog = rng.choice(MINOR_PROGS[3:] + MAJOR_PROGS[2:] + MINOR_PROGS[:1])
    bar = 4 * beat
    stab_at = rng.choice([[0.5, 1.5, 2.5, 3.5], [0.5, 1.75, 3.0], [0.5, 2.5, 3.25]])
    for b in range(int(sec / bar) + 1):
        t0, ch = b * bar, prog[b % len(prog)]
        for k in stab_at:
            for s in ch:
                m.add(t0 + k * beat, beat / 2, m.keys(hz(root * 4, s), 7), 0.09)
        if t0 < intro:
            continue
        for k in range(4):
            m.add(t0 + k * beat, beat, m.kick(110, 8), 0.85)
            m.add(t0 + (k + 0.5) * beat, beat / 2, m.sub(hz(root, ch[0]), 8), 0.4)
            m.add(t0 + (k + 0.5) * beat, 0.15, m.noise(25), 0.12)
        for k in (1, 3):
            m.add(t0 + k * beat, 0.3, m.clap(), 0.35)


def _pop_pluck(m, rng, sec, intro):
    bpm = rng.randint(98, 116)
    beat = 60 / bpm
    root = rng.choice([130.81, 146.83, 155.56, 174.61, 196.0])
    prog = rng.choice(MAJOR_PROGS[:2])
    bar = 4 * beat
    mel = melody(rng, MAJOR_PENTA, 8 * int(sec / bar + 1), rest=0.3)
    for b in range(int(sec / bar) + 1):
        t0, ch = b * bar, prog[b % len(prog)]
        for s in ch:
            m.add(t0, bar, m.saw(hz(root, s), harm=3, attack=0.15, decay=0.4), 0.05)
        m.add(t0, bar / 2, m.sub(hz(root / 4, ch[0]), 2.5), 0.5)
        m.add(t0 + bar / 2, bar / 2, m.sub(hz(root / 4, ch[0]), 2.5), 0.5)
        if t0 < intro:
            continue
        for k in (0, 1.5, 2.5):
            m.add(t0 + k * beat, beat, m.kick(100, 9), 0.7)
        for k in (1, 3):
            m.add(t0 + k * beat, 0.3, m.clap(), 0.3)
        for e in range(8):
            m.add(t0 + e * beat / 2, 0.05, m.noise(100), 0.06)
    for i, s in enumerate(mel):
        if s is not None:
            m.add(i * beat / 2, beat / 2, m.pluck(hz(root * 2, s)), 0.2)


STYLES = {"lofi": _lofi, "trap": _trap, "synthwave": _synthwave, "chiptune": _chiptune,
          "house": _house, "pop_pluck": _pop_pluck}


def make_track(seconds: float, out: Path, *, seed: int, style: str | None = None, cut: float = 0.0,
               recent: list[str] = ()) -> Path:
    rng = random.Random(seed)
    name = style if style in STYLES else rng.choice(sorted(STYLES))
    m = Mix(seconds, rng)
    STYLES[name](m, rng, seconds, intro=0.2 * seconds)  # sparse intro under the hook
    buf, n = m.buf, m.n
    peak = max(max(abs(x) for x in buf), 1e-9)
    fade_in, fade = int(0.03 * SR), int(0.6 * SR)
    frames = bytearray()
    for i, x in enumerate(buf):
        v = math.tanh(1.6 * x / peak) * 0.85
        if i < fade_in:
            v *= i / fade_in
        if i > n - fade:
            v *= (n - i) / fade
        frames += struct.pack("<h", int(v * 32767))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(frames))
    return out
