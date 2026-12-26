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

## 1.15 背景連動與個人化燈效

按 **Ctrl + Shift + L** 開啟「風扇 RGB」。預設使用 Windows 動態光源，支援 LampArray 的裝置無須安裝 SignalRGB。想先看效果，載入影片後按「素材追色 → 僅預覽」，左側燈環就會跟著畫面變色，不會接管燈具。

![背景版的三色漸變與系統匣選項，模擬裝置](docs/rgb.png)

**想縮到系統匣？** 單檔版可選 ASUS Aura，需華碩服務且會接管全部 Aura 裝置。Windows 動態光源需要已註冊的[背景版](docs/lighting-package.md)。上圖示範已具備身分的狀態，單獨執行 EXE 只提供 Windows 前景控制。

1. 選擇燈具及效果。確認「背景連動 · 開」，按「啟用燈效」並核對控制範圍。
2. 按「縮到系統匣」，右鍵點圓映圖示就能查看狀態、改亮度或停止連動。
3. 想先試配色，按「三色漸變 → 個人化與設定檔」，選一組顏色後按「帶回編輯器 → 僅預覽」。可儲存 12 組預設，不會自動接管燈具。

![自訂三色配色、定時停止與具名預設](docs/styles.png)

- **素材追色**　可跟隨正在投放的成品，或取樣目前編輯的構圖與片段。動畫以本機時間估算播放位置，每秒取色 5 次。
- **溫度連動**　讀取感測器，選擇 CPU 或 GPU。可更換三段配色及低溫、高溫門檻。只反映讀值，不影響轉速。
- **開始與停止**　按「讀取裝置」，選擇目標，按「啟用燈效」並確認。可從燈控視窗或系統匣停止連動。不會在下次啟動自動接管。

| 要達成的操作 | 選用工具 | 影響範圍 |
| --- | --- | --- |
| 原生燈控、追色、溫度連動 | [Windows LampArray](https://learn.microsoft.com/en-us/windows/apps/develop/devices-sensors/lighting-dynamic-lamparray) | 整個選定燈具，單檔版離開前景即停止 |
| 華碩主機板燈條備援，同樣支援連動 | [ASUS Aura SDK](https://www.asus.com/microsite/aurareadydevportal/installation.html) | 接管所有 Aura 裝置，僅向唯一可辨識的主機板燈條寫入。釋放時可能全體恢復預設 |
| 恆亮、呼吸、彩虹、熄燈 | [SignalRGB](https://docs.signalrgb.com/guides/advanced-features/application-urls/) | 所有參與同步的裝置，可能包含鍵盤和記憶體 |
| 指定單一燈區恆亮或熄燈 | [OpenRGB 本機 SDK](https://gitlab.com/CalcProgrammer1/OpenRGB/-/blob/master/Documentation/OpenRGBSDK.md) | 選取的 Direct 逐燈區，需支援 SDK 通訊協定 v4 |

Windows 原生模式使用系統介面，其餘路徑需另備對應服務或程式。請避免多套工具同時控制同一裝置。共用 TUF 集線器同步訊號的風扇會一起變色。詳見[接線與換板檢查](使用說明.md#風扇-rgb)。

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

執行 `.\.dev\Scripts\python.exe app.py` 可開啟原始碼版。封裝結果為 `out\LumaPanel.exe`。1.15 以模擬裝置驗證背景連動、控制權交接、裝置失聯及系統匣操作，另核對 Windows 套件內容和單檔啟動。未在實機安裝或註冊套件，也未驗證真實主機板、風扇或面板投放。

圓映為獨立開發的非官方工具。詳見[第三方元件與授權](THIRD_PARTY.md)。
