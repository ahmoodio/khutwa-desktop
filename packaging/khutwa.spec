# Build on the target OS. Qt WebEngine cannot be cross-compiled by PyInstaller.
from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
root=Path(SPECPATH).parent
sys.path.insert(0,str(root))
from app_version import VERSION
hidden=collect_submodules('keyring.backends')
data=[(str(root/'ui'),'ui'),(str(root/'assets'),'assets'),(str(root/'brand'),'brand'),(str(root/'schedule.json'),'.')]
data+=collect_data_files('tzdata')+collect_data_files('certifi')
a=Analysis([str(root/'desktop_app.py')],pathex=[str(root)],binaries=[],datas=data,
           hiddenimports=hidden,excludes=['gi','PyQt6','PyQt5','PySide2'],noarchive=False)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='Khutwa',debug=False,
        bootloader_ignore_signals=False,strip=False,upx=False,console=False,
        icon=str(root/'brand/assets/khutwa.ico') if sys.platform=='win32' else None)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Khutwa')
if __import__('sys').platform=='darwin':
    app=BUNDLE(coll,name='Khutwa.app',icon=str(root/'brand/assets/khutwa.icns'),bundle_identifier='local.om.Khutwa',
               info_plist={'NSHighResolutionCapable':True,'CFBundleShortVersionString':VERSION,'CFBundleVersion':VERSION})
