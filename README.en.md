# Japan Live Translate

[繁體中文](README.md) | **English**

Listens to whatever your PC is playing, translates the Japanese speech live into one of 12 languages, and shows it in a floating window. Everything runs on your own PC at no cost. After the first setup and model download it needs no internet connection.

## Install

You need Windows and an NVIDIA graphics card with 6 GB of memory or more. On GitHub, use Code → Download ZIP and unzip it (or `git clone` this project), then double-click `start.bat`.

If [uv](https://docs.astral.sh/uv/) or [llama.cpp](https://github.com/ggml-org/llama.cpp) is missing, a window offers to install it. Press OK and it is installed with winget.

| Download | Size (about) | When |
|---|---|---|
| uv | 16 MB | After opening `start.bat`, if missing |
| llama.cpp | 31 MB | After opening `start.bat`, if missing |
| Python packages | 4.4 GB once installed | First start |
| Models | 3.2 or 6.4 GB | After pressing **Download models** |

uv and llama.cpp come to about 47 MB together; this changes a little with each version. If the PC has no Microsoft Visual C++ runtime, winget downloads about 19 MB more.

## Use

1. Double-click `start.bat` to open the control window. The first time, it installs the packages it needs, which can take 5 minutes or more.
2. The control window checks your graphics card and picks a suitable translation model. If models are missing, press **Download models**. After an interruption, press it again to carry on where it stopped.
3. Press **Start** and wait for the subtitle window to say it is ready (about 15–20 seconds). **Stop** saves the last sentence and closes the subtitles.
4. Play a Japanese programme in any player or browser. The sound must go to the default Windows output device.

| Graphics card memory | Translation model | Download (with speech recognition) |
|---|---|---|
| 10 GB or more | 7B | 6.4 GB |
| 6 GB or more | 1.8B (faster, rougher translation) | 3.2 GB |

**Translate into** sets the subtitle language: Traditional Chinese, Simplified Chinese, English, Korean, Vietnamese, Thai, Indonesian, Spanish, French, German, Portuguese or Russian. You can change it while the subtitles are running, and it applies from the next sentence.

The windows are in Traditional Chinese if Windows is displayed in Chinese, and in English otherwise.

**Clear subtitle background** removes the black background and outlines the text. You can switch it while the subtitles are running. Clicks then go through to the player behind, so drag **✥ Move** in the bottom left corner to move the subtitles.

In the subtitle window:

| Action | Effect |
|---|---|
| Drag the window | Move it |
| Drag ◢ in the bottom right corner | Resize it |
| Mouse wheel | Change the text size |
| Right-click | Menu: text size, open the subtitle folder, quit |

White text is settled. The grey end of a line may still change. The grey lines above are the previous two sentences; if you cannot see them, make the window taller by dragging ◢.

If a term keeps being translated wrong, list it in a glossary file, one `Japanese=translation` per line. It applies from the next sentence after you save. Each language has its own file: `glossary.txt` for Traditional Chinese, `glossary.en.txt` for English, `glossary.ko.txt` for Korean, and so on.

Subtitles are saved in `transcripts/`, one file per session, with the time, the translation and the Japanese original.

## Models

Models are kept in `models/` inside this project. Set the environment variable `JLT_MODELS` to use another folder.

- Speech recognition `Haas-ja-v1.5\Haas-ja-v1.5.nemo`: [third-intelligence/Haas-ja-v1.5](https://huggingface.co/third-intelligence/Haas-ja-v1.5)
- Translation `Hy-MT3\Hy-MT3-7B-Q4_K_M.gguf`: [tencent/Hy-MT3-7B-GGUF](https://huggingface.co/tencent/Hy-MT3-7B-GGUF)
- Translation `Hy-MT3\Hy-MT3-1.8B-Q8_0.gguf`: [tencent/Hy-MT3-1.8B-GGUF](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF)

## Development

- `launcher.py`: control window (checks the PC, downloads models, starts and stops the subtitles)
- `setup.ps1`: run by `start.bat` to install uv or llama.cpp when missing
- `ui.py`: window language and settings file
- `engine.py`: speech recognition, sentence splitting, translation
- `app.py`: sound capture, subtitle window, saving
- `uv run test_engine.py`: checks sentence splitting and subtitle steadying; needs no graphics card
- `uv run test_launcher.py`: checks model choice and resumed downloads; needs no graphics card or internet
- `uv run bench.py run clip.wav`: measures the delay on a recording (make one with `bench.py record clip.wav 60`)

## License

The code of this project is under the [MIT License](LICENSE). The speech recognition and translation models are not part of it; their authors provide them under Apache-2.0.
