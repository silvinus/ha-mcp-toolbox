// Corrections from anywhere: this is not that person, not this album or place, but that one. Uses the helpers of index.html.
// A fix: {id, text, done(n), send(photos, out)}. Sent again with out=false, it is undone, even once the PC has applied it.
// With `what`, the photo can go to another group of the same kind; `was` is the group it leaves (null: it only gets one).
const outEdit=(what,more={})=>(ps,out)=>edit({kind:'out',what,out,photos:ps.map(p=>p.s),...more});
const putEdit=(what,to,ps)=>edit({kind:'put',what,to,photos:ps.map(p=>p.s)});
const tell=(g,ps,yes)=>edit({kind:'answers',ref:refOf(g),answers:Object.fromEntries(ps.map(p=>[p.s,yes]))});
const outText=(n,what)=>`${plural(n,'photo sortie','photos sorties')} ${what}. À retrouver dans « À trier »`;
const FIX={
 person:g=>({id:'person:'+g.id,what:'person',was:g,text:`Ce n’est pas ${g.name||'cette personne'}`,ask:`Ce n’est pas ${g.name||'cette personne'}. C’est qui ?`,done:n=>outText(n,g.name?`du groupe ${g.name}`:'de ce groupe'),send:(ps,out)=>tell(g,ps,!out)}),
 grow:g=>({id:'grow:'+g.id,text:`C’est bien ${g.name}, mais prends une autre photo`,done:()=>S.pc?'Le PC choisit une autre photo':'Le PC choisira une autre photo à son retour',send:outEdit('grow',{ref:refOf(g)})}),
 album:name=>({id:'album',what:'album',was:name,text:`Changer d’album, ou sortir de « ${name} »`,ask:'Dans quel album la mettre ?',done:n=>outText(n,`de l’album « ${name} »`),send:(ps,out)=>out?outEdit('album')(ps,true):putEdit('album',name,ps)}),
 place:name=>({id:'place',what:'place',was:name,text:`Ce n’est pas à ${name}`,ask:`Ce n’est pas à ${name}. C’est où ?`,done:n=>outText(n,`de ${name}`),send:(ps,out)=>out?outEdit('place')(ps,true):putEdit('place',name,ps)}),
 date:()=>({id:'date',text:'La date est fausse',done:n=>plural(n,'photo rangée','photos rangées')+' dans « À situer »',send:outEdit('date')}),
 heart:()=>({id:'heart',text:'Retirer des favoris',done:n=>`${plural(n,'photo retirée','photos retirées')} des favoris`,async send(ps,out){for(const p of ps)S.favorites=(await call('api/favorite',{photo:p.s,on:!out})).favorites;loadHearts()}}),
 story:t=>({id:'story:'+t.key,text:'Retirer de cet album',done:n=>`${plural(n,'photo retirée','photos retirées')} de « ${t.title} »`,async send(ps,out){if(!out)return change({story:t.key,op:'add',photos:ps.map(p=>p.s)});for(const p of ps)await change({story:t.key,op:'remove',photo:p.s})}})
};
const GIVE={person:{id:'give:person',what:'person',was:null,text:'Ajouter une personne',ask:'Qui est sur la photo ?'},album:{id:'give:album',what:'album',was:null,text:'Mettre dans un album',ask:'Dans quel album la mettre ?'},place:{id:'give:place',what:'place',was:null,text:'Dire où c’est',ask:'C’est où ?'}};
const nameOf=ref=>(G.find(g=>g.id===refIds.get(ref))||{}).name||'ce groupe';
const lastTo={}; // the group chosen last comes first: errors go by pairs
const has=(g,p)=>g.photos.includes(nowOf(p));
const fixesOf=q=>{const p=nowOf(q);return[...G.filter(g=>has(g,p)).map(FIX.person),...(p.album?[FIX.album(p.album)]:[]),...(p.place?[FIX.place(p.place)]:[]),...(p.sure?[FIX.date()]:[]),GIVE.person,...(p.album?[]:[GIVE.album]),...(p.place?[]:[GIVE.place])]};
const growFixes=g=>{const x=G.find(x=>x.id===g.person);return x?[FIX.person(x),FIX.grow(x)]:[]};
const storyFixes=t=>{const g=t.byYear&&G.find(g=>'person:'+g.id===t.key);return[...(g?[FIX.person(g)]:[]),...(t.photos.length>1?[FIX.story(t)]:[])]};

let toastTimer=0;
function toast(text,undo){$('toast')?.remove();clearTimeout(toastTimer);const box=el('div',{id:'toast',role:'status'},el('span',{textContent:text}),undo?button('Annuler',()=>{box.remove();undo()}):null);
 ($('show').open?$('show'):document.body).append(box);toastTimer=setTimeout(()=>box.remove(),undo?10000:5000)}
async function applyFix(f,ps,group){ps=[...ps];const again=()=>{if($('show').open)paint();$('taken')?.redraw()};try{await f.send(ps,true)}catch(e){toast('Non enregistré : '+e.message);return false}
 group?.gone(ps);again();toast(f.done(ps.length),async()=>{try{await f.send(ps,false);group?.back(ps);again();toast('Remis en place.')}catch(e){toast('Non enregistré : '+e.message)}});return true}
// Where the photo can go. People: the last one chosen, then the most seen. Albums and places: those of the same days first.
function targets(f,p){const last=x=>+(x.key===lastTo[f.what]),name=x=>x.name;
 if(f.what==='person')return G.filter(g=>g.id!==f.was?.id&&(f.was||!has(g,p))).map(g=>({key:g.id,name:g.name,n:g.photos.length,face:g,done:n=>`${plural(n,'photo rangée','photos rangées')} chez ${g.name}`,
  send:(ps,out)=>f.was?edit({kind:'move',ref:refOf(f.was),to:refOf(g),out,photos:ps.map(p=>p.s)}):tell(g,ps,out)})).sort((a,b)=>last(b)-last(a)||b.n-a.n);
 const at=+date(p.t),near=ps=>ps.reduce((m,q)=>q.sure?Math.min(m,Math.abs(date(q.t)-at)):m,1/0);
 return[...groupBy(P.filter(q=>q[f.what]&&q[f.what]!==f.was),q=>q[f.what])].map(([k,ps])=>({...target(f,k),n:ps.length,pic:ps[ps.length>>1],near:near(ps)})).sort((a,b)=>last(b)-last(a)||(a.near===b.near?0:a.near-b.near)||name(a).localeCompare(name(b),'fr',{numeric:true}))}
const target=(f,name)=>({key:name,name,done:n=>`${plural(n,'photo rangée','photos rangées')} dans « ${name} »`,send:(ps,out)=>out?putEdit(f.what,name,ps):f.was?putEdit(f.what,f.was,ps):outEdit(f.what)(ps,true)});
// Sure that no group fits: out, and never offered again. « Later » keeps it in « À trier ».
const NONE={person:'Aucun groupe',album:'Aucun album',place:'Aucun lieu'};
const nowhere=f=>({...f,done:n=>`${plural(n,'photo')} dans ${NONE[f.what].toLowerCase()}`,async send(ps,out){const none=outEdit('none:'+f.what);if(out){if(f.was)await f.send(ps,true);await none(ps,true)}else{await none(ps,false);if(f.was)await f.send(ps,false)}}});
const bigPicture=(p,n=1)=>el('div',{},el('img',{className:'fixpic',src:'thumb/'+p.s,alt:''}),n>1?note(`${n} photos semblables, corrigées ensemble`):null);
// The whole choice in one place: another group, or simply out of this one.
function choose(f,ps,group){const box=sheet(),p=nowOf(ps[0]),all=targets(f,p),list=el('div'),fresh=f.what==='album',words=t=>t.normalize('NFD').replace(/\p{M}/gu,'').toLowerCase();
 const run=x=>{box.close();if(x.key)lastTo[f.what]=x.key;applyFix(x,ps,group)};
 const input=all.length>8||fresh?el('input',{type:'search',className:'seek',placeholder:fresh?'Chercher un album, ou en créer un':'Chercher',ariaLabel:'Chercher',maxLength:80,autocomplete:'off'}):null;
 const show=()=>{const q=(input?.value||'').trim(),l=all.filter(x=>words(x.name).includes(words(q))),some=l.slice(0,60);
  list.replaceChildren(f.what==='person'?el('div',{className:'grid covers people'},...some.map(x=>el('button',{className:'tile round',type:'button',onclick:()=>run(x)},faceOf(x.face,''),el('span',{textContent:x.name})))):el('div',{className:'fixes'},...some.map(x=>el('button',{className:'btn goto',type:'button',onclick:()=>run(x)},el('img',{src:'thumb/'+x.pic.s,alt:'',loading:'lazy'}),el('span',{textContent:`${x.name} · ${x.n}`})))),
   ...(fresh&&q&&!all.some(x=>same(x.name,q))&&!(f.was&&same(f.was,q))?[button(`Créer l’album « ${q} »`,()=>run(target(f,q)),'main')]:[]),...(l.length>60?[note(`Et ${l.length-60} autres : écris une partie du nom.`)]:l.length||fresh?[]:[note('Aucun résultat.')]))};
 if(input)input.oninput=show;show();box.onclose=null;
 box.replaceChildren(el('h2',{textContent:f.ask,tabIndex:-1,autofocus:true}),bigPicture(p,ps.length),...(input?[input]:[]),list,el('div',{className:'bar foot'},button(NONE[f.what],()=>run(nowhere(f))),f.was?button('Je ne sais pas, plus tard',()=>run(f)):null,button('Fermer',()=>box.close())));if(!box.open)box.showModal();box.scrollTop=0}
// One possible correction: at once. Several: a short menu first.
function fixMenu(p,list,group=from,ps=[p]){const all=[...new Map(list.map(f=>[f.id,f])).values()],box=sheet();
 const run=f=>{const here=group&&(!group.ids||group.ids(p).includes(f.id))?group:null;f.what?choose(f,ps,here):applyFix(f,ps,here)};
 if(all.length===1&&!$('show').open)return run(all[0]);
 box.onclose=null;box.replaceChildren(el('h2',{textContent:'Corriger cette photo'}),bigPicture(p,ps.length),el('div',{className:'fixes'},...all.map(f=>button(f.text,()=>{box.close();run(f)}))),button('Fermer',()=>box.close()));box.showModal();box.scrollTop=0}
// Photos taken out without saying where they go: here until somebody does.
const TAKEN={person:'une personne',album:'un album',place:'un lieu'};
function takenSection(){const l=Object.entries(TAKEN).map(([k,t])=>[k,t,[...OUT[k].keys()].filter(p=>P.includes(p))]).filter(x=>x[2].length);
 return l.length?[el('h2',{textContent:'Photos sorties d’un groupe'}),note('Elles ne sont pas supprimées. Ouvre une case, puis touche une photo pour la ranger.'),el('div',{className:'grid covers'},...l.map(([k,t,ps])=>el('button',{className:'tile',onclick:()=>takenGrid(k)},el('img',{src:'thumb/'+ps[0].s,alt:'',loading:'lazy'}),el('span',{textContent:`Sorties d’${t} · ${ps.length}`}))))]:[]}
function takenGrid(k){const box=el('div',{id:'taken'});box.redraw=()=>{const ps=[...OUT[k].keys()].filter(p=>P.includes(p)).sort((a,b)=>a.i-b.i);if(!ps.length)return views[tab]();
  box.replaceChildren(el('div',{className:'grid covers'},...ps.map(p=>el('button',{className:'tile',onclick:()=>choose(GIVE[k],[p],null)},el('img',{src:'thumb/'+p.s,alt:'',loading:'lazy'}),el('span',{textContent:[OUT[k].get(p)&&'Pas '+OUT[k].get(p),day(p)].filter(Boolean).join(' · ')})))))};
 main.replaceChildren(el('div',{className:'bar'},button('← Retour',views['À trier'])),el('h2',{textContent:`Sorties d’${TAKEN[k]}`}),note('Touche une photo pour dire où la ranger.'),box);box.redraw();scrollTo(0,0)}
const cross=(label,onclick)=>el('button',{className:'outof',type:'button',title:label,ariaLabel:label,onclick});
const crossed=(tile,act)=>act?el('div',{className:'cell'},tile,cross('Déplacer ou sortir du groupe',act)):tile;

// The grid of a group whose photos can leave it. Tiles are hidden in place, so that the page does not jump.
function crossing(ps,out,changed){const order=new Map(ps.map((p,i)=>[p,i])),cells=[];
 const redo=c=>{const left=ps.filter(p=>c.all.has(p));c.box.hidden=!left.length;if(!left.length)return;if(!left.includes(c.p)){c.p=left[0];c.box.querySelector('img').src='thumb/'+c.p.s}const tag=c.box.querySelector('.tag');if(c.all.size>1&&tag)tag.textContent=left.length>1?left.length+' semblables':''};
 const group={fixes:out,ids:p=>out(p).map(f=>f.id),shown:p=>cells.find(c=>c.first===p)?.p||p,
  gone(l){const was=set===ps&&$('show').open;for(const p of l){const i=ps.indexOf(p);if(i>=0)ps.splice(i,1);if(was&&i>=0&&i<at)at--}cells.forEach(redo);changed?.();if(was){if(!ps.length)return history.back();at%=ps.length;paint()}},
  back(l){const now=set[at];for(const p of l)if(!ps.includes(p))ps.push(p);ps.sort((a,b)=>order.get(a)-order.get(b));cells.forEach(redo);changed?.();if(set===ps&&$('show').open){at=Math.max(0,ps.indexOf(l[0]??now));paint()}},
  cell(tile,p,n){const c={p,first:p,all:new Set(n>1?ps.filter(q=>q.g===p.g):[p])};
   c.box=el('div',{className:'cell'},tile,cross('Déplacer ou sortir du groupe',async e=>{const list=out(c.p),b=e.currentTarget,some=ps.filter(q=>c.all.has(q));if(!list.length)return;if(list.length>1||list[0].what)return fixMenu(c.p,list,group,some);b.disabled=true;await applyFix(list[0],some,group);b.disabled=false}));cells.push(c);return c.box}};
 return group}
