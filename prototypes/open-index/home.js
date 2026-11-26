import {initShell,createChoice,syncChoice,icon,safeText,readerURL,storageGet,storageSet,animateIn,enterPage} from "./common.js";
import {loadCatalog,shortDate} from "./data.js";
const $=id=>document.getElementById(id);
const {search}=initShell("library");
$("readonly-note").innerHTML=icon("lock")+"只读浏览";
const query=new URLSearchParams(location.search);
const state={domain:query.get("domain")||"",q:query.get("q")||"",type:query.get("type")||"",fav:query.get("fav")==="1",page:Math.max(0,(Number(query.get("page"))||1)-1)};
let catalog,typeChoice;const PAGE_SIZE=6;
search.value=state.q;
$("favorite-filter").innerHTML=icon("bookmark","filter-symbol")+"<span>收藏</span>";
$("favorite-filter").setAttribute("aria-pressed",String(state.fav));
$("clear-filters").innerHTML=icon("x")+"<span>清除</span>";
function updateURL(){const url=new URL(location.href);url.search="";for(const key of ["domain","q","type"]){if(state[key])url.searchParams.set(key,state[key]);}if(state.fav)url.searchParams.set("fav","1");if(state.page)url.searchParams.set("page",state.page+1);history.replaceState(null,"",url);}
function updateMarker(){const nav=$("domain-navigation"),indicator=nav.querySelector(".domain-indicator"),active=nav.querySelector('[aria-pressed="true"]');if(!indicator)return;if(active){indicator.style.height=active.offsetHeight+"px";indicator.style.transform="translateY("+active.offsetTop+"px)";indicator.style.opacity="1";}else indicator.style.opacity="0";}
function render(animate=false){
 const q=state.q.trim().toLocaleLowerCase();const filtered=catalog.resources.filter(r=>(!state.domain||r.domain===state.domain)&&(!state.type||r.types.includes(state.type))&&(!state.fav||r.fav)&&(!q||[r.title,r.summary,...r.types,...r.tags].join(" ").toLocaleLowerCase().includes(q)));
 const pages=Math.ceil(filtered.length/PAGE_SIZE);state.page=Math.max(0,Math.min(state.page,pages-1));updateURL();
 const start=state.page*PAGE_SIZE,visible=filtered.slice(start,start+PAGE_SIZE);
 $("resource-list").replaceChildren();
 for(const [i,r] of visible.entries()){const li=document.createElement("li"),link=document.createElement("a");link.className="resource-row";link.dataset.resource=r.id;link.id="resource-"+r.id;link.href=readerURL(r).href;link.setAttribute("aria-label","打开 "+r.title+" 的"+(r.documents.report?"研究报告":"简报"));
 link.innerHTML='<span class="row-number">'+String(start+i+1).padStart(2,"0")+'</span><div class="resource-copy"><h2'+(/^[a-z]/i.test(r.title)?' lang="en"':"")+'>'+safeText(r.title)+'</h2><p>'+safeText(r.summary)+'</p></div><span class="resource-class"><span>'+safeText(r.domain)+'</span><span class="resource-types">'+r.types.map(safeText).join(" / ")+'</span></span><span class="resource-doc">'+(r.documents.report?"研究报告":"简报")+icon("arrow")+'</span><time class="resource-date">'+shortDate(r.updated)+'</time><span class="resource-favorite '+(r.fav?"saved":"unsaved")+'" title="'+(r.fav?"已收藏（只读）":"未收藏")+'">'+icon("bookmark")+'</span>';
 link.addEventListener("click",()=>storageSet("atlas-home-return",JSON.stringify({query:location.search,scroll:scrollY,resource:r.id}),true));li.append(link);$("resource-list").append(li);}
 $("resource-list").dataset.count=filtered.length;$("resource-list").dataset.ready="true";$("empty-state").hidden=filtered.length>0;$("current-scope").textContent=(state.domain||"全部资源")+" · "+filtered.length;
 $("range-label").textContent=filtered.length?"显示 "+String(start+1).padStart(2,"0")+"–"+String(start+visible.length).padStart(2,"0")+" / "+filtered.length+" 条资源":"0 条资源";
 $("previous-page").disabled=state.page===0;$("next-page").disabled=state.page+1>=pages;
 $("clear-filters").hidden=!(state.q||state.domain||state.type);
 $("favorite-filter").setAttribute("aria-pressed",String(state.fav));
 $("favorite-filter").title=state.fav?"关闭收藏筛选":"只显示已收藏资源";
 document.querySelectorAll("[data-domain]").forEach(button=>button.setAttribute("aria-pressed",String(button.dataset.domain===state.domain)));
 updateMarker();if(animate)animateIn($("resource-list"),{duration:180,distance:3});
}
function change(patch){Object.assign(state,patch,{page:0});render(true);}
function clear(){Object.assign(state,{domain:"",q:"",type:"",fav:false,page:0});search.value="";$("favorite-filter").setAttribute("aria-pressed","false");syncChoice(typeChoice,"");render(true);}
async function start(){
 $("loading-state").hidden=false;$("catalog-error").hidden=true;
 try{catalog=await loadCatalog();catalog.resources.sort((a,b)=>(b.updated||"").localeCompare(a.updated||""));
 $("library-total").textContent=catalog.resources.length+" RESOURCES";$("domain-total").textContent=String(catalog.domains.length).padStart(2,"0")+" DOMAINS";$("all-count").textContent=catalog.resources.length+" →";
 const nav=$("domain-navigation");nav.innerHTML='<span class="domain-indicator" aria-hidden="true"></span>';
 catalog.domains.forEach((domain,i)=>{const button=document.createElement("button");button.className="chapter";button.dataset.domain=domain;button.setAttribute("aria-pressed","false");button.innerHTML='<span class="chapter-no">'+String(i+1).padStart(2,"0")+'</span><span class="chapter-name">'+safeText(domain)+'</span><span class="chapter-count">'+catalog.resources.filter(r=>r.domain===domain).length+'</span>'+icon("arrow");button.addEventListener("click",()=>change({domain}));nav.append(button);});
 typeChoice=createChoice({id:"type-choice",label:"资源类型",value:state.type,options:[{value:"",label:"全部类型"},...catalog.types.map(type=>({value:type,label:type}))],onChange:type=>change({type})});$("type-control").replaceChildren(typeChoice);
 $("loading-state").hidden=true;render();enterPage();
 let saved;try{saved=JSON.parse(storageGet("atlas-home-return",true)||"null");}catch{}
 if(saved&&saved.query===location.search){requestAnimationFrame(()=>{scrollTo(0,saved.scroll||0);document.querySelector('[data-resource="'+saved.resource+'"]')?.focus({preventScroll:true});});}
 }catch(error){$("loading-state").hidden=true;$("catalog-error").hidden=false;$("error-message").textContent=error.message;}
}
search.addEventListener("input",()=>{if(catalog)change({q:search.value});});
$("favorite-filter").addEventListener("click",()=>{if(catalog)change({fav:!state.fav});});
document.querySelector(".all-resources").addEventListener("click",()=>{if(catalog)change({domain:""});});
$("clear-filters").addEventListener("click",clear);$("clear-empty").addEventListener("click",clear);
$("previous-page").addEventListener("click",()=>{state.page--;render(true);});$("next-page").addEventListener("click",()=>{state.page++;render(true);});
$("retry-catalog").addEventListener("click",start);
addEventListener("resize",updateMarker);
start();
