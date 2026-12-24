// Animals: the PC recognises them by their look. Added and removed here. Uses the helpers of index.html.
const SPECIES=['chien','chat','lapin','cheval','poney','poule','oiseau','perroquet','hamster','cochon d\'inde','tortue'];
const COLOURS=['blanc','noir','gris','marron','roux','beige','jaune','noir et blanc','tricolore','tigré','tacheté'];
const BREEDS=['labrador','golden retriever','berger allemand','berger australien','border collie','bouledogue français','jack russell','westie','caniche','yorkshire','chihuahua','teckel','beagle','cocker','husky','cavalier king charles','shih tzu','bichon','boxer','rottweiler'];
const isPet=g=>(J.pets||[]).some(p=>p.id===g.id);
const petWaits=()=>(S.edits||[]).filter(e=>e.kind==='pet'&&e.state!=='refused');
function petSection(){const l=J.pets;if(!l)return[]; // the agent of the PC is older
 const gone=new Set(petWaits().filter(e=>e.remove).map(e=>e.ref));
 return[el('h2',{textContent:'Animaux'}),note('Le PC les reconnaît à leur allure. Tes corrections lui apprennent à ne plus se tromper.'),
  ...l.filter(p=>!gone.has('p'+p.id)).map(p=>{const n=(G.find(g=>g.id===p.id)||{photos:[]}).photos.length;let sure=false;
   return el('div',{className:'row'},el('span',{textContent:`${p.name} · ${plural(n,'photo')}`}),button('Ce n’est plus à chercher',async e=>{const b=e.target;if(!sure){sure=true;b.textContent=`Confirmer : retirer ${p.name}`;return}
    b.disabled=true;try{await edit({kind:'pet',remove:true,ref:'p'+p.id,name:p.name});toast(`${p.name} retiré des animaux. Aucune photo n’est supprimée.`);views.Personnes()}catch(x){toast('Non enregistré : '+x.message);b.disabled=false}}))}),
  ...petWaits().filter(e=>!e.remove).map(e=>note(`${e.name} : en attente du PC.`)),
  el('div',{className:'bar'},button('Ajouter un animal',()=>petForm(null)))]}
const petLink=(g,back)=>J.pets&&!isPet(g)?el('div',{className:'bar'},button('C’est un animal',()=>petForm(g,back))):null;
function petForm(g,back){const box=sheet(),pick=(label,l,first)=>el('select',{ariaLabel:label},...(first?[el('option',{value:'',textContent:first})]:[]),...l.map(x=>el('option',{value:x,textContent:x[0].toUpperCase()+x.slice(1)})));
 const name=el('input',{value:g?.name||'',placeholder:'Son nom',ariaLabel:'Son nom',maxLength:60,autocomplete:'off',disabled:!!g}),species=pick('Espèce',SPECIES),breed=pick('Race',BREEDS,'Autre race, ou je ne sais pas'),colour=pick('Couleur',COLOURS,'Couleur : choisir'),
  since=el('input',{type:'number',min:1950,max:new Date().getFullYear(),placeholder:'Année de son arrivée (facultatif)',ariaLabel:'Année de son arrivée',inputMode:'numeric'}),msg=el('p',{className:'dim',role:'status'}),go=el('button',{className:'btn main',textContent:'Chercher cet animal'});
 const show=()=>{breed.hidden=species.value!=='chien';go.disabled=!name.value.trim()||!colour.value};for(const x of[name,species,colour])x.oninput=show;show();
 const form=el('form',{className:'petform',async onsubmit(e){e.preventDefault();go.disabled=true;try{await edit({kind:'pet',remove:false,ref:g?refOf(g):null,name:name.value,species:species.value,breed:breed.hidden?'':breed.value,colour:colour.value,since:since.value?+since.value:null});box.close();toast(`${name.value.trim()} : le PC va regarder toutes les photos, environ un quart d’heure.`);(back||views.Personnes)()}catch(x){msg.textContent='Non enregistré : '+x.message;go.disabled=false}}},name,species,breed,colour,since,msg,el('div',{className:'bar foot'},go,button('Fermer',()=>box.close())));
 box.onclose=null;box.replaceChildren(el('h2',{textContent:g?`${g.name} est un animal`:'Ajouter un animal',tabIndex:-1,autofocus:true}),note(g?'Ses photos seront cherchées à son allure, plus à son visage.':'Plus la race et la couleur sont justes, moins le PC se trompe.'),form);box.showModal();box.scrollTop=0}
