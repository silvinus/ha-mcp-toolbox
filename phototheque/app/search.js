// Search in plain French, answered by the Pi: the PC may be off.
let searchText='',searchNumber=0;
function searchTab(){
 const input=el('input',{type:'search',value:searchText,placeholder:'Zélie à la plage en 2018',ariaLabel:'Que cherches-tu ?',maxLength:200,autocomplete:'off',enterKeyHint:'search'}),go=el('button',{className:'btn main',textContent:'Chercher'}),msg=el('p',{className:'dim',role:'status'}),out=el('div');
 const run=async()=>{const text=input.value.trim();if(!text)return;searchText=text;const mine=++searchNumber;go.disabled=true;out.replaceChildren();msg.textContent='Recherche…';
  try{const r=await call('api/search',{text});if(mine!==searchNumber)return;
   const of=new Map(P.map(p=>[p.s,p])),useless=new Set([...N.values()].flat()),found=r.photos.map(s=>of.get(s)).filter(Boolean),good=found.filter(p=>!useless.has(p)),rest=found.filter(p=>useless.has(p));
   const filters=[...r.people,...r.months.map(m=>new Date(2000,m-1).toLocaleDateString('fr-FR',{month:'long'})),...r.years].join(' · ');
   msg.textContent=[filters&&'Seulement '+filters,good.length?(r.text?'les plus ressemblantes d’abord':plural(good.length,'photo')):'aucune photo trouvée'].filter(Boolean).join(' : ').replace(/^./,c=>c.toUpperCase());
   const show=ps=>out.replaceChildren(...(ps.length?[el('div',{className:'bar'},...actions(ps)),grid(ps)]:[]),...(ps===good&&rest.length?[el('button',{className:'btn',textContent:`Voir aussi ${plural(rest.length,'capture ou document','captures ou documents')}`,onclick:()=>show(found)})]:[]));show(good)
  }catch(x){if(mine===searchNumber)msg.textContent=x.message}finally{if(mine===searchNumber)go.disabled=false}};
 main.replaceChildren(el('form',{className:'bar',onsubmit(e){e.preventDefault();input.blur();run()}},input,go),msg,out);
 if(searchText)run();else{msg.textContent='Décris ce qu’il y a sur la photo. Tu peux ajouter un prénom, un mois ou une année.';input.focus();call('api/search',{text:''}).catch(x=>{if(!searchNumber)msg.textContent=x.message})}}
