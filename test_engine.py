"""Checks of the text logic; needs no GPU. Run: uv run test_engine.py"""

import numpy as np

from engine import SR, Segmenter, Steady, join_bytes, terms_in


def feed(script, seconds):
    """Run a fake recognizer that hears each (token, time) of `script` as it passes."""
    seg = Segmenter(None)

    def read(audio):
        end = seg.start + audio.size / SR
        heard = [(p, t - seg.start) for p, t in script if seg.start <= t < end - 0.05]
        # Like the real one: whatever it has heard so far ends in a full stop.
        if heard and heard[-1][0] not in "。、":
            heard.append(("。", heard[-1][1] + 0.05))
        return heard

    seg.read, out = read, []
    for _ in range(int(seconds / 0.25)):
        seg.push(np.full(SR // 4, 0.1, np.float32))
        out += seg.step()[0]
    return [t for t, *_ in out], [t for t, *_ in seg.step(flush=True)[0]]


# A sentence ends at its full stop, although the sound never does.
said = [("今日", 1), ("は", 1.5), ("晴れ", 2), ("。", 2.3), ("明日", 4), ("は", 4.5), ("雨", 5), ("。", 5.3)]
assert feed(said, 9) == (["今日は晴れ。", "明日は雨。"], []), feed(said, 9)
# The full stop a read puts after a half-heard sentence is not an end; nothing is lost at exit.
assert feed([("消費税", 1), ("を", 1.6), ("上げ", 2.2), ("ない", 2.8)], 3.2) == ([], ["消費税を上げない。"])
# Endless speech is cut at a comma, and without one at the limit; every word survives once.
words = [(chr(0x3042 + i), 0.5 + i * 0.5) for i in range(70)]
finals, rest = feed(words, 36)
assert finals and "".join(finals + rest).replace("。", "") == "".join(p for p, _ in words)
comma = words[:20] + [("、", 10.2)] + words[20:]
assert feed(comma, 20)[0][0].endswith("、")

# A pause after a particle does not end the sentence; a long one does.
half = [("右手", 1), ("の", 1.3), ("奥", 1.6), ("に", 1.9)]
more = [("見える", 4), ("岩", 4.4), ("です", 4.8), ("。", 5)]
assert feed(half + more, 7)[0] == ["右手の奥に見える岩です。"], feed(half + more, 7)
assert feed(half, 7)[0] == ["右手の奥に。"]

rare = [("を", 1), ("<0xE8>", 2), ("<0xA6>", 2.1), ("<0x97>", 2.2), ("いて", 3)]
assert join_bytes(rare) == [("を", 1), ("覗", 2), ("いて", 3)]
assert join_bytes(rare[:3]) == [("を", 1)]  # cut in the middle of the character

words = "# 大=錯\n大根=白蘿蔔\n大根おろし = 蘿蔔泥\n空=\n沒有等號\n"
assert terms_in("大根おろしを入れます。", words) == [("大根おろし", "蘿蔔泥")]
assert terms_in("大根で大根おろしを作る。", words) == [("大根おろし", "蘿蔔泥"), ("大根", "白蘿蔔")]
assert terms_in("空が青い。", words) == []

s = Steady()
assert s.update("政府將提高消費稅。") == ("", "政府將提高消費稅。")
assert s.update("政府將提高稅。") == ("政府將提高", "稅。")
assert s.update("政府表示不會。") == ("政府將提高", "")  # disagreement: hold, do not flash
assert s.update("政府表示不會提高。") == ("政府表示不會", "提高。")
# Languages with spaces: only whole words are held.
s = Steady()
s.update("The government will raise")
assert s.update("The government wants to") == ("The government", " wants to")
s = Steady()
s.update("He goes.")
assert s.update("He goes. Then home.") == ("He goes", ". Then home.")
print("ok")
