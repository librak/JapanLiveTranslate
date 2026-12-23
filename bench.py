"""Times the real pipeline on a recording, so changes can be compared on the same audio.

  uv run bench.py record clip.wav 60    # capture what the PC is playing
  uv run bench.py run clip.wav          # replay it at real-time speed
"""

import statistics as st
import sys
import time
import wave

import numpy as np

from engine import SR, Live, Recognizer, Translator


def record(path, seconds):
    import queue

    from app import Capture

    sink = queue.Queue()
    capture = Capture(sink)
    time.sleep(seconds)
    capture.stop()
    audio = np.concatenate([sink.get() for _ in range(sink.qsize())])
    with wave.open(path, "wb") as w:
        w.setparams((1, 2, SR, 0, "NONE", ""))
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    print(f"{audio.size / SR:.1f}s captured, rms {np.sqrt(np.mean(audio**2)):.4f}")


def run(path):
    with wave.open(path) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    translator, recognizer = Translator(), Recognizer()
    drafts, finals = [], []  # (time shown, ...)
    try:
        t0 = time.perf_counter()

        def now():
            return time.perf_counter() - t0

        live = Live(recognizer, translator,
                    lambda solid, tail, heard: drafts.append((now(), solid, tail, heard)),
                    lambda zh, ja, start, end: finals.append((now(), zh, ja, start, end)))
        block = SR // 50
        for i in range(0, audio.size, block):
            time.sleep(max(0, (i + block) / SR - now()))
            live.audio.put(audio[i : i + block])
        live.stop()
    finally:
        translator.close()

    def line(name, xs):
        if xs:
            print(f"  {name:<36} median {st.median(xs):5.2f}  max {max(xs):5.2f} s  (n={len(xs)})")

    shown = [d for d in drafts if d[1] or d[2]]
    first = []
    for _, _, _, start, _ in finals:
        after = [d[0] for d in shown if d[3] > start]
        if after:
            first.append(after[0] - start)
    line("first word spoken -> first Chinese", first)
    line("audio heard -> draft shown", [d[0] - d[3] for d in drafts])
    line("last word spoken -> final shown", [f[0] - f[4] for f in finals])
    for _, zh, ja, start, _ in finals:
        print(f"[{start:5.1f}] {ja}\n        {zh}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1] == "record":
        record(sys.argv[2], float(sys.argv[3]))
    else:
        run(sys.argv[2])
