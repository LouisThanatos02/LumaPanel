# Single Windows executable. No device software or user data is packaged.
from pathlib import Path
import imageio_ffmpeg
base=Path(SPECPATH)
ffmpeg=Path(imageio_ffmpeg.get_ffmpeg_exe()).resolve()
data=[(str(base/name),'.') for name in ('CHANGELOG.md','THIRD_PARTY.md')]
data.extend((str(f),'licenses') for f in sorted((base/'licenses').glob('*.txt')))
a=Analysis([str(base/'app.py')], pathex=[str(base)], binaries=[(str(ffmpeg),'.')],
           datas=data, hiddenimports=['winrt._winrt','winrt.runtime._internals','winrt.system',
                 'winrt.windows.devices.lights','winrt.windows.devices.enumeration',
                 'winrt.windows.foundation','winrt.windows.foundation.collections',
                 'winrt.windows.ui','winrt.windows.storage.streams','pythoncom','pywintypes'],
           hookspath=[], hooksconfig={}, runtime_hooks=[],
           excludes=['imageio_ffmpeg','PIL','numpy'], noarchive=False, optimize=0)
a.binaries=[('ffmpeg.exe' if Path(path).resolve()==ffmpeg else key,path,kind)
            for key,path,kind in a.binaries]
assert sum(k=='ffmpeg.exe' for k,_,_ in a.binaries)==1
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,a.binaries,a.datas,[],name='LumaPanel',debug=False,
        bootloader_ignore_signals=False,strip=False,upx=False,console=False,
        disable_windowed_traceback=False,argv_emulation=False,target_arch=None,
        codesign_identity=None,entitlements_file=None,icon=[str(base/'app.ico')])
