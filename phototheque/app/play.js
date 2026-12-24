// Favorites, similar photos, map, people growing up, films of the year and quiz. Uses the helpers of index.html and stories.js.
let hearts=new Set,mapView=null;
const loadHearts=()=>{hearts=new Set(S.favorites||[])};
const again=()=>views[tab]();
function paintHeart(p){const on=hearts.has(p.s),b=$('heart');b.textContent=on?'♥':'♡';b.ariaPressed=on;b.ariaLabel=on?'Retirer des favoris':'Ajouter aux favoris'}
async function toggleHeart(p){const on=!hearts.has(p.s);on?hearts.add(p.s):hearts.delete(p.s);paintHeart(p);try{S.favorites=(await call('api/favorite',{photo:p.s,on})).favorites;loadHearts()}catch(e){on?hearts.delete(p.s):hearts.add(p.s);$('cap').textContent='Favori non enregistré : '+e.message}if(set[at]===p)paintHeart(p)}
function favorites(){const of=new Map(P.map(p=>[p.s,p])),ps=[...hearts].map(s=>of.get(s)).filter(Boolean);
 main.replaceChildren(...(ps.length?[el('div',{className:'bar'},...actions(ps)),grid(ps,null,()=>[FIX.heart()])]:[note('Pas encore de favoris. Ouvre une photo et touche le cœur en haut à droite.')]))}
async function similar(p){const back=again;main.replaceChildren(el('div',{className:'bar'},button('← Retour',back)),note('Je cherche les photos qui lui ressemblent…'));scrollTo(0,0);
 try{const of=new Map(P.map(q=>[q.s,q])),ps=(await call('api/similar/'+p.s)).map(s=>of.get(s)).filter(Boolean);
  const one=el('button',{className:'tile one',ariaLabel:'La photo de départ',onclick:()=>view([p],0)},el('img',{src:'thumb/'+p.s,alt:''}));
  detail('Photos qui ressemblent',ps,back,null,one)}catch(e){main.replaceChildren(el('div',{className:'bar'},button('← Retour',back)),note(e.message))}}

// ----- one person through the years -----
const growOf=g=>(J.growing||[]).find(x=>x.person===g.id);
const growPhotos=g=>g.years.filter(([,i])=>P.includes(A[i])&&!noGrow.has(g.person+':'+A[i].s)&&(!G.some(x=>x.id===g.person)||G.find(x=>x.id===g.person).photos.includes(A[i]))).map(([year,i,text])=>({p:A[i],caption:[year,text].filter(Boolean).join(' · '),own:1,x:.5,y:.4,src:`portrait/${g.person}/${year}?v=${A[i].s}`}));
let grown=null;function growRefresh(){if(!$('grow')||$('sheet')?.open||$('film')||$('show').open)return;const g=(J.growing||[]).find(x=>x.person===grown.person),y=scrollY;if(!g)return grown.back();growing(g,grown.back);scrollTo(0,y)}
function growing(g,back){grown={person:g.person,back};const l=growPhotos(g),name=g.name;if(!l.length)return back();const 
 story={title:name,flat:true,byYear:true,key:'grow:'+g.person,cover:l[0].p,first:l[0].p.t.slice(0,10),last:l.at(-1).p.t.slice(0,10),photos:l};
 main.replaceChildren(el('div',{className:'bar'},button('← Retour',back),button('▶ Diaporama',()=>film(story),'main'),button('📺 Sur la TV',e=>showOnTv(e.target,{show:'growing',person:g.person}))),el('h2',{id:'grow',textContent:`${name} au fil des années`}),note('Une photo par an, choisie par le PC. Touche un portrait pour voir la photo entière, ou sa croix pour la corriger ou la déplacer.'),
  el('div',{className:'grid covers'},...l.map(x=>crossed(el('button',{className:'tile',onclick:()=>view(l.map(y=>y.p),l.indexOf(x),null,{fixes:()=>growFixes(g),gone(){},back(){}})},el('img',{src:x.src,loading:'lazy',alt:''}),el('span',{textContent:x.caption})),()=>fixMenu(x.p,growFixes(g),{gone:growRefresh,back:growRefresh})))));scrollTo(0,0)}
function growSection(){const l=(J.growing||[]).map(g=>({g,n:growPhotos(g)})).filter(x=>x.n.length>=3).sort((a,b)=>b.n.length-a.n.length);
 return l.length?[el('h2',{textContent:'Grandir · une photo par an'}),el('div',{className:'grid covers'},...l.map(({g,n})=>el('button',{className:'tile',onclick:()=>growing(g,views.Personnes)},el('img',{src:n[0].src,loading:'lazy',alt:''}),el('span',{textContent:`${g.name} · ${n[0].p.t.slice(0,4)} à ${n.at(-1).p.t.slice(0,4)}`}))))]:[]}

// ----- screen for what is not a list of photos -----
async function showOnTv(from,what){const box=el('div',{className:'box',id:'tv'},'Recherche des écrans…');$('tv')?.remove();from.parentElement.after(box);
 try{const list=await call('api/players');if(!list.length)return box.replaceChildren('Aucun écran Cast trouvé dans Home Assistant.');
  const screen=el('select',{ariaLabel:'Écran'},...list.sort((a,b)=>(a.state==='unavailable')-(b.state==='unavailable')).map(p=>el('option',{value:p.id,textContent:p.name+(p.state==='unavailable'?' (éteint)':'')}))),msg=el('span',{className:'dim',role:'status'});
  const go=button('Lancer',async()=>{go.disabled=true;try{await call('api/tv/show',{player:screen.value,...what});msg.textContent='C’est parti.'}catch(e){msg.textContent=e.message}go.disabled=false},'main');
  box.replaceChildren(el('div',{className:'bar'},screen,go,button('Arrêter',async()=>{await call('api/tv/stop',{});msg.textContent='Arrêté.'}),msg))}catch(e){box.textContent='Écrans indisponibles : '+e.message}}

// ----- map: the background comes from OpenStreetMap, which sees the areas shown; the photos and their positions stay here -----
const loadMap=()=>window.L?Promise.resolve():new Promise((ok,no)=>{document.head.append(el('link',{rel:'stylesheet',href:'leaflet.css'}));document.head.append(el('script',{src:'leaflet.js',onload:ok,onerror:()=>no(Error('la carte ne se charge pas'))}))});
async function photoMap(){const shown=new Set(P),spots=(J.spots||[]).map(([i,lat,lon])=>({p:A[i],lat,lon})).filter(x=>shown.has(x.p)),box=el('div',{id:'map'}),out=el('div');
 main.replaceChildren(el('div',{className:'bar'},button('← Retour',views.Lieux)),note(`${plural(spots.length,'photo')} avec une position GPS. Touche une pastille pour voir ses photos.`),box,out);scrollTo(0,0);
 try{await loadMap()}catch(e){return box.replaceWith(note(e.message))}
 if(!box.isConnected||!spots.length)return;
 const map=L.map(box,{maxZoom:18,worldCopyJump:true});L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,className:'night',referrerPolicy:'strict-origin-when-cross-origin',attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>'}).addTo(map);
 const layer=L.layerGroup().addTo(map);
 const draw=()=>{layer.clearLayers();mapView=[map.getCenter(),map.getZoom()];const zoom=map.getZoom(),near=map.getBounds().pad(.3),cells=groupBy(spots.filter(x=>near.contains([x.lat,x.lon])),x=>{const q=map.project([x.lat,x.lon],zoom);return Math.floor(q.x/74)+':'+Math.floor(q.y/74)});
  for(const l of cells.values()){const ps=l.map(x=>x.p).sort((a,b)=>a.i-b.i),lat=l.reduce((n,x)=>n+x.lat,0)/l.length,lon=l.reduce((n,x)=>n+x.lon,0)/l.length;
   L.marker([lat,lon],{title:plural(ps.length,'photo'),icon:L.divIcon({className:'pin',iconSize:[58,58],html:`<img src="thumb/${ps[ps.length>>1].s}" alt=""><b>${ps.length}</b>`})}).on('click',()=>{const places=[...new Set(ps.map(p=>p.place).filter(Boolean))];out.replaceChildren(el('div',{className:'bar'},...actions(ps)),el('h2',{textContent:[places.slice(0,2).join(', ')+(places.length>2?'…':''),plural(ps.length,'photo')].filter(Boolean).join(' · ')}),grid(ps,null,p=>nowOf(p).place?[FIX.place(nowOf(p).place)]:[]));out.scrollIntoView({behavior:'smooth'})}).addTo(layer)}};
 map.on('moveend',draw);if(mapView)map.setView(...mapView);else map.fitBounds(spots.map(x=>[x.lat,x.lon]),{padding:[30,30]})}
const mapButton=()=>(J.spots||[]).length?[el('div',{className:'bar'},button('🗺 Voir sur la carte',photoMap,'main'))]:[];

// ----- films of the year -----
function films(){const done=S.films||[],asked=S.films_asked||[],many=groupBy(P.filter(p=>p.sure&&!p.v),p=>date(p.t).getFullYear()),years=[...many].filter(([,l])=>l.length>=40).map(([y])=>y).reverse();
 if(!done.length&&!years.length)return[];
 const year=el('select',{ariaLabel:'Année'},...years.map(y=>el('option',{value:y,textContent:y}))),music=el('select',{ariaLabel:'Musique'},el('option',{value:'',textContent:'Musique au hasard'}),...(J.music||[]).map(([path,title])=>el('option',{value:path,textContent:title}))),msg=el('span',{className:'dim',role:'status'});
 const redo=r=>{Object.assign(S,r);const at=scrollY;filmsTab();scrollTo(0,at)};
 return[el('h2',{textContent:'Films de l’année',id:'films'}),...done.map(f=>el('div',{className:'row filmrow'},el('span',{textContent:`🎬 Film ${f.year} · ${size(f.bytes)}`}),el('span',{},button('▶ Voir',()=>{const box=sheet(),v=el('video',{src:`film/${f.year}?v=${f.at}`,controls:true,autoplay:true,playsInline:true,className:'big'});box.onclose=()=>v.pause();box.replaceChildren(v,el('div',{className:'bar'},el('a',{className:'btn',href:`film/${f.year}?dl`,download:`Film ${f.year}.mp4`,textContent:'Télécharger'}),button('Fermer',()=>box.close())));box.showModal()}),' ',button('📺',e=>showOnTv(e.target.parentElement,{show:'film',year:f.year}))))),
  ...asked.map(f=>el('div',{className:'row'},el('span',{textContent:`Film ${f.year}`}),el('span',{},f.error?`échec : ${f.error} `:S.pc?'le PC le prépare ':'attend le PC ',button('Annuler',async()=>redo(await call(`api/films/${f.year}/cancel`,{})))))),
  years.length?el('div',{className:'bar'},year,music,button(done.length?'Faire un autre film':'Faire le film',async()=>{try{redo(await call('api/films',{year:+year.value,music:music.value}))}catch(e){msg.textContent=e.message}},'main'),msg):null].filter(Boolean)}

function filmsTab(){const l=films();main.replaceChildren(...(l.length?[...l,note('Le PC choisit les photos et les vidéos de l’année, avec une musique. Compte environ 5 minutes, PC allumé.')]:[note('Il n’y a pas encore assez de photos datées pour un film.')]))}

// ----- quiz -----
function quizTab(){main.replaceChildren(el('h2',{textContent:'Quiz photo'}),note('Dix questions sur vos photos : en quelle année, où, qui, quel âge ?'),el('div',{className:'bar'},button('Jouer ici',playQuiz,'main'),button('📺 Jouer sur la TV',e=>showOnTv(e.target,{show:'quiz'}))),note('Sur la TV, chacun répond à voix haute : la réponse s’affiche après 18 secondes.'))}
async function playQuiz(){main.replaceChildren(note('Je prépare les questions…'));let l;try{l=await call('api/quiz')}catch(e){return main.replaceChildren(note(e.message),button('Réessayer',playQuiz))}
 if(!l.length)return main.replaceChildren(note('Il n’y a pas assez de photos pour un quiz.'));let n=0,good=0;
 const src=q=>q.face?`portrait/${q.face.person}/${q.face.year}?v=${q.sha1}`:'view/'+q.sha1;
 const ask=()=>{if(n>=l.length)return main.replaceChildren(el('h2',{textContent:`${good} sur ${l.length}`}),note(good>=8?'Bravo, tu connais tes photos par cœur !':good>=5?'Pas mal !':'Il va falloir revoir les albums !'),el('div',{className:'bar'},button('Rejouer',playQuiz,'main'),button('Terminer',quizTab)));
  const q=l[n],after=el('div',{className:'bar'}),msg=el('p',{role:'status'}),choices=q.options.map((o,i)=>button(o,()=>{for(const[k,b]of choices.entries()){b.disabled=true;if(k===q.answer)b.classList.add('yes');else if(k===i)b.classList.add('no')}if(i===q.answer)good++;msg.textContent=(i===q.answer?'Oui ! ':'Non. ')+q.more;after.append(button(n+1<l.length?'Suivante':'Mon score',()=>{n++;ask()},'main'));after.firstChild.focus()}));
  if(l[n+1])new Image().src=src(l[n+1]);
  main.replaceChildren(el('div',{className:'ask quiz'},el('div',{className:'bar'},button('✕ Arrêter',quizTab),el('span',{className:'dim',textContent:`Question ${n+1} sur ${l.length} · ${plural(good,'point')}`})),el('h2',{textContent:q.text}),el('img',{src:src(q),alt:''}),el('div',{className:'four'},...choices),msg,after));scrollTo(0,0)};ask()}
