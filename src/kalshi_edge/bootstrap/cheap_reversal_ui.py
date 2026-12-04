"""BTC-only predictor selection. The reversal panel is read-only."""
STYLE = """
.predictor-picker-group{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.predictor-picker-group .market-picker{min-width:0;flex:0 0 auto}
.predictor-picker-group .market-picker summary{gap:8px;padding:7px 10px}
.predictor-picker-group .market-picker-symbol{width:24px;height:24px;font-size:14px}
.predictor-picker .market-picker-copy{min-width:78px}
.predictor-picker .market-picker-current{white-space:nowrap}
.predictor-picker .market-picker-menu{min-width:178px}
.cheap-reversal-panel{display:none}
body[data-page="trade"][data-predictor="reversal"] .cheap-reversal-panel{display:block;margin-top:12px}
body[data-page="trade"][data-predictor="reversal"] .forecast :is(#direction,#direction-caption,.confidence-row,.progress,#confidence-note,#record-details){display:none!important}
.cr-heading{font-size:12px;font-weight:800;letter-spacing:1.2px;color:#b9ceda}
.cr-state{font-size:clamp(22px,5cqw,44px);font-weight:800;color:#eff2f7;margin:8px 0}
.cr-state.up{color:#18dfa0}.cr-state.down{color:#ff647e}
.cr-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0}
.cr-grid>div{padding:10px;border:1px solid #ffffff28;border-radius:3px;min-width:0;background:#10182280}
.cr-grid span{display:block;font-size:10px;color:#a9bdca}
.cr-grid strong{display:block;font-size:clamp(15px,3cqw,25px);margin-top:5px;color:#eff2f7}
.cr-note{font-size:11px;line-height:1.45;color:#bacbd8;margin:8px 0}
@media(max-width:1300px){body[data-page] .site-header:has(.predictor-picker-group){grid-template-columns:minmax(0,1fr) auto;row-gap:10px}
body[data-page] .site-header:has(.predictor-picker-group) .site-nav{grid-column:1/-1;grid-row:2;justify-self:center}
body[data-page] .site-header:has(.predictor-picker-group) .header-right{grid-column:2;grid-row:1}}
@media(max-width:700px){.predictor-picker-group{gap:5px}.predictor-picker-group .market-picker summary{padding:5px 7px}.predictor-picker-group .market-picker-symbol{display:none}}
"""
SELECTOR = """
<details class="market-picker predictor-picker" id="predictor-picker">
 <summary aria-label="Predictor selector"><span class="market-picker-symbol" aria-hidden="true">P</span>
 <span class="market-picker-copy"><span class="market-picker-label">PREDICTOR</span><span class="market-picker-current" id="predictor-current">Standard</span></span><span class="market-picker-chevron" aria-hidden="true">⌄</span></summary>
 <div class="market-picker-menu" role="group" aria-label="Available predictors">
 <a href="/trade?predictor=standard" data-predictor-choice="standard" aria-current="true">Standard</a>
 <a href="/trade?predictor=reversal" data-predictor-choice="reversal">Reversal</a>
 </div>
</details>
"""
PANEL = """
<section class="cheap-reversal-panel" id="cheap-reversal-panel" aria-label="Cheap contract reversal research">
 <div class="cr-heading">LOW-PRICE SETTLEMENT · RESEARCH MODE</div>
 <div class="cr-state" id="cr-state" role="status" aria-live="polite">WAITING</div>
 <div class="cr-grid">
  <div><span>Cheap-side quoted ask</span><strong id="cr-price">—</strong></div>
  <div><span>Gross payout multiple</span><strong id="cr-multiple">—</strong></div>
  <div><span>Standard-model side probability</span><strong id="cr-prob">—</strong></div>
  <div><span>Gross model edge (before costs)</span><strong id="cr-edge">—</strong></div>
  <div><span>Development settlement estimate</span><strong id="cr-fitted">NOT TRAINED</strong></div>
  <div><span>Quoted depth (not fill)</span><strong id="cr-depth">—</strong></div>
 </div>
 <p class="cr-note" id="cr-note">Waiting for healthy live evidence. Scans both sides from 1–20¢.</p>
 <p class="cr-note">Research only. Fitted estimates are not validated for trading. No automatic reversal orders. Existing Standard AutoTrade is independent of this selector; manage it with the existing Auto controls.</p>
</section>
"""
SCRIPT = """
<script>
(function(){
 const picker=document.getElementById("predictor-picker");
 if(!picker)return;
 const trade=document.body.dataset.page==="trade";
 let mode="standard";
 if(trade){
   const requested=new URLSearchParams(location.search).get("predictor");
   try {
     if(requested==="standard"||requested==="reversal")sessionStorage.setItem("ke-btc-predictor",requested);
     mode=requested==="standard"||requested==="reversal"?requested:sessionStorage.getItem("ke-btc-predictor");
   } catch(_){mode=requested;}
   if(mode!=="reversal")mode="standard";
 }
 document.body.dataset.predictor=mode;
 document.getElementById("predictor-current").textContent=mode==="reversal"?"Reversal":"Standard";
 for(const link of picker.querySelectorAll("[data-predictor-choice]")){
   if(link.dataset.predictorChoice===mode)link.setAttribute("aria-current","true");
   else link.removeAttribute("aria-current");
 }
})();
</script>
"""
RENDER = """
function renderCheapReversal(data){
 const state=document.getElementById("cr-state");
 if(!state)return;
 const r=data?.status==="LIVE"?data.cheap_reversal:null;
 const candidate=r?.status==="CANDIDATE"&&["UP","DOWN"].includes(r.side)&&Number.isFinite(r.quoted_ask)&&r.quoted_ask>0;
 const num=v=>Number.isFinite(v);
 const p=v=>num(v)?(v*100).toFixed(1)+"%":"—";
 const cents=v=>num(v)?(v*100).toFixed(1)+"¢":"—";
 state.textContent=candidate?r.side+" · LOW PRICE":r?.status==="NO_QUOTE"?"NO QUOTE":r?.status==="NO_CHEAP_SIDE"?"NO LOW-PRICE SIDE":"WAITING";
 state.className="cr-state"+(candidate?" "+r.side.toLowerCase():"");
 text("cr-price",candidate?cents(r.quoted_ask):"—");
 text("cr-multiple",candidate?(1/r.quoted_ask).toFixed(1)+"×":"—");
 text("cr-prob",candidate?p(r.standard_probability):"—");
 text("cr-edge",candidate&&num(r.gross_edge)?(r.gross_edge>0?"+":"")+cents(r.gross_edge):"—");
 text("cr-depth",candidate&&num(r.quote_depth)?String(r.quote_depth):"—");
 text("cr-fitted",candidate&&r.model_status==="DEVELOPMENT_ONLY"&&num(r.reversal_probability)?p(r.reversal_probability):"NOT AVAILABLE");
 let note=candidate?"Standard and development estimates are separate. Fees and fills are not modeled.":r?.status==="NO_CHEAP_SIDE"?"Neither side is quoted at 1–20¢.":r?.status==="NO_QUOTE"?"No usable two-sided book.":"Waiting for fresh healthy data.";
 if(num(r?.standard_p_yes))note+=" Standard UP "+p(r.standard_p_yes)+" / DOWN "+p(1-r.standard_p_yes)+".";
 if(candidate&&(!num(r.quote_depth)||r.quote_depth<=0))note+=" Liquidity unavailable.";
 text("cr-note",note);
}
"""
