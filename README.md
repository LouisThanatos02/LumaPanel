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

## 1.13 風扇 RGB

按 **Ctrl + Shift + L**，直接點目前構圖取色，或從色票選擇。燈環在電腦上先預覽，按套用並確認後才會送出指令。

![風扇 RGB 視窗與目前構圖的取色色票](docs/rgb.png)

| 要達成的操作 | 選用工具 | 影響範圍 |
| --- | --- | --- |
| 恆亮、呼吸、彩虹、熄燈 | [SignalRGB](https://docs.signalrgb.com/guides/advanced-features/application-urls/) | 所有參與同步的裝置，可能包含鍵盤和記憶體 |
| 指定單一燈區恆亮或熄燈 | [OpenRGB 本機 SDK](https://gitlab.com/CalcProgrammer1/OpenRGB/-/blob/master/Documentation/OpenRGBSDK.md) | 選取的 Direct 逐燈區，需支援 SDK 通訊協定 v4 |

燈控軟體另行安裝，請避免多套工具同時控制同一裝置。TUF 集線器若接到同一條主機板 ARGB 同步訊號，風扇會一起變色。PWM 轉速線不傳燈色。詳見[接線與疑難排解](使用說明.md#風扇-rgb)。

## 排版與輪播

- **移動一組數值**　從空白處拖曳框選，或按住 Ctrl 逐項點選。用「排列」對齊兩項以上的元件，三項以上可均分間距。
- **調整留白**　拖動邊角縮放元件，靠近其他元件或圓心時吸附。按住 Alt 可暫停吸附與防重疊。縮小底圖後按「移動背景」，留出放數值的空間。
- **整組改樣式**　多選後一起調整字級、字色、底色或透明底。按 Ctrl + Z 復原整組變更。
- **重用排版**　套用三種內建範本，或另存自己的版本。透過 `.lumapreset` 分享排版，檔案不含素材或監看讀值。
- **輪播重排**　優先重用未變動的縮圖，減少反覆拖曳與復原時重繪的次數。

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

執行 `.\.dev\Scripts\python.exe app.py` 可開啟原始碼版。封裝結果為 `out\LumaPanel.exe`。1.13 測試涵蓋離線編輯、轉檔、模擬通訊、燈效連結與分區封包、單檔啟動。未驗證實際風扇亮燈或重新實測面板投放。

圓映為獨立開發的非官方工具。詳見[第三方元件與授權](THIRD_PARTY.md)。
