#!/usr/bin/python3
"""Create a launcher beside the portable app; never copy code or PDFs to .local."""
import argparse
from pathlib import Path
import os
import shutil
import subprocess
from branding import NAME, NAME_EN, TAGLINE
from portable_data import prepare_data_dir

APP_ID = 'local.om.StudyTimer'
ROOT = Path(__file__).resolve().parent


def quoted(path):
    value = str(path).replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
    return '"' + value + '"'


def main():
    parser=argparse.ArgumentParser(description='خُطوة المحمولة: الكود والملفات في مجلد واحد')
    parser.add_argument('--autostart',action='store_true',help='اختياري: اختصار بدء في ~/.config/autostart')
    parser.add_argument('--remove',action='store_true',help='إزالة الاختصارات فقط؛ الكود والبيانات محفوظان')
    args=parser.parse_args()
    desktop=ROOT/'Khutwa.desktop'
    config=Path(os.environ.get('XDG_CONFIG_HOME',str(Path.home()/'.config')))
    autostart=config/'autostart'/(APP_ID+'.desktop')
    if args.remove:
        desktop.unlink(missing_ok=True)
        # Remove an autostart entry only when it refers to this portable folder.
        if autostart.is_file() and quoted(ROOT/'launch.py') in autostart.read_text():
            autostart.unlink()
        print('أُزيلت الاختصارات. الكود وملفات PDF والإنجاز محفوظة في',ROOT)
        return
    state_dir=prepare_data_dir(ROOT)
    entry=f'''[Desktop Entry]
Type=Application
Name={NAME}
Name[en]={NAME_EN}
GenericName=رفيق المذاكرة والالتزام
Comment={TAGLINE}
Exec=/usr/bin/python3 {quoted(ROOT/'launch.py')}
Icon={ROOT/'assets'/(APP_ID+'.svg')}
Terminal=false
Categories=Education;Qt;
StartupNotify=true
X-GNOME-UsesNotifications=true
'''
    desktop.write_text(entry,encoding='utf-8')
    desktop.chmod(0o755)
    if args.autostart:
        autostart.parent.mkdir(parents=True,exist_ok=True)
        autostart.write_text(entry.replace('\nIcon=',' --background\nIcon=').replace('StartupNotify=true','StartupNotify=false')+'X-GNOME-Autostart-enabled=true\n',encoding='utf-8')
    if shutil.which('desktop-file-validate'):
        subprocess.run(['desktop-file-validate',str(desktop)],check=True)
    print('APP',ROOT)
    print('DATA',state_dir)
    print('LAUNCHER',desktop)


if __name__=='__main__':main()
