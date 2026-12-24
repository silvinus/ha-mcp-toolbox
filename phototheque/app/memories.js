// « Souvenirs »: this day in the other years, then the days around it. Uses the helpers of index.html.
const AROUND=3;
const midnight=(y,m,d)=>Date.UTC(y,m,d)/864e5;
// Where a photo stands from the same date in the nearest year: {year, off} with off in days, or null when it is too far. 1 January is next to 31 December.
function standing(when,day){let best=null;for(const y of[when.getFullYear()-1,when.getFullYear(),when.getFullYear()+1]){
  const off=midnight(when.getFullYear(),when.getMonth(),when.getDate())-midnight(y,day.getMonth(),day.getDate());if(Math.abs(off)<=AROUND&&(!best||Math.abs(off)<Math.abs(best.off)))best={year:y,off}}return best}
const byYear=l=>[...groupBy(l,x=>x.year)].sort((a,b)=>b[0]-a[0]).map(([year,xs])=>[year,xs.map(x=>x.p)]);
// {same, around}: both from the latest year to the oldest.
function memoriesOf(photos,day){const same=[],around=[];for(const p of photos){const s=standing(date(p.t),day);if(s&&s.year<day.getFullYear())(s.off?around:same).push({p,year:s.year})}return{same:byYear(same),around:byYear(around)}}
const most=(l,n)=>[...groupBy(l.filter(Boolean),x=>x)].sort((a,b)=>b[1].length-a[1].length||a[0].localeCompare(b[0],'fr')).slice(0,n).map(([x])=>x);
const names3=ps=>most(ps.flatMap(p=>who(p).split(', ')),4),dm=t=>t.toLocaleDateString('fr-FR',{day:'numeric',month:'long'});
// The photo of a card: a still one, with as many known people as possible.
const cover=ps=>{const known=p=>who(p).split(', ').filter(Boolean).length,l=ps.filter(p=>!p.v);return(l.length?l:ps).reduce((a,b)=>known(b)>known(a)?b:a)};
function yearCard(year,ps,day,near,open){const n=day.getFullYear()-year,c=cover(ps),people=names3(ps),place=most(ps.map(p=>p.place),1)[0],
  days=[...new Set(ps.map(p=>dm(date(p.t))))],when=near?days.length>1?`${days[0]} – ${days.at(-1)}`:days[0]:'',
  title=near?`Autour du ${dm(day)} ${year}`:date(ps[0].t).toLocaleDateString('fr-FR',{weekday:'long',day:'numeric',month:'long',year:'numeric'}).replace(/^./,x=>x.toUpperCase());
 return el('button',{className:'tile year',onclick:()=>open(title,ps,near?p=>dm(date(p.t)):null)},
  el('img',{src:(near?'thumb/':'view/')+c.s,loading:'lazy',alt:'',onerror(){this.onerror=null;this.src='thumb/'+c.s}}),
  el('span',{},el('b',{textContent:`Il y a ${plural(n,'an')} · ${year}`}),...[when,people.length>3?people.slice(0,3).join(', ')+'…':people.join(', '),place,plural(ps.length,'photo')].filter(Boolean).map(t=>el('small',{textContent:t}))))}
function memoriesTab(shift=0){
 if(!P.length)return main.replaceChildren(note('Aucune photo triée pour l’instant. Elles apparaîtront ici dès que le PC aura envoyé son tri.'));
 const now=new Date,day=new Date(now.getFullYear(),now.getMonth(),now.getDate()+shift,12),useless=new Set([...N.values()].flat());
 const{same,around}=memoriesOf(P.filter(p=>p.sure&&!useless.has(p)),day),d=dm(day);
 // Coming back from a year finds the page where it was left.
 const open=(title,ps,label)=>{const top=scrollY;detail(title,ps,()=>{memoriesTab(shift);scrollTo(0,top)},label,null,()=>[FIX.date()])};
 const go=(text,label,to)=>el('button',{className:'btn',textContent:text,ariaLabel:label,onclick:()=>memoriesTab(to)});
 const cards=(l,near)=>el('div',{className:'years'+(near?' near':'')},...l.map(([y,ps])=>yearCard(y,ps,day,near,open)));
 const all=[...same].reverse().flatMap(([,ps])=>ps);
 main.replaceChildren(el('div',{className:'bar'},go('‹','Le jour d’avant',shift-1),el('h2',{className:'when',textContent:`${shift?'':'Aujourd’hui, '}${d}`}),go('›','Le jour d’après',shift+1),shift?go('Aujourd’hui','Revenir à aujourd’hui',0):null),
  note(same.length?`Tes photos prises un ${d}, les autres années. Touche une année pour tout voir.`:`Aucune photo prise un ${d} les autres années.`),
  ...(all.length?[el('div',{className:'bar'},...actions(all)),cards(same)]:[]),
  el('h2',{textContent:'Autour de cette date'}),note(around.length?`Les ${AROUND} jours avant et après, les autres années.`:`Rien non plus les ${AROUND} jours avant et après.`),...(around.length?[cards(around,true)]:[]))}
