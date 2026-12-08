const form=document.querySelector("#case-form");
const input=document.querySelector("#username");
const report=document.querySelector("#report");
const subject=document.querySelector("#subject");
const resultCount=document.querySelector("#result-count");
const createdAt=document.querySelector("#created-at");
const resultState=document.querySelector("#result-state");
const resultsList=document.querySelector("#results-list");
const providerStatus=document.querySelector("#provider-status");
const metricResults=document.querySelector("#metric-results");
const exportButton=document.querySelector("#export-btn");
const resetButton=document.querySelector("#reset-btn");
const searchButton=document.querySelector("#search-btn");
let activeReport=null;

function normalizeInput(value){
  const raw=value.trim();
  if(!raw) throw new Error("شناسه یا لینک را وارد کن.");
  let username=raw;
  if(/^https:\/\//i.test(raw)){
    let url;
    try{url=new URL(raw)}catch{throw new Error("لینک واردشده معتبر نیست.")}
    if(!/(^|\.)instagram\.com$/i.test(url.hostname)) throw new Error("فقط لینک instagram.com پذیرفته می‌شود.");
    username=url.pathname.split("/").filter(Boolean)[0]||"";
  }
  username=username.replace(/^@/,"").replace(/\/$/,"");
  if(!/^[a-zA-Z0-9._]{1,30}$/.test(username)) throw new Error("فرمت شناسه معتبر نیست.");
  return username;
}
function faNumber(value){return new Intl.NumberFormat("fa-IR").format(value)}
function renderResults(data){
  resultsList.replaceChildren();
  providerStatus.replaceChildren();
  (data.providers||[]).forEach(provider=>{
    const chip=document.createElement("span");
    chip.className="provider-chip "+(provider.status==="ok"?"provider-ok":"provider-fail");
    chip.textContent=provider.provider+" · "+(provider.status==="ok"?"فعال":"در دسترس نیست")+(provider.status==="ok"?" · "+faNumber(provider.items):"");
    providerStatus.append(chip);
  });
  if(!data.results.length){
    const empty=document.createElement("div");empty.className="empty-state";
    const h=document.createElement("h3");h.textContent="نتیجه‌ای در این جست‌وجو پیدا نشد";
    const p=document.createElement("p");p.textContent="این به معنی نبودن اطلاعات در کل وب نیست؛ فقط در محدوده نمایه GDELT نتیجه‌ای برنگشت.";
    empty.append(h,p);resultsList.append(empty);return;
  }
  data.results.forEach((item,index)=>{
    const card=document.createElement("article");card.className="result-card";
    const top=document.createElement("div");top.className="result-top";
    const number=document.createElement("span");number.className="result-number";number.textContent=faNumber(index+1);
    const domain=document.createElement("span");domain.className="result-domain";domain.textContent=item.domain||"منبع عمومی";
    top.append(number,domain);
    const title=document.createElement("h3");title.textContent=item.title;
    const meta=document.createElement("p");meta.className="result-meta";meta.textContent=(item.provider||"منبع عمومی")+(item.indexed_at?(" · زمان نمایه‌شدن: "+item.indexed_at):"");
    const snippet=document.createElement("p");snippet.className="result-snippet";snippet.textContent=item.snippet||"این نتیجه فقط یک تطبیق در منبع عمومی است و نیاز به بررسی انسانی دارد.";
    const link=document.createElement("a");link.href=item.url;link.target="_blank";link.rel="noopener noreferrer";link.textContent="بازکردن منبع ↗";
    card.append(top,title,meta,snippet,link);resultsList.append(card);
  });
}
form.addEventListener("submit",async event=>{
  event.preventDefault();
  let username;
  try{username=normalizeInput(input.value)}catch(error){window.alert(error.message);return}
  searchButton.disabled=true;searchButton.querySelector("span").textContent="در حال جست‌وجو…";
  report.classList.remove("hidden");resultState.textContent="SEARCHING";resultsList.replaceChildren();providerStatus.replaceChildren();
  const loading=document.createElement("div");loading.className="empty-state";loading.textContent="در حال جست‌وجو برای لینک‌های پروفایل اینستاگرامِ نمایه‌شده و سایر منابع عمومی…";resultsList.append(loading);
  report.scrollIntoView({behavior:"smooth",block:"start"});
  try{
    const response=await fetch("/api/search/public",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({username,max_items:25})});
    const data=await response.json();
    if(!response.ok) throw new Error(data.detail||"جست‌وجو ناموفق بود.");
    activeReport={product:"AMORYG OSINT",version:"0.6.0",...data};
    subject.textContent="@"+data.username;resultCount.textContent=faNumber(data.items_found);
    metricResults.textContent=faNumber(data.items_found);
    createdAt.textContent=new Date(data.searched_at).toLocaleString("fa-IR");
    resultState.textContent="SEARCH COMPLETE";renderResults(data);
  }catch(error){
    activeReport=null;resultState.textContent="SEARCH ERROR";
    resultsList.replaceChildren();const box=document.createElement("div");box.className="empty-state";
    const h=document.createElement("h3");h.textContent="جست‌وجو کامل نشد";
    const p=document.createElement("p");p.textContent=error.message;
    box.append(h,p);resultsList.append(box);
  }finally{
    searchButton.disabled=false;searchButton.querySelector("span").textContent="شروع جست‌وجو";
  }
});
exportButton.addEventListener("click",()=>{
  if(!activeReport)return;
  const blob=new Blob([JSON.stringify(activeReport,null,2)],{type:"application/json;charset=utf-8"});
  const url=URL.createObjectURL(blob);const a=document.createElement("a");
  a.href=url;a.download="amoryg-osint-"+activeReport.username+".json";a.click();URL.revokeObjectURL(url);
});
resetButton.addEventListener("click",()=>{
  activeReport=null;report.classList.add("hidden");resultsList.replaceChildren();providerStatus.replaceChildren();input.focus();
});