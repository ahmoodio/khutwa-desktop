"""Create a source ZIP with public PDFs, without private study/browser data."""
from pathlib import Path
import json
import zipfile
from exam_resources import ResourceLibrary
from build_native import FRESH
from portable_release import fresh_plan

ROOT=Path(__file__).resolve().parent

def main():
    destination=ROOT.parent.parent/'Khutwa-Desktop.zip'
    prefix='Khutwa-Desktop/'
    files=[]
    for pattern in ('*.py','*.md','*.css','requirements*.txt','run*.sh','Start-*','Build-*','schedule.json'):
        files.extend(ROOT.glob(pattern))
    for folder in ('ui','assets','brand','design','packaging','tests','.github'):
        files.extend((ROOT/folder).rglob('*'))
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        for p in sorted(set(files)):
            if not p.is_file() or '__pycache__' in p.parts or p.suffix=='.pyc':continue
            archive.write(p,prefix+p.relative_to(ROOT).as_posix())
        archive.writestr(prefix+'data/portable-storage.json',json.dumps(FRESH)+'\n')
        archive.writestr(prefix+'data/schedule.json',json.dumps(fresh_plan(ROOT),ensure_ascii=False,indent=2)+'\n')
        subjects=json.loads((ROOT/'schedule.json').read_text(encoding='utf-8'))['subjects']
        library=ResourceLibrary(ROOT/'data/exam-resources',subjects)
        public=[];included=set()
        for row in library.records():
            try:path=library.path_for(row['id'])
            except (ValueError,FileNotFoundError):continue
            row={k:v for k,v in row.items() if k in ('id','subject','title','kind','year','term','filename','source_url','origin')}
            row['practiced']=False;public.append(row)
            if path not in included:
                archive.write(path,prefix+'data/exam-resources/files/'+path.name);included.add(path)
        archive.writestr(prefix+'data/exam-resources/library.json',json.dumps(public,ensure_ascii=False,indent=2)+'\n')
    print(destination)
    print('PDFs:',len(included),'— no progress, customized plans, API keys or browser profiles')

if __name__=='__main__':main()
