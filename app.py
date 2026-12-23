"""Floating translated subtitles for whatever Japanese this PC is playing."""

import ctypes
import os
import queue
import re
import socket
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np

import ui
from engine import LANGUAGES, SR, WORD, Live, Recognizer, Translator
from ui import say

HERE = Path(__file__).parent
TRANSCRIPTS = HERE / "transcripts"
CLEAR_AFTER = 10  # seconds without new text before the subtitles are cleared


class Capture:
    """Sends what the default output device plays to `sink` as 16 kHz mono float32."""

    def __init__(self, sink):
        self.sink, self.stopping = sink, threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping.set()
        self.thread.join(3)

    def _run(self):
        import pyaudiowpatch as pa
        import soxr

        while not self.stopping.is_set():
            blocks = queue.Queue()
            with pa.PyAudio() as p:
                dev = p.get_default_wasapi_loopback()
                rate, channels = int(dev["defaultSampleRate"]), dev["maxInputChannels"]
                resample = soxr.ResampleStream(rate, SR, 1, dtype="float32")
                stream = p.open(
                    format=pa.paInt16, channels=channels, rate=rate, input=True,
                    input_device_index=dev["index"], frames_per_buffer=rate // 50,
                    stream_callback=lambda d, *_: (blocks.put(d), (None, pa.paContinue))[1],
                )
                try:
                    idle = 0.0
                    # Windows sends nothing while a device is idle. Send silence instead, so
                    # an open sentence ends when playback is paused. After 5 s open the
                    # default device again: the sound may have moved to another one.
                    while not self.stopping.is_set() and idle < 5:
                        try:
                            raw = np.frombuffer(blocks.get(timeout=0.3), np.int16)
                        except queue.Empty:
                            idle += 0.3
                            self.sink.put(np.zeros(int(0.3 * SR), np.float32))
                            continue
                        idle = 0.0
                        mono = raw.reshape(-1, channels).mean(axis=1, dtype=np.float32) / 32768
                        self.sink.put(resample.resample_chunk(mono))
                finally:
                    stream.close()


class Transcript:
    """One text file per session, made when the first sentence is saved."""

    def __init__(self):
        self.path = TRANSCRIPTS / f"{datetime.now():%Y-%m-%d_%H%M%S}.txt"

    def add(self, zh, ja):
        TRANSCRIPTS.mkdir(exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%H:%M:%S}] {zh}\n           {ja}\n\n")


class Overlay:
    def __init__(self):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        self.events = queue.Queue()  # other threads never touch the widgets
        self.finals = deque(maxlen=2)  # the sentences kept above the current one
        self.touched, self.live, self.closing = time.monotonic(), None, False
        self.failed, self.translator = False, None

        self.root = root = tk.Tk()
        root.title(say("日本直播即時翻譯", "Japan Live Translate"))
        root.overrideredirect(True)
        root.attributes("-topmost", True, "-alpha", 0.82)
        root.configure(bg="black")
        width, height = int(root.winfo_screenwidth() * 0.6), int(root.winfo_screenheight() * 0.16)
        x, y = (root.winfo_screenwidth() - width) // 2, int(root.winfo_screenheight() * 0.8)
        self.font_size, geometry = root.winfo_screenheight() // 36, f"{width}x{height}+{x}+{y}"
        saved = ui.load()
        self.clear = bool(saved.get("clear"))  # True: no background, outlined text
        self._set_target(saved.get("to"))
        try:
            self.font_size, geometry = int(saved["font"]), str(saved["geometry"])
        except (ValueError, KeyError, TypeError):
            pass
        root.geometry(geometry)

        self.text = tk.Canvas(root, bg="black", bd=0, highlightthickness=0, cursor="fleur")
        self.text.pack(fill="both", expand=True)
        self.font = tkfont.Font(family="Microsoft JhengHei UI", size=-self.font_size, weight="bold")
        self.shown = ("", "", "")
        self.text.bind("<Configure>", lambda e: self._draw())
        self.grip = grip = tk.Label(root, text="◢", bg="black", fg="#777777", cursor="size_nw_se")
        grip.place(relx=1, rely=1, anchor="se")
        # Clicks pass through a clear background, so that mode has its own handle to drag.
        self.handle = tk.Label(root, text=say("✥ 拖曳", "✥ Move"), bg="#222222", fg="#cccccc", cursor="fleur")

        self.menu = menu = tk.Menu(root, tearoff=0)
        menu.add_command(label=say("字放大", "Larger text"), command=lambda: self._set_font(4))
        menu.add_command(label=say("字縮小", "Smaller text"), command=lambda: self._set_font(-4))
        menu.add_command(label=say("開啟字幕資料夾", "Open subtitle folder"), command=self._open_folder)
        menu.add_separator()
        menu.add_command(label=say("結束", "Quit"), command=self.close)

        for w in (self.text, self.handle):
            w.bind("<ButtonPress-1>", self._press)
            w.bind("<B1-Motion>", self._move)
            w.bind("<MouseWheel>", lambda e: self._set_font(4 if e.delta > 0 else -4))
            w.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        grip.bind("<ButtonPress-1>", self._press)
        grip.bind("<B1-Motion>", self._resize)
        root.protocol("WM_DELETE_WINDOW", self.close)

        root.update_idletasks()
        self._set_clear(self.clear)
        self.show(say("載入模型中，約需 20 秒…", "Loading the models, about 20 seconds…"))
        root.after(50, self._poll)

    # -- window ------------------------------------------------------------------

    def _set_font(self, change):
        self.font_size = min(160, max(16, self.font_size + change))
        self.font.configure(size=-self.font_size)
        self._draw()

    def _set_target(self, code):
        Translator.target = code if code in LANGUAGES else ui.DEFAULT_TARGET

    def _set_clear(self, clear):
        self.clear = clear
        self.root.attributes("-alpha", 1 if clear else 0.82, "-transparentcolor", "black" if clear else "")
        self.grip.configure(bg="#222222" if clear else "black")
        if clear:
            self.handle.place(x=0, rely=1, anchor="sw")
        else:
            self.handle.place_forget()
        # Never take the keyboard from the player (NOACTIVATE), no taskbar button (TOOLWINDOW).
        # Set again every time: tkinter may drop them when the attributes change.
        hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
        style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
        ctypes.windll.user32.SetWindowLongW(hwnd, -20, style | 0x08000000 | 0x80)
        self._draw()

    def _press(self, e):
        r = self.root
        self.grab = (e.x_root, e.y_root, r.winfo_x(), r.winfo_y(), r.winfo_width(), r.winfo_height())

    def _move(self, e):
        x0, y0, x, y, *_ = self.grab
        self.root.geometry(f"+{x + e.x_root - x0}+{y + e.y_root - y0}")

    def _resize(self, e):
        x0, y0, _, _, w, h = self.grab
        self.root.geometry(f"{max(300, w + e.x_root - x0)}x{max(70, h + e.y_root - y0)}")

    def _open_folder(self):
        TRANSCRIPTS.mkdir(exist_ok=True)
        os.startfile(TRANSCRIPTS)

    # -- subtitles ---------------------------------------------------------------

    def show(self, solid, tail="", old=""):
        self.shown = solid, tail, old
        self._draw()
        self.touched = time.monotonic()

    def _draw(self):
        solid, tail, old = self.shown
        c, measure = self.text, self.font.measure
        # A line is [width, [text, colour], ...]; wrap between words, or at any character
        # of languages written without spaces.
        room, lines = c.winfo_width() - 36, [[0]]
        grey = "#c0c0c0" if self.clear else "#8c8c8c"
        for text, colour in ((old + "\n" if old else "", grey), (solid, "white"), (tail, grey)):
            for ch in re.findall(rf"\n|{WORD}+[^\w\s]*|.", text):
                wide = 0 if ch == "\n" else measure(ch)
                if ch == "\n" or (lines[-1][0] and lines[-1][0] + wide > room):
                    lines.append([0])
                if ch == "\n" or (ch == " " and not lines[-1][0]):
                    continue
                line = lines[-1]
                if len(line) == 1 or line[-1][1] != colour:
                    line.append(["", colour])
                line[-1][0] += ch
                line[0] += wide
        c.delete("all")
        step = self.font.metrics("linespace")
        y = min(10, c.winfo_height() - 10 - step * len(lines))  # too many: keep the newest
        edge = max(2, self.font_size // 18)
        around = [(dx, dy) for dx in (-edge, 0, edge) for dy in (-edge, 0, edge) if dx or dy]
        for width, *runs in lines:
            x = (c.winfo_width() - width) // 2
            places = []
            for text, colour in runs:
                places.append((x, text, colour))
                x += measure(text)
            if self.clear:  # readable on any picture; pure black would be see-through
                for x, text, _ in places:
                    for dx, dy in around:
                        c.create_text(x + dx, y + dy, text=text, fill="#010101", font=self.font, anchor="nw")
            for x, text, colour in places:
                c.create_text(x, y, text=text, fill=colour, font=self.font, anchor="nw")
            y += step

    def _poll(self):
        while not self.events.empty():
            kind, *data = self.events.get()
            if kind == "ready":
                self.show(say("準備好了，請播放日文節目。", "Ready. Play a Japanese programme."))
            elif kind == "draft":
                self.show(*data, old="\n".join(self.finals))
            elif kind == "final":
                self.show(data[0], old="\n".join(self.finals))
                self.finals.append(data[0])
            elif kind == "clear":
                self._set_clear(data[0])
            elif kind == "to":
                self._set_target(data[0])
            elif kind == "quit":
                return self.close()
            elif kind == "error":
                self.failed = True
                self.show(say("發生錯誤，請按右鍵結束後重新啟動。\n",
                              "Something went wrong. Right-click to quit, then start again.\n") + data[0])
        if not self.failed and self.live and time.monotonic() - self.touched > CLEAR_AFTER:
            self.finals.clear()
            self.show("")
        self.root.after(50, self._poll)

    # -- life cycle --------------------------------------------------------------

    def start(self):
        """Load the models and start listening (runs on its own thread)."""
        self.translator = translator = Translator()
        if self.closing:
            return translator.close()
        recognizer = Recognizer()
        if self.closing:
            return translator.close()
        transcript = Transcript()

        def final(zh, ja, start, end):
            transcript.add(zh, ja)
            self.events.put(("final", zh))

        self.live = Live(recognizer, translator,
                         lambda solid, tail, heard: self.events.put(("draft", solid, tail)), final)
        self.capture = Capture(self.live.audio)
        self.events.put(("ready",))

    def close(self):
        if self.closing:
            return
        self.closing = True
        ui.save(font=self.font_size, geometry=self.root.geometry())
        self.root.withdraw()
        self.root.update()
        if self.live:
            self.capture.stop()
            self.live.stop()  # the last sentence is still translated and saved
        if self.translator is None:  # closed while it was starting: start() ends it
            self.loader.join(95)
        else:
            self.translator.close()
        self.root.destroy()

    def obey(self, port):
        """Take orders from the control window; end when it does."""
        try:
            with socket.create_connection(("127.0.0.1", port)) as s, s.makefile() as orders:
                for order in orders:
                    kind, _, value = order.strip().partition(" ")
                    if kind == "clear":
                        self.events.put(("clear", value == "1"))
                    elif kind == "to":
                        self.events.put(("to", value))
                    else:
                        break
        except OSError:
            pass
        self.events.put(("quit",))

    def run(self):
        def failed(args):
            traceback.print_exception(args.exc_type, args.exc_value, args.exc_traceback)
            self.events.put(("error", str(args.exc_value)))

        threading.excepthook = failed
        self.loader = threading.Thread(target=self.start, daemon=True)
        self.loader.start()
        self.root.mainloop()


if __name__ == "__main__":
    overlay = Overlay()
    if len(sys.argv) > 1:  # started by launcher.py
        threading.Thread(target=overlay.obey, args=(int(sys.argv[1]),), daemon=True).start()
    overlay.run()
