# 圓映 LumaPanel

把圖片、GIF 和影片拖進圓形預覽，調整構圖，再投放到喬思伯水冷螢幕。CPU 溫度、顯卡負載和時鐘可以直接疊在動畫上。

**[下載 Windows 單檔版](https://github.com/LouisThanatos02/LumaPanel/releases/latest/download/LumaPanel.exe)**　·　[更新日誌](CHANGELOG.md)　·　[使用說明](使用說明.md)　·　[發行檔與 SHA-256](https://github.com/LouisThanatos02/LumaPanel/releases/latest)

![圓映素材疊圖編輯器，示範讀值](docs/editor.png)

## 第一次投放

1. 確認面板是 `bd09circle_qsb`、480 × 480、原廠播放器 98.0。只連接一台面板。其他型號與韌體尚未支援。
2. 保留 J-Center 安裝的 ADB，從系統匣退出 J-Center。圓映會使用 `C:\Program Files (x86)\horiemtech\J-Center\ADB\adb.exe`。
3. 把 `LumaPanel.exe` 放到可寫入的資料夾後開啟。拖入素材，滾輪縮放、拖曳構圖，按「投放到水冷螢幕」。
4. 要加入監看，按 **Ctrl + Shift + M**，選擇數值或套用範本。勾選「只傳數值」，設定 1～3600 秒後按「持續更新」。動畫會接著播放，到片尾再循環。

> 「只傳數值」會用到原廠自訂主題，可能覆寫面板記住的自訂排版。請先保留原有配置。升級圓映時，保留程式旁的 `panel-cache` 和 `framing.json`。

## 1.12 排版工具

- **移動一組數值**　從空白處拖曳框選，或按住 Ctrl 逐項點選。用「排列」對齊兩項以上的元件，三項以上可均分間距。
- **調整留白**　拖動邊角縮放元件，靠近其他元件或圓心時吸附。按住 Alt 可暫停吸附與防重疊。縮小底圖後按「移動背景」，留出放數值的空間。
- **重用排版**　可套用三種內建範本，或另存自己的版本。範本只記錄排版，換圖也能沿用。

![內建排版範本](docs/presets.png)

## 監看來源

Windows 可提供 CPU 使用率與記憶體資料。NVIDIA 顯卡資料需相容驅動及 nvidia-smi，CPU 溫度需開啟 MSI Afterburner 的 CPU temperature 監測。已有相容的 ARGUS 本機取樣元件也可沿用。這些外部工具均未隨附。上圖使用模擬資料示範排版。

## 從原始碼執行與建置

Windows x64、Python 3.12，在專案根目錄開啟 PowerShell。

```powershell
py -3.12 -m venv .dev
.\.dev\Scripts\python.exe -m pip install -r requirements.txt
.\.dev\Scripts\python.exe tests\run.py
.\build.ps1
```

執行 `.\.dev\Scripts\python.exe app.py` 可開啟原始碼版。封裝結果為 `out\LumaPanel.exe`。離線測試使用合成素材與模擬資料，無須連接面板。1.12 的驗證範圍涵蓋離線編輯、轉檔、模擬通訊與單檔啟動，尚未重新實測實機投放。

圓映為獨立開發的非官方工具。詳見[第三方元件與授權](THIRD_PARTY.md)。
