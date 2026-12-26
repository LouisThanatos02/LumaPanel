# 第三方元件

圓映為獨立開發的 Windows 桌面程式，與所列廠商無隸屬關係。套件版本見 requirements.txt。各元件由原作者保有權利。

- Python 3.12.10，Python Software Foundation。授權全文見 licenses/Python.txt。[Python 原始碼](https://www.python.org/downloads/release/python-31210/)
- Qt、PySide6 Essentials、Shiboken6 6.12.1，The Qt Company 與貢獻者。使用動態函式庫。見 licenses/LGPL-3.0.txt、licenses/GPL-3.0.txt。[Qt 原始碼](https://download.qt.io/archive/qt/6.12/6.12.1/) · [Qt for Python 原始碼](https://code.qt.io/cgit/pyside/pyside-setup.git/)
- FFmpeg 9.0.2 essentials，FFmpeg 開發者與各函式庫作者。程式透過子程序執行 imageio-ffmpeg 0.8.2 所附的 Windows 版本，包含 libx264。見 licenses/GPL-3.0.txt、licenses/imageio-ffmpeg.txt。[FFmpeg 原始碼](https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz) · [Windows 組建](https://www.gyan.dev/ffmpeg/builds/) · [x264 原始碼](https://code.videolan.org/videolan/x264)
- PyInstaller 6.22.3。授權及發行例外見 licenses/PyInstaller.txt。[原始碼](https://github.com/pyinstaller/pyinstaller)
- [PyWinRT](https://github.com/pywinrt/pywinrt) 4.2.1 與 Windows 投影套件，MIT 授權見 licenses/PyWinRT.txt。使用 [Windows LampArray](https://learn.microsoft.com/en-us/windows/apps/develop/devices-sensors/lighting-dynamic-lamparray)。
- [pywin32](https://github.com/mhammond/pywin32) 312，使用 PythonCOM 與 PyWinTypes，授權見 licenses/pywin32-com.txt、licenses/pywin32.txt。[typing_extensions](https://github.com/python/typing_extensions) 4.16.0，授權見 licenses/typing-extensions.txt。

在 Windows 使用原始碼及 build.ps1 可以替換相容的 Qt 函式庫並重新封裝。可透過 IMAGEIO_FFMPEG_EXE 指定替代的 FFmpeg 執行檔後重新建置。授權文字隨程式封裝，亦可在[原始碼倉庫](https://github.com/LouisThanatos02/LumaPanel/tree/main/licenses)查看。

J-Center、ADB、原廠面板程式、ARGUS、MSI Afterburner、NVIDIA 驅動、ASUS Aura SDK 與 Lighting Service、SignalRGB 與 OpenRGB 均未隨附。使用 Aura 備援時需系統已提供 [ASUS 官方服務與 HAL](https://www.asus.com/microsite/aurareadydevportal/installation.html)。

燈效功能使用 [SignalRGB 應用程式連結](https://docs.signalrgb.com/guides/advanced-features/application-urls/) 或 [OpenRGB SDK 通訊協定](https://gitlab.com/CalcProgrammer1/OpenRGB/-/blob/master/Documentation/OpenRGBSDK.md)。圓映不內含這兩款程式的燈效、裝置外掛或驅動。
