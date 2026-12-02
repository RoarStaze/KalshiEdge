"""Original offline arctic visual system for the unified dashboard.

Decorative SVG and CSS only. No fetches, timers, canvas rendering, order
handlers or credentials. The same theme wraps every HTML route at startup.
"""
from __future__ import annotations

import re
from .site_motion import MOTION_SCRIPT

ARCTIC_STYLE = r"""
html{color-scheme:dark;scrollbar-color:#667785 #15212b}
html body{
 --bg:#0c1720;--panel:#172630;--panel2:#202f3a;--line:#536573;
 --text:#f2f6f8;--fg:#f2f6f8;--muted:#b3c2cc;--cyan:#b9e6f8;
 --accent:#b9e6f8;--edge:#637985;--border:#637985;
 --mint:#8be9c4;--pink:#ff9aa9;--amber:#f4cf91;--radius:4px;
 margin:0;min-height:100vh;position:relative;isolation:isolate;
 background:#111e29!important;color:var(--text);
 font-family:"Segoe UI",system-ui,sans-serif;
}
html body::before,html body::after{
 content:none!important;background:none!important;animation:none!important;
 filter:none!important;transform:none!important;will-change:auto!important
}
.ke-arctic-world{
 position:fixed;inset:0;z-index:-1;pointer-events:none;overflow:hidden;
 background:radial-gradient(ellipse at 49% 12%,#d8e7ee 0%,#8c9fac 29%,#3b505e 66%,#172733 100%);
}
.ke-arctic-world svg{display:block;width:100%;height:100%;position:absolute;inset:0;
 transform-origin:50% 60%;animation:ke-ice-drift 38s ease-in-out infinite alternate}
.ke-arctic-world::after{
 content:"";position:absolute;inset:0;pointer-events:none;
 background:linear-gradient(180deg,#101e2a46 0%,#101c2b56 33%,#101d28a1 100%),
 radial-gradient(ellipse at 50% 48%,transparent 5%,#0b19275c 100%);
}
@keyframes ke-ice-drift{from{transform:scale(1.01)}to{transform:scale(1.065) translateX(-.4%)}}
html body :is(.shell,main){position:relative;z-index:1}
html body :is(.site-header,header){border-bottom:1px solid #b7cbd65c}
html body :is(.name,.market,.tag,.eyebrow,.panel-label,.wx-kicker,.gp-kicker,.kpi-label,.datum-label,th,.caption,.site-nav-link){
 font-family:"Cascadia Mono","Consolas","Courier New",monospace;
 letter-spacing:.07em
}
html body :is(h1,h2,h3,.direction,.big,.metric,.kpi-num,.confidence-value){
 font-weight:550;letter-spacing:-.035em
}
html body :is(.tag,.eyebrow,.panel-label,.wx-kicker,.gp-kicker){
 color:#d3e8f2!important;text-shadow:0 1px 4px #101a22
}
html body :is(.subtitle,.tag,.header-right,.datum-label,.kpi-label,.caption,.sub,small){
 color:#c0d0d9
}
html body :is(.mark,.market-picker-symbol){
 background:linear-gradient(135deg,#ecf8ff,#8ba6bb 55%,#577589)!important;
 border:1px solid #e8f7ffad!important;border-radius:3px!important;
 color:#122630!important;box-shadow:inset 0 1px #fff9,0 4px 18px #182e454a!important
}
html body[data-page] :is(.site-nav,.forecast,.context>.manual-trade,.training-card,.history-view .card,.api-card).ke-neon-target,
html body[data-page] :is(.site-nav,.forecast,.context>.manual-trade,.training-card,.history-view .card,.api-card),
html body :is(.card,.wx-panel,.gp-panel,.site-nav,.market-picker summary,.market-picker-menu){
 animation:none!important;
 border:1px solid #a9c0cf91!important;border-radius:4px!important;
 background:linear-gradient(143deg,#263a48ed 0%,#14232fed 45%,#0e1b25f2 100%)!important;
 box-shadow:inset 0 1px 0 #d7efff28,inset 1px 0 0 #abc5d21e,0 12px 36px #07131e66!important;
 backdrop-filter:none!important;-webkit-backdrop-filter:none!important
}
html body :is(.site-nav,.market-picker summary){
 background:linear-gradient(140deg,#283d4bf5,#172730f5)!important
}
html body :is(.site-nav-link,nav a){border-radius:2px!important;color:#d0e0e9;font-weight:550}
html body :is(.site-nav-link.is-active,nav a.active,nav a.current,nav a[aria-current="page"]){
 background:#c7deeb!important;color:#152630!important;
 box-shadow:inset 0 0 0 1px #e8f5ff!important;border-color:#d8edf8!important
}
html body :is(.site-nav-link,nav a):hover{background:#405867;color:#fff;transform:none}
html body :is(.market-picker-menu a):hover{background:#334b5b!important;color:#fff!important}
html body :is(.datum,.wx-stat,.gp-stat,.gp-feature,.wx-station,.training-step,.training-count,.rule,.forecast .hero-price-surface,.mt-inputbox,.training-forward){
 background:linear-gradient(145deg,#263744a8,#13222cc7)!important;
 border-color:#859ba959!important;border-radius:3px!important;box-shadow:none!important
}
html body :is(input:not([type="checkbox"]):not([type="radio"]),select,textarea,.filter){
 background:#14232f!important;border:1px solid #6d8595!important;
 color:#f2f6f8!important;border-radius:3px!important
}
html body :is(button,input,select,textarea){font-family:inherit}
html body button{border-radius:3px!important;box-shadow:none!important}
html body :is(button.secondary,button:not([class]),.train-button,.training-launch .train-button):not(:disabled){
 background:linear-gradient(145deg,#d3e6ef,#91adbe)!important;
 color:#152630!important;border:1px solid #d8ecf7!important
}
html body :is(button.secondary,.train-pause-button){
 background:#253b49!important;color:#e2eff5!important;border-color:#7e96a6!important
}
html body :is(.market-picker summary,.market-picker-menu a,.header-right .chip){
 color:#d5e7f1!important
}
html body :is(.time-value,.datum-number,.confidence-value,.kpi-num,.metric,.big,.wx-stat strong,.gp-stat strong){
 font-variant-numeric:tabular-nums;font-family:"Cascadia Mono","Consolas",monospace
}
html body :is(.site-nav-link,nav a){text-transform:uppercase;font-size:11px}
html body :is(.wx-panel,.gp-panel,.card) h2{font-size:13px;text-transform:uppercase}
html body :is(.site-header,.wx-heading,.gp-heading){text-shadow:0 1px 5px #14232f80}
html body :is(.mark,.market-picker-symbol){text-shadow:none}

html body button:not(:disabled):hover{filter:brightness(1.12)}
html body button:disabled{cursor:not-allowed}
html body :is(button,a,input,select,textarea,summary):focus-visible{
 outline:2px solid #c9f0ff!important;outline-offset:3px
}
html body :is(.chip,.badge,.wx-badge,.gp-badge,.training-pill,.pill){border-radius:3px!important}
html body th{background:#253744!important;color:#e0ebf1!important}
html body td{border-color:#8096a43d;color:#e1ebf2}
html body tr:hover td{background:#304351}
html body :is(.progress,.training-bar,.wx-bucket-track){background:#485c69;border-radius:2px}
html body :is(.progress>div,.training-bar>div,.wx-bucket-fill){
 background:linear-gradient(90deg,#6d9ab7,#d5f0ff);border-radius:2px
}
html body :is(.wx-panel,.gp-panel,.card) h2{
 color:#e3eff6;font-family:"Cascadia Mono","Consolas",monospace;
 font-weight:600;letter-spacing:.025em
}
html body :is(.status-indicator,.status-indicator.on){box-shadow:none}
html body[data-market="weather"]{--mint:#8be9c4}
html body[data-market="gold"]{--mint:#8be9c4}
@media(max-width:700px){.ke-arctic-world svg{animation:none;transform:none}}
@media(prefers-reduced-motion:reduce){
 .ke-arctic-world svg{animation:none!important;transform:none!important}
 html body :is(.card,.wx-panel,.gp-panel,.site-nav,.ke-neon-target){animation:none!important}
}
"""

# Layered mountain silhouettes, triangulated ice facets, a perspective survey
# grid, and drifting atmosphere. All paths are original and self-contained.
ARCTIC_WORLD = r"""
<div class="ke-arctic-world" aria-hidden="true">
<svg viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" focusable="false" xmlns="http://www.w3.org/2000/svg">
<defs>
 <linearGradient id="ke-ice-sky" x2="0" y2="1"><stop stop-color="#dce7ed"/><stop offset=".58" stop-color="#96aebb"/><stop offset="1" stop-color="#4d6577"/></linearGradient>
 <linearGradient id="ke-ice-ground" x2="0" y2="1"><stop stop-color="#aabec9"/><stop offset="1" stop-color="#354c5e"/></linearGradient>
 <linearGradient id="ke-ice-facet" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#f0f8fb" stop-opacity=".9"/><stop offset=".5" stop-color="#a9d1e0" stop-opacity=".65"/><stop offset="1" stop-color="#38586f" stop-opacity=".8"/></linearGradient>
 <radialGradient id="ke-ice-haze"><stop stop-color="#f0f8ff" stop-opacity=".74"/><stop offset="1" stop-color="#d7e8f5" stop-opacity="0"/></radialGradient>
</defs>
<rect width="1600" height="900" fill="url(#ke-ice-sky)"/>
<ellipse cx="810" cy="225" rx="680" ry="310" fill="url(#ke-ice-haze)"/>
<path d="M0 455 120 306 205 380 335 230 439 381 533 303 660 431 811 274 938 393 1041 236 1186 375 1332 213 1450 340 1600 251V900H0Z" fill="#a4b7c3"/>
<path d="M0 495 141 365 253 455 390 305 495 431 640 362 799 479 972 310 1092 429 1226 351 1390 456 1511 334 1600 410V900H0Z" fill="#859da9"/>
<path d="M0 528 133 438 252 488 390 305 357 425 495 431 635 520 767 473 972 310 918 441 1092 429 1226 351 1201 479 1390 456 1511 334 1472 447 1600 410V900H0Z" fill="#dce7e9" opacity=".52"/>
<path d="M0 603 198 509 325 550 456 478 601 570 746 520 916 580 1070 493 1215 550 1420 473 1600 558V900H0Z" fill="#7891a1"/>
<path d="M0 660Q340 520 800 582T1600 620V900H0Z" fill="url(#ke-ice-ground)"/>
<g fill="none" stroke="#e4f1f7" stroke-opacity=".24" stroke-width="1">
 <path d="M800 510 0 900M800 510 200 900M800 510 400 900M800 510 600 900M800 510 800 900M800 510 1000 900M800 510 1200 900M800 510 1400 900M800 510 1600 900"/>
 <path d="M0 633H1600M0 667H1600M0 715H1600M0 787H1600M0 884H1600"/>
</g>
<g stroke="#e7f6ff" stroke-opacity=".57" stroke-width="1.3" stroke-linejoin="round">
 <path d="M18 823 69 606 158 518 210 700 149 840Z" fill="url(#ke-ice-facet)"/>
 <path d="M69 606 149 840 18 823Z" fill="#7897ae" fill-opacity=".76"/>
 <path d="M69 606 158 518 149 840Z" fill="#e8f4fc" fill-opacity=".28"/>
 <path d="M158 518 210 700 149 840Z" fill="#456b84" fill-opacity=".65"/>
 <path d="M124 835 221 655 274 631 301 818 218 865Z" fill="url(#ke-ice-facet)"/>
 <path d="M221 655 218 865 124 835Z" fill="#c4e2ed" fill-opacity=".48"/>
 <path d="M274 631 301 818 218 865Z" fill="#56778e" fill-opacity=".7"/>
 <path d="M1340 813 1402 553 1485 456 1541 671 1500 848Z" fill="url(#ke-ice-facet)"/>
 <path d="M1402 553 1500 848 1340 813Z" fill="#a6c5d5" fill-opacity=".47"/>
 <path d="M1485 456 1541 671 1500 848Z" fill="#4a6e88" fill-opacity=".65"/>
 <path d="M1402 553 1485 456 1500 848Z" fill="#e0f3fb" fill-opacity=".34"/>
 <path d="M1502 848 1558 615 1600 576V900Z" fill="url(#ke-ice-facet)"/>
 <path d="M1558 615 1600 900 1502 848Z" fill="#7096aa" fill-opacity=".6"/>
</g>
<g fill="none" stroke="#f2faff" stroke-opacity=".34" stroke-width="1">
 <path d="M69 606 95 693 75 720 149 840M158 518 128 663 175 699 149 840M221 655 255 735 218 865"/>
 <path d="M1402 553 1431 658 1412 707 1500 848M1485 456 1454 632 1516 690 1500 848M1558 615 1574 746 1543 791"/>
</g>
<ellipse cx="800" cy="560" rx="690" ry="120" fill="url(#ke-ice-haze)" opacity=".45"/>
<g stroke="#e3eef5" fill="none" stroke-width="1" opacity=".47">
 <path d="M34 75V34H75M1525 34H1566V75M34 825V866H75M1525 866H1566V825"/>
 <path d="M800 28V45M790 36H810M800 855V872M790 864H810"/>
</g>
</svg>
</div>
"""


def apply_arctic_theme(page: str) -> str:
    """Add a late, offline visual layer without changing functional HTML."""
    if 'id="ke-arctic-theme"' in page:
        return page
    body = re.search(r"<body\b[^>]*>", page, flags=re.IGNORECASE)
    if body is None or "</head>" not in page:
        raise ValueError("Arctic theme requires a complete HTML document")
    # Remove the legacy mutation observer; the old CSS is overridden by the
    # final style block. Do not change any application scripts or form markup.
    page = page.replace(MOTION_SCRIPT, "")
    page = page.replace("</head>", '<style id="ke-arctic-theme">' + ARCTIC_STYLE + "</style></head>", 1)
    return re.sub(r"<body\b[^>]*>", lambda match: match.group(0) + ARCTIC_WORLD, page, count=1, flags=re.IGNORECASE)
