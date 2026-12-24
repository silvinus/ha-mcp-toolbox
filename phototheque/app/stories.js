// Suggested albums: list, page of an album, changes, slideshow. Uses the helpers of index.html.
// A change shows at once and waits on the Pi until the PC has applied it.
let T=[],openKey=null,asked=null,sizeNote='';
const UNWANTED=/screenshot|capture|facebook|messenger|instagram|whatsapp|snapchat|download|incollage|poemes/i;
const iso=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
const dayKey=(p,byYear)=>{const d=date(p.t);if(byYear)return String(d.getFullYear());d.setHours(d.getHours()-4);return iso(d)}; // a day starts at 4:00
const longDay=(k,o={weekday:'long',day:'numeric',month:'long'})=>new Date(k+'T12:00').toLocaleDateString('fr-FR',o);
const FULL={weekday:'long',day:'numeric',month:'long',year:'numeric'},heading=(t,d)=>t.byYear?d:longDay(d,t.theme?FULL:undefined); // an album on a subject covers several years
const howMany=ps=>{const v=ps.filter(p=>p.v).length,n=ps.length-v;return[n&&plural(n,'photo'),v&&plural(v,'vidéo')].filter(Boolean).join(' et ')};
const span=t=>{const o={day:'numeric',month:'long',year:'numeric'};return t.first===t.last?longDay(t.first,o):`du ${longDay(t.first,o)} au ${longDay(t.last,o)}`};
const button=(text,onclick,cls='')=>el('button',{className:'btn '+cls,type:'button',textContent:text,onclick});
const change=b=>edit({kind:'story',...b});
const waitText=()=>S.pc?'Enregistré, le PC l’applique…':'Enregistré. Le PC est éteint : ce sera fait à son retour.';

function buildStories(){
 const of=new Map(P.map(p=>[p.s,p]));
 T=(J.stories||[]).map(t=>({...t,byYear:t.key.startsWith('person:'),theme:t.key.startsWith('theme:'),cover:A[t.cover],photos:t.photos.map(([i,caption,own,x,y])=>({p:A[i],caption,own,x,y})).filter(x=>of.has(x.p.s))}));
 for(const e of answered()){if(e.kind!=='story'||e.state==='refused')continue;const t=T.find(t=>t.key===e.story);if(!t)continue;
  const has=s=>t.photos.some(x=>x.p.s===s),put=s=>{const p=of.get(s);if(p&&!has(s))t.photos.push({p,caption:'',own:0,x:.5,y:.5})},drop=s=>{t.photos=t.photos.filter(x=>x.p.s!==s)};
  if(e.op==='replace'){put(e.new);drop(e.old);if(t.cover.s===e.old&&of.has(e.new))t.cover=of.get(e.new)}
  if(e.op==='remove')drop(e.photo);
  if(e.op==='add')e.photos.forEach(put);
  if(e.op==='cover'&&of.has(e.photo))t.cover=of.get(e.photo);
  if(e.op==='title')t.title=e.text;
  if(e.op==='state')t.state=e.text;
  if(e.op==='resize')t.want=e.count;
  if(e.op==='caption'){const x=t.photos.find(x=>x.p.s===e.photo);if(x){x.caption=e.text;x.own=e.text?1:0}}
 }
 for(const t of T)t.photos.sort((a,b)=>a.p.t<b.p.t?-1:a.p.t>b.p.t?1:a.p.i-b.p.i);
 T=T.filter(t=>t.photos.length)}
const captionOf=x=>x.caption||[x.p.place,who(x.p)].filter(Boolean).join(' · ');
const storyTold=e=>`Album « ${(T.find(t=>t.key===e.story)||{}).title||'proposé'} » : `+({replace:'photo remplacée',remove:'photo retirée',add:plural((e.photos||[]).length,'photo ajoutée','photos ajoutées'),cover:'couverture',title:'titre',caption:'texte',state:e.text==='kept'?'gardé':e.text==='refused'?'refusé':'remis dans les propositions',resize:`${e.count} photos demandées`})[e.op];

const storyCards=(list,back)=>el('div',{className:'grid covers'},...list.map(t=>el('button',{className:'tile',onclick:()=>openStory(t.key,back)},el('img',{src:'thumb/'+t.cover.s,loading:'lazy',alt:''}),el('span',{textContent:`${t.title} · ${t.photos.length}`}))));
function suggestions(){openKey=null;const part=(title,state)=>{const l=T.filter(t=>t.state===state);return l.length?[el('h2',{textContent:title}),storyCards(l,suggestions)]:[]};
 if(!T.length)return main.replaceChildren(note('Pas encore d’album proposé. Le PC les prépare pendant son tri.'));
 main.replaceChildren(note('Le PC réunit les photos d’un même événement et choisit les meilleures. Rien n’est copié ni déplacé.'),...part('Mes albums','kept'),...part('À découvrir','proposed'),...part('Refusés','refused'));scrollTo(0,0)}

let storyBack=null;
function openStory(key,back){openKey=key;storyBack=back;sizeNote='';asked=null;drawStory();scrollTo(0,0)}
function redraw(){const y=scrollY;drawStory();scrollTo(0,y)}
function drawStory(){const t=T.find(t=>t.key===openKey),back=()=>{openKey=null;(storyBack||suggestions)()};if(!t)return back();
 const msg=el('span',{className:'dim',role:'status'}),act=f=>async()=>{try{await f();redraw()}catch(e){msg.textContent='Non enregistré : '+e.message}},state=s=>act(()=>change({story:t.key,op:'state',text:s}));
 const name=el('input',{value:t.title,maxLength:80,ariaLabel:'Titre de l’album'});name.onchange=act(async()=>{if(name.value.trim())await change({story:t.key,op:'title',text:name.value})});
 const ps=t.photos.map(x=>x.p);
 main.replaceChildren(el('div',{id:'story',className:'bar'},button('← Retour',back)),el('div',{className:'bar'},name),note(`${howMany(ps)} · ${span(t)}. Touche une photo pour la remplacer ou changer son texte.`),
  el('div',{className:'bar'},button('▶ Diaporama',()=>film(t),'main'),button('📺 Sur la TV',e=>tvMenu(ps,e.target)),t.state==='kept'?button('Ne plus le garder',state('proposed')):button('Garder cet album',state('kept')),t.state==='refused'?button('Remettre dans les propositions',state('proposed')):t.state==='kept'?null:button('Non merci',state('refused')),msg),
  sizer(t),...[...groupBy(t.photos,x=>dayKey(x.p,t.byYear))].flatMap(([d,l])=>[el('h2',{textContent:heading(t,d)}),el('div',{className:'grid'},...l.map(x=>crossed(el('button',{className:'tile',ariaLabel:'Modifier : '+captionOf(x),onclick:()=>editPhoto(t,x)},el('img',{src:'thumb/'+x.p.s,loading:'lazy',alt:''}),x.p.v?el('span',{className:'tag',textContent:'▶'}):null),storyFixes(t).length?()=>fixMenu(x.p,storyFixes(t),{gone:redraw,back:redraw}):null)),el('button',{className:'tile plus',textContent:'+',title:'Ajouter des photos',ariaLabel:'Ajouter des photos : '+heading(t,d),onclick:()=>addPhotos(t,d)}))]))}
function sizer(t){const n=t.want||t.photos.length,box=el('input',{type:'number',min:1,max:1000,value:n,id:'count',inputMode:'numeric'}),msg=el('span',{className:'dim',role:'status',textContent:t.want?(S.pc?'Le PC choisit les photos…':'Le PC est éteint : il choisira à son retour.'):sizeNote}),go=el('button',{className:'btn',textContent:'Appliquer'}),ready=()=>{go.disabled=!box.value||!box.checkValidity()||+box.value===n},step=d=>()=>{box.value=Math.min(1000,Math.max(1,(+box.value||n)+d));ready()};
 box.oninput=ready;ready();const less=button('−',step(-5)),more=button('+',step(5));less.ariaLabel='5 de moins';more.ariaLabel='5 de plus';
 return el('form',{className:'bar size',onsubmit:async e=>{e.preventDefault();const want=+box.value;go.disabled=true;try{asked={key:t.key,want,from:t.photos.length};await change({story:t.key,op:'resize',count:want});redraw();soon()}catch(x){asked=null;msg.textContent='Non enregistré : '+x.message;ready()}}},el('label',{htmlFor:'count',textContent:'Nombre de photos'}),less,box,more,go,msg)}
// The PC answers within seconds: look more often until then.
let soonTimer=0;function soon(){clearTimeout(soonTimer);if(asked&&S.pc)soonTimer=setTimeout(async()=>{await refresh();soon()},3000)}
let drawn='';function storyRefresh(){const now=sortedAt+JSON.stringify(S.edits);if(now===drawn)return;drawn=now;if(!$('story')||!openKey)return;
 const t=T.find(t=>t.key===openKey);
 if(asked&&t&&asked.key===t.key&&!answered().some(e=>e.kind==='story'&&e.op==='resize'&&e.story===t.key)){const got=t.photos.length,{want,from}=asked;asked=null;
  sizeNote=got>want?`Arrêté à ${got} : le reste est à toi, je n’y touche pas.`:got<want?`Arrêté à ${got} : les autres photos sont presque identiques à celles de l’album.`:got>from?plural(got-from,'photo ajoutée.','photos ajoutées.'):plural(from-got,'photo retirée','photos retirées')+' de l’album.'}
 if(!sheet().open&&!$('film')&&document.activeElement?.tagName!=='INPUT')redraw()}

function sheet(){let d=$('sheet');if(!d){d=el('dialog',{id:'sheet'});d.onclick=e=>{if(e.target===d)d.close()};document.body.append(d)}return d}
function addPhotos(t,d){const box=sheet(),inside=new Set(t.photos.map(x=>x.p)),person=t.byYear&&G.find(g=>'person:'+g.id===t.key),from=t.byYear?(person?person.photos:[]):P,picked=new Set,msg=note(''),ok=button('',null,'main');
 const list=from.filter(p=>(t.theme?p.sure||p.v:p.sure&&!p.v)&&!inside.has(p)&&!N.get('dark')?.includes(p)&&!UNWANTED.test(p.path)&&dayKey(p,t.byYear)===d),label=()=>{ok.disabled=!picked.size;ok.textContent=picked.size?`Ajouter ${plural(picked.size,'photo')}`:'Touche les photos à ajouter'};label();
 ok.onclick=async()=>{ok.disabled=true;try{await change({story:t.key,op:'add',photos:[...picked].slice(0,500).map(p=>p.s)});box.close();redraw()}catch(e){msg.textContent='Non enregistré : '+e.message;label()}};
 box.replaceChildren(el('h2',{textContent:'Ajouter des photos · '+heading(t,d)}),list.length?el('div',{className:'grid'},...list.map(p=>el('button',{className:'tile pick',ariaPressed:'false',ariaLabel:[date(p.t).toLocaleString('fr-FR'),p.place].filter(Boolean).join(' · '),onclick(){picked.has(p)?picked.delete(p):picked.add(p);this.ariaPressed=picked.has(p);label()}},el('img',{src:'thumb/'+p.s,loading:'lazy',alt:''}),p.v?el('span',{className:'tag',textContent:'▶'}):null,el('span',{textContent:t.byYear?date(p.t).toLocaleDateString('fr-FR',{day:'numeric',month:'short'}):p.t.slice(11,16)})))):note('Toutes les photos de cette journée sont déjà dans l’album.'),
  el('div',{className:'bar foot'},ok,button('Fermer',()=>box.close()),msg));box.showModal();box.scrollTop=0}
async function editPhoto(t,x){const box=sheet(),p=x.p,big=el('img',{className:'big',src:'view/'+p.s,alt:''}),clip=p.v?el('video',{className:'big',src:'api/original/'+p.s,poster:'view/'+p.s,controls:true,preload:'none',playsInline:true}):null,msg=note(''),cap=el('input',{value:captionOf(x),maxLength:160,id:'caption'}),list=el('div',{className:'grid'},note('Recherche…')),take=button('Prendre celle-ci à la place',null,'main'),mine=button('Revoir la photo actuelle',()=>look(null));let pick=null;take.hidden=mine.hidden=true;
 const send=b=>async()=>{try{await change({story:t.key,...b()});box.close();redraw()}catch(e){msg.textContent='Non enregistré : '+e.message}};
 const look=(o,b)=>{for(const c of list.children)c.ariaPressed=c===b;pick=o;big.src='view/'+(o||p).s;if(clip){clip.pause();clip.hidden=!!o;big.hidden=!o}take.hidden=mine.hidden=!o;if(o)big.scrollIntoView({block:'nearest'})};
 take.onclick=send(()=>({op:'replace',old:p.s,new:pick.s}));
 box.replaceChildren(el('div',{className:'two'},el('div',{},big,clip,el('div',{className:'bar'},take,mine),el('label',{htmlFor:'caption',textContent:'Texte du diaporama'}),cap,el('div',{className:'bar'},button('Enregistrer le texte',()=>cap.value===captionOf(x)?box.close():send(()=>({op:'caption',photo:p.s,text:cap.value}))()),button('Photo de couverture',send(()=>({op:'cover',photo:p.s}))),t.photos.length>1?button('Retirer',send(()=>({op:'remove',photo:p.s})),'no'):null,button('Fermer',()=>box.close())),msg),el('div',{},el('h2',{textContent:'La remplacer par…'}),list)));if(clip)big.hidden=true;box.onclose=()=>clip?.pause();box.showModal();box.scrollTop=0;
 try{const of=new Map(P.map(q=>[q.s,q])),inside=new Set(t.photos.map(y=>y.p.s)),found=(await call(`api/others?story=${encodeURIComponent(t.key)}&photo=${p.s}`)).filter(([s])=>of.has(s)&&!inside.has(s));
  list.replaceChildren(...found.map(([s,reason])=>{const b=el('button',{className:'tile pick',ariaPressed:'false'},el('img',{src:'thumb/'+s,loading:'lazy',alt:''}),el('span',{textContent:reason}));b.onclick=()=>look(of.get(s),b);return b}));
  if(!found.length)list.replaceChildren(note(x.caption?'Aucune autre photo à proposer.':'Les propositions arrivent quand le PC a enregistré ton dernier changement.'))}catch(e){list.replaceChildren(note(e.message))}}

// ----- slideshow -----
const CLIP_S=30,CLIP_WAIT_S=60; // a video of the slideshow is cut after that long, and given that long to come from the NAS
const SPEEDS=[['Normal',6],['Lent',9],['Rapide',4]];let speed=0;
function film(t){let at=0,timer=0,paused=false,token=0,idle=0,awake=null;const days=[...groupBy(t.photos,x=>dayKey(x.p,t.byYear))],slides=[{big:t.title,small:span(t),s:t.cover.s}];
 for(const[d,l]of days){if(days.length>1&&!t.flat){const n=t.theme?0:Math.round((new Date(d)-new Date(days[0][0]))/864e5)+1,places=[...new Set(l.map(x=>x.p.place&&x.p.place.replace(/ \(.*\)$/,'')).filter(Boolean))].slice(0,3).join(', ');slides.push({big:t.byYear?d:t.theme?longDay(d,{day:'numeric',month:'long',year:'numeric'}):'Jour '+n,small:t.byYear?'':[t.theme?'':longDay(d),places].filter(Boolean).join(' · '),s:l[0].p.s})}for(const x of l)slides.push({s:x.p.s,src:x.src,v:x.p.v&&!x.src,x:x.x,y:x.y,text:x.own?x.caption:captionOf(x).replace(/^Jour \d+( · |$)/,'')})}
 slides.push({big:'Fin',small:t.title,s:t.cover.s});
 const stage=el('div'),line=el('div',{className:'line'}),box=el('div',{id:'film',role:'dialog',ariaLabel:'Diaporama'}),play=button('Pause',()=>{paused=!paused;box.classList.toggle('still',paused);play.textContent=paused?'Lecture':'Pause';clearTimeout(timer);const c=stage.querySelector('.slide:last-child video');if(c&&paused)return c.pause();if(c&&!c.ended&&!c.error){c.play().catch(()=>{});timer=setTimeout(()=>go(at+1),Math.max(CLIP_S-c.currentTime,2)*1000)}else if(!paused)timer=setTimeout(()=>go(at+1),1200)}),pace=button(SPEEDS[speed][0],()=>{speed=(speed+1)%3;pace.textContent=SPEEDS[speed][0];if(!paused)go(at)}),before=button('◀',()=>go(Math.max(at-1,0))),after=button('▶',()=>go(at+1));before.ariaLabel='Précédente';after.ariaLabel='Suivante';
 box.append(stage,el('div',{className:'ctl'},before,play,after,pace,button('Fermer',()=>history.back())),line);
 const ready=new Set,fetchClip=k=>{if(k){ready.add(k.s);fetch('api/original/'+k.s,{headers:{Range:'bytes=0-1'}}).catch(()=>ready.delete(k.s))}}; // the Pi brings it from the NAS before its turn
 const go=n=>{if(n>=slides.length)return history.back();at=n;clearTimeout(timer);const s=slides[n],mine=++token,secs=SPEEDS[speed][1]*(s.big?.7:1),e=el('div',{className:'slide '+(n%2?'odd ':'')+(s.big?'head':'')}),back=el('div',{className:'back'});e.style.setProperty('--t',secs+2+'s');back.style.backgroundImage=`url(${s.big?'view':'thumb'}/${s.s})`;e.append(back);let img,clip;
  if(s.big)e.append(el('div',{className:'title'},el('b',{textContent:s.big}),el('span',{textContent:s.small})));else if(s.v){const c=el('video',{className:'photo',src:'api/original/'+s.s,poster:'view/'+s.s,playsInline:true,preload:'auto'}),next=wait=>()=>{if(mine===token&&!paused){clearTimeout(timer);timer=setTimeout(()=>go(n+1),wait)}};c.onended=next(400);c.onplaying=()=>{if(!c.started){c.started=true;next(CLIP_S*1000)()}};c.onerror=next(4000);clip=c;e.append(c,el('div',{className:'text',textContent:s.text}))}
  else{img=el('img',{className:'photo',src:s.src||'view/'+s.s,alt:s.text});img.style.transformOrigin=img.style.objectPosition=`${s.x*100}% ${s.y*100}%`;e.append(img,el('div',{className:'text',textContent:s.text}))}
  const show=()=>{if(mine!==token)return;if(img&&img.naturalWidth>=img.naturalHeight)e.classList.add('wide');const old=[...stage.children];old.forEach(o=>o.querySelector('video')?.pause());stage.append(e);requestAnimationFrame(()=>requestAnimationFrame(()=>e.classList.add('on')));setTimeout(()=>old.forEach(o=>o.remove()),1500);line.style.width=n/(slides.length-1)*100+'%';if(clip&&!paused)clip.play().catch(()=>{clip.muted=true;clip.play().catch(()=>{})});if(!paused)timer=setTimeout(()=>go(n+1),(clip&&!clip.started?CLIP_WAIT_S:clip?CLIP_S:secs)*1000);for(const k of slides.slice(n+1,n+3))new Image().src='view/'+k.s;fetchClip(slides.slice(n+1,n+6).find(k=>k.v&&!ready.has(k.s)))};
  img?img.decode().catch(()=>{}).then(show):show()};
 const wake=()=>{box.classList.remove('idle');clearTimeout(idle);idle=setTimeout(()=>box.classList.add('idle'),2500)},keys=e=>{wake();if(e.key==='ArrowRight')go(at+1);else if(e.key==='ArrowLeft')go(Math.max(at-1,0));else if(e.key==='Escape')history.back();else if(e.key===' '&&e.target.tagName!=='BUTTON'){e.preventDefault();play.click()}};
 let x0=null;box.onpointermove=wake;box.onpointerdown=e=>{wake();x0=e.target.closest('.btn')?null:e.clientX};box.onpointerup=e=>{if(x0!==null&&Math.abs(e.clientX-x0)>50)go(Math.max(at+(e.clientX<x0?1:-1),0));x0=null};box.style.touchAction='none';
 const full=()=>{if(!document.fullscreenElement&&$('film'))history.back()},close=()=>{token++;clearTimeout(timer);clearTimeout(idle);box.remove();document.body.classList.remove('film');removeEventListener('keydown',keys);removeEventListener('popstate',close);document.removeEventListener('fullscreenchange',full);if(document.fullscreenElement)document.exitFullscreen().catch(()=>{});awake?.release()};
 history.pushState({film:1},'');addEventListener('popstate',close);addEventListener('keydown',keys);document.addEventListener('fullscreenchange',full);document.body.append(box);document.body.classList.add('film');box.requestFullscreen?.().catch(()=>{});navigator.wakeLock?.request('screen').then(l=>{$('film')===box?awake=l:l.release()}).catch(()=>{});play.focus();go(0);wake()}
