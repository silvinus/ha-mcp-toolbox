// node dev/test_memories.js : which photos the « Souvenirs » tab shows, and the page it builds.
const fs=require('fs'),vm=require('vm'),app=__dirname+'/../phototheque/app/';let bad=0;
const check=(what,ok,seen)=>{console.log((ok?'OK    ':'ÉCHEC ')+what+(ok?'':' : '+JSON.stringify(seen)));bad+=!ok};
class Node{constructor(tag){this.tag=tag;this.kids=[];this.className='';this.textContent='';this.onclick=null;this.style={};this.classList={toggle(){},add(){},remove(){}}}setAttribute(k,v){this[k]=v}append(...k){this.kids.push(...k)}replaceChildren(...k){this.kids=k}
 get all(){return this.kids.flatMap(k=>k instanceof Node?[k,...k.all]:[])}get text(){return[this.textContent,...this.kids.map(k=>k instanceof Node?k.text:String(k))].filter(Boolean).join(' | ')}}
const nodes={},context={console,Date,document:{getElementById:i=>nodes[i]||=new Node(i),createElement:t=>new Node(t),addEventListener(){},querySelectorAll:()=>[]},scrollY:0,scrollTo(){},addEventListener(){},history:{},navigator:{},setTimeout,clearTimeout,setInterval(){},
 fetch:()=>new Promise(()=>{}),IntersectionObserver:class{observe(){}unobserve(){}}};context.window=context;vm.createContext(context);
const html=fs.readFileSync(app+'index.html','utf8'),scripts=[...html.matchAll(/<script src="([^"]+)">/g)].map(m=>m[1]);
for(const f of scripts)vm.runInContext(fs.readFileSync(app+f,'utf8'),context,f);
vm.runInContext(html.match(/<script>([\s\S]*)<\/script>/)[1],context,'index.html');
const run=code=>vm.runInContext(code,context),shot=l=>l.map(([y,ps])=>[y,ps.map(p=>p.s)]);
context.make=(...l)=>l.map(([s,t,place])=>({s,t,place,sure:1,v:0}));
const of=(photos,d)=>{context.photos=photos;context.d=d;const r=run('memoriesOf(make(...photos),d)');return{same:shot(r.same),around:shot(r.around)}};
let r=of([['a','2018-12-23 10:00:00'],['b','2020-12-23 00:00:00'],['c','2020-12-20 23:59:59'],['d','2020-12-19 23:59:59'],['e','2020-12-26 01:00:00'],['f','2020-12-27 00:00:00'],['g','2026-12-23 09:00:00'],['h','2026-12-21 09:00:00']],new Date(2026,11,23,12));
check('le jour même, de la plus récente à la plus ancienne',JSON.stringify(r.same)==='[[2020,["b"]],[2018,["a"]]]',r.same);
check('3 jours avant et après, pas l’année en cours',JSON.stringify(r.around)==='[[2020,["c","e"]]]',r.around);
r=of([['a','2020-12-30 10:00:00'],['b','2021-01-01 10:00:00'],['c','2026-12-31 10:00:00'],['d','2025-12-31 10:00:00']],new Date(2027,0,1,12));
check('autour du 1er janvier : décembre est voisin',JSON.stringify(r)==='{"same":[[2021,["b"]]],"around":[[2026,["d"]],[2021,["a"]]]}',r);
check('29 février',of([['a','2024-02-29 10:00:00']],new Date(2028,1,29,12)).same.length===1);
check('changement d’heure',of([['a','2020-03-29 01:00:00'],['b','2020-10-25 23:30:00']],new Date(2026,2,29,12)).same.length===1);
const pad=n=>String(n).padStart(2,'0'),n=new Date,at=(back,shift=0)=>{const d=new Date(n.getFullYear(),n.getMonth(),n.getDate()+shift,12);return`${n.getFullYear()-back}-${pad(d.getMonth()+1)}-${pad(d.getDate())} 10:00:00`};
context.lib=[['x1',at(4),'Lyon'],['x2',at(4),'Lyon'],['x3',at(9)],['junk',at(9)]].sort((a,b)=>a[1]<b[1]?-1:1);
run("P=A=make(...lib);N=new Map([['capture',P.filter(p=>p.s==='junk')]]);G=[{name:'Zélie',photos:P.filter(p=>p.s==='x2')}];names=null;memoriesTab()");
const main=nodes.main,cards=()=>main.all.filter(x=>x.className==='tile year');
check('une carte par année',cards().length===2&&cards()[0].text.includes('Il y a 4 ans · ')&&cards()[1].text.includes('Il y a 9 ans · '),main.text);
check('prénom, lieu et nombre',['Zélie','Lyon','2 photos'].every(w=>cards()[0].text.includes(w)),cards()[0]?.text);
check('la photo avec quelqu’un de connu en couverture',cards()[0].all.find(x=>x.tag==='img').src==='view/x2');
check('sans les images sans intérêt',cards()[1].text.includes('1 photo')&&!cards()[1].text.includes('2 photos'),cards()[1].text);
cards()[0].onclick();check('la carte ouvre la journée',main.text.includes('2 photos')&&main.text.includes('← Retour'),main.text);
main.all.find(x=>x.textContent==='← Retour').onclick();check('retour aux souvenirs',cards().length===2);
main.all.find(x=>x.textContent==='›').onclick();check('jour suivant : les mêmes photos passent autour',main.text.includes('Aucune photo prise un')&&cards().length===2,main.text);
check('retour à aujourd’hui proposé',main.all.some(x=>x.textContent==='Aujourd’hui'));
run('P=A=make();N=new Map;G=[];names=null;memoriesTab()');check('bibliothèque vide',main.text.includes('Aucune photo triée'));
console.log(bad?`${bad} échec(s)`:'Tout est bon');process.exit(bad?1:0);
