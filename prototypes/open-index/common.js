export const palettes=[
 {value:"vermilion",label:"朱砂",color:"#ff5b3b"},
 {value:"cobalt",label:"深蓝",color:"#3455df"},
 {value:"moss",label:"苔绿",color:"#c8ddb1"},
 {value:"iris",label:"藤紫",color:"#d5b7f1"},
 {value:"night",label:"夜航",color:"#14231e"}
];
export const reducedMotion=()=>matchMedia("(prefers-reduced-motion: reduce)").matches;
export function icon(name,className=""){
 const paths={
  layers:'<path d="m3 7 9-4 9 4-9 4-9-4M3 12l9 4 9-4M3 17l9 4 9-4"/>',
  search:'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/>',
  chevron:'<path d="m6 9 6 6 6-6"/>',
  arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
  left:'<path d="M20 12H4m6-6-6 6 6 6"/>',
  lock:'<rect x="5" y="10" width="14" height="11" rx="1"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  bookmark:'<path d="M6 3h12v18l-6-4-6 4z"/>',
  copy:'<rect x="8" y="8" width="12" height="13" rx="1"/><path d="M16 8V3H3v13h5"/>',
  external:'<path d="M13 4h7v7m0-7L9 15M10 4H4v16h16v-6"/>',
  filter:'<path d="M4 6h16M7 12h10M10 18h4"/>',
  palette:'<path d="M12 3a9 9 0 1 0 0 18h1.2a2.3 2.3 0 0 0 1.6-3.9 1.6 1.6 0 0 1 1.1-2.7H18A3 3 0 0 0 21 11a8 8 0 0 0-9-8Z"/><circle cx="7.5" cy="10" r=".7"/><circle cx="11" cy="7" r=".7"/><circle cx="15.5" cy="8" r=".7"/>',
  check:'<path d="m5 12 4 4L19 6"/>',
  x:'<path d="m6 6 12 12M6 18 18 6"/>',
  grid:'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  terminal:'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3m6 0h4"/>',
  nodes:'<rect x="9" y="2" width="6" height="6" rx="1"/><rect x="2" y="16" width="6" height="6" rx="1"/><rect x="16" y="16" width="6" height="6" rx="1"/><path d="M12 8v4M5 16v-4h14v4"/>',
  article:'<path d="M6 3h8l4 4v14H6Z"/><path d="M14 3v5h4M9 12h6M9 16h6"/>',
  prompt:'<path d="M4 4h16v12H9l-5 4V4Z"/><path d="M8 8h8M8 12h5"/>',
  image:'<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8" cy="8" r="1.5"/><path d="m3 17 6-6 4 4 3-3 5 5"/>'
 };
 return '<svg class="'+className+'" viewBox="0 0 24 24" aria-hidden="true">'+(paths[name]||paths.arrow)+'</svg>';
}
export function safeText(value){return String(value??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");}
export function homeURL(){const url=new URL("./index.html",location.href);for(const key of ["q","domain","type","fav","page"]){const value=new URLSearchParams(location.search).get(key);if(value)url.searchParams.set(key,value);}return url;}
export function readerURL(resource,doc,params=new URLSearchParams(location.search)){const url=new URL("./reader.html",location.href);for(const key of ["q","domain","type","fav","page"]){const value=params.get(key);if(value)url.searchParams.set(key,value);}url.searchParams.set("resource",resource.id);url.searchParams.set("doc",doc||(resource.documents.report?"report":"brief"));return url;}
export function storageGet(key,session=false){try{return(session?sessionStorage:localStorage).getItem(key);}catch{return null;}}
export function storageSet(key,value,session=false){try{(session?sessionStorage:localStorage).setItem(key,value);return true;}catch{return false;}}
export function animateIn(element,{delay=0,duration=220,distance=5}={}){if(!element||reducedMotion())return;element.getAnimations().forEach(a=>a.cancel());element.animate([{opacity:0,transform:"translateY("+distance+"px)"},{opacity:1,transform:"translateY(0)"}],{duration,delay,easing:"cubic-bezier(.2,.75,.25,1)",fill:"backwards"});}
export function enterPage(){const key="atlas-entered:"+location.pathname;if(storageGet(key,true))return;storageSet(key,"1",true);document.querySelectorAll("[data-enter]").forEach((el,i)=>animateIn(el,{delay:Math.min(i,3)*45,duration:360,distance:8}));}
function closeChoice(details,restore){
 details.open=false;
 if(restore)details.querySelector("summary")?.focus({preventScroll:true});
}
function choiceItems(details){return [...details.querySelectorAll('button[role="menuitemradio"]')];}
function setChoiceValue(details,value){
 const items=choiceItems(details),selected=items.find(item=>item.dataset.value===value);
 if(!selected)return false;
 for(const item of items){const current=item===selected;item.setAttribute("aria-checked",String(current));item.tabIndex=current?0:-1;}
 details.querySelector("[data-choice-label]").textContent=selected.dataset.label;
 details.querySelector("summary").setAttribute("aria-label",details.dataset.label+"："+selected.dataset.label);
 if(details.id==="theme-picker"){
  const trigger=details.querySelector("summary");
  trigger.style.setProperty("--theme-color",palettes.find(p=>p.value===value)?.color||"var(--accent)");
  trigger.title=trigger.getAttribute("aria-label");
 }
 return true;
}
export function wireChoice(details,onChange){
 const summary=details.querySelector("summary");
 const focusItem=item=>{if(!item)return;choiceItems(details).forEach(option=>option.tabIndex=option===item?0:-1);item.focus({preventScroll:true});};
 details.addEventListener("toggle",()=>{
  if(!details.open)return;
  document.querySelectorAll("details[data-choice][open]").forEach(other=>{if(other!==details)closeChoice(other,false);});
  animateIn(details.querySelector(".choice-panel"),{duration:160,distance:-3});
  requestAnimationFrame(()=>{
   if(details.open&&!choiceItems(details).includes(document.activeElement))focusItem(details.querySelector('[role="menuitemradio"][aria-checked="true"]')||choiceItems(details)[0]);
  });
 });
 details.addEventListener("click",event=>{
  const option=event.target.closest('button[role="menuitemradio"]');
  if(!option||!details.contains(option))return;
  const value=option.dataset.value;
  setChoiceValue(details,value);
  onChange(value);
  closeChoice(details,true);
 });
 details.addEventListener("keydown",event=>{
  if(event.key==="Escape"&&details.open){event.preventDefault();event.stopPropagation();closeChoice(details,true);return;}
  const items=choiceItems(details);
  if(event.target===summary&&(event.key==="ArrowDown"||event.key==="ArrowUp")){
   event.preventDefault();details.open=true;
   requestAnimationFrame(()=>{if(details.open)focusItem(event.key==="ArrowUp"?items.at(-1):items[0]);});
   return;
  }
  const index=items.indexOf(event.target);
  if(index<0)return;
  if(event.key==="Enter"||event.key===" "){event.preventDefault();event.target.click();return;}
  let target;
  if(event.key==="ArrowDown")target=items[(index+1)%items.length];
  if(event.key==="ArrowUp")target=items[(index-1+items.length)%items.length];
  if(event.key==="Home")target=items[0];
  if(event.key==="End")target=items.at(-1);
  if(target){event.preventDefault();focusItem(target);}
  if(event.key==="Tab")requestAnimationFrame(()=>closeChoice(details,false));
 });
 // A null relatedTarget can occur during a pointer press inside the menu.
 // Outside pointer handling lives on the document; never close before click commits.
 details.addEventListener("focusout",event=>{
  if(event.relatedTarget&&!details.contains(event.relatedTarget))closeChoice(details,false);
 });
 return details;
}
function typeIcon(value){return ({"":"grid",Skill:"layers",CLI:"terminal",MCP:"nodes","文章":"article","提示词":"prompt","素材":"image"})[value]||"layers";}
export function createChoice({id,label,options,value="",onChange}){
 const details=document.createElement("details");details.id=id;details.className="choice filter-choice";details.dataset.choice="";details.dataset.label=label;
 const current=options.find(option=>option.value===value)||options[0];
 details.innerHTML='<summary class="choice-trigger" aria-haspopup="menu" aria-controls="'+safeText(id)+'-menu" aria-label="'+safeText(label)+'：'+safeText(current.label)+'"><span class="choice-label">'+icon("filter","control-icon")+'<span data-choice-label>'+safeText(current.label)+'</span></span>'+icon("chevron","choice-chevron")+'</summary><div class="choice-panel" id="'+safeText(id)+'-menu" role="menu" aria-label="'+safeText(label)+'">'+options.map(option=>'<button type="button" class="choice-option" role="menuitemradio" tabindex="'+(option.value===current.value?"0":"-1")+'" aria-checked="'+(option.value===current.value)+'" data-value="'+safeText(option.value)+'" data-label="'+safeText(option.label)+'"><span class="option-main">'+icon(typeIcon(option.value),"option-icon")+'<span class="option-name">'+safeText(option.label)+'</span></span>'+icon("check","check-icon")+'</button>').join("")+'</div>';
 return wireChoice(details,onChange);
}
export function syncChoice(details,value){setChoiceValue(details,value);}
export function initShell(active="library"){
 const theme=document.documentElement.dataset.theme||"vermilion";
 const current=palettes.find(p=>p.value===theme)||palettes[0];
 const header=document.querySelector("#site-header");
 header.className="site-header";
 const themeOptions=palettes.map(p=>'<button type="button" class="choice-option palette-option" role="menuitemradio" tabindex="'+(p.value===current.value?"0":"-1")+'" aria-checked="'+(p.value===current.value)+'" data-value="'+p.value+'" data-label="'+p.label+'"><span class="option-main"><span class="swatch" style="--swatch:'+p.color+'"></span><span class="option-name">'+p.label+'</span></span>'+icon("check","check-icon")+'</button>').join("");
 header.innerHTML='<a class="brand" href="'+homeURL().href+'"><span class="brand-mark">'+icon("layers")+'</span>Resource Atlas</a><nav class="primary-nav" aria-label="主导航"><a href="'+homeURL().href+'" '+(active==="library"?'aria-current="page"':'')+'>资料库</a><a href="./plan.html" '+(active==="plan"?'aria-current="page"':'')+'>计划核对</a></nav><div class="header-tools"><form class="global-search" role="search">'+icon("search")+'<input id="global-search" type="search" aria-label="搜索资料库" placeholder="搜索名称、摘要或标签"></form><details id="theme-picker" class="choice theme-choice" data-choice data-label="界面配色"><summary class="choice-trigger" aria-haspopup="menu" aria-controls="palette-menu" aria-label="界面配色：'+current.label+'" title="界面配色：'+current.label+'" style="--theme-color:'+current.color+'">'+icon("palette","theme-icon")+'<span class="sr-only" data-choice-label>'+current.label+'</span></summary><div class="choice-panel theme-panel"><p class="menu-heading">界面配色</p><div class="palette-grid" id="palette-menu" role="menu" aria-label="界面配色">'+themeOptions+'</div><p id="theme-note" class="theme-note">全站同步，并记住本次选择。</p></div></details></div>';
 wireChoice(document.querySelector("#theme-picker"),value=>{
  document.documentElement.dataset.theme=value;
  const saved=storageSet("atlas-open-index-theme",value);
  document.querySelector("#theme-note").textContent=saved?"已保存，所有页面同步使用。":"当前配色已应用。\n浏览器未允许保存，下次需重新选择。";
  document.dispatchEvent(new CustomEvent("atlas:theme",{detail:value}));
 });
 document.addEventListener("pointerdown",event=>document.querySelectorAll("details[data-choice][open]").forEach(details=>{if(!details.contains(event.target))closeChoice(details,false);}));
 const form=document.querySelector(".global-search");
 form.addEventListener("submit",event=>{event.preventDefault();const url=homeURL();url.searchParams.set("q",document.querySelector("#global-search").value.trim());url.searchParams.delete("page");location.href=url.href;});
 document.addEventListener("keydown",event=>{if(event.key==="/"&&!/INPUT|TEXTAREA|SELECT/.test(event.target.tagName)){event.preventDefault();document.querySelector("#global-search")?.focus();}});
 return {search:document.querySelector("#global-search")};
}
export async function copyText(text,status){try{await navigator.clipboard.writeText(text);if(status)status.textContent="已复制："+text;return true;}catch{if(status)status.textContent="复制未成功，可手动选取上方文字。";return false;}}
