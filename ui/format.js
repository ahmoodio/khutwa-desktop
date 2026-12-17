(function (root) {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const digits = value => String(value ?? '').replace(/[٠-٩]/g, c => String('٠١٢٣٤٥٦٧٨٩'.indexOf(c)));
  const number = value => new Intl.NumberFormat('ar', {numberingSystem:'latn',maximumFractionDigits:0}).format(Number(value) || 0);
  const minutes = value => {const n=Math.max(0,Math.round(Number(value)||0));return n>=60?`${number(Math.floor(n/60))} س${n%60?' و'+number(n%60)+' د':''}`:`${number(n)} د`;};
  const percent = value => Math.max(0,Math.min(100,Math.round((Number(value)||0)*100)));
  const date = value => {try{return new Intl.DateTimeFormat('ar-OM',{weekday:'long',day:'numeric',month:'long',numberingSystem:'latn',timeZone:'Asia/Muscat'}).format(new Date(value+'T12:00:00+04:00'));}catch{return value;}};
  const time = value => String(value||'').slice(11,16);
  const api={esc,digits,number,minutes,percent,date,time};
  if(typeof module!=='undefined' && module.exports)module.exports=api;
  else root.KhutwaFormat=api;
})(typeof window!=='undefined'?window:globalThis);
