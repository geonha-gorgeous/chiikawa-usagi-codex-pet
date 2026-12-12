#!/usr/bin/env python3
"""Prepare the optional Usagi birthday cue from the original local MP3."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import wave

import numpy as np


SOURCE_SHA256 = "f7a7c361b7c85b0326b4e78678ada3dcb0242173795584ab8c1e7e9ff8afd7f0"
RATE, FRAME, HOP = 48000, 3072, 240
LENGTH = 172320  # 3.59 seconds at 48 kHz
WINDOW = np.sqrt(np.hanning(FRAME))
HZ = np.fft.rfftfreq(FRAME, 1 / RATE)
# Measured pitch trajectory (seconds, Hz) through the overlapping chorus.
PITCH = [
    (.35, 236), (.40, 240), (.45, 228), (.48, 229), (.505, 242), (.523, 278),
    (.54, 318), (.56, 352), (.58, 379), (.60, 400), (.63, 425), (.66, 439),
    (.69, 450), (.72, 458), (.73, 460), (.75, 457), (.78, 452), (.81, 450),
    (.824, 450), (.832, 361), (.85, 357), (.866, 353), (.88, 351), (.896, 345),
    (.92, 345.4), (.943, 346), (.96, 348), (.98, 355), (1.0, 361.3), (1.02, 361.5),
    (1.03, 360), (1.05, 352), (1.065, 350), (1.08, 350), (1.1, 352), (1.13, 355),
    (1.153, 357), (1.17, 356), (1.19, 353), (1.214, 348.5), (1.235, 348),
    (1.29, 349), (1.316, 349.5), (1.357, 347), (1.39, 348.5), (1.42, 348.5),
    (1.45, 350.2), (1.46, 350), (1.47, 348.5), (1.483, 346), (1.496, 344),
    (1.512, 341), (1.53, 339), (1.55, 337),
]
# Strength, bandwidth, fade points and pitch samples for the individual vowels.
VOWELS = [
    (.54, 27, (0, .035, .463, .513),
     [(0, 244), (.08, 250), (.14, 249), (.2, 244), (.29, 239), (.33, 237),
      (.4, 240), (.45, 228), (.48, 229), (.505, 242)]),
    (.47, 20, (.575, .64, .778, .82),
     [(.56, 350), (.6, 400), (.63, 425), (.66, 439), (.70, 454), (.73, 460),
      (.75, 457), (.78, 452), (.82, 447)]),
    (.60, 26, (2.23, 2.268, 2.57, 2.61),
     [(2.234, 197), (2.265, 206), (2.30, 208), (2.32, 206), (2.36, 205),
      (2.38, 207), (2.394, 211), (2.43, 232), (2.44, 234), (2.49, 243),
      (2.53, 250), (2.55, 248), (2.59, 244)]),
    (.65, 34, (2.925, 2.978, 3.075, 3.098),
     [(2.94, 450), (2.98, 454), (3, 458), (3.018, 457), (3.04, 451),
      (3.05, 447), (3.07, 435), (3.087, 429)]),
    (.47, 36, (3.21, 3.235, 3.375, 3.413),
     [(3.2, 316), (3.25, 315), (3.265, 314), (3.28, 301), (3.30, 293),
      (3.337, 285), (3.36, 274), (3.377, 266), (3.393, 260)]),
]


def spectrum(signal):
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(signal, FRAME), FRAME)
    return np.fft.rfft(frames[::HOP] * WINDOW)


def reconstruct(bins, size):
    signal = np.zeros(size + 2 * FRAME)
    for i, frame in enumerate(np.fft.irfft(bins)):
        signal[i * HOP:i * HOP + FRAME] += frame * WINDOW
    return signal[FRAME:FRAME + size] * 2 * HOP / (FRAME - 1)


def smooth(mask):
    x = np.pad(mask, 1, mode="edge")
    x = .22 * x[:-2] + .56 * x[1:-1] + .22 * x[2:]
    return .17 * x[:, :-2] + .66 * x[:, 1:-1] + .17 * x[:, 2:]


def ease(x):
    return .5 - .5 * np.cos(np.pi * np.clip(x, 0, 1))


def envelope(time):
    def fade(a, b, c, d):
        return ease((time - a) / (b - a)) * ease((d - time) / (d - c))
    return fade


def harmonics(time, points, width):
    pitch = np.interp(time, *np.array(points).T)[:, None]
    offset = abs((HZ + .5 * pitch) % pitch - .5 * pitch)
    return np.exp(-.5 * (offset / width) ** 2)


def isolate(mid, side_power, time):
    """Preserve centered harmonics where the backing voices overlap."""
    f = envelope(time[:, None])
    overlap = (f(.30, .56, 1.58, 1.65) + f(2.10, 2.14, 2.22, 2.29)
               + f(2.47, 2.58, 2.83, 2.90) + f(3.385, 3.435, 3.60, 3.65))
    power = smooth(abs(mid) ** 2)
    mask = power / (power + 1e-10 + overlap ** 2 * 11 * side_power)
    width = 24 + 24 * f(.422, .493, .595, .673) + HZ * (.007 + .02 * f(.405, .47, .6, .68))
    tone = .013 + .987 * harmonics(time, PITCH, width)
    blend = .85 * f(.292, .413, .465, .501) + f(.455, .551, 1.56, 1.63)
    mask *= 1 - blend + blend * tone
    mask *= 1 - (1 - ease((HZ - 270) / 70)) * f(.535, .621, 1.55, 1.627) * .97
    mask *= 1 - ease((HZ - 1350) / 1300) * f(.28, .427, .789, .83) * .75
    edges = .98 * f(2.11, 2.16, 2.211, 2.246) + .97 * f(2.745, 2.835, 2.88, 2.931)
    mask *= 1 - (1 - ease((HZ - 600) / 850)) * edges
    mask *= 1 - (1 - ease((HZ - 1500) / 500)) * f(3.407, 3.459, 3.6, 3.65) * .90
    mask *= ease((HZ - 100) / 76)
    gain = (1 + .08 * f(.02, .18, .63, .818) + .06 * f(.6, .69, 1.48, 1.58)
            + .045 * f(2.19, 2.27, 2.53, 2.6))
    return mid * smooth(mask) * gain


def suppress_decay(mid, side_power, time):
    f = envelope(time[:, None])
    power = smooth(abs(mid) ** 2)
    mask = np.ones_like(power)
    for amount, width, bounds, points in VOWELS:
        tone = harmonics(time, points, width + HZ * .011)
        mask *= 1 - amount * (1 - tone) * f(*bounds)
    mask *= 1 - .52 * ease((HZ - 5900) / 4400) * (1 - f(2.83, 2.89, 2.935, 2.97) * .72)
    mask *= 1 - (1 - ease((HZ - 95) / 78)) * .97
    mask *= 1 - (1 - ease((HZ - 250) / 100)) * .9 * f(2.84, 2.90, 3.03, 3.105)
    quiet = (.62 * f(.53, .602, .78, .86) + f(1.50, 1.57, 2.205, 2.28)
             + f(2.55, 2.62, 2.825, 2.91) + f(3.41, 3.456, 3.5, 3.65))
    center = power / (power + side_power * 36 + 1e-9)
    mask *= 1 - (1 - center) * quiet * .68
    # Compare each frequency with its energy 40-100 ms earlier.
    late = sum(np.roll(power, step, axis=0) for step in range(8, 21, 2)) / 7
    tails = (.44 * f(.17, .205, .485, .56) + f(.65, .71, 1.58, 1.66)
             + f(2.36, 2.46, 2.61, 2.65) + f(2.97, 3.02, 3.10, 3.13)
             + f(3.309, 3.4, 3.48, 3.52))
    mask *= 1 - tails * .65 * (1 - power / (power + .084 * late + 1e-11))
    edges = f(2.109, 2.156, 2.207, 2.242) + f(3.411, 3.459, 3.54, 3.61)
    mask *= 1 - .85 * (1 - ease((HZ - 1650) / 500)) * edges
    return mid * smooth(mask)


def level_phrases(signal, seconds):
    # L2 norms from the original cleanup pass, measured before mastering.
    for start, end, target in [(0, 1.75, 20.277055740356445), (1.95, 2.7, 8.761075019836426),
                               (2.8, 3.145, 13.095540046691895), (3.15, 3.58, 8.711360931396484)]:
        selected = (seconds >= start) & (seconds < end)
        signal[selected] *= target / np.linalg.norm(signal[selected])
    return signal


def pcm(signal):
    return np.round(signal[:LENGTH].clip(-.999, .999) * 32768).astype("<i2")


def prepare(stereo):
    size = len(stereo)
    seconds = np.arange(size) / RATE
    f = envelope(seconds)
    mid = spectrum(stereo.mean(axis=1))
    side_power = smooth(abs(spectrum((stereo[:, 0] - stereo[:, 1]) / 2)) ** 2)
    time = (np.arange(len(mid)) * HOP - FRAME / 2) / RATE
    voice = reconstruct(isolate(mid, side_power, time), size)
    dry = reconstruct(suppress_decay(spectrum(voice), side_power, time), size)
    voice *= (f(0, .025, 1.515, 1.578) + f(2.185, 2.239, 2.55, 2.625)
              + f(2.845, 2.883, 3.42, 3.478)) * 2.03
    dry *= (f(.012, .039, 1.509, 1.574) + f(2.191, 2.239, 2.557, 2.606)
            + f(2.851, 2.884, 3.068, 3.118) + f(3.161, 3.214, 3.412, 3.477)) * 2.03

    # Preserve the two intermediate 16-bit renders and restore delicate consonants.
    blend = (1 - .32 * f(0, .075, .41, .51) - .46 * f(2.225, 2.255, 2.542, 2.59)
             - .60 * f(2.865, 2.893, 3.053, 3.1) - .44 * f(3.194, 3.245, 3.381, 3.441))
    dry = pcm(level_phrases(dry, seconds))
    mix = (dry * blend[:LENGTH] + pcm(voice) * (1 - blend[:LENGTH])) / 32768
    hiss = envelope(time[:, None])(.061, .135, .72, .846) * ease((HZ - 2750) / 1950)
    result = reconstruct(spectrum(np.pad(mix, (0, size - LENGTH))) * (1 - .79 * hiss), size)
    return pcm(level_phrases(result, seconds))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, metavar="SOURCE.mp3")
    parser.add_argument("output", type=Path, metavar="OUTPUT.wav")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"Output already exists: {args.output}")
    if args.output.suffix.lower() != ".wav":
        parser.error("Choose a .wav output file.")
    source = args.source.resolve(strict=True)
    if source.stat().st_size != 114669 or hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        parser.error("Expected the unmodified usagi-birthday-spell.mp3 listed in CREDITS.md.")
    data = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-f", "mp3",
        "-i", str(source), "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-",
    ])
    stereo = np.frombuffer(data, "<f4").reshape(-1, 2).astype("f8")
    if len(stereo) != 185344:
        parser.error("Unexpected decoded duration. Check the FFmpeg version.")
    audio = prepare(stereo)
    with args.output.open("xb") as target, wave.open(target, "wb") as wav:
        wav.setparams((1, 2, RATE, len(audio), "NONE", "not compressed"))
        wav.writeframes(audio.tobytes())


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
