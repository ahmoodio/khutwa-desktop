# Build on the target OS. Qt WebEngine cannot be cross-compiled by PyInstaller.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
root=Path(SPECPATH).parent
hidden=collect_submodules('keyring.backends')
data=[(str(root/'ui'),'ui'),(str(root/'assets'),'assets'),(str(root/'brand'),'brand'),(str(root/'schedule.json'),'.')]
data+=collect_data_files('tzdata')+collect_data_files('certifi')
a=Analysis([str(root/'desktop_app.py')],pathex=[str(root)],binaries=[],datas=data,
           hiddenimports=hidden,excludes=['gi','PyQt6','PyQt5','PySide2'],noarchive=False)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='Khutwa',debug=False,
        bootloader_ignore_signals=False,strip=False,upx=False,console=False)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Khutwa')
if __import__('sys').platform=='darwin':
    app=BUNDLE(coll,name='Khutwa.app',bundle_identifier='local.om.Khutwa',
               info_plist={'NSHighResolutionCapable':True})
