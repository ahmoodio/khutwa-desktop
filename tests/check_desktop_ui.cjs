// Exercise every view with real backend JSON; browser layout needs a desktop.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const path=require('node:path'),root=path.resolve(__dirname,'..');
const F=require(path.join(root,'ui/format.js'));
assert.equal(F.esc('<b>"&'), '&lt;b&gt;&quot;&amp;');
assert.equal(F.percent(2),100);assert.equal(F.percent(-1),0);
assert.equal(F.digits('١٢:٣٤'),'12:34');
const node=()=>({innerHTML:'',textContent:'',classList:{add(){},remove(){},toggle(){}},setAttribute(){},showModal(){},querySelector(){return node();}});
const context={window:{KhutwaFormat:F},document:{querySelector:node,addEventListener(){}},Intl,Date,Map,URLSearchParams,matchMedia:()=>({matches:false,addEventListener(){}}),location:{search:''},console};
vm.createContext(context);
let source=fs.readFileSync(path.join(root,'ui/app.js'),'utf8');
source=source.slice(0,source.lastIndexOf("if(new URLSearchParams(location.search).has('preview'))"))+"window.testUI={S,focus,plan,subjects,gemini,library,progress,settings,subjectForm,eventForm,details,planningForm,dayForm};})();";
vm.runInContext(source,context);
const ui=context.window.testUI,fixture=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
Object.assign(ui.S,fixture);
for(const name of ['focus','plan','subjects','gemini','library','progress','settings']){
 const html=ui[name]();assert(html.length>100,name);assert(!html.includes('undefined'),name+' undefined');assert(!html.includes('NaN'),name+' NaN');
}
const dailyHTML=ui.plan();
assert.equal((dailyHTML.match(/data-day-section=/g)||[]).length,fixture.planning.days.length);
assert(dailyHTML.includes('الصلاة'));assert(dailyHTML.includes('إعادة توزيع هذا اليوم'));
ui.planningForm();ui.dayForm(fixture.planning.days[0].date);
ui.subjectForm();ui.eventForm();ui.details(fixture.data.events.find(x=>x.kind==='study').id);
console.log('Seven desktop views and editor dialogs rendered from real backend JSON.');
