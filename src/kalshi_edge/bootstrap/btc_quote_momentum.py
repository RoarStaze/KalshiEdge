"""Display-only contract price momentum using the existing live quote events."""
import re

CARD = """<div class="scalp-flip-row btc-momentum-card">
    <div class="scalp-monitor-row">
     <span class="scalp-monitor-title">CONTRACT PRICE MOMENTUM</span>
     <span class="scalp-flip-status" id="btc-momentum" role="status" aria-live="polite">MONITORING</span>
    </div>
    <div class="scalp-monitor-note" id="btc-momentum-detail" style="margin-bottom:0">Waiting for live UP/DOWN quotes…</div>
   </div>
   <div hidden style="display:none!important"><span id="scalp-flip-alert"></span><span id="scalp-flip-detail"></span></div>"""

STYLE = """
.forecast .btc-momentum-card #btc-momentum{font-variant-numeric:tabular-nums}
.forecast .btc-momentum-card #btc-momentum.up{color:#18dfa0!important}
.forecast .btc-momentum-card #btc-momentum.down{color:#ff647e!important}
.forecast .btc-momentum-card #btc-momentum.caution{color:#ffd277!important}
"""

MOMENTUM_LOGIC = r"""function assessMomentum(samples,now){
 const last=samples[samples.length-1];
 if(!last||now-last.t>3000||now<last.t)return {status:"UNAVAILABLE"};
 const rows=samples.filter(s=>s.t>=last.t-10000&&s.t<=last.t);
 if(rows.length<3||last.t-rows[0].t<5000)return {status:"COLLECTING"};
 const qualifying=[];
 for(const side of ["up","down"]){
  if(last[side]<5100)continue;
  const delta=last[side]-rows[0][side];
  let rises=0;
  for(let i=1;i<rows.length;i++)if(rows[i][side]>rows[i-1][side])rises++;
  const recent=rows.find(s=>s.t>=last.t-5000);
  if(delta>=100&&rises>=2&&recent&&last[side]>recent[side]&&last[side]>=rows[rows.length-2][side])
   qualifying.push({side,price:last[side],delta,seconds:(last.t-rows[0].t)/1000});
 }
 return qualifying.length===1?{status:"RISING",...qualifying[0]}:{status:qualifying.length>1?"AMBIGUOUS":"MONITORING"};
}"""

SCRIPT = r"""<script>
(function(){
"use strict";
""" + MOMENTUM_LOGIC + r"""
const value=document.getElementById("btc-momentum"), detail=document.getElementById("btc-momentum-detail");
if(!value||!detail||document.body.dataset.page!=="trade")return;
// Kalshi uses one server-side diagnostic for BOTH cards. No account/REST polling
// and no settlement direction fallback. Polymarket retains its separate baseline.
if(document.body.dataset.market!=="polymarket"){
 const risk=document.getElementById("scalp-reversal-risk"),riskDetail=document.getElementById("scalp-reversal-detail");
 let joint=null;
 const set=(node,v)=>{if(node&&node.textContent!==v)node.textContent=v;};
 const cents=v=>Number.isFinite(v)?(v*100).toLocaleString("en-US",{maximumFractionDigits:2})+"¢":"—";
 function drawJoint(){
  const r=joint, age=r&&Number.isFinite(r.observed_ts_ns)?Date.now()-r.observed_ts_ns/1e6:Infinity;
  const valid=r&&age>=-100&&age<=3000&&["LOW","MEDIUM","HIGH","UNAVAILABLE"].includes(r.risk)&&["CONFIRMED","CAUTION","CONFLICT","FADING","MONITORING","UNAVAILABLE"].includes(r.momentum);
  const level=valid?r.risk:"UNAVAILABLE", state=valid?r.momentum:"UNAVAILABLE";
  const side=valid&&["UP","DOWN"].includes(r.direction)?r.direction:null;
  if(risk){risk.className="scalp-risk-value "+(level==="UNAVAILABLE"?"":level.toLowerCase());set(risk,level);}
  value.className="scalp-flip-status";
  if(state==="CONFIRMED"&&side)value.classList.add(side.toLowerCase());
  else if(["CONFLICT","CAUTION","FADING"].includes(state))value.classList.add("caution");
  set(value,side&&state!=="MONITORING"&&state!=="UNAVAILABLE"?side+" · "+state:state);
  if(!valid||state==="UNAVAILABLE"){
   set(riskDetail,r?.reason||"Waiting for fresh, contiguous market evidence.");
   set(detail,"Waiting for shared market evidence.");
   return;
  }
  const support=Array.isArray(r.support)?r.support.join(", "):"", opposition=Array.isArray(r.opposition)?r.opposition.join(", "):"";
  set(riskDetail,(side?side+" contract · ":"")+(r.reason||"Monitoring")+" · "+(opposition?"Opposing: "+opposition:support?"Supporting: "+support:"No strong confirmation")+" · heuristic");
  set(detail,side?cents(r.price)+" · 5s "+(r.delta_5s>0?"+":"")+cents(r.delta_5s)+" · 15s "+(r.delta_15s>0?"+":"")+cents(r.delta_15s)+" mid · "+(Number.isFinite(r.pullback_dollars)&&r.pullback_dollars>=.015?"Pullback "+cents(r.pullback_dollars):level==="LOW"?"Aligned":level==="HIGH"?"Reversal warning":"Unconfirmed"):(r.reason||"Monitoring"));
 }
 document.addEventListener("kalshiedge:joint-momentum",e=>{joint=e.detail;drawJoint();});
 setInterval(drawJoint,250);drawJoint();
 return;
}
let samples=[],ticker=null;
const price=v=>v!==null&&v!==undefined&&v!==""&&Number.isFinite(Number(v))&&Number(v)>0&&Number(v)<1?Math.round(Number(v)*10000):null;
const cents=v=>(v/100).toLocaleString("en-US",{maximumFractionDigits:2})+"¢";
function draw(){
 const r=assessMomentum(samples,Date.now());
 value.className="scalp-flip-status";
 if(r.status==="RISING"){
  value.textContent=r.side.toUpperCase()+" · RISING";
  value.classList.add(r.side);
  detail.textContent=cents(r.price)+" · +"+cents(r.delta)+" over "+r.seconds.toFixed(1)+"s · contract ask price";
 }else{
  value.textContent=r.status==="UNAVAILABLE"?"UNAVAILABLE":r.status==="COLLECTING"?"COLLECTING":"MONITORING";
  detail.textContent=r.status==="UNAVAILABLE"?"Waiting for fresh two-sided quotes.":r.status==="COLLECTING"?"Collecting recent contract prices.":r.status==="AMBIGUOUS"?"Both asks rising; no clear side.":"No side at 51¢ or higher with confirmed rising price.";
 }
}
document.addEventListener("kalshiedge:contract-quotes",e=>{
 const d=e.detail, now=Date.now();
 const up=price(d?.up),down=price(d?.down),t=d?.observed_at_ms;
 if(!d||typeof d.ticker!=="string"||!d.ticker||up===null||down===null||!Number.isFinite(t)||t>now||now-t>3000){
  samples=[];ticker=null;draw();return;
 }
 const last=samples[samples.length-1];
 if(ticker!==d.ticker||(last&&t-last.t>4000)){samples=[];ticker=d.ticker;}
 const previous=samples[samples.length-1];
 if(previous&&t<=previous.t){draw();return;}
 samples.push({t,up,down});
 samples=samples.filter(s=>s.t>=t-10000).slice(-100);
 draw();
});
setInterval(draw,250);draw();
})();
</script>"""


def integrate_quote_momentum(page):
    pattern=r'<div class="scalp-flip-row">\s*<div class="scalp-monitor-row">[\s\S]*?</div>\s*<div class="scalp-monitor-note" id="scalp-flip-detail"[^>]*>[\s\S]*?</div>\s*</div>'
    page,n=re.subn(pattern,lambda _:CARD,page,count=1)
    if n!=1:
        raise ValueError("BTC flip card layout changed")
    page=re.sub(r'<div class="scalp-monitor-disclaimer">Early flip warnings[^<]*</div>',"",page,count=1)
    return page.replace("</style>",STYLE+"</style>",1).replace("</body>",SCRIPT+"</body>",1)
