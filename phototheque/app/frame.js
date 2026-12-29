// The album shown by the photo frame: what the Pi would send, what must stay out, and the link with Google.
function frameBox(){const box=el('div'),all=el('details',{id:'frame',ontoggle(){if(this.open)load()}},el('summary',{className:'dim',textContent:'Cadre photo'}),box);
 const fail=e=>box.append(note(e.message)),post=(path,body)=>call('api/frame/'+path,body),name=m=>new Date(m+'-15T12:00').toLocaleDateString('fr-FR',{month:'long',year:'numeric'});
 let month='';
 async function load(){let f;try{f=await call('api/frame'+(month?'?month='+month:''))}catch(e){box.replaceChildren();return fail(e)}
  month=f.month;const go=(step)=>{const d=new Date(month+'-15T12:00');d.setMonth(d.getMonth()+step);month=d.toISOString().slice(0,7);load()};
  box.replaceChildren(note(f.sent?`L’album montre ${name(f.sent)}. Il change tout seul chaque mois.`:'Rien n’a encore été envoyé. Après le premier envoi, l’album changera tout seul chaque mois.'),
   el('div',{className:'bar'},el('button',{className:'btn',textContent:'‹',ariaLabel:'Mois précédent',onclick:()=>go(-1)}),el('b',{textContent:`${name(month)} · ${plural(f.photos.length,'photo')}`}),el('button',{className:'btn',textContent:'›',ariaLabel:'Mois suivant',onclick:()=>go(1)})));
  if(f.error)box.append(note(f.error));
  if(f.photos.length)box.append(note('Touche une photo pour qu’elle ne soit jamais montrée.'),el('div',{className:'grid'},...f.photos.map(s=>el('button',{className:'tile',ariaLabel:'Ne jamais montrer cette photo',async onclick(){try{await post('off',{sha1:s,off:true});await load();const back=el('button',{className:'btn',textContent:'Annuler',async onclick(){try{await post('off',{sha1:s,off:false});load()}catch(e){fail(e)}}});box.prepend(el('div',{className:'bar'},'Photo écartée.',back))}catch(e){fail(e)}}},el('img',{src:'thumb/'+s,loading:'lazy',alt:''})))));
  if(!f.configured)return box.append(note('Mets d’abord l’identifiant et le code secret Google dans la configuration de l’app.'));
  if(f.linked)box.append(el('button',{className:'btn main',disabled:f.busy||!f.photos.length,textContent:f.busy?'Envoi en cours…':'Mettre ces photos dans l’album',async onclick(){this.disabled=true;this.textContent='Envoi en cours…';try{await post('send',{month});wait()}catch(e){fail(e)}}}),f.address?.startsWith('https://photos.google.com/')?el('a',{className:'btn',href:f.address,target:'_blank',rel:'noopener',textContent:'Voir l’album'}):'');
  else link()}
 async function wait(){for(let i=0;i<60;i++){await new Promise(r=>setTimeout(r,3000));try{if(!(await call('api/frame')).busy)break}catch{}}load()}
 function link(){const go=el('button',{className:'btn main',textContent:'Relier Google Photos',async onclick(){try{const{address}=await post('link',{});const given=el('input',{ariaLabel:'Adresse de la page',placeholder:'http://127.0.0.1:53682/?…',autocomplete:'off'});
   this.replaceWith(note('1. Ouvre la page de Google et accepte.'),el('a',{className:'btn main',href:address,target:'_blank',rel:'noopener noreferrer',textContent:'Ouvrir la page de Google'}),note('2. La page suivante ne s’affichera pas, c’est normal. Copie son adresse entière et colle-la ici.'),el('div',{className:'bar'},given,el('button',{className:'btn main',textContent:'Terminer',async onclick(){try{await post('link',{address:given.value});given.value='';load()}catch(e){fail(e)}}})))}catch(e){fail(e)}}});box.append(go)}
 return all}
