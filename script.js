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
const metricSources=document.querySelector("#metric-sources");
const exportButton=document.querySelector("#export-btn");
const resetButton=document.querySelector("#reset-btn");
const searchButton=document.querySelector("#search-btn");
const progressRing=document.querySelector("#progress-ring");
const progressPercent=document.querySelector("#progress-percent");
const progressBar=document.querySelector("#progress-bar");
const progressDetail=document.querySelector("#progress-detail");
const progressCount=document.querySelector("#progress-count");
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
function setProgress(completed,total,percent,message){
  const safe=Math.max(0,Math.min(100,Number(percent)||0));
  progressRing.style.setProperty("--progress",safe+"%");
  progressPercent.textContent=faNumber(safe)+"٪";
  progressBar.style.width=safe+"%";
  progressCount.textContent=faNumber(completed)+" / "+faNumber(total)+" منبع";
  progressDetail.textContent=message||"در انتظار پاسخ منابع…";
}
function renderProviders(providers){
  providerStatus.replaceChildren();
  (providers||[]).forEach(provider=>{
    const chip=document.createElement("span");
    chip.className="provider-chip "+(provider.status==="ok"?"provider-ok":"provider-fail");
    chip.textContent=provider.provider+" · "+(provider.status==="ok"?"پاسخ داد":"ناموفق")+(provider.status==="ok"?" · "+faNumber(provider.items):"");
    chip.title=provider.reason||"";
    providerStatus.append(chip);
  });
  metricSources.textContent=faNumber((providers||[]).filter(p=>p.status==="ok").length);
}
function renderResults(data){
  resultsList.replaceChildren();
  renderProviders(data.providers||[]);
  const rows=data.results||[];
  if(!rows.length){
    const empty=document.createElement("div");empty.className="empty-state";
    const h=document.createElement("h3");h.textContent="تا این لحظه نتیجه‌ای پیدا نشد";
    const p=document.createElement("p");p.textContent="منابع بیشتری هنوز ممکن است پاسخ دهند؛ نبود نتیجه به معنی نبود حساب نیست.";
    empty.append(h,p);resultsList.append(empty);return;
  }
  rows.forEach((item,index)=>{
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
function parseSSEBlock(block){
  let eventName="message",dataText="";
  for(const line of block.split(/\r?\n/)){
    if(line.startsWith("event:"))eventName=line.slice(6).trim();
    if(line.startsWith("data:"))dataText+=line.slice(5).trim();
  }
  if(!dataText)return null;
  return {eventName,data:JSON.parse(dataText)};
}
form.addEventListener("submit",async event=>{
  event.preventDefault();
  let username;
  try{username=normalizeInput(input.value)}catch(error){window.alert(error.message);return}
  searchButton.disabled=true;searchButton.querySelector("span").textContent="در حال جست‌وجو…";
  report.classList.remove("hidden");resultState.textContent="SEARCHING";resultsList.replaceChildren();providerStatus.replaceChildren();
  subject.textContent="@"+username;resultCount.textContent="0";metricResults.textContent="0";metricSources.textContent="0";
  setProgress(0,12,0,"در حال اتصال به ۱۲ موتور و منبع عمومی…");
  const loading=document.createElement("div");loading.className="empty-state";loading.textContent="در حال اجرای جست‌وجوی چندمنبعی؛ نتایج به‌تدریج نمایش داده می‌شوند…";resultsList.append(loading);
  report.scrollIntoView({behavior:"smooth",block:"start"});
  let partial={username,providers:[],results:[],searched_at:null};
  try{
    const response=await fetch("/api/search/progress",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({username,max_items:25})});
    if(!response.ok){let errorData={};try{errorData=await response.json()}catch{}throw new Error(errorData.detail||"اتصال به موتور جست‌وجو ناموفق بود.")}
    if(!response.body)throw new Error("مرورگر از دریافت زنده نتایج پشتیبانی نمی‌کند.");
    const reader=response.body.getReader(),decoder=new TextDecoder();
    let buffer="",completeData=null;
    while(true){
      const {value,done}=await reader.read();
      if(done)break;
      buffer+=decoder.decode(value,{stream:true});
      let boundary;
      while((boundary=buffer.indexOf("\n\n"))>=0){
        const block=buffer.slice(0,boundary);buffer=buffer.slice(boundary+2);
        const parsed=parseSSEBlock(block);if(!parsed)continue;
        const {eventName,data}=parsed;
        if(eventName==="progress"){
          partial={...partial,...data};
          setProgress(data.completed,data.total,data.percent,data.message);
          renderResults(partial);resultCount.textContent=faNumber(partial.results.length);metricResults.textContent=faNumber(partial.results.length);
        }else if(eventName==="complete"){completeData=data;}
        else if(eventName==="error"){throw new Error(data.message||"جست‌وجو با خطا متوقف شد.")}
      }
    }
    if(!completeData)throw new Error("جریان نتایج پیش از دریافت پیام پایان قطع شد.");
    activeReport={product:"AMORYG OSINT",version:"0.8.0",...completeData};
    subject.textContent="@"+completeData.username;resultCount.textContent=faNumber(completeData.items_found);
    metricResults.textContent=faNumber(completeData.items_found);
    createdAt.textContent=new Date(completeData.searched_at).toLocaleString("fa-IR");
    resultState.textContent="SEARCH COMPLETE";
    setProgress(completeData.providers.length,completeData.providers.length,100,"جست‌وجو تمام شد؛ "+faNumber(completeData.items_found)+" نتیجه برای بازبینی جمع‌آوری شد.");
    renderResults(completeData);
  }catch(error){
    activeReport=null;resultState.textContent="SEARCH ERROR";
    const p=document.createElement("p");p.textContent=error.message;
    const box=document.createElement("div");box.className="empty-state";const h=document.createElement("h3");h.textContent="جست‌وجو کامل نشد";box.append(h,p);resultsList.replaceChildren(box);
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
