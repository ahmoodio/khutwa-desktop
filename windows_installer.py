"""Per-user NSIS setup with explicit preservation of the writable data folder."""
from pathlib import Path
import shutil
import subprocess
from app_version import VERSION


def quote(path):
    return str(path).replace('$','$$').replace('"','$\\"')


def installer_script(release,destination,icon=None):
    release=Path(release).resolve();destination=Path(destination).resolve()
    icon_lines=f'!define MUI_ICON "{quote(icon)}"\n!define MUI_UNICON "{quote(icon)}"\n' if icon else ''
    return r'''Unicode true
!include "MUI2.nsh"
Name "Khutwa"
OutFile "@DEST@"
InstallDir "$LOCALAPPDATA\Programs\Khutwa"
InstallDirRegKey HKCU "Software\Khutwa" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ShowInstDetails show
@ICON@
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Khutwa.exe"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
VIProductVersion "@VERSION@.0"
VIAddVersionKey /LANG=1033 "ProductName" "Khutwa"
VIAddVersionKey /LANG=1033 "FileDescription" "Khutwa Setup"
VIAddVersionKey /LANG=1033 "FileVersion" "@VERSION@"
Section "Khutwa"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r /x data "@RELEASE@\*.*"
  IfFileExists "$INSTDIR\data\schedule.json" keep_user_data
  SetOutPath "$INSTDIR\data"
  File /r "@RELEASE@\data\*.*"
keep_user_data:
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\Khutwa"
  CreateShortCut "$SMPROGRAMS\Khutwa\Khutwa.lnk" "$INSTDIR\Khutwa.exe"
  CreateShortCut "$SMPROGRAMS\Khutwa\Uninstall.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\Khutwa" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Khutwa" "DisplayName" "Khutwa"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Khutwa" "DisplayVersion" "@VERSION@"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Khutwa" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Khutwa" "DisplayIcon" "$INSTDIR\Khutwa.exe"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Khutwa" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Khutwa" "NoRepair" 1
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  Delete "$INSTDIR\Khutwa.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\Uninstall.exe"
  ; Non-recursive: retain data, PDFs, exported files and any user-created files.
  RMDir "$INSTDIR"
  RMDir /r "$SMPROGRAMS\Khutwa"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Khutwa"
  DeleteRegKey HKCU "Software\Khutwa"
SectionEnd
'''.replace('@DEST@',quote(destination)).replace('@RELEASE@',quote(release)).replace('@ICON@',icon_lines).replace('@VERSION@',VERSION)


def create_windows_installer(release,destination,icon=None):
    tool=shutil.which('makensis')
    if not tool:raise RuntimeError('NSIS is required to create the Windows setup executable')
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    script=destination.parent/'khutwa-setup.nsi'
    script.write_text(installer_script(release,destination,icon),encoding='utf-8')
    subprocess.check_call([tool,'/V2',str(script)],timeout=900)
    if not destination.is_file():raise RuntimeError('The Windows installer was not produced')
    return destination
