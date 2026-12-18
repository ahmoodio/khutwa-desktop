"""Exercise the real Windows setup, upgrade and uninstall in a disposable runner."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,subprocess,sys

if sys.platform!='win32':raise SystemExit('This check requires Windows')
root=Path(__file__).resolve().parents[1]
setup=root/'release/Khutwa-Windows-x64-Setup.exe'
with TemporaryDirectory(prefix='khutwa-installer-check-') as tmp:
    folder=Path(tmp)/'Khutwa';profile=Path(tmp)/'ui-check'
    subprocess.run([str(setup),'/S','/D='+str(folder)],check=True,timeout=180)
    executable=folder/'Khutwa.exe'
    assert executable.is_file(),'Installer did not place the app executable'
    subprocess.run([str(executable),'--check'],check=True,timeout=45)
    subprocess.run([str(executable),'--smoke-test','--state-dir',str(profile)],check=True,timeout=90)
    assert json.loads((profile/'smoke-test.json').read_text())['success']
    schedule=folder/'data/schedule.json'
    plan=json.loads(schedule.read_text(encoding='utf-8'));plan['title']='Saved user timetable'
    schedule.write_text(json.dumps(plan,ensure_ascii=False),encoding='utf-8');before=schedule.read_bytes()
    pdf=folder/'data/my-paper.pdf';pdf.write_bytes(b'%PDF-1.4\n user data preservation test')
    subprocess.run([str(setup),'/S','/D='+str(folder)],check=True,timeout=180)
    assert schedule.read_bytes()==before,'Upgrade overwrote the saved timetable'
    assert pdf.is_file(),'Upgrade removed a saved PDF'
    subprocess.run([str(folder/'Uninstall.exe'),'/S','_?='+str(folder)],check=True,timeout=120)
    assert not executable.exists(),'Uninstall did not remove application executable'
    assert schedule.read_bytes()==before and pdf.is_file(),'Uninstall removed study data'
print('PASS: Windows setup, installed UI launch, upgrade and uninstall preserve user timetable and PDFs')
