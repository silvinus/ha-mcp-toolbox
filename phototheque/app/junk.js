// « Sans intérêt ? »: groups of pictures that are probably not souvenirs, and the bin. Uses the helpers of index.html.
// Nothing leaves without a tap, and no file is erased from the NAS.
const FAMILIES=[['dark','Photos presque noires','Prises par erreur, le plus souvent.'],['capture','Captures d’écran','Sites, messages, recettes photographiés sur l’écran du téléphone.'],['capture_people','Captures avec des personnes','À regarder une par une : ta famille peut y être.'],['joke','Blagues, affiches et dessins','Regarde bien : des dessins des enfants peuvent s’y trouver.'],['received','Images reçues','WhatsApp, Facebook… : des blagues, mais aussi de vraies photos.'],['document','Étiquettes, notes et tickets','Photos prises pour se souvenir d’une information.'],['official','Papiers importants','Factures, courriers, cartes… À garder si tu n’as pas l’original.']];
const DELETED=['deleted','Supprimées de OneDrive','Corbeille : elles ne sont plus montrées ici. Je garde : la question ne revient pas. Le fichier reste sur le NAS dans les deux cas.'];
let N=new Map,B=[]; // family -> photos, and the bin
function junkSection(){const back=views['À trier'],l=FAMILIES.filter(([k])=>N.get(k)?.length),out=[];
 const card=(ps,text,go)=>el('button',{className:'tile',onclick:go},el('img',{src:'thumb/'+ps[0].s,loading:'lazy',alt:''}),el('span',{textContent:`${text} · ${ps.length.toLocaleString('fr-FR')}`}));
 if(N.get('deleted')?.length)out.push(el('h2',{textContent:'Supprimées de OneDrive'}),note('Tu les as effacées de OneDrive. Tu les veux encore ici ?'),el('div',{className:'grid covers'},card(N.get('deleted'),'À jeter aussi ?',()=>openPicks('deleted',back))));
 if(l.length)out.push(el('h2',{textContent:'Sans intérêt ?'}),note('Le PC pense que ces images ne sont pas des souvenirs. Ouvre un groupe pour choisir.'),el('div',{className:'grid covers'},...l.map(([k,name])=>card(N.get(k),name,()=>openPicks(k,back)))));
 if(B.length)out.push(el('h2',{textContent:'Corbeille'}),note('Ces images ne sont plus montrées, mais elles restent sur le NAS.'),el('div',{className:'grid covers'},card(B,'À la corbeille',()=>openPicks('bin',back))));
 return out}
function openPicks(kind,back){const picked=new Set,bin=kind==='bin',[,title,about]=bin?[0,'Corbeille','Reprends ce que tu veux revoir. Rien n’est effacé du NAS.']:[DELETED,...FAMILIES].find(f=>f[0]===kind);
 const now=()=>[...(bin?B:N.get(kind)||[])].reverse(),what=n=>plural(n,'image'),cells=new Map; // the pictures already on the page
 const btn=(textContent,cls='')=>el('button',{className:'btn '+cls,type:'button',textContent}),head=el('h2'),msg=el('span',{className:'dim',role:'status'}),none=btn('Tout décocher'),all=btn('Tout cocher'),box=el('div',{className:'grid'}),end=el('div');
 // The same buttons, always at the same place at the bottom of the screen.
 const acts=(bin?[['restore','Reprendre','main','Tout reprendre']]:[['throw','🗑 Corbeille','no','🗑 Tout le groupe à la corbeille'],['keep','Je garde','','Je garde tout le groupe']]).map(([edits,label,cls,whole])=>({edits,label,whole,one:btn(label,cls),every:btn(whole)}));
 let l=now(),sure=null,chain=Promise.resolve();
 const draw=()=>{const n=picked.size;head.textContent=`${title} – ${what(l.length)}`;none.disabled=!n;all.disabled=n===l.length;for(const a of acts){a.one.textContent=n?`${a.label} (${n})`:a.label;a.one.disabled=!n;a.every.textContent=sure===a?`Confirmer : ${what(l.length)}`:a.whole;a.every.hidden=!l.length}
  if(!l.length)msg.textContent=bin?'La corbeille est vide.':'Ce groupe est terminé.';else if(n)msg.textContent='';else msg.textContent||='Touche les images à choisir.'};
 // Pictures leave the page at once, without moving the rest; they come back only if the Pi could not write the answer down.
 const send=(edits,ps)=>{if(!ps.length)return;const gone=new Set(ps.map(p=>p.s)),many=ps.length>1;sure=null;l=l.filter(p=>!gone.has(p.s));for(const s of gone){picked.delete(s);cells.get(s)?.remove();cells.delete(s)}
  msg.textContent={throw:what(ps.length)+' à la corbeille.',keep:what(ps.length)+(many?' gardées.':' gardée.'),restore:what(ps.length)+(many?' reprises.':' reprise.')}[edits]+(S.pc?'':' Le PC est éteint : ce sera fait à son retour.');draw();more();
  chain=chain.then(async()=>{try{for(let i=0;i<ps.length;i+=5000)await edit({kind:edits,photos:ps.slice(i,i+5000).map(p=>p.s)})}catch(e){l=now();cells.clear();box.replaceChildren();msg.textContent='Non enregistré : '+e.message;more();draw()}})};
 const mark=()=>{for(const[s,c]of cells)c.firstChild.ariaPressed=picked.has(s);sure=null;draw()};
 const more=end.more=()=>{const next=[];for(const p of l){if(next.length===120)break;if(!cells.has(p.s))next.push(p)}
  for(const p of next){const c=el('div',{className:'cell'},el('button',{className:'tile pick',type:'button',ariaPressed:String(picked.has(p.s)),ariaLabel:'Choisir : '+[day(p),p.path.split('/').pop()].join(' · '),onclick(){picked.has(p.s)?picked.delete(p.s):picked.add(p.s);this.ariaPressed=picked.has(p.s);sure=null;draw()}},el('img',{src:'thumb/'+p.s,loading:'lazy',alt:''})),
    el('button',{className:'zoom',type:'button',textContent:'⤢',title:'Voir en grand',ariaLabel:'Voir en grand',onclick:()=>view(l,l.indexOf(p),acts.map(a=>[a.label,a.one.className.replace('btn ',''),q=>send(a.edits,[q])]))}));cells.set(p.s,c);box.append(c)}
  seen.unobserve(end);if(cells.size<l.length)seen.observe(end)};
 for(const a of acts){a.one.onclick=()=>send(a.edits,l.filter(p=>picked.has(p.s)));a.every.onclick=()=>{if(sure!==a){sure=a;return draw()}send(a.edits,l)}} // the whole group asks twice
 all.onclick=()=>{for(const p of l)picked.add(p.s);mark()};none.onclick=()=>{picked.clear();mark()};
 main.replaceChildren(el('div',{className:'bar'},el('button',{className:'btn',textContent:'← Retour',onclick:back}),...acts.map(a=>a.every),all),head,note(about),box,end,el('div',{className:'pickbar'},el('div',{className:'bar'},none,msg),el('div',{className:'picks'},...acts.map(a=>a.one))));more();draw();scrollTo(0,0)}
