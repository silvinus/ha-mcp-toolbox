// The last photos that arrived, by day, and where each one was filed.
const SEEN='phototheque-ajouts';
const added=()=>(J.added||[]).map(([i,at])=>({p:A[i],at})).filter(x=>P.includes(x.p));
const seenAt=()=>{try{return localStorage.getItem(SEEN)}catch{return null}};
const localText=d=>new Date(d-d.getTimezoneOffset()*6e4).toISOString().slice(0,16).replace('T',' ');
const isNew=(at,since)=>at>(since??localText(new Date(Date.now()-864e5)));
function addedBadge(){const b=[...$('tabs').children].find(b=>b.dataset.name==='Derniers ajouts');if(!b)return;const since=seenAt(),n=added().filter(x=>isNew(x.at,since)).length;b.textContent='Derniers ajouts'+(n?` · ${n}`:'')}
const dayName=d=>{const t=localText(new Date).slice(0,10),y=localText(new Date(Date.now()-864e5)).slice(0,10);return d===t?'Aujourd’hui':d===y?'Hier':new Date(d+'T12:00').toLocaleDateString('fr-FR',{weekday:'long',day:'numeric',month:'long'}).replace(/^./,c=>c.toUpperCase())};
// Each group leads to all its photos, not only to the new ones.
function filedIn(ps){const back=views['Derniers ajouts'],chip=(icon,name,n,open)=>el('button',{className:'btn',textContent:`${icon} ${name} · ${n}`,onclick:open}),most=m=>[...m].sort((a,b)=>b[1].length-a[1].length).slice(0,6);
 const people=G.map(g=>[g,ps.filter(p=>g.photos.includes(p))]).filter(([,l])=>l.length);
 return el('div',{className:'bar'},...most(people).map(([g,l])=>chip('👤',g.name,l.length,()=>person(g,back))),
  ...most(groupBy(ps.filter(p=>p.place),p=>p.place)).map(([k,l])=>chip('📍',k,l.length,()=>detail(k,P.filter(p=>p.place===k),back,null,null,p=>[FIX.place(nowOf(p).place)]))),
  ...most(groupBy(ps.filter(p=>p.album),p=>p.album)).map(([k,l])=>chip('📁',k,l.length,()=>detail(k,P.filter(p=>p.album===k),back,null,albumName(k),p=>[FIX.album(nowOf(p).album)]))))}
function recentTab(){const all=added(),since=seenAt(),days=groupBy(all,x=>x.at.slice(0,10)),count=new Map((J.added_days||[]).map(([d,n,u])=>[d,[n,u]])),sent=groupBy(J.added||[],([,at])=>at.slice(0,10));
 main.replaceChildren(el('div',{id:'recent'}));if(!J.added)return main.append(note('Le PC doit d’abord envoyer cette liste : reviens dans quelques minutes.'));
 const list=[...new Set([...days.keys(),...count.keys()])].sort().reverse();
 if(!list.length)return main.append(note('Aucune photo n’est arrivée ces deux derniers mois.'));
 main.append(note('Les photos par jour d’arrivée dans la Photothèque. Touche un groupe pour voir où elles sont rangées.'));
 for(const d of list){const ps=(days.get(d)||[]).map(x=>x.p),fresh=new Set((days.get(d)||[]).filter(x=>isNew(x.at,since)).map(x=>x.p)),[total,unseen]=count.get(d)||[ps.length,0],left=total-unseen-(sent.get(d)||[]).length;
  main.append(el('h2',{textContent:`${dayName(d)} · ${plural(total,'photo')}${fresh.size?` · ${plural(fresh.size,'nouvelle')}`:''}`}));
  if(left>0)main.append(note(ps.length?`Gros import : seules les ${ps.length} dernières sont montrées ici.`:'Gros import : retrouve ces photos dans « Dates » et « Albums ».'));
  if(unseen)main.append(note(`${plural(unseen,'photo non montrée','photos non montrées')} : en double, sans date ou à la corbeille.`));
  if(ps.length)main.append(filedIn(ps),grid(ps,p=>[who(p),p.place||p.album].filter(Boolean).join(' · ')||day(p)))}
 if(all.length)try{localStorage.setItem(SEEN,all[0].at)}catch{}
 addedBadge()}
