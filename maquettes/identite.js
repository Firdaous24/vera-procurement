/* Identité VERA, commune aux trois écrans : outils, visage, messages, thème, soleil, données fictives. Aucun appel réseau. */
const VERA=(()=>{
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)],R=document.documentElement;
const H=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
/* Typographie française : espaces insécables et apostrophes */
const T=h=>h.replace(/ ([?!:;»%])/g,"\u00a0$1").replace(/« /g,"«\u00a0").replace(/(\d) (ans?|MAD|postes?|jours?|points?)\b/g,"$1\u00a0$2").replace(/'/g,"’");
const pose=(el,h)=>{el.innerHTML=T(h)},nf=n=>new Intl.NumberFormat("fr-FR").format(n),JOUR=new Date("2026-12-23T12:00:00"),jd=v=>new Date(v+"T12:00:00");
const df=(d,o={day:"numeric",month:"long",year:"numeric"})=>new Intl.DateTimeFormat("fr-FR",o).format(d),et=L=>L.length<2?L.join(""):L.slice(0,-1).join(", ")+" et "+L.at(-1),som=v=>v.reduce((a,b)=>a+b,0),pl=(n,m)=>`${nf(n)} ${m}${n>1?"s":""}`;
const P={plume:"M4 20l4-1L20 7l-3-3L5 16zM14 7l3 3",croix:"M6 6l12 12M18 6L6 18",heure:"M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2",loupe:"M11 18a7 7 0 100-14 7 7 0 000 14zM16 16l5 5",coche:"M4 12l5 5L20 6",va:"M4 12h15M13 6l6 6-6 6",plus:"M12 5v14M5 12h14",moins:"M5 12h14",lune:"M20 14.5A8.500 8.500 0 119.500 4a7 7 0 0010.500 10.500z",soleil:"M12 16a4 4 0 100-8 4 4 0 000 8zM12 2v2.500M12 19.500V22M2 12h2.500M19.500 12H22M5 5l1.700 1.700M17.300 17.300L19 19M5 19l1.700-1.700M17.300 6.700L19 5",alerte:"M12 4l9 16H3zM12 10v4M12 17h.01",
doc:"M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",camera:"M3 7h12v10H3zM15 11l6-3v8l-6-3",cle:"M8 15a4 4 0 100-8 4 4 0 000 8zM12 11h9M18 11v4",table:"M4 5h16v14H4zM4 10h16M4 14.500h16M10 5v14",sac:"M5 8h14v12H5zM9 8V5h6v3",cadenas:"M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 017 0v3",mobile:"M8 3h8v18H8zM11 18h2",gomme:"M4 16l9-9 6 6-6 6H8zM9 11l6 6",camion:"M3 6h11v10H3zM14 10h4l3 3v3h-7M7 19a2 2 0 100-4 2 2 0 000 4zM17 19a2 2 0 100-4 2 2 0 000 4z",stock:"M4 8l8-4 8 4v8l-8 4-8-4zM4 8l8 4 8-4M12 12v8",bouclier:"M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z",piece:"M12 21a9 9 0 100-18 9 9 0 000 18zM8 12h8M12 8v8"};
const ico=(n,t=20,c="")=>`<svg class="${c}" width="${t}" height="${t}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${P[n]}"/></svg>`;

/* --- VERA --- */
const vera=ids=>`<svg viewBox="0 0 160 160"><defs><radialGradient id="gs" cx=".35" cy=".3" r=".85"><stop offset="0" stop-color="#9B7BE8"/><stop offset="1" stop-color="#5B3FD1"/></radialGradient><radialGradient id="gl" cx=".35" cy=".3" r=".9"><stop offset="0" stop-color="#E8F6FF"/><stop offset="1" stop-color="#C9B3FF"/></radialGradient><radialGradient id="gd"><stop offset=".6" stop-color="#FFC94D" stop-opacity=".75"/><stop offset="1" stop-color="#FFC94D" stop-opacity="0"/></radialGradient></defs>
<g class="orbite">${ids.map((id,i)=>{const a=(i*360/ids.length-90)*Math.PI/180;return`<circle data-o="${id}" cx="${80+75*Math.cos(a)}" cy="${80+75*Math.sin(a)}" r="3"/>`}).join("")}</g><circle class="onde" cx="80" cy="80" r="46"/>
<g class="souffle"><circle class="dorure" cx="80" cy="80" r="64" fill="url(#gd)"/><circle class="halo" cx="80" cy="80" r="60"/><g class="rayons">${Array.from({length:12},(_,i)=>`<path d="M80 ${i%2?25:21}V30" transform="rotate(${i*30+15} 80 80)"/>`).join("")}</g><circle class="soleil" cx="80" cy="80" r="42" fill="url(#gs)"/><g class="lune"><circle cx="80" cy="80" r="46" fill="url(#gl)"/><g fill="#9B7BE8" opacity=".42"><circle cx="50" cy="96" r="6"/><circle cx="104" cy="52" r="7"/><circle cx="112" cy="92" r="4"/><circle cx="66" cy="48" r="3.5"/></g></g>
<g class="yeux"><ellipse cx="66" cy="74" rx="4.6" ry="6.4"/><ellipse cx="94" cy="74" rx="4.6" ry="6.4"/></g><g class="traits"><path class="joie" d="M59 76q7-9 14 0M87 76q7-9 14 0"/><path class="calme" d="M70 91q10 8 20 0"/><path class="moue" d="M75 93h10"/><path class="rire" d="M64 89l12 11 22-19"/></g></g></svg>`;
const humeur=h=>$("#vera").dataset.humeur=h,dit=t=>pose($("#dit"),`<span>${H(t)}</span>`);
const calme=()=>R.hasAttribute("data-calme"),pause=ms=>new Promise(r=>setTimeout(r,calme()?0:ms));
const lire=k=>{try{return localStorage.getItem("maquette."+k)}catch{return null}},ecrire=(k,v)=>{try{localStorage.setItem("maquette."+k,v)}catch{}};
function message(t){const m=$("#message");m.textContent=T(t);m.classList.add("la");clearTimeout(message.t);message.t=setTimeout(()=>m.classList.remove("la"),3800)}
const heure=()=>new Date().toLocaleTimeString("fr-FR",{hour:"2-digit",minute:"2-digit"});
function sauver(etat="ok",mot="Enregistré"){const s=$("#sauve");s.className="sauve "+(etat==="ok"?"neuf":etat);clearTimeout(sauver.t);if(etat==="cours")pose(s,"Enregistrement…");else if(etat==="panne")pose(s,`${ico("alerte",18)}Non enregistré<button data-a="reessayer">Réessayer</button>`);else pose(s,`${ico("coche",18)}<span>${mot}<span class="h"> à ${heure()}</span></span>`)}
/* --- Éclats : petite célébration --- */
function eclats(el,n,d){if(calme()||!el)return;const b=el.getBoundingClientRect(),c=["#5B3FD1","#9B7BE8","#38BDF8","#7DD3FC"];if(!b.width||b.bottom<0||b.top>innerHeight)return;for(let i=0;i<n;i++){const e=document.createElement("i"),t=5+i%3*3,a=i/n*6.283,r=d*(.7+i%3*.2);e.className="eclat";e.style.cssText=`left:${b.x+b.width/2-t/2}px;top:${b.y+b.height/2-t/2}px;width:${t}px;height:${t}px;background:${c[i%4]}`;document.body.append(e);e.animate([{transform:"scale(.3)"},{transform:`translate(${Math.cos(a)*r}px,${Math.sin(a)*r}px) scale(1)`,offset:.7},{transform:`translate(${Math.cos(a)*r*1.1}px,${Math.sin(a)*r*1.1}px) scale(0)`}],{duration:400,easing:"cubic-bezier(.1,.7,.3,1)"}).onfinish=()=>e.remove()}}

/* --- Jour et nuit --- */
function theme(t,doux){const f=()=>{R.dataset.theme=t;const s=t==="sombre";pose($("#theme"),ico(s?"soleil":"lune"));$("#theme").setAttribute("aria-label",s?"Passer au thème clair":"Passer au thème sombre");$("#theme").title=s?"Thème clair":"Thème sombre"};if(doux&&!calme()&&document.startViewTransition)document.startViewTransition(f);else f()}

/* --- Soleil doré ou mauve, en thème clair seulement --- */
function soleil(s,doux){const f=()=>{R.dataset.soleil=s;$("#b-soleil").textContent="Soleil : "+(s==="dore"?"doré":"mauve");$("#b-soleil").title="Comparer mauve et doré"};if(doux&&!calme()&&document.startViewTransition)document.startViewTransition(f);else f()}
const p=new URLSearchParams(location.search),mq=matchMedia("(prefers-reduced-motion:reduce)"),mouv=c=>R.toggleAttribute("data-calme",c||mq.matches);
mouv((p.get("calme")??lire("calme"))==="1");mq.onchange=()=>mouv(lire("calme")==="1");$("#b-calme").value=calme()?"1":"0";$("#b-calme").disabled=mq.matches;$("#b-calme").onchange=e=>{mouv(e.target.value==="1");ecrire("calme",e.target.value)};
theme(p.get("theme")||lire("theme")||(matchMedia("(prefers-color-scheme:dark)").matches?"sombre":"clair"));$("#theme").onclick=()=>{const t=R.dataset.theme==="sombre"?"clair":"sombre";ecrire("theme",t);theme(t,true)};
$(".etoiles").innerHTML=Array.from({length:110},(_,i)=>[(i*61.8)%100,(i*37.3)%78,i]).filter(([x,y])=>x>49||y>56).map(([x,y,i])=>`<circle cx="${x}%" cy="${y}%" r="${.7+i%4*.4}" fill="${i%5?"#C9B3FF":"#7DD3FC"}" opacity="${.35+i%4*.18}"/>`).join("");
const majSoleil=()=>{$("#b-soleil").disabled=R.dataset.theme==="sombre"};new MutationObserver(majSoleil).observe(R,{attributes:true,attributeFilter:["data-theme"]});majSoleil();
soleil(p.get("soleil")||lire("soleil")||"dore");$("#b-soleil").onclick=()=>{const s=R.dataset.soleil==="dore"?"mauve":"dore";ecrire("soleil",s);soleil(s,true)};
/* --- Données fictives et rôles --- */
const STADES=["Rédaction","Offres attendues","Évaluation","Validation","Attribué"];
const DOSSIERS=[
{ref:"AO-2026-014",titre:"Renouvellement des postes de la direction financière",etape:0,offres:0,d:"2027-01-08",resp:"Amal Idrissi",suite:"Terminer le cahier des charges",lien:"assistant.html?etat=reprise"},
{ref:"AO-2026-013",titre:"Réseau du site de Rabat",etape:1,offres:2,d:"2026-12-29",resp:"Amal Idrissi",suite:"Relancer un fournisseur"},
{ref:"AO-2026-012",titre:"Maintenance des climatiseurs",etape:3,offres:4,d:"2026-12-24",resp:"Karim Tazi",suite:"Décision de Salma Berrada",montant:312000,choix:"Atlas Froid",score:84},
{ref:"AO-2026-011",titre:"Mobilier des salles de formation",etape:2,offres:3,d:"2026-12-30",resp:"Amal Idrissi",suite:"Compléter une offre"},
{ref:"AO-2026-010",titre:"Licences de sauvegarde",etape:3,offres:3,d:"2026-12-21",resp:"Amal Idrissi",suite:"Décision de Salma Berrada",montant:96500,choix:"Nordis Conseil",score:78},
{ref:"AO-2026-009",titre:"Nettoyage des locaux",etape:4,offres:5,d:null,resp:"Karim Tazi",suite:"Aucune action"},
{ref:"AO-2026-008",titre:"Fournitures d'impression",etape:4,offres:4,d:null,resp:"Amal Idrissi",suite:"Aucune action"},
{ref:"AO-2026-007",titre:"Groupes électrogènes",etape:2,offres:2,d:"2027-01-05",resp:"Karim Tazi",suite:"Comparer les offres"}];
const ROLES={acheteur:{nom:"Amal Idrissi",mot:"Acheteur"},validateur:{nom:"Salma Berrada",mot:"Validateur"},admin:{nom:"Youssef Amrani",mot:"Administrateur"}};
const jours=d=>Math.round((jd(d)-JOUR)/864e5);
function badge(d){if(!d)return`<span class="puce-e fini">${ico("coche",16)}Terminé</span>`;const n=jours(d);return n<0?`<span class="puce-e tard">${ico("alerte",16)}En retard de ${pl(-n,"jour")}</span>`:n<=2?`<span class="puce-e tot">${ico("heure",16)}${["Aujourd'hui","Demain","Dans 2 jours"][n]}</span>`:`<span class="puce-e">Dans ${pl(n,"jour")}</span>`}
/* En-tête et barre de maquette du tableau de bord et du registre */
function cadre(page,rendre){let role=ROLES[p.get("role")]?p.get("role"):lire("role")||"acheteur";const nav=()=>{const L=[["tableau-de-bord.html","Accueil"],["registre.html","Appels d'offres"]].concat(role==="acheteur"?[["assistant.html","Assistant"]]:[]);pose($("#nav"),L.map(([h,t])=>`<a href="${h}" ${h===page?'aria-current="page"':""}>${t}</a>`).join(""));pose($("#qui"),`<strong>${ROLES[role].nom}</strong>${ROLES[role].mot}`)};
const e=$("#b-etat"),maj=()=>{nav();rendre({role,nom:ROLES[role].nom,etat:e.value})};$("#b-role").value=role;if($(`[value="${p.get("etat")}"]`,e))e.value=p.get("etat");$("#b-role").onchange=x=>{role=x.target.value;ecrire("role",role);maj()};e.onchange=maj;maj()}
return{$,$$,R,H,T,pose,nf,JOUR,jd,df,et,som,pl,ico,vera,humeur,dit,calme,pause,lire,ecrire,message,sauver,eclats,STADES,DOSSIERS,ROLES,jours,badge,cadre}})();
