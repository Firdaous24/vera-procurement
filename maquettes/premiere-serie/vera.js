/* Coquille commune des maquettes : menu par rôle, thème, messages. Données fictives. */
const V=(()=>{
const DOSSIERS=[
{ref:"AO-2026-014",titre:"Renouvellement des postes de la direction financière",etape:"Rédaction",offres:0,echeance:"2027-01-08",resp:"Amal Idrissi",suite:"Terminer l'entretien",lien:"assistant.html"},
{ref:"AO-2026-013",titre:"Réseau du site de Rabat",etape:"Offres attendues",offres:2,echeance:"2026-12-29",resp:"Amal Idrissi",suite:"Relancer un fournisseur"},
{ref:"AO-2026-012",titre:"Maintenance des climatiseurs",etape:"Validation",offres:4,echeance:"2026-12-24",resp:"Karim Tazi",suite:"Attendre la décision",montant:"312 000 MAD HT",choix:"Atlas Froid",score:"84 sur 100"},
{ref:"AO-2026-011",titre:"Mobilier des salles de formation",etape:"Évaluation",offres:3,echeance:"2026-12-30",resp:"Amal Idrissi",suite:"Compléter une offre"},
{ref:"AO-2026-010",titre:"Licences de sauvegarde",etape:"Validation",offres:3,echeance:"2026-12-21",resp:"Amal Idrissi",suite:"Attendre la décision",montant:"96 500 MAD HT",choix:"Nordis Conseil",score:"78 sur 100"},
{ref:"AO-2026-009",titre:"Nettoyage des locaux",etape:"Attribué",offres:5,echeance:null,resp:"Karim Tazi",suite:"Aucune action"},
{ref:"AO-2026-008",titre:"Fournitures d'impression",etape:"Attribué",offres:4,echeance:null,resp:"Amal Idrissi",suite:"Aucune action"},
{ref:"AO-2026-007",titre:"Groupes électrogènes",etape:"Évaluation",offres:2,echeance:"2027-01-05",resp:"Karim Tazi",suite:"Comparer les offres"}];
const ETAPES=["Rédaction","Offres attendues","Évaluation","Validation","Attribué"],JOUR=new Date("2026-12-23T12:00:00");
const ROLES={acheteur:{nom:"Amal Idrissi",titre:"Acheteur",menu:[["Accueil","tableau-de-bord.html","maison"],["Appels d'offres","registre.html","liste"],["Assistant","assistant.html","plume"],["Mes actions",null,"horloge"]]},
validateur:{nom:"Salma Berrada",titre:"Validateur",menu:[["Accueil","tableau-de-bord.html","maison"],["À valider","registre.html?vue=Validation","coche",2],["Appels d'offres","registre.html","liste"],["Journal",null,"livre"]]},
admin:{nom:"Youssef Amrani",titre:"Administrateur",menu:[["Accueil","tableau-de-bord.html","maison"],["Utilisateurs",null,"gens"],["Connexions",null,"prise"],["Journal",null,"livre"],["Appels d'offres","registre.html","liste"]]}};
const I={maison:"M3 11l9-7 9 7v9h-6v-6H9v6H3z",liste:"M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01",plume:"M4 20l4-1L20 7l-3-3L5 16zM14 7l3 3",horloge:"M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2",coche:"M4 12l5 5L20 6",livre:"M5 4h13v16H5zM9 4v16",gens:"M9 11a3.5 3.5 0 100-7 3.5 3.5 0 000 7zM2.5 20c0-4 3-6 6.5-6s6.5 2 6.5 6M16 4.5a3.5 3.5 0 010 6M18 14.5c2 .8 3.5 2.6 3.5 5.5",prise:"M9 3v5M15 3v5M6 8h12v3a6 6 0 01-12 0zM12 17v4",menu:"M4 7h16M4 12h16M4 17h16"};
const ico=n=>`<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${I[n]}"/></svg>`;
const logo=`<svg width="30" height="26" viewBox="0 0 30 26" fill="none" aria-hidden="true"><path d="M3 9l9 13L27 3" stroke="currentColor" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round"/></svg><span aria-hidden="true">era</span><span class="sr">Vera</span>`;
const lire=k=>{try{return localStorage.getItem("maquette."+k)}catch{return null}},ecrire=(k,v)=>{try{localStorage.setItem("maquette."+k,v)}catch{}};
const date=d=>d?new Intl.DateTimeFormat("fr-FR",{day:"numeric",month:"short",year:"numeric"}).format(new Date(d+"T12:00:00")):"Aucune";
const delai=d=>{if(!d)return["Terminé",""];const n=Math.round((new Date(d+"T12:00:00")-JOUR)/864e5);return n<0?[`En retard de ${-n} jour${n<-1?"s":""}`,"danger"]:n<=2?[n===0?"Aujourd'hui":n===1?"Demain":"Dans 2 jours","alerte"]:[`Dans ${n} jours`,""]};
const dire=t=>{const m=document.querySelector(".message");m.textContent=t;clearTimeout(dire.t);dire.t=setTimeout(()=>m.textContent="",5000)};
function init({page,etats,roles=Object.keys(ROLES),rendre}){
 let role=new URLSearchParams(location.search).get("role")||lire("role")||"acheteur";if(!roles.includes(role))role=roles[0];
 document.documentElement.dataset.theme=new URLSearchParams(location.search).get("theme")||lire("theme")||(matchMedia("(prefers-color-scheme:dark)").matches?"sombre":"clair");
 const contenu=document.querySelector("template").innerHTML;
 document.body.insertAdjacentHTML("afterbegin",`<a class="evitement" href="#contenu">Aller au contenu</a>
 <div class="banc"><strong>Maquette, données fictives</strong><label>Rôle <select id="b-role">${roles.map(r=>`<option value="${r}">${ROLES[r].titre}</option>`).join("")}</select></label>
 ${etats?`<label>État affiché <select id="b-etat">${Object.entries(etats).map(([k,v])=>`<option value="${k}">${v}</option>`).join("")}</select></label>`:""}
 <label>Thème <select id="b-theme"><option value="clair">Clair</option><option value="sombre">Sombre</option></select></label><a href="index.html">Direction visuelle</a><span class="muet">Entrées grisées : hors maquette</span></div>
 <div class="barre-mobile"><a class="logo" href="tableau-de-bord.html">${logo}</a><button class="btn" id="b-menu" aria-expanded="false" aria-controls="menu">${ico("menu")} Menu</button></div>
 <div class="cadre"><nav class="menu" id="menu" aria-label="Menu principal"></nav><main id="contenu" tabindex="-1">${contenu}</main></div><div class="message" role="status"></div>`);
 const $=s=>document.querySelector(s),params=new URLSearchParams(location.search);
 $("#b-role").value=role;$("#b-theme").value=document.documentElement.dataset.theme;if(etats&&params.get("etat")in etats)$("#b-etat").value=params.get("etat");
 const menu=()=>{const r=ROLES[role];$("#menu").innerHTML=`<a class="logo" href="tableau-de-bord.html">${logo}</a><ul>${r.menu.map(([t,h,i,n])=>{const ici=h&&(h===page+location.search.replace(/[?&](role|theme|etat)=[^&]*/g,"")||(h===page&&!params.get("vue")));return`<li>${h?`<a href="${h}"${ici?' aria-current="page"':""}>${ico(i)}${t}${n?`<span class="compteur">${n}<span class="sr"> en attente</span></span>`:""}</a>`:`<span data-hors>${ico(i)}${t}</span>`}</li>`}).join("")}</ul><div class="moi"><strong>${r.nom}</strong><span class="muet">${r.titre}</span></div>`};
 const maj=()=>{menu();rendre({role,etat:$("#b-etat")?.value,nom:ROLES[role].nom})};
 $("#b-role").onchange=e=>{role=e.target.value;ecrire("role",role);maj()};$("#b-theme").onchange=e=>{document.documentElement.dataset.theme=e.target.value;ecrire("theme",e.target.value)};if(etats)$("#b-etat").onchange=maj;
 const basculer=o=>{$("#menu").classList.toggle("ouvert",o);$("#b-menu").setAttribute("aria-expanded",o);if(o)$("#menu a").focus()};
 $("#b-menu").onclick=()=>basculer(!$("#menu").classList.contains("ouvert"));document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("#menu").classList.contains("ouvert")){basculer(false);$("#b-menu").focus()}});$("#contenu").addEventListener("click",()=>basculer(false));
 maj();}
return{DOSSIERS,ETAPES,ROLES,init,ico,logo,date,delai,dire}})();
