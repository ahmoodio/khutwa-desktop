/* Purposeful interaction motion. No external dependencies or continuous effects. */
(() => {
'use strict';
const reduced=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
const easing='cubic-bezier(.22,1,.36,1)';
const wait=animation=>animation.finished.catch(()=>{});
let themeBusy=false;
let removedLayout=null;
async function theme(update,origin){
 if(themeBusy)return;
 themeBusy=true;
 try{
  if(reduced()||!document.startViewTransition){await update();return;}
  const box=origin?.getBoundingClientRect();
  const x=box?box.x+box.width/2:innerWidth/2,y=box?box.y+box.height/2:0;
  const radius=Math.hypot(Math.max(x,innerWidth-x),Math.max(y,innerHeight-y));
  let transition;
  try{
   transition=document.startViewTransition(update);
   await transition.ready;
   await wait(document.documentElement.animate({clipPath:[`circle(0px at ${x}px ${y}px)`,`circle(${radius}px at ${x}px ${y}px)`]}, {duration:420,easing,pseudoElement:'::view-transition-new(root)'}));
  }catch(error){
   // A resize or unsupported animation must not prevent the actual theme change.
   if(transition){transition.skipTransition();await transition.updateCallbackDone;}
   else await update();
  }
 }finally{themeBusy=false;}
}
function toast(message){
 const stack=document.getElementById('toast');
 const item=document.createElement('div');item.className='toast-message';
 const text=document.createElement('span');text.textContent=message;
 const close=document.createElement('button');close.type='button';close.className='toast-close';close.setAttribute('aria-label','إغلاق الإشعار');close.textContent='×';
 item.append(text,close);stack.prepend(item);
 const dismiss=()=>{clearTimeout(timer);item.remove();};
 close.addEventListener('click',dismiss);const timer=setTimeout(dismiss,6500);
 while(stack.children.length>3)stack.lastElementChild.remove();
 if(!reduced())item.animate([{opacity:0,transform:'translateY(12px) scale(.97)'},{opacity:1,transform:'none'}],{duration:260,easing});
}
function captureNumbers(root){return new Map([...root.querySelectorAll('[data-number]')].map(n=>[n.dataset.number,n.dataset.numberValue||n.textContent]));}
function rollNumbers(root,previous){
 if(reduced())return;
 for(const node of root.querySelectorAll('[data-number]')){
  const old=previous?.get(node.dataset.number),value=node.textContent;node.dataset.numberValue=value;
  if(old===undefined||old===value)continue;
  // Each digit has a fixed cell; assistive technology reads the final number once.
  node.setAttribute('aria-label',value);node.textContent='';
  [...value].forEach((char,i)=>{
   const cell=document.createElement('span');cell.className='number-cell';cell.setAttribute('aria-hidden','true');
   if(/\d/.test(char)&&/\d/.test(old[i]||'')&&old[i]!==char){
    const strip=document.createElement('span');strip.className='number-strip';
    const from=document.createElement('span'),to=document.createElement('span');from.textContent=old[i];to.textContent=char;strip.append(from,to);cell.append(strip);
    strip.animate({transform:['translateY(0)','translateY(-50%)']},{duration:360,delay:i*18,easing,fill:'forwards'});
   }else cell.textContent=char;
   node.append(cell);
  });
 }
}
async function collapse(node){
 if(!node||reduced())return;
 removedLayout=new Map([...document.querySelectorAll('[data-motion-key]')].map(n=>[n.dataset.motionKey,n.getBoundingClientRect()]));
 await wait(node.animate([{opacity:1,transform:'scaleY(1)'},{opacity:0,transform:'scaleY(.2)'}],{duration:180,easing}));
}
function settle(container){for(const node of container.children)for(const animation of node.getAnimations()){try{animation.finish();}catch(error){}}}
function reflow(container,change){
 settle(container);
 const before=new Map([...container.children].map(n=>[n,n.getBoundingClientRect()]));
 change();if(reduced())return;
 for(const [node,rect] of before){const after=node.getBoundingClientRect(),dy=rect.top-after.top;if(dy)node.animate({transform:[`translateY(${dy}px)`,'none']},{duration:260,easing});}
}
function reorder(row,direction){
 const list=row.parentElement,other=direction==='up'?row.previousElementSibling:row.nextElementSibling;
 if(!other)return;
 reflow(list,()=>direction==='up'?list.insertBefore(row,other):list.insertBefore(other,row));
 row.querySelector(`[data-priority-move="${direction}"]`)?.focus();
}
let priorityGesture=null;
document.addEventListener('dragstart',event=>{if(event.target.closest('[data-drag-priority]'))event.preventDefault();});
document.addEventListener('pointerdown',event=>{
 const handle=event.target.closest('[data-drag-priority]');if(!handle||event.button!==0)return;
 event.preventDefault();handle.setPointerCapture(event.pointerId);
 const row=handle.closest('.priority-choice');settle(row.parentElement);
 priorityGesture={handle,row,y:event.clientY,target:null};
});
document.addEventListener('pointermove',event=>{
 if(!priorityGesture)return;
 const g=priorityGesture;if(Math.abs(event.clientY-g.y)<6&&!g.target)return;
 g.row.classList.add('dragging');
 const rows=[...g.row.parentElement.children].filter(n=>n!==g.row);
 let target=null,distance=Infinity;
 for(const row of rows){const box=row.getBoundingClientRect(),d=Math.abs(event.clientY-(box.top+box.bottom)/2);if(d<distance){target=row;distance=d;}}
 g.target?.classList.remove('drop-target');g.target=target;target?.classList.add('drop-target');
});
function finishPriority(cancel=false){
 const g=priorityGesture;if(!g)return;priorityGesture=null;
 g.row.classList.remove('dragging');g.target?.classList.remove('drop-target');
 if(cancel||!g.target)return;
 const list=g.row.parentElement,rows=[...list.children];
 reflow(list,()=>rows.indexOf(g.row)<rows.indexOf(g.target)?list.insertBefore(g.row,g.target.nextSibling):list.insertBefore(g.row,g.target));
 g.handle.focus({preventScroll:true});
}
document.addEventListener('pointerup',()=>finishPriority());
document.addEventListener('pointercancel',()=>finishPriority(true));
document.addEventListener('click',event=>{const move=event.target.closest('[data-priority-move]');if(move)reorder(move.closest('.priority-choice'),move.dataset.priorityMove);});
document.addEventListener('keydown',event=>{if(!event.altKey||!['ArrowUp','ArrowDown'].includes(event.key))return;const row=event.target.closest('.priority-choice');if(row){event.preventDefault();reorder(row,event.key==='ArrowUp'?'up':'down');}});
let gesture=null;
document.addEventListener('pointerdown',event=>{if(event.pointerType==='mouse'||event.target.closest('button,input,a'))return;const row=event.target.closest('.task-row');if(row)gesture={row,x:event.clientX,y:event.clientY};});
document.addEventListener('pointerup',event=>{if(!gesture)return;const {row,x,y}=gesture;gesture=null;const dx=event.clientX-x,dy=event.clientY-y;if(Math.abs(dx)>70&&Math.abs(dy)<35){const actions=row.querySelector('.task-actions');if(actions){const opened=row.classList.toggle('swipe-open');row.querySelector('.task-options')?.setAttribute('aria-expanded',String(opened));}}});
document.addEventListener('pointercancel',()=>{gesture=null;});
function enhance(root,previous){
 if(removedLayout&&!reduced()){
  for(const node of root.querySelectorAll('[data-motion-key]')){
   const old=removedLayout.get(node.dataset.motionKey);if(!old)continue;
   const now=node.getBoundingClientRect(),dy=old.top-now.top,dx=old.left-now.left;
   if(dx||dy)node.animate({transform:[`translate(${dx}px,${dy}px)`,'none']},{duration:260,easing});
  }
 }
 removedLayout=null;
 rollNumbers(root,previous);
 for(const carousel of root.querySelectorAll('.exam-list')){
  const cards=[...carousel.children];
  const update=()=>{const bounds=carousel.getBoundingClientRect();let best=0,distance=Infinity;cards.forEach((card,i)=>{const b=card.getBoundingClientRect();const d=Math.abs((b.top+b.bottom-bounds.top-bounds.bottom)/2);if(d<distance){best=i;distance=d;}});cards.forEach((card,i)=>card.classList.toggle('exam-active',i===best));};
  carousel.addEventListener('scroll',update,{passive:true});requestAnimationFrame(update);
 }
}
window.KhutwaMotion={theme,toast,captureNumbers,enhance,collapse,reduced};
})();
