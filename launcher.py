"""Control window: checks this PC, downloads the models, starts and ends the subtitles."""

import ctypes
import hashlib
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import ttk

import ui
from engine import ASR_MODEL, LANGUAGES, LLM, MT_MODELS
from ui import say

HERE = Path(__file__).parent
GB = 1e9
HF = "https://huggingface.co/{}/resolve/{}/{}"
# url, bytes, sha256; pinned to the versions this tool was tested with
ASR = (HF.format("third-intelligence/Haas-ja-v1.5", "47249ad0723ee1c8863f5c992325f7e83c69c6d0",
                 "Haas-ja-v1.5.nemo"),
       1285447680, "1c1f202b7d832883c6e12e4866ef90cf3d4c1e30a46ce4f0a4616b5b7c81289d")
MT = {
    "7B": (HF.format("tencent/Hy-MT3-7B-GGUF", "4447cb3fa166b0a9b7219fe942a7fa979ac46423",
                     "Hy-MT3-7B-Q4_K_M.gguf"),
           5145531232, "e08a5098918c6615e1a84fbe714637237bfdc832e17761bdde4bb65878eb17c9"),
    "1.8B": (HF.format("tencent/Hy-MT3-1.8B-GGUF", "02969629feae5b30a9c084179517a5de188f8862",
                       "Hy-MT3-1.8B-Q8_0.gguf"),
             1908528448, "03e246991a57d31fe01ac203331e032eabd327ffd0098e570411b811f6119af8"),
}


def gpu():
    """(name, total MiB) of the first NVIDIA card, or None."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=15, check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout
        name, total = out.splitlines()[0].rsplit(",", 1)
        return name.strip(), int(total)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def suited(mib):
    """The translation model for a card of this size, or None. Measured with speech
    recognition loaded: 7B takes 7.7 GB, 1.8B 4.3 GB; the desktop needs some as well."""
    return "7B" if mib >= 9.5 * 1024 else "1.8B" if mib >= 5.5 * 1024 else None


def download(url, path, size, sha256, progress):
    """Fetch `url` to `path`, going on from an earlier try. `path` appears only when the
    file is whole and right. `progress(bytes so far)` is called along the way."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if have < size:
        if shutil.disk_usage(path.parent).free < size - have + GB:
            need = f"{(size - have) / GB:.1f} GB"
            raise OSError(say(f"磁碟空間不足，還需要 {need}", f"the disk is full, {need} more is needed"))
        request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        with urllib.request.urlopen(request, timeout=30) as r:
            if r.status != 206:  # the server sends it from the beginning
                have = 0
            with open(part, "ab" if have else "wb") as f:
                while block := r.read(1 << 20):
                    f.write(block)
                    have += len(block)
                    progress(have)
        if have < size:
            raise OSError(say("連線中斷", "the connection was lost"))
    with open(part, "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha256:
            f.close()
            part.unlink()
            raise OSError(say("檔案內容不正確，請重新下載", "the file is damaged and was removed"))
    os.replace(part, path)


class Launcher:
    def __init__(self):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        self.events = queue.Queue()  # other threads never touch the widgets
        self.model, self.child, self.link = None, None, None
        self.downloading = self.ending = self.leaving = False

        self.root = root = tk.Tk()
        root.title(say("日本直播即時翻譯", "Japan Live Translate"))
        root.resizable(False, False)
        ttk.Style().configure(".", font=("Microsoft JhengHei UI", 11))
        box = ttk.Frame(root, padding=20)
        box.pack()
        self.card = ttk.Label(box, text=say("正在檢查電腦…", "Checking this PC…"))
        self.card.grid(row=0, column=0, columnspan=3, sticky="w")
        self.advice = ttk.Label(box, font=("Microsoft JhengHei UI", 12, "bold"))
        self.advice.grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 12))
        self.bar = ttk.Progressbar(box, length=460, maximum=1)
        self.bar.grid(row=2, column=0, columnspan=3, sticky="ew")
        self.status = ttk.Label(box, wraplength=460)
        self.status.grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 14))
        self.bar.bind("<Configure>", lambda e: self.status.configure(wraplength=e.width))
        self.get = ttk.Button(box, text=say("下載模型", "Download models"), command=self.fetch)
        self.go = ttk.Button(box, text=say("開始", "Start"), command=self.start)
        self.end = ttk.Button(box, text=say("結束", "Stop"), command=self.stop)
        for i, b in enumerate((self.get, self.go, self.end)):
            b.grid(row=4, column=i, sticky="ew", padx=(0 if i == 0 else 8, 0), ipady=6)
            box.columnconfigure(i, weight=1, uniform="b")
        saved = ui.load()
        ttk.Label(box, text=say("翻譯成", "Translate into")).grid(row=5, column=0, sticky="w", pady=(16, 0))
        self.names = {name: code for code, (name, *_) in LANGUAGES.items()}
        self.to = ttk.Combobox(box, values=list(self.names), state="readonly",
                               font=("Microsoft JhengHei UI", 11))
        self.to.set(LANGUAGES.get(saved.get("to"), LANGUAGES[ui.DEFAULT_TARGET])[0])
        self.to.grid(row=5, column=1, columnspan=2, sticky="ew", padx=(8, 0), pady=(16, 0))
        self.to.bind("<<ComboboxSelected>>", self.set_to)
        self.clear = tk.BooleanVar(value=bool(saved.get("clear")))
        ttk.Checkbutton(box, text=say("字幕背景透明", "Clear subtitle background"),
                        variable=self.clear, command=self.set_clear).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=(14, 0))
        root.protocol("WM_DELETE_WINDOW", self.leave)
        self.refresh()
        threading.Thread(target=lambda: self.events.put(("card", gpu())), daemon=True).start()
        root.after(50, self._poll)

    def missing(self):
        """[(path, url, bytes, sha256)] still to download."""
        wanted = [(ASR_MODEL, *ASR), (MT_MODELS[self.model], *MT[self.model])]
        return [w for w in wanted if not os.path.exists(w[0])]

    def refresh(self, status=None):
        """Set the buttons from the state, and the status line."""
        missing = self.missing() if self.model else []
        can_start = self.model and not missing and not self.child and not self.downloading
        server = shutil.which("llama-server")
        self.get["state"] = "normal" if missing and not self.downloading else "disabled"
        self.go["state"] = "normal" if can_start and server else "disabled"
        self.end["state"] = "normal" if self.child and not self.ending else "disabled"
        if status is None and self.model:
            if missing:
                size = f"{sum(m[2] for m in missing) / GB:.1f} GB"
                status = say(f"需要下載 {size}，存到 {LLM}", f"{size} to download, saved in {LLM}")
            elif not server:
                status = say("缺少 llama.cpp，請在終端機執行 winget install llama.cpp，再重新開啟本程式",
                             "llama.cpp is missing. Run winget install llama.cpp in a terminal, "
                             "then open this program again")
            else:
                status = say("模型已就緒，可以開始", "The models are ready. You can start")
                self.bar["value"] = 1
        if status is not None:
            self.status["text"] = status

    def _poll(self):
        while not self.events.empty():
            kind, *data = self.events.get()
            if kind == "card":
                self._show_card(data[0])
            elif kind == "progress":
                done, total = data
                self.bar["value"] = done / total
                self.status["text"] = (
                    say("下載中", "Downloading") + f" {done / total:.0%} ({done / GB:.2f} / {total / GB:.2f} GB)"
                    if done < total else say("正在檢查檔案…", "Checking the files…"))
            elif kind == "downloaded":
                self.downloading = False
                self.refresh(data[0])
        if self.child and self.child.poll() is not None:
            crashed = self.child.returncode and not self.ending
            self.link.close()
            self.child, self.ending = None, False
            if self.leaving:
                return self.root.destroy()
            self.refresh(say("字幕程式意外結束，詳見 app.log",
                             "The subtitles stopped unexpectedly, see app.log") if crashed else None)
        self.root.after(100, self._poll)

    def _show_card(self, card):
        if card:
            self.card["text"] = say("顯示卡：", "Graphics card: ") + f"{card[0]} ({card[1] / 1024:.0f} GB)"
            self.model = suited(card[1])
        else:
            self.card["text"] = say("顯示卡：找不到 NVIDIA 顯示卡", "Graphics card: no NVIDIA card found")
        self.advice["text"] = (
            say("適合的翻譯模型：", "Suitable translation model: ") + self.model
            if self.model else say("這台電腦無法執行", "This PC cannot run it"))
        self.refresh(None if self.model else say(
            "需要 NVIDIA 顯示卡，記憶體 6 GB 以上", "An NVIDIA card with 6 GB of memory or more is needed"))

    # -- buttons -----------------------------------------------------------------

    def fetch(self):
        self.downloading, files = True, self.missing()
        self.refresh(say("連線中…", "Connecting…"))

        def work():
            done, total, error = 0, sum(f[2] for f in files), None
            try:
                for path, url, size, sha256 in files:
                    download(url, path, size, sha256,
                             lambda n: self.events.put(("progress", done + n, total)))
                    done += size
            except Exception as e:
                error = say(f"下載失敗：{e}。再按一次「下載模型」會從中斷處繼續",
                            f"Download failed: {e}. Press Download models again to go on from there")
            self.events.put(("downloaded", error))

        threading.Thread(target=work, daemon=True).start()

    def start(self):
        ui.save(clear=self.clear.get(), to=self.names[self.to.get()])
        # Its own process: ending it frees all of the card's memory. A socket rather than
        # stdin, because a blocked read of stdin can hang other code on Windows.
        with socket.create_server(("127.0.0.1", 0)) as server, \
                open(HERE / "app.log", "w", encoding="utf-8") as log:
            server.settimeout(0.2)
            self.child = subprocess.Popen(
                [sys.executable, "app.py", str(server.getsockname()[1])], cwd=HERE,
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                env={**os.environ, "JLT_MT": self.model, "PYTHONIOENCODING": "utf-8"},
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.link = None
            while not self.link:
                try:
                    self.link = server.accept()[0]
                except TimeoutError:
                    if self.child.poll() is not None:
                        self.child = None
                        return self.refresh(say("字幕程式無法啟動，詳見 app.log",
                                                "The subtitles did not start, see app.log"))
        self.refresh(say("執行中，請播放日文節目", "Running. Play a Japanese programme"))

    def _order(self, text):
        try:
            self.link.sendall(text.encode() + b"\n")
        except OSError:
            pass  # it has just ended; _poll notices

    def stop(self):
        self._order("quit")
        self.ending = True
        self.refresh(say("正在結束…", "Stopping…"))

    def set_clear(self):
        ui.save(clear=self.clear.get())
        if self.child:
            self._order(f"clear {int(self.clear.get())}")

    def set_to(self, _=None):
        self.to.selection_clear()
        ui.save(to=self.names[self.to.get()])
        if self.child:
            self._order(f"to {self.names[self.to.get()]}")

    def leave(self):
        if not self.child:
            return self.root.destroy()
        self.leaving = True
        if not self.ending:
            self.stop()


if __name__ == "__main__":
    Launcher().root.mainloop()
