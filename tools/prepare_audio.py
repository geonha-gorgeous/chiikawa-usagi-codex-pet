#!/usr/bin/env python3
"""Clean the twelve source recordings listed in CREDITS.md using local CPU inference."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from scipy.ndimage import gaussian_filter
from scipy.signal import correlate, correlation_lags, istft, resample_poly, stft
import soundfile as sf
import torch
from demucs.apply import apply_model
from demucs.states import load_model

RATE = 44100
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error"]
# Start and end in seconds on the source recording. None keeps the entire tail.
WINDOWS = {
    "bryy": (.265, .565), "fight": (.302, None), "haiyaha": (0, None),
    "huh": (.022, None), "puriyaha": (.326, 1.858), "sniff": (1.373, 2.187),
    "unayaha": (.122, 1.207), "ura": (.107, .595), "wula-high": (.084, .785),
    "wulala": (.176, None), "wuyayiha": (.347, None), "yaha-long": (.495, None),
}
# Two quiet uploads were gain-matched before separation. Previously adjusted inputs pass through.
SOURCE_GAIN = {
    "c89118c31deb09c7b8237aa8be36f880ab7c0b7ba666e63165ad07cd5d934953": 4,
    "64a25ac0e94977a0170e851957928cda363ac2f9fcd5538037fb87109a49d6be": 6,
}
VOCAL_URL = "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/"
CINEMA_URL = (
    "https://github.com/ZFTurbo/MVSEP-CDX23-Cinematic-Sound-Demixing/"
    "releases/download/v.1.0.0/"
)
CHECKPOINTS = (
    (VOCAL_URL, "04573f0d-f3cf25b2.th", "f3cf25b222c4eed7cd49dd8b2c9597d50c18bd154090f7b919cfa5f93cf22c49"),
    (CINEMA_URL, "97d170e1-dbb4db15.th", "dbb4db154df7e45a5cb72d1659c48937e757f6d6b0eef8ca4199e6e38f8d8f37"),
    (CINEMA_URL, "97d170e1-a778de4a.th", "a778de4a72b90482a578bfb6ea6bf41462785d9136c11802c67a864a40f29434"),
    (CINEMA_URL, "97d170e1-e41a5468.th", "e41a54684d3cd6794ee2bb59183ffeb11a9a3d42db873a6a08a9829ac3ef4cfe"),
)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def model_file(cache, prefix, name, expected):
    target = cache / name
    if not target.is_file() or digest(target) != expected:
        print("Downloading", name, flush=True)
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            download = Path(temp) / name
            subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                            "--retry", "2", "--output", str(download), prefix + name], check=True)
            if digest(download) != expected:
                raise ValueError("Unexpected model SHA-256: " + name)
            download.replace(target)
    return load_model(target).eval()


def input_files(directory):
    source_names = json.loads(Path(__file__).with_name("sound-filenames.json").read_text())
    paths = {}
    for original, filename in source_names.items():
        standard = directory / filename
        candidate = standard if standard.is_file() else directory / original
        if not candidate.is_file():
            raise ValueError(f"Missing {filename} (also accepted: {original})")
        paths[Path(filename).stem] = candidate
    if set(paths) != set(WINDOWS):
        raise ValueError("Source filename map does not cover the twelve clips.")
    return paths


def decode(path):
    pcm = subprocess.check_output(FFMPEG + ["-i", str(path), "-ac", "2", "-ar", str(RATE),
                                             "-f", "f32le", "-"])
    return np.frombuffer(pcm, dtype="<f4").reshape(-1, 2)


def vocal_stem(model, signal, lower=False):
    samples = resample_poly(signal, 2, 1, axis=0) if lower else signal
    audio = torch.from_numpy(samples.T.copy())
    center = audio.mean(0)
    mean, deviation = center.mean(), center.std()
    if deviation <= 1e-8:
        raise ValueError("Input contains no audible signal.")
    random.seed(91)
    stems = apply_model(model, ((audio - mean) / deviation)[None], shifts=3, overlap=.25)
    vocal = (stems[0, model.sources.index("vocals")] * deviation + mean).T.contiguous().numpy()
    return resample_poly(vocal, 1, 2, axis=0)[:len(signal)] if lower else vocal


def align(vocal, signal, mix):
    # libsndfile and ffmpeg can differ in resampler gain and MP3 encoder delay.
    x, y = mix.mean(1), signal.mean(1)
    delay = correlation_lags(len(x), len(y))[np.argmax(correlate(x, y, method="fft"))]
    left, right = max(delay, 0), max(-delay, 0)
    n = min(len(x) - left, len(y) - right)
    ref = signal[right:right+n]
    scale = np.sum(mix[left:left+n] * ref) / np.sum(ref**2)
    if abs(delay) >= 2000 or not .5 < scale < 1.55:
        raise ValueError("Could not align the decoded recording.")
    aligned = np.zeros_like(mix)
    aligned[left:left+n] = scale * vocal[right:right+n]
    return aligned


def remove_music(signal, original, models):
    audio = torch.from_numpy(original.T.copy())[None]
    random.seed(2026)
    stems = np.mean([apply_model(m, audio, shifts=1, overlap=.8)[0].numpy()
                     for m in models], axis=0)
    def spectrum(samples):
        return stft(samples, fs=RATE, nperseg=1024, noverlap=768)[2]
    music = np.mean(abs(spectrum(stems[0]))**2, axis=0)
    foreground = np.mean(abs(spectrum(stems[1] + stems[2]))**2, axis=0)
    mask = np.sqrt((foreground + 1e-12) / (foreground + .85 * music + 1e-12))
    mask = gaussian_filter(np.maximum(mask, .06), sigma=(.5, .55))
    return istft(spectrum(signal.T) * mask, fs=RATE, nperseg=1024, noverlap=768)[1].T[:len(signal)]


def clean(name, mix, signal, vocal_model, cinema_models):
    if name == "bryy":
        return mix.copy()  # The separator otherwise removes the trill itself.
    def vocal(lower=False):
        return align(vocal_stem(vocal_model, signal, lower), signal, mix)
    if name == "yaha-long":
        return vocal(lower=True)
    result = vocal()
    if name in ("huh", "wulala", "unayaha"):
        return .70 * result + .30 * mix
    if name == "sniff":
        result = .65 * vocal(lower=True) + .35 * result
    if name in ("sniff", "wuyayiha"):
        return remove_music(result, mix, cinema_models)
    return result


def foreground_level(samples):
    frame = 441
    frames = samples[:len(samples) // frame * frame].reshape(-1, frame, samples.shape[1])
    return np.quantile(np.sqrt(np.mean(frames**2, axis=(1, 2))), .89)


def render(name, source, output, vocal_model, cinema_models):
    native, rate = sf.read(source, dtype="float32", always_2d=True)
    if native.shape[1] not in (1, 2):
        raise ValueError(f"Expected a mono or stereo recording: {source.name}")
    mono = native.shape[1] == 1
    stereo = np.repeat(native, 2, axis=1) if mono else native
    factor = math.gcd(RATE, rate)
    signal = resample_poly(stereo, RATE // factor, rate // factor, axis=0)
    mix = decode(source)
    start, end = WINDOWS[name]
    first = round(start * RATE)
    last = len(mix) if end is None else round(end * RATE)
    if last > len(mix) or last - first < 441:
        raise ValueError(f"Recording is too short for the edit: {source.name}")
    edited = clean(name, mix, signal, vocal_model, cinema_models)[first:last].copy()
    edited *= np.clip(foreground_level(mix[first:last]) / max(foreground_level(edited), .0001),
                      .90, 1.26)
    if mono:
        edited = edited.mean(axis=1, keepdims=True) * np.sqrt(2)
    peak = np.max(abs(resample_poly(edited, 4, 1, axis=0)))
    edited *= min(1, .84 / max(peak, 1e-8))
    for section, length in ((edited, .006), (edited[::-1], .014)):
        frames = min(round(length * RATE), len(edited) // 4)
        section[:frames] *= np.linspace(0, 1, frames)[:, None]
    subprocess.run(FFMPEG + ["-f", "f32le", "-ar", str(RATE), "-ac", str(edited.shape[1]),
                            "-i", "-", "-map_metadata", "-1", "-codec:a", "libmp3lame",
                            "-q:a", "1", str(output)], input=edited.astype("<f4").tobytes(), check=True)
    check = decode(output)
    if len(check) != len(edited) or not np.isfinite(check).all() or not np.any(check):
        raise ValueError("Output verification failed: " + output.name)


def prepare(source, output):
    paths = input_files(source)
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("Choose a new or empty output directory.")
    if not shutil.which("ffmpeg") or not shutil.which("curl"):
        raise ValueError("ffmpeg and curl must be on PATH.")
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "chiikawa-usagi/models"
    cache.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    vocal_model, *cinema_models = [model_file(cache, *spec) for spec in CHECKPOINTS]
    if any(m.sources != ["music", "sfx", "speech"] for m in cinema_models):
        raise ValueError("Unexpected cinema model stem order.")

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp, torch.inference_mode():
        stage = Path(temp) / "result"
        stage.mkdir()
        for name, path in paths.items():
            print("Processing", name, flush=True)
            gain = SOURCE_GAIN.get(digest(path))
            if gain:
                adjusted = Path(temp) / (name + ".mp3")
                subprocess.run(FFMPEG + ["-i", str(path), "-af", f"volume={gain}dB", "-codec:a",
                                         "libmp3lame", "-q:a", "2", str(adjusted)], check=True)
                path = adjusted
            render(name, path, stage / (name + ".mp3"), vocal_model, cinema_models)
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="directory containing the twelve original MP3s")
    parser.add_argument("output", type=Path, help="new or empty directory for the cleaned files")
    args = parser.parse_args()
    try:
        prepare(args.input.resolve(), args.output.resolve())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
    print(f"Prepared 12 clips in {args.output}")
