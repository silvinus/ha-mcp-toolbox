// Corrections from anywhere: this is not that person, not this album, place or date. Uses the helpers of index.html.
// A fix: {id, text, done(n), send(photos, out)}. Sent again with out=false, it is undone, even once the PC has applied it.
const outEdit=(what,more={})=>(ps,out)=>edit({kind:'out',what,out,photos:ps.map(p=>p.s),...more});
const outText=(n,what)=>`${plural(n,'photo sortie','photos sorties')} ${what}`;
const FIX={
 person:g=>({id:'person:'+g.id,wrong:g,text:`Ce n’est pas ${g.name||'cette personne'}`,done:n=>outText(n,g.name?`du groupe ${g.name}`:'de ce groupe'),send:(ps,out)=>edit({kind:'answers',ref:refOf(g),answers:Object.fromEntries(ps.map(p=>[p.s,!out]))})}),
 grow:g=>({id:'grow:'+g.id,text:`C’est bien ${g.name}, mais prends une autre photo`,done:()=>S.pc?'Le PC choisit une autre photo':'Le PC choisira une autre photo à son retour',send:outEdit('grow',{ref:refOf(g)})}),
 album:name=>({id:'album',text:`Sortir de l’album « ${name} »`,done:n=>outText(n,`de l’album « ${name} »`),send:outEdit('album')}),
 place:name=>({id:'place',text:`Ce n’est pas à ${name}`,done:n=>outText(n,`de ${name}`),send:outEdit('place')}),
 date:()=>({id:'date',text:'La date est fausse',done:n=>plural(n,'photo rangée','photos rangées')+' dans « À situer »',send:outEdit('date')}),
 heart:()=>({id:'heart',text:'Retirer des favoris',done:n=>outText(n,'des favoris'),async send(ps,out){for(const p of ps)S.favorites=(await call('api/favorite',{photo:p.s,on:!out})).favorites;loadHearts()}}),
 story:t=>({id:'story:'+t.key,text:'Retirer de cet album',done:n=>outText(n,`de « ${t.title} »`),async send(ps,out){if(!out)return change({story:t.key,op:'add',photos:ps.map(p=>p.s)});for(const p of ps)await change({story:t.key,op:'remove',photo:p.s})}})
};
const nameOf=ref=>(G.find(g=>g.id===refIds.get(ref))||{}).name||'ce groupe';
let lastTo=null; // the person chosen last comes first: errors go by pairs
const has=(g,p)=>g.photos.includes(nowOf(p));
const fixesOf=q=>{const p=nowOf(q);return[...G.filter(g=>has(g,p)).map(FIX.person),...(p.album?[FIX.album(p.album)]:[]),...(p.place?[FIX.place(p.place)]:[]),...(p.sure?[FIX.date()]:[])]};
const growFixes=g=>{const x=G.find(x=>x.id===g.person);return x?[FIX.person(x),FIX.grow(x)]:[]};
const storyFixes=t=>{const g=t.byYear&&G.find(g=>'person:'+g.id===t.key);return[...(g?[FIX.person(g)]:[]),...(t.photos.length>1?[FIX.story(t)]:[])]};

let toastTimer=0;
function toast(text,undo,other){$('toast')?.remove();clearTimeout(toastTimer);const box=el('div',{id:'toast',role:'status'},el('span',{textContent:text}),other?button('C’est…',()=>{box.remove();other()},'main'):null,undo?button('Annuler',()=>{box.remove();undo()}):null);
 ($('show').open?$('show'):document.body).append(box);toastTimer=setTimeout(()=>box.remove(),other?14000:undo?9000:5000)}
async function applyFix(f,ps,group){try{await f.send(ps,true)}catch(e){toast('Non enregistré : '+e.message);return false}
 group?.gone(ps);toast(f.done(ps.length),async()=>{try{await f.send(ps,false);group?.back(ps);toast('Remis en place.')}catch(e){toast('Non enregistré : '+e.message)}},f.wrong&&G.some(g=>g.id!==f.wrong.id)?()=>whoElse(f.wrong,ps,group):null);return true}
function whoElse(g,ps,group){const box=sheet(),l=G.filter(x=>x.id!==g.id).sort((a,b)=>(b.id===lastTo)-(a.id===lastTo)||b.photos.length-a.photos.length);box.onclose=null;
 const pick=async to=>{box.close();const send=out=>edit({kind:'move',ref:refOf(g),to:refOf(to),out,photos:ps.map(p=>p.s)});try{await send(true)}catch(e){return toast('Non enregistré : '+e.message)}lastTo=to.id;if($('show').open)paint();
  toast(`${plural(ps.length,'photo rangée','photos rangées')} chez ${to.name}`,async()=>{try{await send(false);group?.back(ps);if($('show').open)paint();toast('Remis en place.')}catch(e){toast('Non enregistré : '+e.message)}})};
 box.replaceChildren(el('h2',{textContent:`Ce n’est pas ${g.name||'cette personne'}. C’est qui ?`}),el('img',{className:'fixpic',src:'thumb/'+ps[0].s,alt:''}),el('div',{className:'grid covers people'},...l.map(x=>el('button',{className:'tile round',type:'button',onclick:()=>pick(x)},faceOf(x,''),el('span',{textContent:x.name})))),el('div',{className:'bar foot'},button('Je ne sais pas',()=>box.close())));box.showModal();box.scrollTop=0}
// One possible correction: done at once. Several: a short menu.
function fixMenu(p,list,group=from){const all=[...new Map(list.map(f=>[f.id,f])).values()],box=sheet();
 const run=async f=>{const here=group&&(!group.ids||group.ids(p).includes(f.id));if(await applyFix(f,[p],here?group:null)&&$('show').open&&!here)paint()};
 if(all.length===1&&!$('show').open)return run(all[0]);
 box.onclose=null;box.replaceChildren(el('h2',{textContent:all.length?'Corriger cette photo':'Rien à corriger'}),el('img',{className:'fixpic',src:'thumb/'+p.s,alt:''}),
  ...(all.length?[]:[note('Aucune personne, aucun album, lieu ou date n’est attaché à cette photo.')]),
  el('div',{className:'fixes'},...all.map(f=>button(f.text,()=>{box.close();run(f)}))),button('Fermer',()=>box.close()));box.showModal();box.scrollTop=0}
const cross=(label,onclick)=>el('button',{className:'outof',type:'button',title:label,ariaLabel:label,onclick});
const crossed=(tile,act)=>act?el('div',{className:'cell'},tile,cross('Sortir du groupe',act)):tile;

// The grid of a group whose photos can leave it. Tiles are hidden in place, so that the page does not jump.
function crossing(ps,out,changed){const order=new Map(ps.map((p,i)=>[p,i])),cells=[];
 const redo=c=>{const left=ps.filter(p=>c.all.has(p));c.box.hidden=!left.length;if(!left.length)return;if(!left.includes(c.p)){c.p=left[0];c.box.querySelector('img').src='thumb/'+c.p.s}const tag=c.box.querySelector('.tag');if(c.all.size>1&&tag)tag.textContent=left.length>1?left.length+' semblables':''};
 const group={fixes:out,ids:p=>out(p).map(f=>f.id),shown:p=>cells.find(c=>c.first===p)?.p||p,
  gone(l){const was=set===ps&&$('show').open;for(const p of l){const i=ps.indexOf(p);if(i>=0)ps.splice(i,1);if(was&&i>=0&&i<at)at--}cells.forEach(redo);changed?.();if(was){if(!ps.length)return history.back();at%=ps.length;paint()}},
  back(l){const now=set[at];for(const p of l)if(!ps.includes(p))ps.push(p);ps.sort((a,b)=>order.get(a)-order.get(b));cells.forEach(redo);changed?.();if(set===ps&&$('show').open){at=Math.max(0,ps.indexOf(l[0]??now));paint()}},
  cell(tile,p,n){const c={p,first:p,all:new Set(n>1?ps.filter(q=>q.g===p.g):[p])};
   c.box=el('div',{className:'cell'},tile,cross('Sortir du groupe',async e=>{const list=out(c.p),b=e.currentTarget,some=ps.filter(q=>c.all.has(q));if(!list.length)return;if(list.length>1)return fixMenu(c.p,list,group);b.disabled=true;await applyFix(list[0],some,group);b.disabled=false}));cells.push(c);return c.box}};
 return group}
