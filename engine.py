"""Japanese audio -> sentences -> another language, all on the local GPU."""

import json
import os
import queue
import re
import socket
import subprocess
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

import numpy as np

from ui import say

SR = 16000
LLM = os.environ.get("JLT_MODELS") or str(Path(__file__).with_name("models"))
ASR_MODEL = LLM + r"\Haas-ja-v1.5\Haas-ja-v1.5.nemo"
MT_MODELS = {
    "7B": LLM + r"\Hy-MT3\Hy-MT3-7B-Q4_K_M.gguf",
    "1.8B": LLM + r"\Hy-MT3\Hy-MT3-1.8B-Q8_0.gguf",
}
MT_MODEL = MT_MODELS[os.environ.get("JLT_MT", "7B")]

STEP = 0.25  # seconds of new audio between reads
SETTLE = 1.0  # a sentence end counts once this much audio follows it
PAUSE = 2.5  # with no clear sentence end: this long without a new word ends the sentence
SOFT_MAX = 16.0  # past this, a comma is good enough to cut at
HARD_MAX = 24.0  # past this, cut at the widest gap (the model reads up to about 30 s)
SENTENCE_END = "。？！?!"
UNFINISHED = tuple("がはをにでとてへも、")  # after one of these, a full stop is likely just a pause
CONTEXT = 4  # earlier sentences shown to the translator
KANA = re.compile("[ぁ-ゖァ-ヺ]")
HAN = re.compile("[一-鿿]")
WORD = r"[^\W\u0e00-\u0e7f\u3040-\u30ff\u4e00-\u9fff]"  # letters of languages that space their words
_STYLE = "电视字幕的自然口语，简洁，"
_FILLERS = "省略「えー」等语气填充词"
_PLAIN_ENDS = "句尾不加「啦」「喔」「呢」「啊」等语气词，"
LANGUAGES = {  # code: (name in the menu, name for the translator, style)
    "zh-TW": ("繁體中文", "繁体中文", "台湾" + _STYLE + _PLAIN_ENDS + _FILLERS),
    "zh-CN": ("简体中文", "简体中文", _STYLE + _PLAIN_ENDS + _FILLERS),
    **{code: (name, zh, _STYLE + _FILLERS) for code, name, zh in (
        ("en", "English", "英语"), ("ko", "한국어", "韩语"), ("vi", "Tiếng Việt", "越南语"),
        ("th", "ไทย", "泰语"), ("id", "Bahasa Indonesia", "印尼语"), ("es", "Español", "西班牙语"),
        ("fr", "Français", "法语"), ("de", "Deutsch", "德语"), ("pt", "Português", "葡萄牙语"),
        ("ru", "Русский", "俄语"),
    )},
}


def glossary(target):
    """glossary.txt is for Traditional Chinese; another language has its own, like
    glossary.en.txt, if there is one."""
    name = "glossary.txt" if target == "zh-TW" else f"glossary.{target}.txt"
    return Path(__file__).with_name(name)


def terms_in(text, glossary):
    """The "日文=中文" lines of `glossary` whose Japanese is in `text`, longest first: a
    term inside a longer one (大根 in 大根おろし) counts only where it stands alone."""
    pairs = [[x.strip() for x in line.split("=", 1)] for line in glossary.splitlines()
             if "=" in line and not line.startswith("#")]
    found = []
    for ja, zh in sorted(pairs, key=lambda p: -len(p[0])):
        if ja and zh and ja in text:
            found.append((ja, zh))
            text = text.replace(ja, "\n")
    return found


def join_bytes(tokens):
    """The recognizer spells rare characters as UTF-8 bytes (覗 = <0xE8><0xA6><0x97>):
    put them back together."""
    out, run = [], []
    for piece, t in [*tokens, ("", 0)]:
        if re.fullmatch("<0x[0-9A-F]{2}>", piece):
            run.append((int(piece[3:5], 16), t))
            continue
        if run:
            out.append((bytes(b for b, _ in run).decode("utf-8", "ignore"), run[0][1]))
            run = []
        out.append((piece, t))
    return [(p, t) for p, t in out if p]


class Recognizer:
    """Haas-ja-v1.5: audio -> [(token text, seconds)]."""

    def __init__(self):
        import haas_asr
        import haas_asr.fast
        import torch

        self.torch = torch
        self.model = haas_asr.load_model(ASR_MODEL, device="cuda")
        self.fast = haas_asr.fast.accelerate(self.model)  # only weakly held by the model
        for seconds in (1, 4, 12):  # the first reads are slow
            self.read(np.zeros(seconds * SR, np.float32))

    def read(self, audio):
        # The public call returns text only; the times are needed to cut between words.
        # Short clips would be padded on both sides, which shifts the times: pad the end.
        audio = np.pad(audio, (0, max(0, self.fast.pad_min - audio.size)))
        with self.torch.inference_mode():
            encoded, lengths, done = self.fast.encode([audio])
            if done is not None:
                self.torch.cuda.current_stream(encoded.device).wait_event(done)
            hyp = self.fast._decoding().rnnt_decoder_predictions_tensor(
                encoder_output=encoded, encoded_lengths=lengths, return_hypotheses=True
            )[0]
        pieces = self.model.tokenizer.ids_to_tokens(hyp.y_sequence.tolist())
        return join_bytes(
            (p.replace("▁", ""), t * 0.08) for p, t in zip(pieces, hyp.timestamp.tolist())
        )


class Segmenter:
    """Splits a live stream into sentences where the recognizer hears them end.

    Loudness cannot do this: programmes keep music under the speech, so there is no
    silence to find. `read` maps audio to [(token, seconds)]."""

    def __init__(self, read):
        self.read = read
        self.audio = np.zeros(0, np.float32)
        self.start = 0.0  # stream time where self.audio begins
        self.unread = 0
        self.previous = ""

    def push(self, samples):
        self.audio = np.concatenate([self.audio, samples])
        self.unread += samples.size

    def step(self, flush=False):
        """Read the open audio. Returns (finished sentences, open text), each sentence
        as (text, start, end) in stream seconds; None when there is nothing new."""
        if not flush and self.unread < STEP * SR:
            return None
        self.unread = 0
        if self.audio.size < 0.3 * SR:
            return [], ""
        tokens = self.read(self.audio) if np.abs(self.audio).max() > 1e-3 else []
        length = self.audio.size / SR
        if not tokens:
            if length > 2:
                self._drop(length - 1)
            self.previous = ""
            return [], ""
        text = "".join(p for p, _ in tokens)
        last = len(tokens) - 1 if flush else self._last_final(tokens, length)
        done = []
        if last is not None:
            done = self._sentences(tokens[: last + 1])
            after = tokens[last + 1][1] if last + 1 < len(tokens) else length
            self._drop(max(tokens[last][1] + 0.08, after - 0.3))
            text = "".join(p for p, _ in tokens[last + 1 :])
        self.previous = text
        return done, text

    def _last_final(self, tokens, length):
        """Index of the last token that can be committed, or None."""
        ends, commas, so_far = [], [], ""
        for i, (piece, t) in enumerate(tokens):
            so_far += piece
            # Unchanged since the last read, and enough audio behind it to trust it: a
            # read always ends in a full stop, whether or not the speaker does.
            if length - t >= SETTLE and self.previous.startswith(so_far):
                if piece[-1:] and piece[-1] in SENTENCE_END:
                    paused = i == len(tokens) - 1 and so_far[:-1].endswith(UNFINISHED)
                    if not paused:
                        ends.append(i)
                elif piece.endswith("、"):
                    commas.append(i)
        if ends:
            return ends[-1]
        if length - tokens[-1][1] >= PAUSE:
            return len(tokens) - 1
        if length > SOFT_MAX and commas:
            return commas[-1]
        if length > HARD_MAX and len(tokens) > 1:
            gaps = [(b[1] - a[1], i) for i, (a, b) in enumerate(zip(tokens, tokens[1:]))]
            return max(gaps[len(gaps) // 2 :])[1]
        return None

    def _sentences(self, tokens):
        out, text, begin = [], "", None
        for i, (piece, t) in enumerate(tokens):
            begin = t if begin is None else begin
            text += piece
            if i == len(tokens) - 1 or (piece[-1:] and piece[-1] in SENTENCE_END):
                if text.strip(SENTENCE_END + "、 "):
                    out.append((text, self.start + begin, self.start + t))
                text, begin = "", None
        return out

    def _drop(self, seconds):
        n = min(self.audio.size, int(seconds * SR))
        self.audio = self.audio[n:]
        self.start += n / SR


class Translator:
    """Hy-MT3 in a private llama-server on this machine."""

    PLAIN = "将以下文本翻译为{to}，注意只需要输出翻译后的结果，不要额外解释：\n\n{text}"
    PROMPT = (
        "【背景信息】\n日本电视节目的即时字幕。\n{context}\n\n"
        "请结合背景信息将以下文本翻译为{to}。注意翻译的风格要严格符合"
        "【{style}】，只输出翻译结果：\n\n"
        "【待翻译文本】\n{text}"
    )
    target = "zh-TW"  # a key of LANGUAGES; may change at any time

    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.log = open("llama-server.log", "w")
        self.proc = subprocess.Popen(
            ["llama-server", "-m", MT_MODEL, "--host", "127.0.0.1", "--port", str(port),
             "-dev", "Vulkan0", "-ngl", "99", "-c", "4096", "-np", "1", "--jinja"],
            stdout=self.log, stderr=self.log, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            deadline = time.monotonic() + 90
            while True:
                if self.proc.poll() is not None:
                    raise RuntimeError(say("llama-server 無法啟動，詳見 llama-server.log",
                                           "llama-server did not start, see llama-server.log"))
                try:
                    urllib.request.urlopen(self.url + "/health", timeout=1).close()
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise RuntimeError(say("llama-server 逾時，詳見 llama-server.log",
                                               "llama-server timed out, see llama-server.log")) from None
                    time.sleep(0.25)
            self.translate("こんにちは。")  # the first call is slow
        except BaseException:
            self.close()
            raise

    def translate(self, text, context=()):
        """`context`: the Japanese sentences before `text`."""
        target = self.target
        _, to, style = LANGUAGES[target]
        try:  # read every time, so an edit counts from the next sentence
            terms = terms_in(text, glossary(target).read_text("utf-8-sig", errors="replace"))
        except OSError:
            terms = []
        known = "".join(f"{ja} 翻译成 {zh}\n" for ja, zh in terms)
        known = known and f"参考下面的翻译：\n{known}\n"
        zh = self._ask(known + self.PROMPT.format(
            context="\n".join(context), text=text, to=to, style=style))
        # The longer prompt sometimes hands the Japanese back; the plain one does not.
        if not zh or KANA.search(zh) or (not target.startswith("zh") and HAN.search(zh)):
            zh = self._ask(known + self.PLAIN.format(text=text, to=to))
        return zh

    def _ask(self, prompt):
        body = json.dumps({
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0, "max_tokens": 256, "cache_prompt": True,
        }).encode()
        request = urllib.request.Request(
            self.url + "/v1/chat/completions", body, {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=30) as r:
            return json.load(r)["choices"][0]["message"]["content"].strip()

    def close(self):
        self.proc.kill()
        self.proc.wait()
        self.log.close()


class Steady:
    """Steadies a draft that is translated again and again: what two translations in a
    row agree on is held until a longer agreement replaces it."""

    def __init__(self):
        self.previous = self.solid = ""

    def update(self, text):
        """(held part, tail that may still change)"""
        agreed = os.path.commonprefix([self.previous, text])
        after = self.previous[len(agreed):][:1] + text[len(agreed):][:1]
        if re.search(WORD, after):  # do not hold half a word
            agreed = re.sub(WORD + "+$", "", agreed)
        agreed = agreed.rstrip("。，、！？….,!? ")
        if len(agreed) > len(self.solid):
            self.solid = agreed
        self.previous = text
        tail = text[len(self.solid):] if text.startswith(self.solid) else ""
        return self.solid, tail


class Live:
    """Runs recognition and translation on two threads.

    Put 16 kHz mono float32 blocks in ``audio``. ``on_draft(solid, tail, heard)`` and
    ``on_final(zh, ja, start, end)`` are called from the translation thread; times are
    seconds of audio since the start."""

    def __init__(self, recognizer, translator, on_draft, on_final):
        self.audio = queue.Queue()
        self.segmenter = Segmenter(recognizer.read)
        self.translator = translator
        self.on_draft, self.on_final = on_draft, on_final
        self.finals = deque()
        self.draft = None  # (sentence number, text, seconds heard); only the newest counts
        self.changed = threading.Condition()
        self.ended = False
        self.threads = [threading.Thread(target=f, daemon=True) for f in (self._hear, self._speak)]
        for t in self.threads:
            t.start()

    def stop(self, timeout=8):
        """Finish the open sentence, then stop."""
        self.audio.put(None)
        for t in self.threads:
            t.join(timeout)

    def _hear(self):
        heard, number, last, going = 0, 0, "", True
        while going:
            blocks = [self.audio.get()]
            while not self.audio.empty():
                blocks.append(self.audio.get())
            for block in blocks:
                if block is None:
                    going = False
                    break
                self.segmenter.push(block)
                heard += block.size
            result = self.segmenter.step(flush=not going)
            if result is None:
                continue
            done, text = result
            with self.changed:
                self.finals.extend(done)
                number += len(done)
                if done or text != last:
                    self.draft = (number, text, heard / SR) if text else None
                last = text
                self.changed.notify()
        with self.changed:
            self.ended = True
            self.changed.notify()

    def _speak(self):
        steady, current = Steady(), 0
        before = deque(maxlen=CONTEXT)
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.finals or self.draft or self.ended)
                if self.finals:
                    final, draft = self.finals.popleft(), None
                elif self.draft:
                    final, (draft, self.draft) = None, (self.draft, None)
                else:
                    return
            if final:
                ja, start, end = final
                self.on_final(self.translator.translate(ja, before), ja, start, end)
                before.append(ja)
            else:
                number, ja, heard = draft
                if number != current:
                    steady, current = Steady(), number
                self.on_draft(*steady.update(self.translator.translate(ja, before)), heard)
