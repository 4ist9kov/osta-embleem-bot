const tg=window.Telegram?.WebApp;
if(tg){tg.ready();tg.expand();}
const state={items:[],sellers:[],filter:"all",statusFilter:"active",query:"",sellerMode:false,sellerFilter:"",reminders:new Set()};
const $=id=>document.getElementById(id);
function initData(){return tg?.initData||"";}
async function api(path,options={}){
  const headers={...(options.headers||{}),"X-Telegram-Init-Data":initData()};
  if(options.body&&!headers["Content-Type"])headers["Content-Type"]="application/json";
  const res=await fetch(path,{...options,headers});
  const data=await res.json();
  if(!res.ok)throw new Error(data.error||"Ошибка сервера");
  return data;
}
function toast(msg){const e=$("toast");e.textContent=msg;e.classList.add("show");setTimeout(()=>e.classList.remove("show"),1800);}
function saleBadge(type){return type==="Без аукциона"?"💰 Без аукциона":type==="Аукцион"?"🔨 Аукцион":"❔ Не определено";}
function saleClass(type){return type==="Без аукциона"?"fixed":type==="Не удалось определить"?"unknown":"";}
function isEnded(item){
  return item.status==="Завершено" || (item.ends_at && Number(item.ends_at)<=Math.floor(Date.now()/1000));
}
function filteredItems(){
  let list=[...state.items],q=state.query.trim().toLowerCase();
  if(q)list=list.filter(x=>[x.title,x.seller,x.price].join(" ").toLowerCase().includes(q));
  if(state.sellerFilter)list=list.filter(x=>x.seller===state.sellerFilter);
  if(state.statusFilter==="active")list=list.filter(x=>!isEnded(x));
  if(state.statusFilter==="ended")list=list.filter(x=>isEnded(x));
  if(state.filter==="fixed")list=list.filter(x=>x.sale_type==="Без аукциона");
  if(state.filter==="auction")list=list.filter(x=>x.sale_type==="Аукцион");
  return list;
}
function remainingText(endsAt){
  if(!endsAt)return "";
  const seconds=Math.max(0,Number(endsAt)-Math.floor(Date.now()/1000));
  if(seconds<=0)return "⏳ Лот закончился";
  const days=Math.floor(seconds/86400);
  const hours=Math.floor((seconds%86400)/3600);
  const minutes=Math.floor((seconds%3600)/60);
  if(days>0)return "⏳ До конца: "+days+" д. "+hours+" ч.";
  if(hours>0)return "⏳ До конца: "+hours+" ч. "+minutes+" мин.";
  return "⏳ До конца: "+minutes+" мин.";
}
function syncCountdowns(){
  document.querySelectorAll("[data-ends-at]").forEach(el=>{
    el.textContent=remainingText(el.dataset.endsAt);
  });
}
function render(){
  const list=filteredItems();
  $("stats").textContent=list.length
    ? (list.length+" объявлений · "+new Date().toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"}))
    : "";
  $("empty").classList.toggle("hidden",list.length!==0);

  const grid=$("catalog");
  grid.innerHTML="";

  const groups=new Map();
  list.forEach(item=>{
    if(!groups.has(item.seller))groups.set(item.seller,[]);
    groups.get(item.seller).push(item);
  });

  groups.forEach((sellerItems,seller)=>{
    const heading=document.createElement("div");
    heading.className="seller-section-title";
    heading.innerHTML="<span>"+escapeHtml(seller)+"</span><small>"+sellerItems.length+" эмблем</small>";
    grid.appendChild(heading);

    const row=document.createElement("div");
    row.className="seller-section-grid";
    grid.appendChild(row);

    sellerItems.forEach(item=>{
    const card=document.createElement("article");
    card.className="card"+(ended?" ended-card":"");

    const image = item.image_proxy
      ? '<img loading="lazy" src="' + escapeHtml(item.image_proxy) + '" alt="' + escapeHtml(item.title) + '" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'grid\'">'
      : '<div class="placeholder">🇪🇪</div>';

    const ended=isEnded(item);
    const typeLabel = ended ? "⚫ Завершено" :
      item.sale_type==="Аукцион" ? "🔨 Аукцион" :
      item.sale_type==="Без аукциона" ? "💰 Без аукциона" :
      "❔ Не определено";

    const priceIcon = item.sale_type==="Аукцион" ? "🔨 " : "💰 ";

    card.innerHTML =
      '<div class="thumb">' +
        image +
        '<div class="badge ' + saleClass(item.sale_type) + '">' + typeLabel + '</div>' +
      '</div>' +
      '<div class="card-body">' +
        '<div class="card-title">' + escapeHtml(item.title) + '</div>' +
        '<div class="card-meta">' + escapeHtml(item.seller) + '</div>' +
        '<div class="price">' + priceIcon + escapeHtml(item.price) + '</div>' +
        (item.ends_at ? '<div class="card-countdown" data-ends-at="'+item.ends_at+'">'+remainingText(item.ends_at)+'</div>' : '') +
      '</div>';

    card.onclick=()=>openDetail(item);
      row.appendChild(card);
    });
  });
}

function renderSellers(){
  $("sellerPanel").classList.toggle("hidden",!state.sellerMode);
  if(!state.sellerMode)return;
  const list=$("sellerList");list.innerHTML="";
  state.sellers.forEach(s=>{
    const pill=document.createElement("div");pill.className="seller-pill";
    pill.innerHTML='<span>👤 '+escapeHtml(s)+'</span><button>×</button>';
    pill.querySelector("button").onclick=async()=>{try{await api("/api/sellers/remove",{method:"POST",body:JSON.stringify({seller:s})});await load();toast("Продавец удалён")}catch(e){toast(e.message)}};
    list.appendChild(pill);
  });
}
function openDetail(item){
  const d=$("detail"),c=$("detailContent");
  const image=item.image_proxy
    ? '<img class="detail-img" src="'+item.image_proxy+'" alt="' + escapeHtml(item.title) + '" onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'grid\'">'
    : '<div class="detail-placeholder">🇪🇪</div>';

  const reminderOn=state.reminders.has(String(item.id));
  const reminderButton=item.ends_at
    ? '<button id="reminderBtn" class="reminder-btn">'+
        (reminderOn?"🔕 Напоминание включено":"🔔 Напомнить за 30 минут")+
      '</button>'
    : '';

  c.innerHTML=image+
    '<div class="detail-title">'+escapeHtml(item.title)+'</div>'+
    '<div class="detail-price">'+(item.sale_type==="Аукцион"?"🔨 ":"💰 ")+escapeHtml(item.price)+'</div>'+
    (item.ends_at ? '<div class="detail-row"><span class="detail-label">Время</span><strong id="detailCountdown" data-ends-at="'+item.ends_at+'">'+remainingText(item.ends_at)+'</strong></div>' : '')+
    '<div class="detail-row"><span class="detail-label">Продавец</span><strong>'+escapeHtml(item.seller)+'</strong></div>'+
    '<div class="detail-row"><span class="detail-label">Тип</span><strong>'+saleBadge(item.sale_type)+'</strong></div>'+
    '<div class="detail-row"><span class="detail-label">Лот</span><strong>'+escapeHtml(item.id)+'</strong></div>'+
    reminderButton+
    '<a class="open-btn" href="'+item.url+'" target="_blank">🔗 Открыть на Osta.ee</a>';

  d.classList.remove("hidden");

  const rb=$("reminderBtn");
  if(rb){
    rb.onclick=async()=>{
      const enabled=!state.reminders.has(String(item.id));
      try{
        const data=await api("/api/reminder",{
          method:"POST",
          body:JSON.stringify({item_id:item.id,enabled})
        });
        state.reminders=new Set(data.reminders||[]);
        rb.textContent=enabled?"🔕 Напоминание включено":"🔔 Напомнить за 30 минут";
        toast(enabled?"Напоминание включено":"Напоминание отключено");
      }catch(e){toast(e.message)}
    };
  }

  if(tg?.BackButton){
    tg.BackButton.show();
    tg.BackButton.onClick(closeDetail);
  }
  tg?.HapticFeedback?.impactOccurred?.("light");
}
function closeDetail(){$("detail").classList.add("hidden");tg?.BackButton?.hide();}
async function load(){
  const data=await api("/api/catalog");
  state.items=data.items||[];
  state.sellers=data.sellers||[];
  state.reminders=new Set((data.reminders||[]).map(String));
  const select=$("sellerFilter");
  select.replaceChildren(new Option("Все продавцы",""));
  [...new Set([...state.sellers,...state.items.map(x=>x.seller).filter(Boolean)])].sort((a,b)=>a.localeCompare(b)).forEach(s=>select.add(new Option(s,s)));
  select.value=state.sellerFilter;
  state.sellerFilter=select.value;
  render();
  renderSellers();
  syncCountdowns();
}
function escapeHtml(v){return String(v??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#039;");}
$("sellerFilter").onchange=e=>{state.sellerFilter=e.target.value;render();};
$("searchInput").addEventListener("input",e=>{state.query=e.target.value;$("clearSearch").classList.toggle("hidden",!state.query);render();});
$("clearSearch").onclick=()=>{$("searchInput").value="";state.query="";$("clearSearch").classList.add("hidden");render();};
$("refreshBtn").onclick=async()=>{try{await load();toast("Обновлено")}catch(e){toast(e.message)}};
document.querySelectorAll(".status-chip").forEach(chip=>chip.onclick=()=>{
  document.querySelectorAll(".status-chip").forEach(x=>x.classList.remove("active"));
  chip.classList.add("active");
  state.statusFilter=chip.dataset.status;
  render();
});
document.querySelectorAll(".chip").forEach(chip=>chip.onclick=()=>{document.querySelectorAll(".chip").forEach(x=>x.classList.remove("active"));chip.classList.add("active");state.filter=chip.dataset.filter;if(state.filter==="seller"){state.sellerMode=true;state.filter="all";renderSellers()}else{state.sellerMode=false;renderSellers();render()}});
document.querySelectorAll(".nav-item").forEach(btn=>btn.onclick=()=>{document.querySelectorAll(".nav-item").forEach(x=>x.classList.remove("active"));btn.classList.add("active");const n=btn.dataset.nav;if(n==="catalog"){state.sellerMode=false;state.filter="all"}else if(n==="fixed"){state.sellerMode=false;state.filter="fixed"}else{state.sellerMode=true;state.filter="all"}renderSellers();render();window.scrollTo({top:0,behavior:"smooth"})});
$("detailBackdrop").onclick=closeDetail;$("closeDetail").onclick=closeDetail;
$("addSellerBtn").onclick=async()=>{const username=prompt("Username продавца Osta.ee:");if(!username)return;try{await api("/api/sellers/add",{method:"POST",body:JSON.stringify({seller:username})});await load();toast("Продавец добавлен")}catch(e){toast(e.message)}};
(async()=>{try{await load()}catch(e){$("catalog").innerHTML="";$("empty").classList.remove("hidden");$("empty").querySelector("h2").textContent="Не удалось загрузить каталог";$("empty").querySelector("p").textContent=e.message}})();

setInterval(syncCountdowns,30000);
