# 日本直播即時翻譯

**繁體中文** | [English](README.en.md)

擷取電腦正在播放的聲音,把日文即時翻成中文、英文等 12 種語言,用浮動視窗顯示。全部在本機執行,不需要付費;除了第一次安裝和下載模型,也不需要連網。

## 安裝

需要 Windows 和 NVIDIA 顯示卡(記憶體 6 GB 以上)。在 GitHub 按 Code → Download ZIP 下載本專案並解壓縮(或用 `git clone`),再雙擊 `start.bat`。

缺少 [uv](https://docs.astral.sh/uv/) 或 [llama.cpp](https://github.com/ggml-org/llama.cpp) 時會跳出視窗,按「確定」就會用 winget 自動安裝。

| 下載項目 | 大小(約) | 時機 |
|---|---|---|
| uv | 16 MB | 缺少時,雙擊 `start.bat` 後 |
| llama.cpp | 31 MB | 缺少時,雙擊 `start.bat` 後 |
| Python 套件 | 安裝後佔 4.4 GB | 第一次啟動 |
| 模型 | 3.2 或 6.4 GB | 按「下載模型」後 |

uv 和 llama.cpp 共約 47 MB,大小會隨版本略有不同。電腦如果沒有 Microsoft Visual C++ 執行元件,winget 會另外下載約 19 MB。

## 使用

1. 雙擊 `start.bat`,開啟控制視窗。第一次會先安裝所需套件,可能要等 5 分鐘以上。
2. 控制視窗會檢查顯示卡,選出適合的翻譯模型。缺少模型時按「下載模型」,中斷後再按一次會從中斷處繼續。
3. 按「開始」,等字幕視窗顯示「準備好了」(約 15–20 秒)。按「結束」會存好最後一句並關閉字幕。
4. 用任何播放器或瀏覽器播放日文節目,聲音要從 Windows 的預設輸出裝置播出。

| 顯示卡記憶體 | 翻譯模型 | 需下載(含辨識模型) |
|---|---|---|
| 10 GB 以上 | 7B | 6.4 GB |
| 6 GB 以上 | 1.8B(較快,翻譯較粗略) | 3.2 GB |

「翻譯成」選單可選字幕語言,執行中也能切換,從下一句開始生效:繁體中文、簡體中文、英文、韓文、越南文、泰文、印尼文、西班牙文、法文、德文、葡萄牙文、俄文。

Windows 顯示語言是中文時,介面用繁體中文,其他語言用英文。

勾選「字幕背景透明」會去掉黑底,字加上黑邊,執行中也能切換。透明時滑鼠會點到後面的播放器,要移動字幕請拖曳左下角的「✥ 拖曳」。

字幕視窗的操作:

| 操作 | 效果 |
|---|---|
| 拖曳視窗 | 移動 |
| 拖曳右下角 ◢ | 改變大小 |
| 滑鼠滾輪 | 調整字的大小 |
| 右鍵 | 選單:開啟字幕資料夾、結束 |

白字是已穩定的譯文,灰色句尾還可能變動,上方灰字是前兩句（視窗太矮時看不到，拖曳 ◢ 拉高即可）。

有詞一直翻錯時，在 `glossary.txt` 加一行「日文=中文」並存檔，下一句就生效。這個檔案只用於繁體中文；其他語言可另建一個，例如英文用 `glossary.en.txt`，寫「日文=英文」。

字幕存在 `transcripts/`,每次啟動一個檔案,包含時間、譯文和日文原文。

## 模型

模型放在本專案的 `models/`(可用環境變數 `JLT_MODELS` 改位置):

- 語音辨識 `Haas-ja-v1.5\Haas-ja-v1.5.nemo`:[third-intelligence/Haas-ja-v1.5](https://huggingface.co/third-intelligence/Haas-ja-v1.5)
- 翻譯 `Hy-MT3\Hy-MT3-7B-Q4_K_M.gguf`:[tencent/Hy-MT3-7B-GGUF](https://huggingface.co/tencent/Hy-MT3-7B-GGUF)
- 翻譯 `Hy-MT3\Hy-MT3-1.8B-Q8_0.gguf`:[tencent/Hy-MT3-1.8B-GGUF](https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF)

## 開發

- `launcher.py`:控制視窗(檢查電腦、下載模型、開始與結束)
- `setup.ps1`:缺少 uv 或 llama.cpp 時,由 `start.bat` 執行來安裝
- `ui.py`:介面語言與設定檔
- `engine.py`:辨識、斷句、翻譯
- `app.py`:聲音擷取、浮動視窗、存檔
- `uv run test_engine.py`:檢查斷句與字幕穩定邏輯,不需要顯示卡
- `uv run test_launcher.py`:檢查模型選擇與下載續傳,不需要顯示卡或網路
- `uv run bench.py run clip.wav`:用錄音測延遲(先用 `bench.py record clip.wav 60` 錄一段)

## 授權

本專案的程式碼採用 [MIT 授權](LICENSE)。語音辨識和翻譯模型不包含在內,由各自的作者以 Apache-2.0 授權提供。
