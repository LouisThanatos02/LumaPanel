# Windows 11 背景燈控套件

圓映使用 [Windows 動態光源](https://learn.microsoft.com/en-us/windows/apps/develop/devices-sensors/lighting-dynamic-lamparray) 控制相容的 LampArray 裝置。背景控制需要應用程式身分與 `com.microsoft.windows.lighting` 擴充宣告。單獨執行下載的 EXE 不會取得這個身分。這一頁供建置與驗證套件的人員使用。

## 先選擇執行方式

- 一般使用者直接開啟單檔版即可。使用 Windows 動態光源時，單檔版離開前景會停止。若是有相容華碩服務和主機板燈條的電腦，也可在單檔版選擇 ASUS Aura 保持背景連動。請先閱讀[接管範圍](../使用說明.md#asus-aura-備援)。
- 正式部署需使用有信任簽章的 MSIX。此版提供建置流程，未發行已簽署的安裝包。下方開發用附件只有宣告和圖示，單獨解壓縮不會安裝程式或取得控制權。
- 套件版資料放在使用者的 `%LOCALAPPDATA%\LumaPanel`，實際路徑可能受套件重新導向。單檔版則沿用執行檔旁的資料。兩版不會自動搬移排版、燈效設定或投放紀錄，請勿同時執行。

## 已具備開發環境的 Windows 11 測試機

僅適用於原本就允許本機[開發用目錄註冊](https://learn.microsoft.com/en-us/windows/apps/develop/testing/loose-file-registration)的環境。若組織原則或開發模式不允許註冊，請沿用單檔版。下列操作會為目前使用者註冊一個可執行完整桌面程式的開發套件。

1. 從[同一版發行頁](https://github.com/LouisThanatos02/LumaPanel/releases/tag/v1.15)下載 `LumaPanel-Background-Layout.zip`、`LumaPanel.exe`、`SHA256SUMS.txt`。用 PowerShell 的 `Get-FileHash` 核對 ZIP 和 EXE 摘要。
2. 關閉圓映。解壓縮到只有自己能修改的新資料夾，將同版 EXE 放在 `AppxManifest.xml` 旁。應只有這兩個檔案與 `Assets` 資料夾。開發套件會從此處執行，請保留資料夾，不要使用原有的投放或下載目錄。
3. 在該資料夾用 Windows PowerShell 執行 `Get-AppxPackage -Name LouisThanatos02.LumaPanel`。若已有套件，先檢查現有版本，請勿覆蓋。若沒有套件且確定要註冊，執行 `Add-AppxPackage -Register (Resolve-Path .\AppxManifest.xml).Path`。
4. 從開始功能表啟動，按 **Ctrl+Shift+L → Windows 原生**。若仍顯示「背景連動 · 需註冊」，本次程序沒有取得完整背景身分。請先退出其他版本並檢查啟動方式。
5. 測試完成要解除註冊，先退出圓映、備份套件資料。用 `Get-AppxPackage -Name LouisThanatos02.LumaPanel | Select-Object PackageFullName,InstallLocation,IsDevelopmentMode` 核對該資料夾與開發模式。僅對確認的測試套件執行 `Remove-AppxPackage -Package '此處換成測試套件的完整 PackageFullName'`。移除可能清除該套件的使用者資料。

## 建置完整 MSIX

1. 準備 Windows 11 x64、PowerShell 7 和 Windows SDK 的 x64 [MakeAppx](https://learn.microsoft.com/en-us/windows/msix/package/create-app-package-with-makeappx-tool)。依 [建置說明](../README.md) 先產生 `out\LumaPanel.exe`。
2. 在專案根目錄執行下列命令。將 `-Publisher` 的值換成簽署憑證的完整主體名稱。每次建置使用新輸出目錄，避免覆蓋先前成果。

```powershell
.\make-lighting-package.ps1 -Publisher 'CN=LouisThanatos02' -OutputDirectory .\out\lighting-msix
```

3. 取得 `out\lighting-msix\LumaPanel.msix`。此檔尚未簽署。腳本只封裝單檔執行程式、[套件宣告](lighting-manifest.xml) 和三張圖示，並使用 MakeAppx 的標準驗證。請保留 `layout.txt` 在本機，它含有建置路徑。
4. 發行前依 [Microsoft 的簽署說明](https://learn.microsoft.com/en-us/windows/msix/package/sign-app-package-using-signtool) 使用信任的程式碼簽署憑證，雜湊演算法選 SHA-256。簽署後重新計算檔案摘要。腳本本身不會安裝、註冊或簽署套件。

使用 `-Exe` 可指定其他已建置的圓映 x64 執行檔。套件固定使用 `LouisThanatos02.LumaPanel` 身分名稱及 `LumaPanel` 應用程式識別碼。桌面程式宣告 `runFullTrust`，不要求以系統管理員權限執行。

## 離線檢查與開發測試

已有 Windows 開發測試環境時，可另外產生[鬆散檔案配置](https://learn.microsoft.com/en-us/windows/apps/develop/testing/loose-file-registration)。

```powershell
.\make-lighting-package.ps1 -Loose -OutputDirectory .\out\lighting-test
```

這個選項只輸出開發用目錄，不執行 MakeAppx 或註冊。直接開啟資料夾內的 EXE 無法驗證背景權限。

## 換板後驗收

1. 完成可信任套件安裝後，退出既有單檔版，從開始功能表啟動已安裝的圓映。
2. 在「設定 → 個人化 → 動態光源」確認相容燈具與背景光源控制優先順序。套件身分無法保證 Windows 一定授予控制權。
3. 先用低亮度測試一個燈具，改用呼吸或漸變後縮到系統匣，確認燈效持續變化。最後從系統匣停止連動，確認已釋放控制權。

本版已離線核對套件結構，尚未實測套件安裝、背景優先順序或燈具反應。
