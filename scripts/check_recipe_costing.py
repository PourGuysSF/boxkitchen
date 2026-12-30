#!/usr/bin/env python3
"""
Behaviour guard for the Recipe Costing page (tempest_recipe_costing.html),
docs/recipe-costing.md, Slice 2: the recipes, read-only, unlinked.

    python3 scripts/check_recipe_costing.py           # fixtures (CI runs this)
    python3 scripts/check_recipe_costing.py --live    # LOCAL ONLY, never in CI:
        # reads the live Recipes rows with one GET, then renders every one of
        # them in the page with every write blocked, and checks the counts
        # (expected 43 recipes / 340 lines / 15 part headers on 2026-11-09; override with
        # LIVE_RECIPES=.. LIVE_LINES=.. LIVE_HEADERS=..)

On the check_costing.py pattern: load the REAL page, neutralise the
site-password gate, replace XMLHttpRequest with a stub BEFORE the page script
parses (so no request can leave the machine), drive it in headless Chrome,
STYLED (assets/ is copied beside it), and read the results back from
#harnessResults.

Slice 2 promises: the page writes nothing - so every scenario asserts that no
request other than a GET was ever made; archived recipes are left out; every
line appears, in order, under its part, with the amount and unit RecipeMath
reads and "not linked".

Exit 0 = clean. Exit 1 = a regression, with the failing assertion named.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = "tempest_recipe_costing.html"

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]


def find_chrome():
    env = os.environ.get("CHROME")
    if env:
        return env if os.path.exists(env) else shutil.which(env)
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    for n in ("google-chrome", "google-chrome-stable", "chromium",
              "chromium-browser", "chrome"):
        found = shutil.which(n)
        if found:
            return found
    return None


# Fixtures, in the order the server returns them (order=name.asc).
RECIPES = [
    {"id": 101, "name": "Basil Aioli", "category": "Sauce", "station": "Garde",
     "status": "archived", "ingredients": "2 cups mayo\n1 bunch basil"},
    {"id": 102, "name": "Chilorio Sauce", "category": "Sauce", "station": None,
     "status": "active",
     "ingredients": "6 oz. dried ancho chiles\n1 Tbsp + 1 tsp dried Mexican oregano\n1⅓ cups cider vinegar\n\nSalt TT"},
    {"id": 103, "name": "Empty Draft", "category": None, "station": None,
     "status": "active", "ingredients": None},
    {"id": 104, "name": "Mac & Cheese", "category": "Side", "station": "Saute",
     "status": "active",
     "ingredients": "— CHEESE BASE —\r\n1.5 qt. half & half\r\n2.5 lb. Velveeta cheese\r\n  8 oz. butter  \r\n— NOODLES —\r\n2 qt. dried macaroni noodles\r\n½ c. salt\r\n5# <b>onion</b>\r\n2 bay leaves"},
]

# What the page must show for Mac & Cheese, in order: (header?, text, reads)
MAC = [
    (True, "— CHEESE BASE —", None),
    (False, "1.5 qt. half & half", "reads: 1.5 qt"),
    (False, "2.5 lb. Velveeta cheese", "reads: 2.5 lb"),
    (False, "8 oz. butter", "reads: 8 oz"),
    (True, "— NOODLES —", None),
    (False, "2 qt. dried macaroni noodles", "reads: 2 qt"),
    (False, "½ c. salt", "reads: 0.5 cup"),
    (False, "5# <b>onion</b>", "reads: 5 lb"),
    (False, "2 bay leaves", "reads: 2 each — no unit word"),
]
CHILORIO = [
    (False, "6 oz. dried ancho chiles", "reads: 6 oz"),
    (False, "1 Tbsp + 1 tsp dried Mexican oregano", "reads: no amount — two amounts on one line"),
    (False, "1⅓ cups cider vinegar", "reads: 1.333 cup"),
    (False, "Salt TT", "reads: no amount"),
]

# Slice 3: the price list, the order guide and stored links.
ORDERS = [
    {"id": 11, "name": "Half & half", "vendor": "Birite"},
    {"id": 12, "name": "Velveeta", "vendor": "Birite"},
    {"id": 13, "name": "Butter", "vendor": "Birite"},
    {"id": 14, "name": "Macaroni noodles", "vendor": "Cooks"},
    {"id": 15, "name": "Kosher salt", "vendor": "Birite"},
    {"id": 16, "name": "Cider vinegar", "vendor": "Birite"},
    {"id": 17, "name": "Bay leaves", "vendor": "Cooks"},
]
COSTS = [
    {"id": 1, "name": "Half & half", "order_item_id": 11, "pack_qty": 1, "pack_unit": "1/2 gal", "pack_price": 6, "active": True},
    {"id": 2, "name": "Velveeta", "order_item_id": 12, "pack_qty": 5, "pack_unit": "lb", "pack_price": 18.47, "active": True},
    {"id": 3, "name": "Butter", "order_item_id": 13, "pack_qty": 36, "pack_unit": "lb", "pack_price": 72, "active": True},
    {"id": 4, "name": "Macaroni noodles", "order_item_id": 14, "pack_qty": 20, "pack_unit": "lb", "pack_price": 30, "active": True},
    {"id": 5, "name": "Kosher salt", "order_item_id": 15, "pack_qty": 3, "pack_unit": "lb", "pack_price": None, "active": True},
    {"id": 6, "name": "Old onion", "order_item_id": None, "pack_qty": 50, "pack_unit": "lb", "pack_price": 30, "active": False},
    {"id": 7, "name": "Cider vinegar", "order_item_id": 16, "pack_qty": 1, "pack_unit": "gal", "pack_price": 16.40, "active": True},
    {"id": 8, "name": "Soy sauce", "order_item_id": None, "pack_qty": 1, "pack_unit": "gal", "pack_price": 20, "active": True},
]
def L(i, text, qty=None, unit=None, cost=None, skip=False, occ=1, comp=None, name=None):
    return {"id": i, "recipe_id": 104, "line_text": text, "occurrence": occ, "component": comp,
            "qty": qty, "unit": unit, "ingredient_cost_id": cost, "sub_recipe_id": None,
            "skip": skip, "linked_name": name, "active": True}
LINKS = [
    L(1, "1.5 qt. half & half", 1.5, "qt", 1, comp="— CHEESE BASE —", name="Half & half"),
    L(2, "2.5 lb. Velveeta cheese", 2.5, "lb", 2, comp="— CHEESE BASE —", name="Velveeta"),
    L(3, "8 oz. butter", 8, "oz", 3, comp="— CHEESE BASE —", name="Butter"),
    L(4, "2 qt. dried macaroni noodles", 2, "qt", 4, comp="— NOODLES —", name="Macaroni noodles"),
    L(5, "½ c. salt", 0.5, "cup", 5, comp="— NOODLES —", name="Kosher salt"),
    L(6, "2 bay leaves", skip=True, comp="— NOODLES —"),
]

# Step 4: the guards. A renamed item, a retired price, an edited line, a skipped
# line edited away, and the second of two identical lines.
LINKS_GUARDS = [
    L(1, "1 qt. half & half", 1, "qt", 1, comp="— CHEESE BASE —", name="Half & half"),
    L(2, "2.5 lb. Velveeta cheese", 2.5, "lb", 2, comp="— CHEESE BASE —", name="Heirloom tomato"),
    L(3, "8 oz. butter", 8, "oz", 3, comp="— CHEESE BASE —", name="  BUTTER "),
    L(4, "5# <b>onion</b>", 5, "lb", 6, comp="— NOODLES —", name="Old onion"),
    L(5, "old skipped line", skip=True),
    dict(L(6, "salt", 1, "tsp", 5, occ=2, name="Kosher salt"), recipe_id=105),
]
PORK = {"id": 105, "name": "Pork Belly", "category": "Protein", "station": "Grill",
        "status": "active", "ingredients": "salt\n2 each carrot\nsalt"}

# Slice 4: conversions. One price (Macaroni noodles, 20 lb for $30) linked by
# volume in two recipes, by weight once, and once on an orphan line (its text is
# gone from the recipe, so the "used by" count must leave it out).
PASTA = {"id": 106, "name": "Pasta Salad", "category": "Side", "station": "Garde",
         "status": "active", "ingredients": "1 cup macaroni\n1 lb macaroni\nparsley"}
LINKS_CONV = [
    L(1, "2 qt. dried macaroni noodles", 2, "qt", 4, comp="— NOODLES —", name="Macaroni noodles"),
    L(2, "8 oz. butter", 8, "oz", 3, comp="— CHEESE BASE —", name="Butter"),
    dict(L(3, "1 cup macaroni", 1, "cup", 4, name="Macaroni noodles"), recipe_id=106),
    dict(L(4, "1 lb macaroni", 1, "lb", 4, name="Macaroni noodles"), recipe_id=106),
    dict(L(5, "gone macaroni line", 1, "cup", 4, name="Macaroni noodles"), recipe_id=106),
    dict(L(6, "parsley", skip=True), recipe_id=106),
]
CONV_OLD = {"id": 900, "location": "Tempest", "ingredient_cost_id": 4, "from_kind": "volume",
            "from_qty": 1, "from_unit": "qt", "to_qty": 0.8, "to_unit": "lb",
            "estimate": True, "note": "dry", "updated_at": "2026-11-01T00:00:00Z"}

# Slice 6: recipes inside recipes. Aioli Base ($5 a qt, 1 qt = 2.1 lb as made)
# inside Jang Aioli three ways (same kind, through the conversion, and the
# archived Old Aioli at $1.25 a cup). Garlic Confit is incomplete, inside Confit
# Dip. Spicy Mayo uses Jang (a direct loop from Jang), Hot Mayo uses Spicy Mayo
# (two steps). Confit Dip holds an orphan recipe link.
def SL(i, rid, text, qty=None, unit=None, cost=None, sub=None, name=None, skip=False):
    return {"id": i, "location": "Tempest", "recipe_id": rid, "line_text": text, "occurrence": 1, "component": None,
            "qty": qty, "unit": unit, "ingredient_cost_id": cost, "sub_recipe_id": sub,
            "skip": skip, "linked_name": name, "active": True}
def SR(i, name, cat, text, status="active"):
    return {"id": i, "name": name, "category": cat, "station": None, "status": status, "ingredients": text}
SUB_ROWS = [SR(201, "Aioli Base", "Sauce", "1 qt soy sauce"),
            SR(207, "Confit Dip", "Side", "1 cup garlic confit\n1 tsp salt"),
            SR(203, "Garlic Confit", "Prep", "1 qt soy sauce\n2 lb garlic"),
            SR(206, "Hot Mayo", "Sauce", "1 cup spicy mayo"),
            SR(202, "Jang Aioli", "Sauce", "4 cup aioli base\n8 oz aioli base\n1 cup old aioli"),
            SR(204, "Old Aioli", "Sauce", "1 cup soy sauce", "archived"),
            SR(205, "Spicy Mayo", None, "1 cup jang aioli")]
SUB_LINKS = [SL(301, 201, "1 qt soy sauce", 1, "qt", 8, name="Soy sauce"),
             SL(302, 202, "4 cup aioli base", 4, "cup", sub=201, name="Aioli Base"),
             SL(303, 202, "8 oz aioli base", 8, "oz", sub=201, name="Aioli Base"),
             SL(304, 202, "1 cup old aioli", 1, "cup", sub=204, name="Old Aioli"),
             SL(305, 203, "1 qt soy sauce", 1, "qt", 8, name="Soy sauce"),
             SL(306, 204, "1 cup soy sauce", 1, "cup", 8, name="Soy sauce"),
             SL(307, 205, "1 cup jang aioli", 1, "cup", sub=202, name="Jang Aioli"),
             SL(308, 206, "1 cup spicy mayo", 1, "cup", sub=205, name="Spicy Mayo"),
             SL(309, 207, "1 cup garlic confit", 1, "cup", sub=203, name="Garlic Confit"),
             SL(310, 207, "1 cup aioli", 1, "cup", sub=201, name="Aioli Base")]
def SY(rid, q, u):
    return {"id": 650 + rid, "location": "Tempest", "recipe_id": rid, "yield_qty": q, "yield_unit": u,
            "yield_estimate": False, "portion_qty": None, "portion_unit": None, "updated_at": "2026-12-01T00:00:00Z"}
SUB_YIELDS = [SY(201, 1, "qt"), SY(202, 2, "qt"), SY(204, 1, "cup")]
SUB_RCONVS = [{"id": 860, "location": "Tempest", "recipe_id": 201, "from_kind": "weight", "from_qty": 2.1,
               "from_unit": "lb", "to_qty": 1, "to_unit": "qt", "estimate": False, "note": None,
               "updated_at": "2026-12-01T00:00:00Z"}]
SUB_SCEN = '{sub:1,sublost:1,subrconv:1}'

SCENARIOS = ("ok", "fail", "gate", "links", "guards",
             # step 5: the write path
             "write", "hang", "lost", "retry", "reject", "oldlink", "oldfail", "dismiss",
             # Slice 4: conversions
             "conv", "convask", "convlost", "convstale", "convoz",
             # Slice 5a: the numbers, Makes and Portion
             "yield", "ylost", "yreject",
             # Slice 5b: a recipe's own conversions
             "rconv", "rconvask", "rconvlost", "rconvstale",
             # Slice 6: recipes inside recipes
             "sub", "sublost", "subrconv",
             # Slice 7: the Ingredients | Recipes tabs, and the re-read on coming back
             "tabs", "backread")
YIELD_SCEN = '{yield:1,ylost:1,yreject:1,rconv:1,rconvask:1,rconvlost:1,rconvstale:1}'
RCONV_SCEN = '{rconv:1,rconvask:1,rconvlost:1,rconvstale:1}'
CONV_SCEN = '{conv:1,convask:1,convlost:1,convstale:1,convoz:1}'
CONV_OLD_SCEN = '{convask:1,convstale:1,convoz:1}'

# Deliberate breaks of the conversion write path, each of which must be caught.
BREAKS = [
    ("the double-tap guard removed", "convSaving||!cv", "!cv", ("conv",)),
    ("the magnitude ask skipped", "if(ask){showAsk(ask);return;}", "", ("convask",)),
    ("the ask kept after the number changes", "if(cv.asking&&!convSaving)showAsk(null);", "", ("convask",)),
    ("a pre-filled answer", "document.getElementById('cvQty').value='';",
     "document.getElementById('cvQty').value=old?String(old.to_qty):'';", ("convask", "convstale")),
    # Slice 5a
    ("the Makes double-tap guard removed", "if(ymSaving||!ym)return;",
     "if(!ym)return;ymSaving=false;document.getElementById('ymSave').disabled=false;", ("yield",)),
    ("a per-unit figure on the list while incomplete", "else if(r.costed+r.skipped>0){started++;st=esc(soFarText(r,n));}",
     "else if(r.costed+r.skipped>0){started++;st=esc(soFarText(r,n));if(r.perYield!==null)per=esc(perText(r));}", ("yield",)),
    ("a per-unit figure on the recipe while incomplete", "h+='<div class=\"rc-total-note\">Cost per '",
     "h+=(r.perYield!==null?'<div class=\"rc-total-per\">'+esc(perText(r))+'</div>':'')+'<div class=\"rc-total-note\">Cost per '", ("yield",)),
    # Slice 5b
    ("the recipe-conversion double-tap guard removed", "if(rconvSaving||!rcv)return;",
     "if(!rcv)return;rconvSaving=false;document.getElementById('rcvSave').disabled=false;", ("rconv",)),
    ("the recipe-conversion ask skipped", "if(ask){showRconvAsk(ask);return;}", "", ("rconvask",)),
    ("a pre-filled recipe-conversion answer", "document.getElementById('rcvQty').value='';", "document.getElementById('rcvQty').value='2.1';", ("rconv", "rconvask")),
    ("a portion figure while incomplete", "portion: costs through '+esc(rconvText(pt.conv))+' as made, and shows when every line is costed",
     "portion: '+portionMoney(pt.cost)+' · costs through '+esc(rconvText(pt.conv))+' as made, and shows when every line is costed", ("rconv",)),
    # Slice 6
    ("a loop row tappable in the picker", "priced:!usesRecipe(rec.id,lk.rec.id)});", "priced:true});", ("sub",)),
    ("sub_recipe_id left out of the payload", "          sub_recipe_id:sub!=null?Number(sub):null,\n", "", ("sub",)),
    ("a figure on a parent line whose inner recipe is incomplete",
     "case 'recipe not complete':return '<span>'+amt+'</span>'",
     "case 'recipe not complete':return '<span>'+amt+'</span><span class=\"rc-cost\">'+esc(fmtMoney(0))+'</span>'", ("sub",)),
    ("a house recipe pre-picked when it is the only match",
     "  document.getElementById('pickList').innerHTML=h;\n}",
     "  document.getElementById('pickList').innerHTML=h;var one=document.querySelectorAll('#pickList .pick-row:not(.pick-off)');if(one.length===1&&/House/.test(one[0].textContent))one[0].click();\n}", ("sub",)),
    ("a read-back back on 60 s", "  },API_TIMEOUT);   // Slice 6 ruling 11: 15 s, not the 60 s read default", "  });", ("sublost",)),
    # Slice 7
    ("no re-read on a persisted pageshow", "if(e.persisted&&document", "if(false&&document", ("backread",)),
    ("a re-read on every pageshow", "if(e.persisted&&document", "if(document", ("backread",)),
    ("a re-read while locked", "&&document.getElementById('gate').classList.contains('hide'))init();", ")init();", ("backread",)),
    ("the open recipe dropped to the list on a re-read", "    if(openId!=null)openRecipe(openId,true);   // Slice 7",
     "    closeRecipe();   // Slice 7", ("backread",)),
    ("a rounded line summed (assets/recipe-math.js)", "out.total += ln.cost;",
     "out.total += Math.round(ln.cost * 100) / 100;", ("yield",), "assets/recipe-math.js"),
]

GATE_RE = re.compile(r"<script>\s*//\s*Site-password gate.*?</script>", re.S)

HARNESS = r"""
<script>
/* ---- test harness: installed BEFORE the page script parses ----
   A stateful recipe_lines, so a write that lands is there for the next read,
   and per-write fates (consumed in order) to lose, refuse or hold a write:
     'ok'      lands, answers 201 with the row
     'lost'    lands, the answer never comes (onerror)
     'drop'    lost before the table: nothing written, onerror
     'reject'  the server says no (400), nothing written
     'gateway' lands, a gateway answers 502
     'hang'    held, unanswered, until __h.release() lands it
   nextGet: fates for recipe_lines GETs made after the first load ('fail'). */
(function(){
  var SCEN=(location.hash||'#ok').slice(1);
  var READ_ONLY={ok:1,fail:1,gate:1,links:1,guards:1,live:1,tabs:1,backread:1};
  var ROWS=__ROWS__, COSTS=__COSTS__, ORDERS=__ORDERS__, CONVS=__CONVS__;
  var GUARDS=__LINKS_GUARDS__;
  var CS=CONV_SCEN[SCEN];
  var LINKS=(SCEN==="links"||SCEN==="backread")?__LINKS__:CS?__LINKS_CONV__:(GUARDS_SCEN[SCEN]?GUARDS:[]);
  if(GUARDS_SCEN[SCEN])ROWS=ROWS.concat([__PORK__]);
  if(CS){ROWS=ROWS.concat([__PASTA__]);if(CONV_OLD_SCEN[SCEN])CONVS=[__CONV_OLD__];}
  /* Slice 5a: Pasta Salad complete through a measured conversion (no estimate),
     Mac & Cheese started; noodles at $30.09 so each Pasta line has a
     fraction of a cent that only the unrounded sum carries ($1.8054) */
  var YS=YIELD_SCEN[SCEN],RS=RCONV_SCEN[SCEN];
  if(YS){ROWS=ROWS.concat([__PASTA__]);LINKS=__LINKS_CONV__;
    CONVS=[__CONV_OLD__].map(function(c){c.estimate=false;return c;});
    COSTS=COSTS.map(function(c){if(c.id!==4)return c;c=JSON.parse(JSON.stringify(c));c.pack_price=30.09;return c;});}
  /* Slice 5b: Pasta Salad made by the qt with an oz portion; Mac & Cheese
     (incomplete) the same; stored rows per scenario */
  function YR(rid,q,u,pq,pu){return {id:600+rid,location:'Tempest',recipe_id:rid,yield_qty:q,yield_unit:u,yield_estimate:false,portion_qty:pq,portion_unit:pu,updated_at:'2026-11-01T00:00:00Z'};}
  var RCROWS=[];
  if(RS){
    if(SCEN==='rconvstale')RCROWS=[{id:800,location:'Tempest',recipe_id:106,from_kind:'each',from_qty:8,from_unit:'each',to_qty:1,to_unit:'qt',estimate:true,note:'scooped',updated_at:'2026-11-01T00:00:00Z'}];
    if(SCEN==='rconvask')RCROWS=[{id:801,location:'Tempest',recipe_id:106,from_kind:'weight',from_qty:2.1,from_unit:'lb',to_qty:1,to_unit:'qt',estimate:true,note:'cooled',updated_at:'2026-11-01T00:00:00Z'}];
  }
  /* a pack re-entered: in another kind (lb -> case), or within its kind (lb -> oz) */
  if(SCEN==='convstale'||SCEN==='convoz')COSTS=COSTS.map(function(c){
    if(c.id!==4)return c;c=JSON.parse(JSON.stringify(c));
    if(SCEN==='convstale'){c.pack_qty=1;c.pack_unit='case';}else{c.pack_qty=320;c.pack_unit='oz';}return c;});
  var convs=JSON.parse(JSON.stringify(CONVS)), nextConvId=950;
  var server=JSON.parse(JSON.stringify(LINKS)), nextId=500, loads=0;
  var LIVEDATA=__LIVEDATA__;
  if(SCEN==='live'&&LIVEDATA){COSTS=LIVEDATA.costs;ORDERS=LIVEDATA.orders;CONVS=LIVEDATA.convs;LINKS=LIVEDATA.links;}
  var H=window.__h={scen:SCEN,reqs:[],writes:[],bad:[],fails:[],log:[],nextWrite:[],nextGet:[],nextConvGet:[],held:[],refused:[],server:server,convs:convs,checks:[],yields:[],rconvs:RCROWS};
  var SS=SUB_SCEN[SCEN];
  if(SS){ROWS=__SUB_ROWS__;server.length=0;__SUB_LINKS__.forEach(function(x){server.push(x);});
    H.yields=__SUB_YIELDS__;H.rconvs=SCEN==='subrconv'?[]:__SUB_RCONVS__;}
  if(SCEN==='live'&&LIVEDATA){H.yields=LIVEDATA.yields;H.rconvs=LIVEDATA.rconvs;server.length=0;LIVEDATA.links.forEach(function(x){server.push(x);});convs.length=0;LIVEDATA.convs.forEach(function(x){convs.push(x);});}
  H.data=function(){return {COSTS:COSTS,ROWS:ROWS};};
  if(RS)H.yields=SCEN==='rconvstale'?[YR(106,1,'qt',1,'each')]:[YR(106,1,'qt',2,'oz'),YR(104,2,'qt',2,'oz')];
  try{ if(SCEN==='gate')sessionStorage.removeItem('boxkitchen_mgr'); else sessionStorage.setItem('boxkitchen_mgr','1'); }catch(e){}
  function param(u,k){var m=new RegExp('[?&]'+k+'=eq\\.([^&]*)').exec(u);return m?decodeURIComponent(m[1]):null;}
  /* ingredient_conversions as the database holds it: one row per
     (ingredient_cost_id, from_kind), and the table's checks enforced */
  function applyConv(w){
    var b=w.body,row=null;
    if(!(b.from_qty===1&&b.to_qty>0&&/^(weight|volume|each|[a-z]+)$/.test(b.from_kind)))H.checks.push('check failed: '+JSON.stringify(b));
    for(var i=0;i<convs.length;i++)if(Number(convs[i].ingredient_cost_id)===b.ingredient_cost_id&&convs[i].from_kind===b.from_kind)row=convs[i];
    if(row){for(var k in b)row[k]=b[k];}
    else{row={id:nextConvId++};for(var k2 in b)row[k2]=b[k2];convs.push(row);}
    return JSON.parse(JSON.stringify(row));
  }
  /* recipe_yields as the database holds it: one row per recipe_id, both
     pair checks (amount and unit set together, amount above 0) enforced */
  var nextYieldId=700;
  function applyYield(w){
    var b=w.body,row=null;
    if((b.yield_qty==null)!==(b.yield_unit==null)||(b.portion_qty==null)!==(b.portion_unit==null)
      ||(b.yield_qty!=null&&!(b.yield_qty>0))||(b.portion_qty!=null&&!(b.portion_qty>0)))H.checks.push('yield check failed: '+JSON.stringify(b));
    for(var i=0;i<H.yields.length;i++)if(Number(H.yields[i].recipe_id)===b.recipe_id)row=H.yields[i];
    if(row){for(var k in b)row[k]=b[k];}
    else{row={id:nextYieldId++};for(var k2 in b)row[k2]=b[k2];H.yields.push(row);}
    return JSON.parse(JSON.stringify(row));
  }
  /* recipe_conversions as the database holds it: one row per (recipe_id,
     from_kind), the table's checks enforced */
  var nextRconvId=850;
  function applyRconv(w){
    var b=w.body,row=null;
    if(!(b.from_qty>0&&b.to_qty>0&&String(b.from_kind||'').trim()&&String(b.from_unit||'').trim()&&String(b.to_unit||'').trim()))H.checks.push('recipe conversion check failed: '+JSON.stringify(b));
    for(var i=0;i<H.rconvs.length;i++)if(Number(H.rconvs[i].recipe_id)===b.recipe_id&&H.rconvs[i].from_kind===b.from_kind)row=H.rconvs[i];
    if(row){for(var k in b)row[k]=b[k];}
    else{row={id:nextRconvId++};for(var k2 in b)row[k2]=b[k2];H.rconvs.push(row);}
    return JSON.parse(JSON.stringify(row));
  }
  function apply(w){
    if(/recipe_conversions\?/.test(w.u))return applyRconv(w);
    if(/ingredient_conversions\?/.test(w.u))return applyConv(w);
    if(/recipe_yields\?/.test(w.u))return applyYield(w);
    if(w.m==='POST'){
      var b=w.body,row=null;
      for(var i=0;i<server.length;i++){var s=server[i];
        if(Number(s.recipe_id)===b.recipe_id&&s.line_text===b.line_text&&Number(s.occurrence)===b.occurrence)row=s;}
      if(row){for(var k in b)row[k]=b[k];}
      else{row={id:nextId++,sub_recipe_id:null};for(var k2 in b)row[k2]=b[k2];server.push(row);}
      return JSON.parse(JSON.stringify(row));
    }
    var id=Number(param(w.u,'id'));
    for(var j=0;j<server.length;j++)if(server[j].id===id){for(var k3 in w.body)server[j][k3]=w.body[k3];return JSON.parse(JSON.stringify(server[j]));}
    return null;
  }
  function X(){this.status=0;this.responseText='';this.timeout=0;this.hdr={};}
  X.prototype.open=function(m,u){this.m=m;this.u=u;};
  X.prototype.setRequestHeader=function(k,v){this.hdr[k]=v;};
  X.prototype.send=function(body){
    var self=this;
    H.reqs.push({m:self.m,u:self.u,t:self.timeout});
    if(self.m!=='GET'){
      var w={m:self.m,u:self.u,body:body?JSON.parse(body):null,prefer:self.hdr.Prefer||''};
      H.writes.push(w);
      var okTable=SS?(/\/rest\/v1\/recipe_lines\?/.test(self.u)||SCEN==='subrconv'&&/\/rest\/v1\/recipe_conversions\?/.test(self.u)&&self.m==='POST'):RS?/\/rest\/v1\/(recipe_yields|recipe_conversions)\?/.test(self.u)&&self.m==='POST':YS?/\/rest\/v1\/recipe_yields\?/.test(self.u)&&self.m==='POST':CS?/\/rest\/v1\/ingredient_conversions\?/.test(self.u)&&self.m==='POST':/\/rest\/v1\/recipe_lines\?/.test(self.u);
      if(READ_ONLY[SCEN]||self.m==='DELETE'||!okTable){H.bad.push(self.m+' '+self.u);setTimeout(function(){self.onerror&&self.onerror();},5);return;}
      if(/\/rest\/v1\/recipe_lines\?/.test(self.u)&&self.m==='POST'){
        var b0=w.body,cur={};
        server.forEach(function(r){if(Number(r.recipe_id)===b0.recipe_id&&r.line_text===b0.line_text&&Number(r.occurrence)===b0.occurrence)cur=r;});
        var m0={};for(var a0 in cur)m0[a0]=cur[a0];for(var a1 in b0)m0[a1]=b0[a1];
        var nn=(m0.ingredient_cost_id!=null?1:0)+(m0.sub_recipe_id!=null?1:0);
        var tgt=m0.skip?nn===0:(m0.qty>0&&!!String(m0.unit||'').trim()&&nn===1);
        var self0=m0.sub_recipe_id==null||Number(m0.sub_recipe_id)!==Number(m0.recipe_id);
        if(!tgt||!self0){H.refused.push((tgt?'recipe_lines_not_itself':'recipe_lines_target')+': '+JSON.stringify(b0));
          setTimeout(function(){self.status=400;self.responseText='{"message":"check"}';self.onload&&self.onload();},5);return;}
      }
      var fate=H.nextWrite.shift()||'ok';
      function answer(){var row=apply(w);self.status=self.m==='POST'?201:200;self.responseText=JSON.stringify(row?[row]:[]);self.onload&&self.onload();}
      if(fate==='hang'){H.held.push(answer);return;}
      setTimeout(function(){
        if(fate==='ok')answer();
        else if(fate==='lost'){apply(w);self.onerror&&self.onerror();}
        else if(fate==='drop'){self.onerror&&self.onerror();}
        else if(fate==='reject'){self.status=400;self.responseText='{"message":"refused"}';self.onload&&self.onload();}
        else if(fate==='gateway'){apply(w);self.status=502;self.responseText='bad gateway';self.onload&&self.onload();}
      },10);
      return;
    }
    setTimeout(function(){
      if(SCEN==='fail'){self.onerror&&self.onerror();return;}
      var m=/\/rest\/v1\/(\w+)\?/.exec(self.u),t=m&&m[1],rows;
      if(t==='recipe_lines'){
        if(loads++>0&&H.nextGet.shift()==='fail'){self.onerror&&self.onerror();return;}
        rows=server.filter(function(s){
          if(/active=eq\.true/.test(self.u)&&s.active!==true)return false;
          var f={id:1,recipe_id:1,occurrence:1};
          for(var k in f){var v=param(self.u,k);if(v!==null&&Number(s[k])!==Number(v))return false;}
          var lt=param(self.u,'line_text');if(lt!==null&&s.line_text!==lt)return false;
          return true;});
      }else if(t==='ingredient_conversions'){
        if(param(self.u,'ingredient_cost_id')!==null&&H.nextConvGet.shift()==='fail'){self.onerror&&self.onerror();return;}
        rows=convs.filter(function(c){
          var ci=param(self.u,'ingredient_cost_id'),fk=param(self.u,'from_kind');
          return (ci===null||Number(c.ingredient_cost_id)===Number(ci))&&(fk===null||c.from_kind===fk);});
        rows=JSON.parse(JSON.stringify(rows));
      }else if(t==='recipe_conversions'){
        rows=JSON.parse(JSON.stringify(H.rconvs.filter(function(c){var ri=param(self.u,'recipe_id'),fk=param(self.u,'from_kind');return (ri===null||Number(c.recipe_id)===Number(ri))&&(fk===null||c.from_kind===fk);})));
      }else if(t==='recipe_yields'){
        rows=JSON.parse(JSON.stringify(H.yields.filter(function(y){var ri=param(self.u,'recipe_id');return ri===null||Number(y.recipe_id)===Number(ri);})));
      }else rows={Recipes:ROWS,ingredient_costs:COSTS,order_items:ORDERS}[t];
      if(rows){self.status=200;self.responseText=JSON.stringify(rows);}
      else{self.status=404;self.responseText='[]';}
      self.onload&&self.onload();
    },10);
  };
  H.release=function(){var a=H.held.splice(0);a.forEach(function(f){f();});};
  window.XMLHttpRequest=X;
})();
</script>
""".replace("SUB_SCEN", SUB_SCEN).replace("RCONV_SCEN", RCONV_SCEN).replace("GUARDS_SCEN", '{guards:1,oldlink:1,oldfail:1,dismiss:1}').replace("CONV_OLD_SCEN", CONV_OLD_SCEN).replace("CONV_SCEN", CONV_SCEN).replace("YIELD_SCEN", YIELD_SCEN)


RUNNER = r"""
<script>
/* ---- assertions: run after the page has loaded and rendered ---- */
setTimeout(function(){
  var H=window.__h, MAC=__MAC__, CHILORIO=__CHILORIO__, LIVE=__LIVE__;
  function ok(c,m){H.log.push(m);if(!c)H.fails.push(m);}
  function txt(el){return el?el.textContent.replace(/\s+/g,' ').trim():'';}
  function shown(el){return !!el&&getComputedStyle(el).display!=='none';}
  function rendered(){
    var out=[],ch=document.getElementById('recipeBody').children;
    for(var i=0;i<ch.length;i++){
      var c=ch[i];
      if(c.classList.contains('vhead'))out.push([true,txt(c),null,false]);
      else if(c.classList.contains('rc-line')){
        var u=c.querySelector('.ing-pack.unset');
        var rd=txt(c.querySelector('.rc-read')).replace(/\s*not linked$/,'');
        out.push([false,txt(c.querySelector('.rc-text')),rd,!!u&&txt(u)==='not linked']);
      }
    }
    return out;
  }
  function checkRecipe(id,want,label){
    openRecipe(id);
    var got=rendered();
    ok(shown(document.getElementById('recipeBody'))&&!shown(document.getElementById('listBody')),label+': opening a recipe shows it in place of the list');
    ok(got.length===want.length,label+': '+want.length+' rows shown, got '+got.length);
    for(var i=0;i<want.length;i++){
      var g=got[i]||[];
      ok(g[0]===want[i][0]&&g[1]===want[i][1],label+' row '+i+': '+JSON.stringify(want[i][1])+' in order, got '+JSON.stringify(g[1]));
      if(!want[i][0]){
        ok(g[2]===want[i][2],label+' row '+i+': '+JSON.stringify(want[i][2])+', got '+JSON.stringify(g[2]));
        ok(g[3],label+' row '+i+': says "not linked"');
      }
    }
    closeRecipe();
  }
  try{
    var gate=document.getElementById('gate');
    // styled: kitchen.css hides .gate.hide; unstyled, the gate would show
    if(H.scen!=='gate')ok(!shown(gate),'css: kitchen.css resolved (unlocked gate is hidden)');

    if(H.scen==='gate'){
      ok(shown(gate),'gate: without manager mode the PIN gate shows');
      ok(H.reqs.length===0,'gate: nothing is read before the PIN, got '+H.reqs.length+' requests');
      var gi=document.getElementById('gateInput');
      ok(parseFloat(getComputedStyle(gi).fontSize)>=16,'css: the PIN box is at least 16px');
    }

    if(H.scen==='fail'){
      ok(/Could not load recipes/.test(txt(document.getElementById('listBody'))),'fail: a failed load says so');
      var b=document.querySelector('#listBody button');
      ok(!!b,'fail: offers Try again');
      if(b){b.click();}
    }

    if(H.scen==='ok'){
      var rows=document.querySelectorAll('#listBody .ing-row');
      var names=[].map.call(rows,function(r){return txt(r.querySelector('.ing-name'));});
      ok(JSON.stringify(names)===JSON.stringify(['Chilorio Sauce','Empty Draft','Mac & Cheese']),'list: the active recipes in order, archived left out; got '+JSON.stringify(names));
      ok(txt(document.getElementById('countTag'))==='3 recipes · 0 complete · 0 started','list: count says 3 recipes · 0 complete · 0 started, got '+txt(document.getElementById('countTag')));
      ok(/Saute · not started · 7 lines$/.test(txt(rows[2]&&rows[2].querySelector('.ing-pack'))),'list: Mac & Cheese shows its 7 lines');
      ok(parseFloat(getComputedStyle(rows[0]).height)>=44,'css: a recipe row is a 44px tap target');
      var tabs=H.reqs.map(function(q){return (/\/rest\/v1\/(\w+)\?/.exec(q.u)||[])[1];}).sort().join(',');
      ok(tabs==='Recipes,ingredient_conversions,ingredient_costs,order_items,recipe_conversions,recipe_lines,recipe_yields','read: Recipes, the price list, the order guide, recipe_lines, the conversions, the yields and the recipe conversions, once each; got '+tabs);
      ok(/select=id,name,category,station,status,ingredients(&|$)/.test((H.reqs[0]||{}).u),'read: Recipes select= names the columns');
      H.reqs.forEach(function(q){
        ok(/[?&]select=[a-z_,]+(&|$)/.test(q.u)&&!/select=\*/.test(q.u),'read: select= names the columns: '+q.u.split('?')[0]);
        ok(/[?&]location=eq\.Tempest(&|$)/.test(q.u),'read: location=eq.Tempest: '+q.u.split('?')[0]);
      });
      checkRecipe(104,MAC,'Mac & Cheese');
      var back=document.querySelector('#recipeBody .rc-back');
      openRecipe(104);back=document.querySelector('#recipeBody .rc-back');
      ok(back&&parseFloat(getComputedStyle(back).height)>=44,'css: ← Recipes is a 44px tap target');
      var un=document.querySelector('#recipeBody .ing-pack.unset');
      ok(un&&getComputedStyle(un).backgroundColor!=='rgba(0, 0, 0, 0)','css: "not linked" carries the yellow highlighter');
      ok(!document.querySelector('#recipeBody .rc-text b'),'escape: recipe text is shown as text, never as markup');
      back&&back.click();
      ok(shown(document.getElementById('listBody')),'back: ← Recipes returns to the list');
      checkRecipe(102,CHILORIO,'Chilorio');
      openRecipe(103);
      ok(/No ingredients/.test(txt(document.getElementById('recipeBody'))),'empty: a recipe with no ingredients says so');
      closeRecipe();
      ok(typeof openRecipe(101)==='undefined'&&!shown(document.getElementById('recipeBody')),'archived: an archived recipe cannot be opened');
    }

    if(H.scen==='links'){
      /* Slice 3, read side: each line's state, and the editor. */
      openRecipe(104);
      var ls=[].map.call(document.querySelectorAll('#recipeBody .rc-line'),function(el){return [].map.call(el.querySelector('.rc-read').children,txt).join(' ');});
      var want=[
        [/^Half & half · Birite · 1\.5 qt \$4\.50$/,'costed by volume'],
        [/^Velveeta · Birite · 2\.5 lb \$9\.24$/,'costed by weight, shown to the cent'],
        [/^Butter · Birite · 8 oz \$1\.00$/,'oz costed against lb, as weight'],
        [/^Macaroni noodles · Cooks · 2 qt needs a conversion Set conversion$/,'qt against lb: needs a conversion'],
        [/^Kosher salt · Birite · 0\.5 cup no price yet Price →$/,'linked, no price: no price yet · Price →'],
        [/not linked$/,'no stored link: not linked'],
        [/^not costed on purpose$/,'skip: not costed on purpose']];
      // Mac & Cheese order: 1.5 qt, 2.5 lb, 8 oz, 2 qt, ½ c, 5# onion, 2 bay leaves
      var expect=want;
      for(var i=0;i<expect.length;i++)ok(expect[i][0].test(ls[i]||''),'state: '+expect[i][1]+'; got '+JSON.stringify(ls[i]));
      var pl=document.querySelector('#recipeBody .rc-price-link');
      ok(pl&&pl.getAttribute('href')==='tempest_costing.html','state: Price → goes to the price list, no filter in the address');
      var c1=document.querySelectorAll('#recipeBody .rc-line')[0];
      ok(parseFloat(getComputedStyle(c1).height)>=44,'css: a line is a 44px tap target');
      ok(!/\$0\.00/.test(txt(document.getElementById('recipeBody'))),'state: no line shows $0.00');

      // the editor on a not-linked line whose filter matches exactly ONE row
      openRecipe(102);
      openLink(2);                               // 1⅓ cups cider vinegar
      var mod=document.getElementById('linkModal');
      ok(shown(mod),'editor: tapping a line opens the editor');
      ok(txt(document.getElementById('lkTitle'))==='1⅓ cups cider vinegar','editor: titled with the line exactly as written');
      ok(document.getElementById('pickFilter').value==='cider vinegar','editor: the filter starts with the line\'s words; got '+JSON.stringify(document.getElementById('pickFilter').value));
      var tap=document.querySelectorAll('#pickList .pick-row:not(.pick-off)');
      ok(tap.length===1,'editor: exactly one row matches, got '+tap.length);
      ok(pickId===null&&shown(document.getElementById('pickChoose'))&&!shown(document.getElementById('pickChosen')),'NOTHING PICKED: one match is still not picked for you');
      ok(document.getElementById('lkSave').disabled,'editor: Save is off until something is picked');
      ok(document.getElementById('lkQty').value==='1.333'&&document.getElementById('lkUnit').value==='cup','editor: amount and unit pre-filled from the reader; got '+document.getElementById('lkQty').value+' '+document.getElementById('lkUnit').value);
      ['pickFilter','lkQty','lkUnit'].forEach(function(id){
        ok(parseFloat(getComputedStyle(document.getElementById(id)).fontSize)>=16,'css: #'+id+' renders at 16px or more (#135), got '+getComputedStyle(document.getElementById(id)).fontSize);});
      var units=[].map.call(document.querySelectorAll('#lkUnit option'),function(o){return o.value;}).filter(Boolean);
      ok(units.join(',')===RecipeMath.units().map(function(u){return u.unit;}).join(','),'editor: the unit box offers RecipeMath.units()');
      tap[0].click();
      ok(pickId===7&&shown(document.getElementById('pickChosen')),'editor: a tap is the pick');
      ok(/Cider vinegar/.test(txt(document.getElementById('pickChosenN'))),'editor: the chosen line names the item');
      ok(/→ \$1\.37$/.test(txt(document.getElementById('lkPreview'))),'editor: the preview costs it; got '+txt(document.getElementById('lkPreview')));
      ok(!document.getElementById('lkSave').disabled,'editor: Save is on once picked with an amount and unit');
      document.getElementById('pickChange').click();
      ok(pickId===null&&document.getElementById('lkQty').value===''&&document.getElementById('lkUnit').value===''&&shown(document.getElementById('pickChoose')),'Change: clears the pick and the amount');
      ok(document.getElementById('lkSave').disabled,'Change: Save is off again');

      // unpriced rows and order-guide items are listed but cannot be picked; retired rows are not listed
      var f=document.getElementById('pickFilter');
      f.value='salt';renderPick();
      var off=document.querySelector('#pickList .pick-row.pick-off');
      ok(off&&/no price yet — price it first/.test(txt(off)),'picker: an unpriced row says no price yet — price it first');
      off&&off.click();
      ok(pickId===null,'picker: an unpriced row cannot be picked');
      f.value='bay';renderPick();
      ok(/Bay leaves/.test(txt(document.getElementById('pickList')))&&!!document.querySelector('#pickList .pick-row.pick-off'),'picker: an order-guide item with no price row is listed, unpickable');
      f.value='old onion';renderPick();
      ok(!document.querySelector('#pickList .pick-row'),'picker: a retired row is not listed');
      f.value='';renderPick();
      var allRows=[].slice.call(document.querySelectorAll("#pickList .pick-row")),houseRs=allRows.filter(function(r){return /^House recipe/.test(txt(r.querySelector('.pick-v')));});
      ok(allRows.length-houseRs.length===8,'picker: 7 active rows + 1 guide item with no row, got '+(allRows.length-houseRs.length));
      ok(houseRs.length===recipes.length-1,'picker (Slice 6): every other active recipe is offered as a house recipe, got '+houseRs.length);
      ok(pickId===null,'NOTHING PICKED: clearing the filter picks nothing');
      closeLink();
      ok(!shown(mod),'editor: Cancel closes it');

      // a two-amounts line opens with the amount box empty
      openLink(1);
      ok(document.getElementById('lkQty').value===''&&document.getElementById('lkUnit').value==='','editor: a two-amounts line opens with amount and unit empty');
      closeLink();

      // the oz hint
      openLink(0);                               // 6 oz. dried ancho chiles
      f.value='soy';renderPick();
      var soy=document.querySelector('#pickList .pick-row:not(.pick-off)');soy&&soy.click();
      ok(shown(document.getElementById('lkOzHint'))&&/fluid ounces/.test(txt(document.getElementById('lkOzHint'))),'oz hint: oz against a price sold by volume asks about fl oz');
      ok(document.getElementById('lkUnit').value==='oz','oz hint: words only - the unit is not changed for you');
      document.getElementById('lkUnit').value='fl oz';showLinkState();
      ok(!shown(document.getElementById('lkOzHint')),'oz hint: gone once the unit is fl oz');
      closeLink();

      // an existing link opens showing its own earlier pick
      openRecipe(104);openLink(2);               // 2.5 lb. Velveeta cheese
      ok(pickId===2&&/Velveeta/.test(txt(document.getElementById('pickChosenN')))&&document.getElementById('lkQty').value==='2.5','editor: an existing link opens with what it is linked to');
      closeLink();
    }

    if(H.scen==='guards'){
      /* Slice 3, step 4: each guard stops the line counting, with its reason. */
      function states(){return [].map.call(document.querySelectorAll('#recipeBody .rc-line.tap'),function(el){return [].map.call(el.querySelector('.rc-read').children,txt).join(' ');});}
      openRecipe(104);
      var g=states();
      ok(/not linked$/.test(g[0]),'match: an edited line (1 qt -> 1.5 qt) is not linked; got '+JSON.stringify(g[0]));
      ok(g[1]==='2.5 lb renamed — linked as Heirloom tomato, now Velveeta — check','renamed: says what it was linked as and what it is now; got '+JSON.stringify(g[1]));
      ok(/^Butter · Birite · 8 oz \$1\.00$/.test(g[2]),'renamed: case and spacing alone are not a rename; got '+JSON.stringify(g[2]));
      ok(/price retired — relink$/.test(g[5]),'retired: a retired price row says price retired — relink; got '+JSON.stringify(g[5]));
      ok(!/\$/.test(g[1])&&!/\$/.test(g[5]),'guards: a renamed or retired line shows no cost');
      var gone=[].map.call(document.querySelectorAll('#recipeBody .rc-gone'),function(el){return txt(el.querySelector('.rc-text'));});
      ok(JSON.stringify(gone)===JSON.stringify(['1 qt. half & half','old skipped line']),'No longer in the recipe: lists the unmatched stored lines; got '+JSON.stringify(gone));
      ok(document.querySelectorAll('#recipeBody .rc-gone .rc-dismiss').length===2,'No longer in the recipe: each has Dismiss');
      ok(/No longer in the recipe/.test(txt(document.querySelector('#recipeBody .rc-gone-head'))),'No longer in the recipe: headed as such');
      var dm=document.querySelector('#recipeBody .rc-dismiss');
      ok(dm&&parseFloat(getComputedStyle(dm).height)>=44,'css: Dismiss is a 44px tap target');
      ok(dm&&getComputedStyle(dm).color!==getComputedStyle(document.documentElement).getPropertyValue('--danger'),'css: Dismiss is not drawn as destructive');

      // Use the old link: offered on the NOT LINKED line, fills only
      openLink(1);
      var olds=document.querySelectorAll('#lkOld .lk-old-btn');
      ok(olds.length===1&&txt(olds[0])==='Use the old link: Half & half · Birite, 1 qt','old link: one offer, the linked old line only (not the skipped one); got '+[].map.call(olds,txt).join(' | '));
      ok(pickId===null&&shown(document.getElementById('pickChoose')),'NOTHING PICKED: the old link is offered, never applied');
      olds[0]&&olds[0].click();
      ok(pickId===1&&document.getElementById('lkQty').value==='1'&&document.getElementById('lkUnit').value==='qt'&&lk.oldId===1,'old link: a tap fills pick, amount and unit');
      ok(shown(mod=document.getElementById('linkModal'))&&!document.getElementById('lkSave').disabled,'old link: the editor stays open; Save is still yours');
      document.getElementById('pickChange').click();
      ok(lk.oldId===null&&pickId===null,'old link: Change forgets it');
      closeLink();
      openLink(2);
      ok(!shown(document.getElementById('lkOld')),'old link: not offered on a line that already has a link');
      closeLink();
      openLink(7);                                // 5# <b>onion</b>, linked to a retired row
      ok(pickId===null&&shown(document.getElementById('pickChoose')),'retired: the editor opens on the chooser, nothing picked');
      closeLink();

      // identical lines are told apart by occurrence
      openRecipe(105);
      var p=states();
      ok(/not linked$/.test(p[0])&&/not linked$/.test(p[1])&&/no price yet/.test(p[2]),'occurrence: the second "salt" holds the link, the first does not; got '+JSON.stringify(p));
      ok(!document.querySelector('#recipeBody .rc-gone'),'occurrence: a matched second line is not "no longer in the recipe"');
    }

    /* ---- Slice 3, step 5: the write path ---- */
    function posts(){return H.writes.filter(function(w){return w.m==='POST';});}
    function patches(){return H.writes.filter(function(w){return w.m==='PATCH';});}
    function rowsFor(rid,text,occ){return H.server.filter(function(s){return Number(s.recipe_id)===rid&&s.line_text===text&&Number(s.occurrence)===(occ||1);});}
    function lineStates(){return [].map.call(document.querySelectorAll('#recipeBody .rc-line.tap'),function(el){return [].map.call(el.querySelector('.rc-read').children,txt).join(' ');});}
    function pick(word){var f=document.getElementById('pickFilter');f.value=word;renderPick();var r=document.querySelector('#pickList .pick-row:not(.pick-off)');r&&r.click();}
    function toast(){return txt(document.getElementById('toast'));}
    function keysOf(w){return JSON.stringify(Object.keys(w.body).sort());}
    var LINK_KEYS=JSON.stringify(['active','component','ingredient_cost_id','line_text','linked_name','location','occurrence','qty','recipe_id','skip','sub_recipe_id','unit','updated_at']);
    function checkUpsert(w,label){
      ok(/\/rest\/v1\/recipe_lines\?on_conflict=recipe_id,line_text,occurrence$/.test(w.u),label+': POST recipe_lines?on_conflict=recipe_id,line_text,occurrence; got '+w.u);
      ok(/resolution=merge-duplicates/.test(w.prefer),label+': Prefer: resolution=merge-duplicates; got '+w.prefer);
      ok(keysOf(w)===LINK_KEYS,label+': exactly the columns of Slice 6 ruling 6, both targets; got '+keysOf(w));
      ok(typeof w.body.updated_at==='string'&&!isNaN(Date.parse(w.body.updated_at)),label+': updated_at is a timestamp');
    }
    var steps=[];
    function step(f){steps.push(f);}

    if(H.scen==='write'){
      // LINK: the not-linked "1⅓ cups cider vinegar", picked by a tap
      step(function(){openRecipe(102);openLink(2);pick('cider vinegar');
        ok(pickId===7,'link: picked by a tap');document.getElementById('lkSave').click();});
      step(function(){
        var w=posts()[0]||{body:{}};
        ok(posts().length===1,'link: one POST, got '+posts().length);
        checkUpsert(w,'link');
        var b=w.body;
        ok(b.location==='Tempest'&&b.recipe_id===102&&b.line_text==='1⅓ cups cider vinegar'&&b.occurrence===1&&b.component===null,'link: recipe, line exactly as written, occurrence 1, no part; got '+JSON.stringify(b));
        ok(Math.abs(b.qty-4/3)<1e-12&&b.qty!==1.333,'link: qty saved UNROUNDED (1⅓, not the 1.333 on screen); got '+b.qty);
        ok(b.unit==='cup'&&b.ingredient_cost_id===7&&b.linked_name==='Cider vinegar'&&b.skip===false&&b.active===true,'link: unit, price row, its name at that moment, skip false, active');
        ok(!shown(document.getElementById('linkModal')),'link: the editor closes once saved');
        ok(/^Cider vinegar · Birite · 1\.333 cup \$1\.37$/.test(lineStates()[2]),'link: the line now shows its cost; got '+JSON.stringify(lineStates()[2]));
        ok(/Linked/.test(toast()),'link: says so');
        // SKIP: "Salt TT"
        openLink(3);document.getElementById('lkSkip').click();
      });
      step(function(){
        var w=posts()[1]||{body:{}};
        checkUpsert(w,'skip');
        var b=w.body;
        ok(b.skip===true&&b.qty===null&&b.unit===null&&b.ingredient_cost_id===null&&b.linked_name===null&&b.line_text==='Salt TT','skip: skip true and no target; got '+JSON.stringify(b));
        ok(lineStates()[3]==='not costed on purpose','skip: the line says not costed on purpose; got '+JSON.stringify(lineStates()[3]));
        // CHANGE: re-open the linked cider line, Change, pick soy, 2 cup
        openLink(2);
        ok(pickId===7,'change: the linked line opens with its pick');
        document.getElementById('pickChange').click();
        ok(pickId===null&&document.getElementById('lkQty').value==='','change: Change clears the pick and the amount');
        pick('soy');document.getElementById('lkQty').value='2';document.getElementById('lkUnit').value='cup';showLinkState();
        document.getElementById('lkSave').click();
      });
      step(function(){
        var w=posts()[2]||{body:{}};
        checkUpsert(w,'change');
        ok(w.body.ingredient_cost_id===8&&w.body.qty===2&&w.body.linked_name==='Soy sauce','change: the new pick and amount; got '+JSON.stringify(w.body));
        ok(rowsFor(102,'1⅓ cups cider vinegar').length===1&&rowsFor(102,'1⅓ cups cider vinegar')[0].ingredient_cost_id===8,'change: still ONE row for the line, now pointing at the new item');
        ok(H.server.length===2,'link + skip + change = 2 rows, got '+H.server.length);
      });
    }

    if(H.scen==='hang'){
      // DOUBLE TAP and the in-flight lock
      step(function(){openRecipe(102);openLink(0);pick('soy');
        H.nextWrite.push('hang');
        var s=document.getElementById('lkSave');s.click();s.click();saveLink();skipLine();});
      step(function(){
        ok(posts().length===1,'double tap: one write, got '+posts().length);
        ['lkQty','lkUnit','pickFilter','pickChange','lkSkip','lkSave','lkCancel'].forEach(function(id){ok(document.getElementById(id).disabled,'in flight: #'+id+' is locked');});
        ok(document.getElementById('pickList').classList.contains('is-saving'),'in flight: the pick list is locked');
        closeLink();
        ok(shown(document.getElementById('linkModal')),'in flight: Cancel / closing does nothing');
        document.getElementById('linkModal').dispatchEvent(new MouseEvent('click',{bubbles:true}));
        ok(shown(document.getElementById('linkModal')),'in flight: a tap outside does nothing');
        changePick();pickItem(7);
        ok(pickId===8,'in flight: the pick cannot be changed');
        showLinkState();
        ok(document.getElementById('lkSave').disabled,'in flight: Save cannot be re-enabled by a redraw');
        var pk=document.getElementById('pickChange');
        ok(/dashed/.test(getComputedStyle(pk).borderStyle)&&getComputedStyle(pk).color!==getComputedStyle(document.getElementById('lkSkip')).borderColor,'css: locked reads as a dashed edge');
        H.release();
      });
      step(function(){
        ok(posts().length===1&&H.server.length===1,'double tap: one row, got '+H.server.length);
        ok(!shown(document.getElementById('linkModal')),'released: saved and closed');
        ok(/needs a conversion Set conversion$/.test(lineStates()[0]),'saved oz against a gal price: needs a conversion (oz is weight); got '+JSON.stringify(lineStates()[0]));
      });
    }

    if(H.scen==='lost'){
      // the write LANDS but its answer is lost: the page looks, finds it, says saved - no second POST
      step(function(){openRecipe(102);openLink(2);pick('cider');H.nextWrite.push('lost');document.getElementById('lkSave').click();});
      step(function(){
        ok(posts().length===1,'lost answer: no second POST, got '+posts().length);
        var rb=H.reqs.filter(function(q){return q.m==='GET'&&/recipe_lines\?/.test(q.u)&&/line_text=eq\./.test(q.u);});
        ok(rb.length===1&&/recipe_id=eq\.102/.test(rb[0].u)&&/occurrence=eq\.1/.test(rb[0].u)&&/location=eq\.Tempest/.test(rb[0].u),'lost answer: the page reads that line back by its key');
        ok(!shown(document.getElementById('linkModal'))&&/Cider vinegar/.test(lineStates()[2]),'lost answer: found landed, so it is saved and shown');
        ok(H.server.length===1,'lost answer: one row');
        // a 502 from a gateway after the row committed: the same
        openLink(1);pick('cider');document.getElementById('lkQty').value='4';document.getElementById('lkUnit').value='tsp';showLinkState();
        H.nextWrite.push('gateway');document.getElementById('lkSave').click();
      });
      step(function(){
        ok(posts().length===2&&H.server.length===2&&!shown(document.getElementById('linkModal')),'gateway 502 after landing: read back, saved, one row');
        ok(/4 tsp/.test(lineStates()[1]),'a two-amounts line saved with the amount the person typed (4 tsp); got '+JSON.stringify(lineStates()[1]));
      });
    }

    if(H.scen==='retry'){
      // DROPPED response AND the read-back fails: the page cannot know, says so, unlocks; the retry is the same upsert -> one row
      step(function(){openRecipe(102);openLink(2);pick('cider');H.nextWrite.push('lost');H.nextGet.push('fail');document.getElementById('lkSave').click();});
      step(function(){
        ok(shown(document.getElementById('linkModal'))&&!document.getElementById('lkSave').disabled,'unconfirmed: the editor stays open and unlocks');
        ok(/Could not confirm/.test(toast())&&/cannot make a second row/.test(toast()),'unconfirmed: says it could not confirm, and that a retry is safe; got '+JSON.stringify(toast()));
        ok(!/Linked/.test(toast()),'unconfirmed: never claims it saved');
        document.getElementById('lkSave').click();
      });
      step(function(){
        var p=posts();
        ok(p.length===2,'retry: a second POST, got '+p.length);
        ok(p.length===2&&p[0].u===p[1].u&&p[0].body.recipe_id===p[1].body.recipe_id&&p[0].body.line_text===p[1].body.line_text&&p[0].body.occurrence===p[1].body.occurrence,'retry: the same upsert key both times');
        ok(H.server.length===1,'DROPPED RESPONSE + RETRY: one row, got '+H.server.length);
        ok(!shown(document.getElementById('linkModal')),'retry: saved and closed');
        // dropped before the table: nothing landed - the page reads back, finds nothing, does not claim it saved
        openLink(3);H.nextWrite.push('drop');document.getElementById('lkSkip').click();
      });
      step(function(){
        ok(shown(document.getElementById('linkModal'))&&rowsFor(102,'Salt TT').length===0,'dropped before the table: not saved, editor open');
        ok(/Not saved|Could not confirm/.test(toast()),'dropped: says not saved; got '+JSON.stringify(toast()));
        document.getElementById('lkSkip').click();
      });
      step(function(){ok(rowsFor(102,'Salt TT').length===1&&H.server.length===2,'dropped then retried: one row');});
    }

    if(H.scen==='reject'){
      step(function(){openRecipe(102);openLink(2);pick('cider');H.nextWrite.push('reject');document.getElementById('lkSave').click();});
      step(function(){
        ok(shown(document.getElementById('linkModal'))&&!document.getElementById('lkSave').disabled&&pickId===7,'refused: editor open, unlocked, pick kept');
        ok(/refused/.test(toast())&&document.getElementById('toast').classList.contains('error'),'refused: an error toast says so');
        ok(H.server.length===0&&posts().length===1,'refused: nothing written, and no automatic retry');
      });
    }

    if(H.scen==='oldlink'||H.scen==='oldfail'){
      step(function(){openRecipe(104);openLink(1);
        var b=document.querySelector('#lkOld .lk-old-btn');b&&b.click();
        if(H.scen==='oldfail'){H.nextWrite.push('ok');H.nextWrite.push('reject');}
        document.getElementById('lkSave').click();});
      step(function(){
        var p=posts()[0]||{body:{}},q=patches()[0]||{body:{},u:''};
        checkUpsert(p,'old link');
        ok(p.body.line_text==='1.5 qt. half & half'&&p.body.qty===1&&p.body.unit==='qt'&&p.body.ingredient_cost_id===1,'old link: saved on the NEW line with the old pick and amount');
        ok(patches().length===1&&/\/rest\/v1\/recipe_lines\?id=eq\.1&location=eq\.Tempest$/.test(q.u),'old link: a second write to the old row, by id; got '+q.u);
        ok(JSON.stringify(Object.keys(q.body).sort())==='["active","updated_at"]'&&q.body.active===false,'old link: it sets active false, nothing else');
        var gone=[].map.call(document.querySelectorAll('#recipeBody .rc-gone .rc-text'),txt);
        if(H.scen==='oldlink')ok(JSON.stringify(gone)==='["old skipped line"]','old link: the old row leaves No longer in the recipe; got '+JSON.stringify(gone));
        else{
          ok(JSON.stringify(gone)==='["1 qt. half & half","old skipped line"]','old link, clear failed: the old row stays under No longer in the recipe; got '+JSON.stringify(gone));
          ok(/old link could not be cleared/.test(toast()),'old link, clear failed: says so on screen; got '+JSON.stringify(toast()));
        }
        ok(/Half & half · Birite · 1 qt/.test(lineStates()[0]),'old link: the new line is linked');
      });
    }

    if(H.scen==='dismiss'){
      step(function(){openRecipe(104);
        var b=document.querySelectorAll('#recipeBody .rc-dismiss')[1];
        H.nextWrite.push('hang');b.click();b.click();dismissLink(5);});
      step(function(){
        ok(patches().length===1,'dismiss: a double tap is one write, got '+patches().length);
        var b=document.querySelector('.rc-dismiss[data-id="5"]');
        ok(b&&b.disabled,'dismiss: its button is locked in flight');
        var q=patches()[0]||{u:'',body:{}};
        ok(/recipe_lines\?id=eq\.5&location=eq\.Tempest$/.test(q.u)&&q.body.active===false,'dismiss: PATCH that row active false');
        H.release();
      });
      step(function(){
        var gone=[].map.call(document.querySelectorAll('#recipeBody .rc-gone .rc-text'),txt);
        ok(JSON.stringify(gone)==='["1 qt. half & half"]','dismiss: it leaves the list; got '+JSON.stringify(gone));
        ok(H.server.length===6&&H.server.filter(function(s){return s.id===5;})[0].active===false,'dismiss: the row is kept, inactive - nothing deleted');
      });
    }


    /* ---- Slice 4: conversions ---- */
    function convPosts(){return H.writes.filter(function(w){return /ingredient_conversions\?/.test(w.u);});}
    function convBtns(){return [].slice.call(document.querySelectorAll('#recipeBody .rc-conv-btn'));}
    function cvShown(){return document.getElementById('convModal').classList.contains('show');}
    function typeConv(q){var e=document.getElementById('cvQty');e.value=q;showConvState();}
    function askShown(){return shown(document.getElementById('cvAsk'));}
    function checkConvPayload(w,want,label){
      var b=(w||{}).body||{};
      ok(JSON.stringify(Object.keys(b).sort())==='["estimate","from_kind","from_qty","from_unit","ingredient_cost_id","location","note","to_qty","to_unit","updated_at"]',label+': exactly the ten fields; got '+JSON.stringify(Object.keys(b).sort()));
      ok(/\/rest\/v1\/ingredient_conversions\?on_conflict=ingredient_cost_id,from_kind$/.test((w||{}).u||''),label+': POST ingredient_conversions?on_conflict=ingredient_cost_id,from_kind; got '+(w||{}).u);
      ok(/resolution=merge-duplicates/.test((w||{}).prefer||''),label+': Prefer resolution=merge-duplicates');
      ok(b.location==='Tempest',label+': location Tempest');
      ok(b.from_qty===1,label+': from_qty 1');
      ok(typeof b.updated_at==='string'&&!isNaN(Date.parse(b.updated_at)),label+': the page sends updated_at');
      for(var k in want)ok(b[k]===want[k],label+': '+k+' = '+JSON.stringify(want[k])+', got '+JSON.stringify(b[k]));
    }
    function noLineWrites(label){ok(!H.writes.some(function(w){return /recipe_lines\?/.test(w.u);}),label+': the conversion window never writes recipe_lines');}

    if(H.scen==='conv'){
      step(function(){
        openRecipe(104);
        var st=lineStates();
        ok(/Macaroni noodles · Cooks · 2 qt needs a conversion Set conversion$/.test(st[3]||''),'conv: 2 qt against a lb price needs a conversion; got '+JSON.stringify(st[3]));
        var b=convBtns()[0];b&&b.click();
        ok(cvShown()&&!shown(document.getElementById('linkModal')),'conv: Set conversion opens the conversion window, not the link editor');
        ok(txt(document.getElementById('cvTitle'))==='Set conversion','conv: titled Set conversion');
        ok(document.getElementById('cvQty').value==='','conv: the answer box opens empty');
        ok(document.getElementById('cvFromUnit').value==='qt'&&document.getElementById('cvToUnit').value==='lb','conv: asks about 1 qt, answered in lb');
        ok(!shown(document.getElementById('cvWas')),'conv: no "Was" when there is no old conversion');
        ok(txt(document.getElementById('cvUsed'))==='Used by 2 lines in 2 recipes: Mac & Cheese, Pasta Salad','conv: used by counts volume lines only, orphans and skips out; got '+JSON.stringify(txt(document.getElementById('cvUsed'))));
        ok(document.getElementById('cvSave').disabled,'conv: Save is off with no answer');
        typeConv('0');ok(document.getElementById('cvSave').disabled,'conv: a zero answer cannot be saved');
        typeConv('-1');ok(document.getElementById('cvSave').disabled,'conv: a negative answer cannot be saved');
        typeConv('0.8');ok(!document.getElementById('cvSave').disabled,'conv: a real answer can');
        document.getElementById('cvNote').value='  cooked weight ';
        H.nextWrite.push('hang');
        document.getElementById('cvSave').click();document.getElementById('cvSave').click();saveConv();writeConv();
      });
      step(function(){
        ok(convPosts().length===1,'conv: a double tap (and direct calls) make one write, got '+convPosts().length);
        ['cvFromUnit','cvQty','cvToUnit','cvEst','cvNote','cvCancel','cvSave'].forEach(function(id){ok(document.getElementById(id).disabled,'conv: '+id+' locked in flight');});
        closeConv();ok(cvShown(),'conv: cannot be closed while saving');
        H.release();
      });
      step(function(){
        checkConvPayload(convPosts()[0],{ingredient_cost_id:4,from_kind:'volume',from_unit:'qt',to_qty:0.8,to_unit:'lb',estimate:false,note:'cooked weight'},'conv payload');
        ok(H.convs.length===1,'conv: one row');
        ok(!cvShown(),'conv: saved and closed');
        ok(/Conversion saved/.test(toast()),'conv: says saved; got '+JSON.stringify(toast()));
        var st=lineStates();
        ok(/2 qt \$2\.40 via 1 qt = 0\.8 lb as bought Change conversion$/.test(st[3]||''),'conv: Mac & Cheese costs at once, $2.40; got '+JSON.stringify(st[3]));
        closeRecipe();openRecipe(106);st=lineStates();
        ok(/1 cup \$0\.30 via 1 qt = 0\.8 lb as bought/.test(st[0]||''),'conv: Pasta Salad costs too, $0.30; got '+JSON.stringify(st[0]));
        ok(/1 lb \$1\.50$/.test(st[1]||''),'conv: the weight line is untouched; got '+JSON.stringify(st[1]));
        noLineWrites('conv');
      });
    }

    if(H.scen==='convask'){
      step(function(){
        openRecipe(104);
        ok(/2 qt \$2\.40 via 1 qt = 0\.8 lb as bought · estimate Change conversion$/.test(lineStates()[3]||''),'convask: costed through the stored conversion, marked estimate; got '+JSON.stringify(lineStates()[3]));
        convBtns()[0].click();
        ok(txt(document.getElementById('cvTitle'))==='Change conversion','convask: titled Change conversion');
        ok(txt(document.getElementById('cvWas'))==='Was: 1 qt = 0.8 lb as bought · estimate','convask: shows the old one as words');
        ok(document.getElementById('cvQty').value==='','convask: the answer box opens EMPTY even with an old row');
        typeConv('8');saveConv();
        ok(askShown()&&txt(document.getElementById('cvAskText'))==="That's 10× the old conversion (1 qt = 0.8 lb). Save anyway?",'convask: 10x asks; got '+JSON.stringify(txt(document.getElementById('cvAskText'))));
        ok(!shown(document.getElementById('cvBtns')),'convask: Save/Cancel hidden while asking');
        saveConv();
        typeConv('9');
        ok(!askShown()&&shown(document.getElementById('cvBtns')),'convask: changing the number takes the ask away (it was about the old number)');
        typeConv('8');saveConv();
        document.getElementById('cvAskBack').click();
      });
      step(function(){
        ok(convPosts().length===0&&!askShown()&&cvShown(),'convask: Go back writes nothing and keeps the window');
        typeConv('0.08');saveConv();
        ok(askShown()&&/^That's about a 10× drop from the old conversion \(1 qt = 0\.8 lb\)\. Save anyway\?$/.test(txt(document.getElementById('cvAskText'))),'convask: 1/10 asks; got '+JSON.stringify(txt(document.getElementById('cvAskText'))));
        document.getElementById('cvAskBack').click();
        typeConv('7.2');saveConv();
        ok(!askShown(),'convask: a 9x change does not ask');
      });
      step(function(){
        ok(convPosts().length===1&&!cvShown(),'convask: 9x saved without asking');
        checkConvPayload(convPosts()[0],{ingredient_cost_id:4,from_kind:'volume',from_unit:'qt',to_qty:7.2,to_unit:'lb',estimate:true,note:'dry'},'convask payload');
        ok(H.convs.length===1&&H.convs[0].id===900&&H.convs[0].to_qty===7.2,'convask: a change overwrites the same row');
        convBtns()[0].click();typeConv('80');saveConv();
        ok(askShown()&&/^That's 11×/.test(txt(document.getElementById('cvAskText'))),'convask: asks against the new old row (80 vs 7.2)');
        document.getElementById('cvAskYes').click();
      });
      step(function(){
        ok(convPosts().length===2&&!cvShown()&&H.convs.length===1&&H.convs[0].to_qty===80,'convask: Save anyway saves, still one row');
        noLineWrites('convask');
      });
    }

    if(H.scen==='convlost'){
      step(function(){openRecipe(104);convBtns()[0].click();typeConv('0.8');H.nextWrite.push('lost');document.getElementById('cvSave').click();});
      step(function(){
        var rb=H.reqs.filter(function(q){return q.m==='GET'&&/ingredient_conversions\?/.test(q.u)&&/ingredient_cost_id=eq\./.test(q.u);});
        ok(convPosts().length===1&&rb.length===1&&/ingredient_cost_id=eq\.4/.test(rb[0].u)&&/from_kind=eq\.volume/.test(rb[0].u)&&/location=eq\.Tempest/.test(rb[0].u),'convlost: a lost answer is read back by its key, no second POST');
        ok(!cvShown()&&/Conversion saved/.test(toast())&&H.convs.length===1,'convlost: found landed, so saved');
        convBtns()[0].click();typeConv('0.9');H.nextWrite.push('lost');H.nextConvGet.push('fail');document.getElementById('cvSave').click();
      });
      step(function(){
        ok(cvShown()&&!document.getElementById('cvSave').disabled,'convlost: unconfirmed - window open and unlocked');
        ok(/Could not confirm/.test(toast())&&/cannot make a second row/.test(toast()),'convlost: says it could not confirm, retry is safe; got '+JSON.stringify(toast()));
        document.getElementById('cvSave').click();
      });
      step(function(){
        var p=convPosts();
        ok(p.length===3&&p[1].u===p[2].u&&p[1].body.ingredient_cost_id===p[2].body.ingredient_cost_id&&p[1].body.from_kind===p[2].body.from_kind,'convlost: the retry is the same upsert key');
        ok(H.convs.length===1&&!cvShown(),'DROPPED RESPONSE + RETRY: one conversion row, got '+H.convs.length);
        convBtns()[0].click();typeConv('1');H.nextWrite.push('reject');document.getElementById('cvSave').click();
      });
      step(function(){
        ok(cvShown()&&!document.getElementById('cvSave').disabled&&document.getElementById('cvQty').value==='1','convlost: refused - window open, unlocked, answer kept');
        ok(/refused/.test(toast())&&document.getElementById('toast').classList.contains('error'),'convlost: refused says so in an error toast');
        ok(convPosts().length===4&&H.convs[0].to_qty===0.9,'convlost: refused wrote nothing, no automatic retry');
        noLineWrites('convlost');
      });
    }

    if(H.scen==='convstale'){
      step(function(){
        openRecipe(104);
        var s3=lineStates()[3]||'';
        ok(/conversion no longer matches — was lb, now case Fix conversion$/.test(s3)&&!/\$/.test(s3),'convstale: pack changed kind - no longer matches, was lb now case, no cost; got '+JSON.stringify(s3));
        closeRecipe();openRecipe(106);
        ok(/conversion no longer matches/.test(lineStates()[0]||''),'convstale: every line relying on it, in every recipe');
        convBtns()[0].click();
        ok(txt(document.getElementById('cvTitle'))==='Fix conversion','convstale: titled Fix conversion');
        ok(txt(document.getElementById('cvWas'))==='Was: 1 qt = 0.8 lb as bought · estimate','convstale: shows the old one as words');
        ok(document.getElementById('cvQty').value===''&&document.getElementById('cvToUnit').value==='case','convstale: answer empty, unit set to the new pack unit');
        ok(!document.getElementById('cvEst').checked&&document.getElementById('cvNote').value==='','convstale: a stale estimate and note are not carried over');
        document.getElementById('cvFromUnit').value='qt';typeConv('0.05');saveConv();
      });
      step(function(){
        ok(!askShown()&&convPosts().length===1,'convstale: a fix across kinds is not compared, so it does not ask');
        checkConvPayload(convPosts()[0],{ingredient_cost_id:4,from_kind:'volume',from_unit:'qt',to_qty:0.05,to_unit:'case',estimate:false,note:null},'convstale payload');
        ok(H.convs.length===1&&H.convs[0].id===900,'convstale: Fix overwrites the same key');
        ok(/1 cup \$/.test(lineStates()[0]||'')&&!/no longer matches/.test(lineStates()[0]||''),'convstale: costs again after the fix; got '+JSON.stringify(lineStates()[0]));
        noLineWrites('convstale');
      });
    }

    if(H.scen==='convoz'){
      openRecipe(104);
      ok(/2 qt \$2\.40 via 1 qt = 0\.8 lb as bought/.test(lineStates()[3]||''),'convoz: a pack re-entered within its kind (lb -> oz) still costs; got '+JSON.stringify(lineStates()[3]));
      closeRecipe();
    }

    /* ---- Slice 5a: the numbers, Makes and Portion ---- */
    function yPosts(){return H.writes.filter(function(w){return /recipe_yields\?/.test(w.u);});}
    function ymShown(){return document.getElementById('yieldModal').classList.contains('show');}
    function ymSet(q,u,pq,pu,e){
      document.getElementById('ymQty').value=q;document.getElementById('ymUnit').value=u;
      document.getElementById('ymPQty').value=pq;document.getElementById('ymPUnit').value=pu;
      if(e!==undefined)document.getElementById('ymEst').checked=e;
      showYieldState();
    }
    function kids(el){return el?[].map.call(el.children,txt).join(' '):'';}
    function totalTxt(){return kids(document.getElementById('rcTotal'));}
    function perTxt(){return txt(document.querySelector('#rcTotal .rc-total-per'));}
    function makesTxt(){return kids(document.getElementById('rcMakes')).replace(/ Edit$/,'');}
    function listRow(name){
      var rs=document.querySelectorAll('#listBody .ing-row');
      for(var i=0;i<rs.length;i++)if(txt(rs[i].querySelector('.ing-name'))===name)return rs[i];
      return null;
    }
    function rowPer(name){return txt((listRow(name)||document).querySelector('.ing-per'));}
    function rowPack(name){return txt((listRow(name)||document).querySelector('.ing-pack'));}
    function checkYieldPayload(w,want,label){
      var b=(w||{}).body||{};
      ok(JSON.stringify(Object.keys(b).sort())==='["location","portion_qty","portion_unit","recipe_id","updated_at","yield_estimate","yield_qty","yield_unit"]',label+': exactly the eight fields; got '+JSON.stringify(Object.keys(b).sort()));
      ok(/\/rest\/v1\/recipe_yields\?on_conflict=recipe_id$/.test((w||{}).u||''),label+': POST recipe_yields?on_conflict=recipe_id; got '+(w||{}).u);
      ok(/resolution=merge-duplicates/.test((w||{}).prefer||''),label+': Prefer resolution=merge-duplicates');
      ok(b.location==='Tempest',label+': location Tempest');
      ok(typeof b.updated_at==='string'&&!isNaN(Date.parse(b.updated_at)),label+': the page sends updated_at');
      for(var k in want)ok(b[k]===want[k],label+': '+k+' = '+JSON.stringify(want[k])+', got '+JSON.stringify(b[k]));
    }
    function onlyYieldWrites(label){ok(H.writes.every(function(w){return /recipe_yields\?/.test(w.u)&&w.m==='POST';}),label+': the Makes window writes recipe_yields only, by POST');}

    if(H.scen==='yield'){
      step(function(){
        ok(txt(document.getElementById('countTag'))==='4 recipes · 1 complete · 1 started','ylist: heading 4 recipes · 1 complete · 1 started; got '+JSON.stringify(txt(document.getElementById('countTag'))));
        ok(rowPack('Pasta Salad')==='Side · Garde · $1.81 batch','ylist: Pasta Salad shows its batch to the cent, the unrounded sum ($1.8054); got '+JSON.stringify(rowPack('Pasta Salad')));
        ok(!listRow('Pasta Salad').querySelector('.ing-per'),'ylist: no per-unit line before Makes is set');
        ok(/^Side · Saute · \$3\.41 so far · 5 of 7 lines not costed$/.test(rowPack('Mac & Cheese')),'ylist: Mac & Cheese is started, so far; got '+JSON.stringify(rowPack('Mac & Cheese')));
        ok(/^Sauce · not started · 4 lines$/.test(rowPack('Chilorio Sauce')),'ylist: Chilorio not started; got '+JSON.stringify(rowPack('Chilorio Sauce')));
        openRecipe(106);
        ok(totalTxt()==='$1.81 batch Set Makes to see the cost per unit.','yield: complete, no Makes yet, the orphan line left out; got '+JSON.stringify(totalTxt()));
        ok(!/estimate/.test(totalTxt()),'yield: no estimate when nothing is guessed');
        ok(makesTxt()==='Makes — not set','yield: Makes — not set; got '+JSON.stringify(makesTxt()));
        document.getElementById('rcMakesEdit').click();
        ok(ymShown(),'yield: Edit opens the Makes window');
        ok(document.getElementById('ymQty').value===''&&document.getElementById('ymUnit').value===''&&!document.getElementById('ymEst').checked,'yield: opens empty, never a suggested number');
        ok(document.getElementById('ymSave').disabled,'yield: Save is off with nothing to save');
        ymSet('1','','','');
        ok(txt(document.getElementById('ymMsg'))==='Makes needs a unit as well as an amount.'&&document.getElementById('ymSave').disabled,'yield: an amount with no unit is stopped, in words; got '+JSON.stringify(txt(document.getElementById('ymMsg'))));
        ymSet('','qt','','');
        ok(txt(document.getElementById('ymMsg'))==='Makes needs an amount as well as a unit.'&&document.getElementById('ymSave').disabled,'yield: a unit with no amount is stopped');
        ymSet('0','qt','','');
        ok(document.getElementById('ymSave').disabled,'yield: a zero amount is stopped');
        ymSet('1','qt','2','');
        ok(txt(document.getElementById('ymMsg'))==='Portion needs a unit as well as an amount.'&&document.getElementById('ymSave').disabled,'yield: a half portion is stopped');
        saveYield();
        ok(yPosts().length===0,'yield: a half pair is never sent, even by a direct call');
        ymSet('1','qt','2','fl oz');
        ok(!document.getElementById('ymSave').disabled,'yield: a whole pair can be saved');
        H.nextWrite.push('hang');
        document.getElementById('ymSave').click();document.getElementById('ymSave').click();saveYield();
      });
      step(function(){
        ok(yPosts().length===1,'yield: a double tap (and a direct call) make one write, got '+yPosts().length);
        ['ymQty','ymUnit','ymEst','ymPQty','ymPUnit','ymCancel','ymSave'].forEach(function(id){ok(document.getElementById(id).disabled,'yield: '+id+' locked in flight');});
        closeYield();ok(ymShown(),'yield: cannot be closed while saving');
        H.release();
      });
      step(function(){
        checkYieldPayload(yPosts()[0],{recipe_id:106,yield_qty:1,yield_unit:'qt',yield_estimate:false,portion_qty:2,portion_unit:'fl oz'},'yield payload');
        ok(H.yields.length===1,'yield: one row');
        ok(!ymShown()&&/Makes and portion saved/.test(toast()),'yield: saved, closed, says so; got '+JSON.stringify(toast()));
        ok(makesTxt()==='Makes 1 qt Portion 2 fl oz','yield: Makes and Portion shown; got '+JSON.stringify(makesTxt()));
        ok(perTxt()==='$1.81 / qt · $0.11 / 2 fl oz portion','yield: per qt and per portion, to the cent; got '+JSON.stringify(perTxt()));
        ok(totalTxt()==='$1.81 batch · makes 1 qt $1.81 / qt · $0.11 / 2 fl oz portion','yield: the whole total; got '+JSON.stringify(totalTxt()));
        closeRecipe();
        ok(rowPer('Pasta Salad')==='$1.81 / qt · $0.11 / 2 fl oz portion','ylist: the list shows the per-unit line at once; got '+JSON.stringify(rowPer('Pasta Salad')));
        ok(rowPack('Pasta Salad')==='Side · Garde · $1.81 batch · makes 1 qt','ylist: and the batch; got '+JSON.stringify(rowPack('Pasta Salad')));
        // an incomplete recipe with Makes set: never a per-unit figure
        openRecipe(104);
        document.getElementById('rcMakesEdit').click();
        ymSet('2','qt','1','cup',true);
        document.getElementById('ymSave').click();
      });
      step(function(){
        checkYieldPayload(yPosts()[1],{recipe_id:104,yield_qty:2,yield_unit:'qt',yield_estimate:true,portion_qty:1,portion_unit:'cup'},'yield payload (Mac)');
        ok(H.yields.length===2,'yield: a second recipe, a second row');
        ok(makesTxt()==='Makes 2 qt · estimate Portion 1 cup','yield: Makes marked estimate; got '+JSON.stringify(makesTxt()));
        ok(!document.querySelector('#rcTotal .rc-total-per'),'yield: no per-unit line while incomplete');
        ok(!/\/ qt|portion/.test(totalTxt()),'yield: no per qt or portion figure while incomplete; got '+JSON.stringify(totalTxt()));
        ok(/Cost per qt shows when every line is costed\./.test(totalTxt()),'yield: says when it will show');
        ok(/^\$3\.41 so far · 5 of 7 lines not costed · estimate/.test(totalTxt()),'yield: so far, with the estimate yield marked; got '+JSON.stringify(totalTxt()));
        closeRecipe();
        ok(!listRow('Mac & Cheese').querySelector('.ing-per')&&!/\/ qt/.test(txt(listRow('Mac & Cheese'))),'ylist: no per-unit figure on the list while incomplete; got '+JSON.stringify(txt(listRow('Mac & Cheese'))));
        ok(txt(document.getElementById('countTag'))==='4 recipes · 1 complete · 1 started','ylist: counts unchanged by Makes');
        // Pasta: tick estimate, portion by weight against a yield by volume
        openRecipe(106);
        document.getElementById('rcMakesEdit').click();
        ok(document.getElementById('ymQty').value==='1'&&document.getElementById('ymUnit').value==='qt'&&document.getElementById('ymPQty').value==='2'&&document.getElementById('ymPUnit').value==='fl oz','yield: reopens with what is saved');
        ok(document.getElementById('ymSave').disabled,'yield: unchanged, Save is off');
        ymSet('1','qt','4','oz',true);
        document.getElementById('ymSave').click();
      });
      step(function(){
        checkYieldPayload(yPosts()[2],{recipe_id:106,yield_qty:1,yield_unit:'qt',yield_estimate:true,portion_qty:4,portion_unit:'oz'},'yield payload (other kind)');
        ok(H.yields.length===2,'yield: saving again lands on the same row');
        ok(perTxt()==='$1.81 / qt · estimate','yield: per qt, marked estimate, no portion money; got '+JSON.stringify(perTxt()));
        ok(/portion: needs a conversion — Pasta Salad is made by the qt/.test(totalTxt()),'yield: an oz portion of a qt yield needs a conversion; got '+JSON.stringify(totalTxt()));
        ok(/Includes an estimate: the yield$/.test(totalTxt()),'yield: names what is guessed; got '+JSON.stringify(totalTxt()));
        // clear both pairs: nulls, and the estimate goes with Makes
        document.getElementById('rcMakesEdit').click();
        ymSet('','','','');
        ok(!document.getElementById('ymSave').disabled,'yield: clearing what is saved can be saved');
        document.getElementById('ymSave').click();
      });
      step(function(){
        checkYieldPayload(yPosts()[3],{recipe_id:106,yield_qty:null,yield_unit:null,yield_estimate:false,portion_qty:null,portion_unit:null},'yield payload (cleared)');
        ok(H.yields.length===2,'yield: cleared, the row is kept - nothing deleted');
        ok(makesTxt()==='Makes — not set','yield: back to not set; got '+JSON.stringify(makesTxt()));
        ok(totalTxt()==='$1.81 batch Set Makes to see the cost per unit.','yield: back to the batch alone; got '+JSON.stringify(totalTxt()));
        onlyYieldWrites('yield');
      });
    }

    if(H.scen==='ylost'){
      step(function(){
        openRecipe(106);document.getElementById('rcMakesEdit').click();
        ymSet('1','qt','','');
        H.nextWrite.push('drop');
        document.getElementById('ymSave').click();
      });
      step(function(){
        ok(H.yields.length===0,'ylost: a dropped write wrote nothing');
        ok(/Could not confirm the save\. Tap Save to try again — it cannot make a second row\./.test(toast()),'ylost: says it could not confirm; got '+JSON.stringify(toast()));
        ok(ymShown()&&!document.getElementById('ymSave').disabled,'ylost: the window stays, unlocked, to try again');
        H.nextWrite.push('lost');
        document.getElementById('ymSave').click();
      });
      step(function(){
        ok(yPosts().length===2,'ylost: the retry is a second POST');
        ok(H.yields.length===1,'ylost: lost answer, read back - one row, got '+H.yields.length);
        ok(!ymShown()&&/Makes and portion saved/.test(toast()),'ylost: the read-back confirms it; got '+JSON.stringify(toast()));
        ok(perTxt()==='$1.81 / qt','ylost: and the page shows it; got '+JSON.stringify(perTxt()));
        onlyYieldWrites('ylost');
      });
    }

    if(H.scen==='yreject'){
      step(function(){
        openRecipe(106);document.getElementById('rcMakesEdit').click();
        ymSet('1','qt','','');
        H.nextWrite.push('reject');
        document.getElementById('ymSave').click();
      });
      step(function(){
        ok(H.yields.length===0,'yreject: a refused write writes nothing');
        ok(/Not saved — the server refused it\. Nothing changed\./.test(toast()),'yreject: says so; got '+JSON.stringify(toast()));
        ok(ymShown()&&!document.getElementById('ymSave').disabled,'yreject: the window stays, unlocked');
        closeYield();
        ok(makesTxt()==='Makes — not set','yreject: nothing shown as saved');
        onlyYieldWrites('yreject');
      });
    }


    /* ---- Slice 5b: a recipe's own conversions ---- */
    function rPosts(){return H.writes.filter(function(w){return /recipe_conversions\?/.test(w.u);});}
    function rcvShown(){return document.getElementById('rconvModal').classList.contains('show');}
    function rcvType(q,u){var e=document.getElementById('rcvQty');e.value=q;if(u!==undefined)document.getElementById('rcvToUnit').value=u;showRconvState();}
    function rcvAsk(){return shown(document.getElementById('rcvAsk'))?txt(document.getElementById('rcvAskText')):'';}
    function rconvList(){var el=document.getElementById('rcRconvs');return el?[].map.call(el.children,kids).join(' '):'';}
    function portionLine(){return kids(document.querySelector('#rcTotal .rc-portion'));}
    function portionBtn(){return document.querySelector('#rcTotal .rc-portion button');}
    function listBtn(i){return document.querySelectorAll('#rcRconvs .rc-rconv button')[i||0];}
    function rcvVal(id){return document.getElementById(id).value;}
    function checkRconvPayload(w,want,label){
      var b=(w||{}).body||{};
      ok(JSON.stringify(Object.keys(b).sort())==='["estimate","from_kind","from_qty","from_unit","location","note","recipe_id","to_qty","to_unit","updated_at"]',label+': exactly the ten fields; got '+JSON.stringify(Object.keys(b).sort()));
      ok(/\/rest\/v1\/recipe_conversions\?on_conflict=recipe_id,from_kind$/.test((w||{}).u||''),label+': POST recipe_conversions?on_conflict=recipe_id,from_kind; got '+(w||{}).u);
      ok(/resolution=merge-duplicates/.test((w||{}).prefer||''),label+': Prefer resolution=merge-duplicates');
      ok(b.location==='Tempest',label+': location Tempest');
      ok(b.to_qty===1,label+': to_qty 1 (the yield side)');
      ok(typeof b.updated_at==='string'&&!isNaN(Date.parse(b.updated_at)),label+': the page sends updated_at');
      for(var k in want)ok(b[k]===want[k],label+': '+k+' = '+JSON.stringify(want[k])+', got '+JSON.stringify(b[k]));
    }
    function onlyRconvWrites(label){ok(rPosts().length&&H.writes.filter(function(w){return !/recipe_yields\?/.test(w.u);}).every(function(w){return /recipe_conversions\?/.test(w.u)&&w.m==='POST';}),label+': the conversion window writes recipe_conversions only, by POST');}

    if(H.scen==='rconv'){
      step(function(){
        ok(rowPer('Pasta Salad')==='$1.81 / qt','rconv: before, the list shows no portion money for an oz portion; got '+JSON.stringify(rowPer('Pasta Salad')));
        openRecipe(106);
        ok(/^portion: needs a conversion — Pasta Salad is made by the qt Set conversion$/.test(portionLine()),'rconv: the portion needs a conversion, with Set conversion; got '+JSON.stringify(portionLine()));
        ok(!!document.getElementById('rcAddConv'),'rconv: ＋ Add a conversion shows when Makes is set');
        portionBtn().click();
        ok(rcvShown()&&!document.getElementById('convModal').classList.contains('show'),'rconv: Set conversion opens the recipe conversion window alone');
        ok(txt(document.getElementById('rcvTitle'))==='Set conversion','rconv: titled Set conversion');
        ok(rcvVal('rcvQty')==='','rconv: the answer box opens empty on Set');
        ok(rcvVal('rcvFromUnit')==='qt'&&rcvVal('rcvToUnit')==='oz','rconv: asks about 1 qt, answered in oz (the portion unit)');
        ok(txt(document.getElementById('rcvQ'))==='How much does'&&txt(document.getElementById('rcvOf'))==='of Pasta Salad weigh?','rconv: the weight question');
        ok(txt(document.getElementById('rcvUsed'))==="Used for this recipe's portion (2 oz).",'rconv: used for the portion; got '+JSON.stringify(txt(document.getElementById('rcvUsed'))));
        ok([].every.call(document.getElementById('rcvToUnit').options,function(o){return !o.value||RecipeMath.measureOf(o.value)!=='volume';}),'rconv: the answer offers no unit of the yield kind');
        ok(document.getElementById('rcvSave').disabled,'rconv: Save is off with no answer');
        rcvType('0');ok(document.getElementById('rcvSave').disabled,'rconv: zero cannot be saved');
        rcvType('2.1','lb');ok(!document.getElementById('rcvSave').disabled,'rconv: a real answer can');
        H.nextWrite.push('hang');
        document.getElementById('rcvSave').click();document.getElementById('rcvSave').click();saveRconv();writeRconv();
      });
      step(function(){
        ok(rPosts().length===1,'rconv: a double tap (and direct calls) make one write, got '+rPosts().length);
        ['rcvFromUnit','rcvQty','rcvToUnit','rcvEst','rcvNote','rcvCancel','rcvSave'].forEach(function(id){ok(document.getElementById(id).disabled,'rconv: '+id+' locked in flight');});
        closeRconv();ok(rcvShown(),'rconv: cannot be closed while saving');
        H.release();
      });
      step(function(){
        checkRconvPayload(rPosts()[0],{recipe_id:106,from_kind:'weight',from_qty:2.1,from_unit:'lb',to_unit:'qt',estimate:false,note:null},'rconv payload');
        ok(H.rconvs.length===1,'rconv: one row');
        ok(!rcvShown()&&/Conversion saved/.test(toast()),'rconv: saved, closed, says so; got '+JSON.stringify(toast()));
        ok(perTxt()==='$1.81 / qt · $0.11 / 2 oz portion · via 1 qt = 2.1 lb as made','rconv: an oz portion of a qt recipe costs to the cent ($0.1075); got '+JSON.stringify(perTxt()));
        ok(rconvList()==='1 qt = 2.1 lb as made Change ＋ Add a conversion','rconv: listed under Makes; got '+JSON.stringify(rconvList()));
        ok(!/estimate/.test(totalTxt()),'rconv: no estimate');
        closeRecipe();
        ok(rowPer('Pasta Salad')==='$1.81 / qt · $0.11 / 2 oz portion · via 1 qt = 2.1 lb as made','rconv: and on the list; got '+JSON.stringify(rowPer('Pasta Salad')));
        openRecipe(104);
        document.getElementById('rcAddConv').click();
        ok(txt(document.getElementById('rcvTitle'))==='Add a conversion'&&rcvVal('rcvQty')===''&&rcvVal('rcvToUnit')==='','rconv: Add opens empty, no unit picked');
        ok(txt(document.getElementById('rcvOf'))==='of Mac & Cheese?','rconv: a neutral question before a unit is picked');
        rcvType('2');ok(document.getElementById('rcvSave').disabled,'rconv: no unit, no Save');
        rcvType('2','lb');document.getElementById('rcvNote').value='  cooled ';
        document.getElementById('rcvSave').click();
      });
      step(function(){
        checkRconvPayload(rPosts()[1],{recipe_id:104,from_kind:'weight',from_qty:2,from_unit:'lb',to_unit:'qt',note:'cooled'},'rconv payload (Mac)');
        ok(H.rconvs.length===2,'rconv: another recipe, another row');
        ok(portionLine()==='portion: costs through 1 qt = 2 lb as made, and shows when every line is costed','rconv: incomplete - says how it will cost; got '+JSON.stringify(portionLine()));
        ok(!/\$/.test(portionLine())&&!document.querySelector('#rcTotal .rc-total-per'),'rconv: no portion figure while incomplete');
        closeRecipe();openRecipe(106);
        document.getElementById('rcAddConv').click();
        rcvType('','oz');
        ok(txt(document.getElementById('rcvTitle'))==='Change conversion'&&txt(document.getElementById('rcvWas'))==='Was: 1 qt = 2.1 lb as made','rconv: Add with a kind that has a row becomes a Change; got '+JSON.stringify(txt(document.getElementById('rcvTitle'))));
        ok(rcvVal('rcvQty')==='','rconv: the answer box stays empty');
        closeRconv();
        onlyRconvWrites('rconv');
      });
    }

    if(H.scen==='rconvask'){
      step(function(){
        openRecipe(106);
        ok(rconvList()==='1 qt = 2.1 lb as made · estimate Change ＋ Add a conversion','rconvask: an estimated row is marked; got '+JSON.stringify(rconvList()));
        ok(/ · via 1 qt = 2\.1 lb as made · estimate$/.test(perTxt()),'rconvask: the portion is marked estimate; got '+JSON.stringify(perTxt()));
        ok(/Includes an estimate: the recipe's conversion$/.test(totalTxt()),'rconvask: names the recipe conversion; got '+JSON.stringify(totalTxt()));
        listBtn(0).click();
        ok(txt(document.getElementById('rcvTitle'))==='Change conversion','rconvask: Change');
        ok(rcvVal('rcvQty')==='','rconvask: the answer box opens EMPTY on Change');
        ok(document.getElementById('rcvEst').checked&&rcvVal('rcvNote')==='cooled'&&rcvVal('rcvToUnit')==='lb','rconvask: estimate and note carry over on Change');
        rcvType('21');saveRconv();
        ok(rcvAsk()==="That's 10× the old conversion (1 qt = 2.1 lb). Save anyway?",'rconvask: 10x heavier asks as 10x; got '+JSON.stringify(rcvAsk()));
        ok(!shown(document.getElementById('rcvBtns')),'rconvask: Save/Cancel hidden while asking');
        rcvType('20');ok(rcvAsk()===''&&shown(document.getElementById('rcvBtns')),'rconvask: changing the number takes the ask away');
        rcvType('21');saveRconv();document.getElementById('rcvAskBack').click();
      });
      step(function(){
        ok(rPosts().length===0&&rcvAsk()===''&&rcvShown(),'rconvask: Go back writes nothing and keeps the window');
        rcvType('0.21');saveRconv();
        ok(rcvAsk()==="That's about a 10× drop from the old conversion (1 qt = 2.1 lb). Save anyway?",'rconvask: 1/10 asks; got '+JSON.stringify(rcvAsk()));
        document.getElementById('rcvAskBack').click();
        rcvType('18.9');saveRconv();
        ok(rcvAsk()==='','rconvask: 9x does not ask');
      });
      step(function(){
        checkRconvPayload(rPosts()[0],{recipe_id:106,from_kind:'weight',from_qty:18.9,from_unit:'lb',to_unit:'qt',estimate:true,note:'cooled'},'rconvask payload');
        ok(H.rconvs.length===1,'rconvask: same row');
        listBtn(0).click();rcvType('189');saveRconv();
        ok(/^That's 10×/.test(rcvAsk()),'rconvask: asks again');
        document.getElementById('rcvAskYes').click();
      });
      step(function(){
        ok(rPosts().length===2&&rPosts()[1].body.from_qty===189,'rconvask: Save anyway saves');
        ok(H.rconvs.length===1&&Number(H.rconvs[0].from_qty)===189,'rconvask: still one row');
        onlyRconvWrites('rconvask');
      });
    }

    if(H.scen==='rconvlost'){
      step(function(){
        openRecipe(106);portionBtn().click();rcvType('2.1','lb');
        H.nextWrite.push('drop');document.getElementById('rcvSave').click();
      });
      step(function(){
        ok(H.rconvs.length===0,'rconvlost: a dropped write wrote nothing');
        ok(/Could not confirm the save\. Tap Save to try again — it cannot make a second row\./.test(toast()),'rconvlost: says it could not confirm; got '+JSON.stringify(toast()));
        ok(rcvShown()&&!document.getElementById('rcvSave').disabled,'rconvlost: the window stays, unlocked');
        H.nextWrite.push('lost');document.getElementById('rcvSave').click();
      });
      step(function(){
        ok(rPosts().length===2&&H.rconvs.length===1,'rconvlost: retry, lost answer read back - one row, got '+H.rconvs.length);
        ok(!rcvShown()&&/Conversion saved/.test(toast()),'rconvlost: the read-back confirms it');
        listBtn(0).click();rcvType('2.5');
        H.nextWrite.push('reject');document.getElementById('rcvSave').click();
      });
      step(function(){
        ok(/Not saved — the server refused it\. Nothing changed\./.test(toast()),'rconvlost: a refusal says so; got '+JSON.stringify(toast()));
        ok(Number(H.rconvs[0].from_qty)===2.1&&rcvShown(),'rconvlost: a refused write writes nothing');
        closeRconv();
        onlyRconvWrites('rconvlost');
      });
    }

    if(H.scen==='rconvstale'){
      step(function(){
        openRecipe(106);
        ok(perTxt()==='$1.81 / qt · $0.23 / 1 each portion · via 1 qt = 8 each as made · estimate','rconvstale: a count portion (an estimated row) through a count row; got '+JSON.stringify(perTxt()));
        document.getElementById('rcMakesEdit').click();
        ymSet('1','gal','1','each');
        ok(txt(document.getElementById('ymNote'))==='','rconvstale: a change within the kind (qt -> gal) shows no notice');
        ymSet('2','lb','1','each');
        ok(txt(document.getElementById('ymNote'))==='This recipe has a conversion tied to qt (1 qt = 8 each). Making it by the lb stops that conversion counting until you fix it.','rconvstale: a kind change warns in words; got '+JSON.stringify(txt(document.getElementById('ymNote'))));
        ok(!document.getElementById('ymSave').disabled,'rconvstale: the notice never blocks Save');
        document.getElementById('ymSave').click();
      });
      step(function(){
        ok(rconvList()==='1 qt = 8 each · no longer matches the yield — was qt, now lb Fix conversion ＋ Add a conversion','rconvstale: the row no longer matches; got '+JSON.stringify(rconvList()));
        ok(portionLine()==='portion: conversion no longer matches — was qt, now lb Fix conversion','rconvstale: the portion says so; got '+JSON.stringify(portionLine()));
        ok(perTxt()==='$0.90 / lb','rconvstale: it counts for nothing - no portion figure; got '+JSON.stringify(perTxt()));
        portionBtn().click();
        ok(txt(document.getElementById('rcvTitle'))==='Fix conversion'&&rcvVal('rcvQty')===''&&!document.getElementById('rcvEst').checked,'rconvstale: Fix opens empty, the estimate not carried');
        ok(rcvVal('rcvFromUnit')==='lb'&&rcvVal('rcvToUnit')==='each'&&txt(document.getElementById('rcvQ'))==='How many are in','rconvstale: asks how many in 1 lb');
        rcvType('4');saveRconv();
        ok(rcvAsk()==='','rconvstale: a Fix across kinds does not ask');
      });
      step(function(){
        checkRconvPayload(rPosts()[0],{recipe_id:106,from_kind:'each',from_qty:4,from_unit:'each',to_unit:'lb',estimate:false,note:null},'rconvstale payload');
        ok(H.rconvs.length===1&&H.rconvs[0].id===800,'rconvstale: Fix overwrites the same key');
        ok(perTxt()==='$0.90 / lb · $0.23 / 1 each portion · via 1 lb = 4 each as made','rconvstale: costs again; got '+JSON.stringify(perTxt()));
        onlyRconvWrites('rconvstale');
      });
    }

    /* ---- Slice 6: recipes inside recipes ---- */
    function houseRows(){return [].filter.call(document.querySelectorAll('#pickList .pick-row'),function(r){return /^House recipe/.test(txt(r.querySelector('.pick-v')));});}
    function rowNamed(n){var r=houseRows().filter(function(x){return txt(x.querySelector('.pick-n'))===n;});return r[0]||null;}
    function innerBtns(i){var el=document.querySelectorAll('#recipeBody .rc-line.tap')[i];return el?el.querySelectorAll('.rc-inner-btn'):[];}
    function linePosts(){return posts().filter(function(w){return /recipe_lines\?/.test(w.u);});}
    function checkSub(w,want,label){
      checkUpsert(w,label);
      for(var k in want)ok(w.body[k]===want[k],label+': '+k+' = '+JSON.stringify(want[k])+', got '+JSON.stringify(w.body[k]));
    }
    if(H.scen==='sub'){
      step(function(){
        // a complete two-level parent, to the cent, on its screen and the list
        ok(rowPer('Jang Aioli')==='$3.72 / qt','sub: the list shows Jang Aioli per qt ($7.4405 / 2); got '+JSON.stringify(rowPer('Jang Aioli')));
        ok(/^Sauce · \$7\.44 batch · makes 2 qt$/.test(rowPack('Jang Aioli')),'sub: the list shows the batch; got '+JSON.stringify(rowPack('Jang Aioli')));
        openRecipe(202);
        var ls=lineStates();
        ok(ls[0]==='Aioli Base · house recipe · 4 cup $5.00','sub: same kind, 4 cup of a $5 qt = $5.00; got '+JSON.stringify(ls[0]));
        ok(ls[1]==='Aioli Base · house recipe · 8 oz $1.19 via 1 qt = 2.1 lb as made Change conversion','sub: through the inner conversion, 0.5 lb / 2.1 x $5 = $1.19; got '+JSON.stringify(ls[1]));
        ok(ls[2]==='Old Aioli · house recipe · archived · 1 cup $1.25','sub: an archived inner recipe costs and reads archived; got '+JSON.stringify(ls[2]));
        ok(innerBtns(2).length===0,'sub: an archived inner recipe has no button');
        ok(perTxt()==='$3.72 / qt','sub: the recipe shows its per qt; got '+JSON.stringify(perTxt()));
        // an incomplete inner recipe
        openRecipe(207);
        ls=lineStates();
        ok(ls[0]==='1 cup uses Garlic Confit, which is not complete Open Garlic Confit','sub: incomplete inner says so; got '+JSON.stringify(ls[0]));
        ok(!/\$/.test(ls[0]),'sub: no figure on a line whose inner recipe is incomplete');
        ok(!document.querySelector('#rcTotal .rc-total-per')&&!/\/ /.test(totalTxt()),'sub: the parent shows no per-unit or portion figure');
        ok(totalTxt()==='Not started · 2 lines','sub: nothing costed yet, so no figure; got '+JSON.stringify(totalTxt()));
        var b=innerBtns(0)[0];b&&b.click();
        ok(openId===203&&!shown(document.getElementById('linkModal')),'sub: Open Garlic Confit opens it, not the link editor');
        // the picker, from Jang Aioli
        openRecipe(202);openLink(0);
        ok(pickSub===201&&pickId===null&&txt(document.getElementById('pickChosenV'))==='House recipe'&&txt(document.getElementById('pickChosenN'))==='Aioli Base','sub: an existing recipe link opens with its recipe picked');
        ok(document.getElementById('lkQty').value==='4'&&document.getElementById('lkUnit').value==='cup','sub: with its amount and unit');
        ok(txt(document.getElementById('pickHint'))==='Makes 1 qt. Complete.','sub: the hint; got '+JSON.stringify(txt(document.getElementById('pickHint'))));
        changePick();
        ok(pickSub===null&&pickId===null,'sub: Change clears both picks');
        document.getElementById('pickFilter').value='';renderPick();
        var names=houseRows().map(function(r){return txt(r.querySelector('.pick-n'));}).sort();
        ok(JSON.stringify(names)==='["Aioli Base","Confit Dip","Garlic Confit","Hot Mayo","Spicy Mayo"]','sub: every other active recipe offered, not itself, not archived; got '+JSON.stringify(names));
        ok(txt(rowNamed('Aioli Base').querySelector('.pick-v'))==='House recipe · Sauce'&&txt(rowNamed('Spicy Mayo').querySelector('.pick-v'))==='House recipe','sub: vendor line House recipe · category');
        ['Spicy Mayo','Hot Mayo'].forEach(function(n){var r=rowNamed(n);
          ok(r&&r.classList.contains('pick-off')&&/uses this recipe — can’t go inside it/.test(txt(r)),'sub: '+n+' (a loop) is listed and cannot be tapped');
          r&&r.click();});
        ok(pickSub===null,'sub: tapping a loop row picks nothing');
        pickItem(205,'recipe');pickItem(206,'recipe');pickItem(202,'recipe');pickItem(204,'recipe');
        ok(pickSub===null&&pickId===null,'sub: pickItem refuses a direct loop, a two-step loop, itself and an archived recipe');
        ok(!rowNamed('Aioli Base').classList.contains('pick-off'),'sub: a house recipe is tappable');
        document.getElementById('pickFilter').value='garlic confit';renderPick();
        ok(document.querySelectorAll('#pickList .pick-row:not(.pick-off)').length===1&&pickSub===null&&pickId===null,'sub: NOTHING PICKED when one recipe is the only match');
        rowNamed('Garlic Confit').click();
        ok(pickSub===203,'sub: a tap picks it');
        ok(txt(document.getElementById('pickHint'))==='Makes — not set'||/No Makes yet: set it on Garlic Confit first\./.test(txt(document.getElementById('pickHint'))),'sub: no Makes hint; got '+JSON.stringify(txt(document.getElementById('pickHint'))));
        document.getElementById('lkQty').value='4';document.getElementById('lkUnit').value='cup';showLinkState();
        ok(txt(document.getElementById('lkPreview'))==='4 cup · costs when Garlic Confit is complete and has Makes','sub: preview of an incomplete recipe; got '+JSON.stringify(txt(document.getElementById('lkPreview'))));
        changePick();pick('aioli base');document.getElementById('lkQty').value='8';document.getElementById('lkUnit').value='oz';showLinkState();
        ok(txt(document.getElementById('lkPreview'))==='8 oz → $1.19 via 1 qt = 2.1 lb as made','sub: preview through the conversion; got '+JSON.stringify(txt(document.getElementById('lkPreview'))));
        closeLink();
        ok(pickSub===null&&pickId===null,'sub: Cancel clears both picks');
        // the old recipe link, then a recipe pick saved
        openRecipe(207);openLink(1);
        var ob=document.querySelector('#lkOld .lk-old-btn');
        ok(ob&&txt(ob)==='Use the old link: Aioli Base · house recipe, 1 cup','sub: the old recipe link is offered; got '+JSON.stringify(txt(ob)));
        ob&&ob.click();
        ok(pickSub===201&&document.getElementById('lkQty').value==='1'&&document.getElementById('lkUnit').value==='cup','sub: the old link fills the pick through pickItem');
        ok(linePosts().length===0,'sub: filling writes nothing');
        document.getElementById('lkSave').click();
      });
      step(function(){
        checkSub(linePosts()[0]||{body:{}},{recipe_id:207,line_text:'1 tsp salt',occurrence:1,qty:1,unit:'cup',ingredient_cost_id:null,sub_recipe_id:201,linked_name:'Aioli Base',skip:false,active:true},'sub recipe pick');
        ok(/Linked/.test(toast())&&!shown(document.getElementById('linkModal')),'sub: saved, closed, says Linked');
        ok(lineStates()[1]==='Aioli Base · house recipe · 1 cup $1.25','sub: the line costs at once; got '+JSON.stringify(lineStates()[1]));
        openLink(1);
        ok(pickSub===201,'sub: reopens on the recipe');
        changePick();pick('soy');document.getElementById('lkQty').value='1';document.getElementById('lkUnit').value='tsp';showLinkState();
        document.getElementById('lkSave').click();
      });
      step(function(){
        checkSub(linePosts()[1]||{body:{}},{ingredient_cost_id:8,sub_recipe_id:null,linked_name:'Soy sauce',qty:1,unit:'tsp'},'sub price pick');
        var r=rowsFor(207,'1 tsp salt');
        ok(r.length===1&&r[0].sub_recipe_id===null&&r[0].ingredient_cost_id===8,'sub: recipe -> price, one row, the recipe cleared; got '+JSON.stringify(r));
        openLink(1);document.getElementById('lkSkip').click();
      });
      step(function(){
        checkSub(linePosts()[2]||{body:{}},{skip:true,ingredient_cost_id:null,sub_recipe_id:null,qty:null,unit:null,linked_name:null},'sub skip');
        var r=rowsFor(207,'1 tsp salt');
        ok(r.length===1&&r[0].sub_recipe_id===null&&r[0].ingredient_cost_id===null&&r[0].skip===true,'sub: price -> skip, one row, both cleared');
        openLink(1);pick('aioli base');document.getElementById('lkQty').value='2';document.getElementById('lkUnit').value='cup';showLinkState();
        H.nextWrite.push('hang');
        var sv=document.getElementById('lkSave');sv.click();sv.click();saveLink();writeLink(false);
      });
      step(function(){
        ok(linePosts().length===4,'sub: a double tap (and direct calls) make one write, got '+linePosts().length);
        H.release();
      });
      step(function(){
        var r=rowsFor(207,'1 tsp salt');
        ok(r.length===1&&r[0].sub_recipe_id===201&&r[0].ingredient_cost_id===null&&r[0].skip===false,'sub: skip -> recipe, ONE row throughout; got '+JSON.stringify(r));
        ok(lineStates()[1]==='Aioli Base · house recipe · 2 cup $2.50','sub: costs $2.50; got '+JSON.stringify(lineStates()[1]));
        ok(H.refused.length===0,'sub: every write passes the table checks; got '+JSON.stringify(H.refused));
        // the fake itself refuses what the table would
        api('POST','recipe_lines',UPSERT,{location:'Tempest',recipe_id:207,line_text:'1 tsp salt',occurrence:1,qty:1,unit:'cup',ingredient_cost_id:8,sub_recipe_id:201,skip:false,active:true},function(rr,st){H.bothStatus=st;},API_TIMEOUT,'resolution=merge-duplicates,return=representation');
        api('POST','recipe_lines',UPSERT,{location:'Tempest',recipe_id:207,line_text:'1 tsp salt',occurrence:1,qty:1,unit:'cup',ingredient_cost_id:null,sub_recipe_id:207,skip:false,active:true},function(rr,st){H.selfStatus=st;},API_TIMEOUT,'resolution=merge-duplicates,return=representation');
      });
      step(function(){
        ok(H.bothStatus===400&&H.selfStatus===400&&H.refused.length===2,'sub: the fake refuses both targets set, and a recipe inside itself');
        ok(rowsFor(207,'1 tsp salt')[0].sub_recipe_id===201,'sub: a refused write changes nothing');
        H.refused=[];
        ok(H.writes.every(function(w){return /\/rest\/v1\/recipe_lines\?/.test(w.u)&&w.m!=='DELETE';}),'sub: the link editor writes recipe_lines only, never DELETE');
      });
    }
    if(H.scen==='sublost'){
      step(function(){openRecipe(207);openLink(1);pick('aioli base');document.getElementById('lkQty').value='1';document.getElementById('lkUnit').value='cup';showLinkState();
        H.nextWrite.push('lost');H.nextGet.push('fail');document.getElementById('lkSave').click();});
      step(function(){
        var rb=H.reqs.filter(function(q){return q.m==='GET'&&/recipe_lines\?/.test(q.u)&&/line_text=eq\./.test(q.u);});
        ok(rb.length===1&&rb[0].t===15000,'sublost: the read-back waits 15 s; got '+JSON.stringify(rb.map(function(q){return q.t;})));
        ok(/Could not confirm/.test(toast())&&shown(document.getElementById('linkModal')),'sublost: says it could not confirm');
        document.getElementById('lkSave').click();
      });
      step(function(){
        ok(rowsFor(207,'1 tsp salt').length===1&&rowsFor(207,'1 tsp salt')[0].sub_recipe_id===201,'sublost: DROPPED RESPONSE + RETRY: one row');
        openLink(1);document.getElementById('lkQty').value='3';showLinkState();
        H.nextWrite.push('reject');document.getElementById('lkSave').click();
      });
      step(function(){
        ok(Number(rowsFor(207,'1 tsp salt')[0].qty)===1&&/refused/.test(toast()),'sublost: a refused write writes nothing');
        closeLink();
        var n=H.reqs.length;
        convReadBack({ingredient_cost_id:8,from_kind:'weight'},function(){});
        yieldReadBack({recipe_id:201},function(){});
        rconvReadBack({recipe_id:201,from_kind:'weight'},function(){});
        var t=H.reqs.slice(n).map(function(q){return q.t;});
        ok(JSON.stringify(t)==='[15000,15000,15000]','sublost: the conversion, Makes and recipe-conversion read-backs wait 15 s; got '+JSON.stringify(t));
        H.nextWrite.push('lost');dismissLink(310);
      });
      step(function(){
        var g=H.reqs.filter(function(q){return q.m==='GET'&&/recipe_lines\?select=id,active/.test(q.u);});
        ok(g.length===1&&g[0].t===15000,'sublost: Dismiss\'s fallback read waits 15 s; got '+JSON.stringify(g.map(function(q){return q.t;})));
        ok(H.reqs.filter(function(q){return q.m==='GET'&&!/line_text=eq\.|select=id,active|recipe_id=eq\.|ingredient_cost_id=eq\./.test(q.u);}).every(function(q){return q.t===60000;}),'sublost: page loads keep 60 s');
      });
    }
    if(H.scen==='subrconv'){
      step(function(){
        openRecipe(202);
        var ls=lineStates();
        ok(ls[1]==='Aioli Base · house recipe · 8 oz needs a conversion — Aioli Base is made by the qt Set conversion','subrconv: the line needs a conversion; got '+JSON.stringify(ls[1]));
        innerBtns(1)[0].click();
        ok(rcvShown()&&!shown(document.getElementById('linkModal')),'subrconv: Set conversion opens the recipe conversion window, not the link editor');
        ok(txt(document.getElementById('rcvSub'))==='Aioli Base · makes 1 qt'&&rcvVal('rcvToUnit')==='oz'&&rcvVal('rcvQty')==='','subrconv: for the inner recipe, at the line unit, answer empty');
        ok(txt(document.getElementById('rcvUsed'))==='Used by 1 line in 1 recipe: Jang Aioli.','subrconv: Used by names the parent; got '+JSON.stringify(txt(document.getElementById('rcvUsed'))));
        rcvType('2.1','lb');document.getElementById('rcvSave').click();
      });
      step(function(){
        ok(H.rconvs.length===1&&H.rconvs[0].recipe_id===201,'subrconv: one row for the inner recipe');
        ok(lineStates()[1]==='Aioli Base · house recipe · 8 oz $1.19 via 1 qt = 2.1 lb as made Change conversion','subrconv: after saving, the parent line costs; got '+JSON.stringify(lineStates()[1]));
        ok(openId===202,'subrconv: still on the parent');
      });
    }

    /* ---- Slice 7: the tabs, the PIN once, the re-read ---- */
    var PRINT_HIDE_B=__PRINT_HIDE__;
    function printHiddenB(el){for(var e=el;e&&e.matches;e=e.parentElement)if(PRINT_HIDE_B.some(function(q){try{return e.matches(q);}catch(x){return false;}}))return true;return false;}
    function pageshow(p){var e=new Event('pageshow');Object.defineProperty(e,'persisted',{value:p});window.dispatchEvent(e);}
    if(H.scen==='backread'){
      var n0,mac=function(){return lineStates().filter(function(t){return /Velveeta/.test(t);})[0]||'';};
      step(function(){
        openRecipe(104);
        ok(/\$9\.24/.test(mac()),'backread: (Velveeta at $9.24 first); got '+JSON.stringify(mac()));
        H.data().COSTS.forEach(function(c){if(c.id===2)c.pack_price=36.94;});
        n0=H.reqs.length;pageshow(false);
        ok(H.reqs.length===n0,'backread: pageshow not persisted (a normal load) reads nothing');
        document.getElementById('gate').classList.remove('hide');pageshow(true);
        ok(H.reqs.length===n0,'backread: persisted while locked reads nothing');
        document.getElementById('gate').classList.add('hide');
        pageshow(true);
      });
      step(function(){
        var nw=H.reqs.slice(n0);
        var tabs=nw.map(function(q){return (/\/rest\/v1\/(\w+)\?/.exec(q.u)||[])[1];}).sort();
        ok(nw.length===7&&nw.every(function(q){return q.m==='GET';}),'backread: persisted and unlocked, every GET sent again once; got '+JSON.stringify(tabs));
        ok(JSON.stringify(tabs)==='["Recipes","ingredient_conversions","ingredient_costs","order_items","recipe_conversions","recipe_lines","recipe_yields"]','backread: one of each table; got '+JSON.stringify(tabs));
        ok(openId===104&&shown(document.getElementById('recipeBody')),'backread: the open recipe stays open');
        ok(/\$18\.47/.test(mac()),'backread: the price changed meanwhile shows; got '+JSON.stringify(mac()));
        H.data().ROWS.forEach(function(r){if(r.id===104)r.status='archived';});
        n0=H.reqs.length;pageshow(true);
      });
      step(function(){
        ok(openId===null&&shown(document.getElementById('listBody'))&&!shown(document.getElementById('recipeBody')),'backread: a recipe archived meanwhile goes back to the list');
        ok(!listRow('Mac & Cheese'),'backread: and it is not listed');
        ok(H.writes.length===0&&H.reqs.every(function(q){return q.m==='GET';}),'backread: no write, ever');
      });
    }

    if(steps.length){
      H.async=true;
      (function run(i){
        if(i>=steps.length){H.finish();return;}
        try{steps[i]();}catch(e){H.fails.push('threw in step '+i+': '+e);}
        setTimeout(function(){run(i+1);},250);
      })(0);
    }

    /* ---- Slice 7: the tabs, the PIN once, the re-read ---- */
    var PRINT_HIDE=__PRINT_HIDE__;
    function printHidden(el){for(var e=el;e&&e.matches;e=e.parentElement)if(PRINT_HIDE.some(function(q){try{return e.matches(q);}catch(x){return false;}}))return true;return false;}
    function pageshow(p){var e=new Event('pageshow');Object.defineProperty(e,'persisted',{value:p});window.dispatchEvent(e);}
    if(H.scen==='tabs'){
      var nav=document.querySelector('nav.cost-tabs'),it=nav?nav.children:[];
      ok(!!nav&&nav.classList.contains('mode-toggle')&&nav.getAttribute('aria-label')==='Recipe Costing','tabs: a nav.mode-toggle.cost-tabs labelled Recipe Costing');
      ok(it.length===2&&txt(it[0])==='Ingredients'&&txt(it[1])==='Recipes','tabs: Ingredients then Recipes');
      ok(it.length===2&&it[1].tagName==='SPAN'&&it[1].classList.contains('active')&&it[1].getAttribute('aria-current')==='page','tabs: Recipes is current, filled, not a link');
      ok(it.length===2&&it[0].tagName==='A'&&it[0].getAttribute('href')==='tempest_costing.html','tabs: Ingredients links to the price list');
      ok(it.length===2&&it[0].getBoundingClientRect().height>=44&&it[1].getBoundingClientRect().height>=44,'tabs: both at least 44px');
      ok(!!nav&&shown(nav),'tabs: shows on the list');
      ok(!!nav&&printHidden(nav),'tabs: hidden in print');
      openRecipe(104);
      ok(!!nav&&shown(nav)&&nav.getBoundingClientRect().height>0,'tabs: shows on an open recipe');
      closeRecipe();
      // the PIN once, both directions
      ok(document.getElementById('gate').classList.contains('hide')&&document.querySelectorAll('#listBody .ing-row').length>0,'PIN once: with the flag the price list writes, this page opens without the gate and reads');
      sessionStorage.removeItem('boxkitchen_mgr');boot();
      ok(!document.getElementById('gate').classList.contains('hide'),'PIN once: a locked page still shows its gate');
      document.getElementById('gateInput').value=MANAGER_PIN;submitGate();
      ok(sessionStorage.getItem('boxkitchen_mgr')==='1'&&document.getElementById('gate').classList.contains('hide'),'PIN once: this gate writes the flag the price list reads');
    }
    if(H.scen==='live'){
      var lr=document.querySelectorAll('#listBody .ing-row');
      ok(lr.length===LIVE.recipes,'live: '+LIVE.recipes+' recipes listed, got '+lr.length);
      var all=[];
      LIVE.ids.forEach(function(id){openRecipe(id);rendered().forEach(function(x){all.push([id].concat(x));});closeRecipe();});
      var lines=all.filter(function(x){return !x[1];}), heads=all.filter(function(x){return x[1];});
      ok(lines.length===LIVE.lines,'live: '+LIVE.lines+' lines rendered, got '+lines.length);
      ok(heads.length===LIVE.headers,'live: '+LIVE.headers+' part headers rendered, got '+heads.length);
      var nl=lines.filter(function(x){return x[4];}).length;
      ok(nl===LIVE.lines-LIVE.linked,'live: every line not linked but the '+LIVE.linked+' live links ('+(LIVE.lines-LIVE.linked)+'), got '+nl);
      ok(lines.filter(function(x){return x[4];}).every(function(x){return /^reads: /.test(x[3]);}),'live: every not-linked line shows what it reads');
      var flat=all.map(function(x){return [x[0],x[1],x[2]];});
      ok(JSON.stringify(flat)===JSON.stringify(LIVE.expect),'live: every line and header, in order, under its recipe');
      // Slice 6: the picker offers every other active recipe as a house recipe
      var ml=recipes.filter(function(x){return x.name==='Meyer Lemon Aioli';})[0];
      ok(!!ml,'live: Meyer Lemon Aioli is an active recipe');
      var offered=null;
      if(ml){openRecipe(ml.id);openLink(linesOf(ml).findIndex(function(l){return !l.header;}));changePick();document.getElementById('pickFilter').value='';renderPick();
        offered=[].filter.call(document.querySelectorAll('#pickList .pick-row'),function(r){return /^House recipe/.test(txt(r.querySelector('.pick-v')));}).length;
        ok(offered===LIVE.recipes-1,'live: Meyer Lemon Aioli\'s picker offers '+(LIVE.recipes-1)+' house recipes, got '+offered);closeLink();closeRecipe();}
      // Slice 7: the bar, and the real recipe-inside link
      var nav=document.querySelector('nav.cost-tabs');
      ok(!!nav&&shown(nav)&&nav.children[1].getAttribute('aria-current')==='page'&&nav.children[0].getAttribute('href')==='tempest_costing.html','live: the Ingredients | Recipes bar, Recipes current');
      var mla=null;
      if(ml){openRecipe(ml.id);mla=[].map.call(document.querySelectorAll('#recipeBody .rc-line.tap .rc-read'),txt).filter(function(t){return /Roasted Garlic Aioli/.test(t);})[0]||null;closeRecipe();}
      ok(!!mla&&/uses Roasted Garlic Aioli, which is not complete/.test(mla),'live: Meyer Lemon Aioli reads uses Roasted Garlic Aioli, which is not complete; got '+JSON.stringify(mla));
      H.live={recipes:lr.length,lines:lines.length,headers:heads.length,offered:offered,mla:mla};
    }
  }catch(e){H.fails.push('threw: '+e);}
  H.finish=function(){
    if(H.scen==='fail')ok(H.reqs.length===14,'fail: Try again reads all seven again, got '+H.reqs.length+' requests');
    if(!H.async){
      ok(H.writes.length===0,'writes: a read-only scenario makes no request other than a GET, got '+JSON.stringify(H.writes.map(function(w){return w.m+' '+w.u;})));
      ok(H.reqs.every(function(q){return q.m==='GET';}),'writes: every request is a GET');
    }
    ok(H.bad.length===0,'writes: only the table this window may write (recipe_lines, ingredient_conversions from the conversion window, recipe_yields from Makes), never DELETE (recipe_conversions from its window); got '+JSON.stringify(H.bad));
    ok(H.rconvs.every(function(y){return H.rconvs.filter(function(z){return Number(z.recipe_id)===Number(y.recipe_id)&&z.from_kind===y.from_kind;}).length===1;}),'writes: one recipe_conversions row per recipe and kind');
    ok(H.yields.every(function(y){return H.yields.filter(function(z){return Number(z.recipe_id)===Number(y.recipe_id);}).length===1;}),'writes: one recipe_yields row per recipe');
    ok(H.checks.length===0,'writes: every conversion passes the table checks; got '+JSON.stringify(H.checks));
    ok(H.writes.every(function(w){return w.m!=='DELETE';}),'writes: nothing is ever deleted');
    var d=document.createElement('div');d.id='harnessResults';d.textContent=JSON.stringify({fails:H.fails,log:H.log,live:H.live||null});document.body.appendChild(d);
  };
  if(!H.async)setTimeout(H.finish,300);
},600);
</script>
"""


def print_hide():
    """Selectors kitchen.css's @media print block hides (display:none)."""
    css = open(os.path.join(ROOT, "assets", "kitchen.css"), encoding="utf-8").read()
    block = css[css.index("@media print"):]
    out = []
    for sel in re.findall(r"([^{}]+)\{display:none\s*!important\}", block):
        out += [x.strip() for x in re.sub(r"/\*.*?\*/", "", sel, flags=re.S).split(",") if x.strip()]
    return out


def build_page(rows, live=None, costs=COSTS, orders=ORDERS, convs=(), brk=None, livedata=None):
    src = open(os.path.join(ROOT, PAGE), encoding="utf-8").read()
    if brk:
        if brk[0] not in src:
            sys.exit("check_recipe_costing: break target not found: " + brk[0])
        src = src.replace(brk[0], brk[1])
    src, n = GATE_RE.subn("<!-- gate neutralised by check_recipe_costing.py -->", src)
    if n != 1:
        sys.exit("check_recipe_costing: could not find the site-password gate in " + PAGE)
    marker = "<script>\nvar SB="
    if marker not in src:
        sys.exit("check_recipe_costing: could not find the page script in " + PAGE)
    harness = (HARNESS.replace("__ROWS__", json.dumps(rows)).replace("__COSTS__", json.dumps(costs))
                      .replace("__ORDERS__", json.dumps(orders)).replace("__CONVS__", json.dumps(list(convs))).replace("__LINKS__", json.dumps(LINKS))
                      .replace("__LINKS_GUARDS__", json.dumps(LINKS_GUARDS)).replace("__PORK__", json.dumps(PORK))
                      .replace("__PASTA__", json.dumps(PASTA)).replace("__LINKS_CONV__", json.dumps(LINKS_CONV))
                      .replace("__CONV_OLD__", json.dumps(CONV_OLD)).replace("__SUB_ROWS__", json.dumps(SUB_ROWS))
                      .replace("__SUB_LINKS__", json.dumps(SUB_LINKS)).replace("__SUB_YIELDS__", json.dumps(SUB_YIELDS))
                      .replace("__SUB_RCONVS__", json.dumps(SUB_RCONVS)).replace("__LIVEDATA__", json.dumps(livedata)))
    src = src.replace(marker, harness + marker, 1)
    src = re.sub(r'<link rel="preconnect"[^>]*>\s*', '', src)
    src = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\s*', '', src)
    runner = (RUNNER.replace("__MAC__", json.dumps(MAC))
                    .replace("__CHILORIO__", json.dumps(CHILORIO))
                    .replace("__LIVE__", json.dumps(live)).replace("__PRINT_HIDE__", json.dumps(print_hide())))
    return src.replace("</body>", runner + "</body>", 1)


RESULT_RE = re.compile(r'<div id="harnessResults">(.*?)</div>', re.S)


def run_scenario(chrome, path, scen):
    url = "file://" + path + "#" + scen
    td = os.path.dirname(path)
    dom = os.path.join(td, "dom-" + scen + ".html")
    err = os.path.join(td, "err-" + scen + ".txt")
    with open(dom, "w") as fo, open(err, "w") as fe:
        proc = subprocess.Popen(
            [chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--no-first-run", "--disable-extensions",
             "--disable-background-networking", "--disable-component-update",
             "--disable-default-apps", "--disable-sync", "--window-size=390,844",
             "--user-data-dir=" + os.path.join(td, "cd-" + scen),
             "--virtual-time-budget=20000", "--dump-dom", url],
            stdout=fo, stderr=fe)
        deadline, m = time.time() + 120, None
        try:
            while time.time() < deadline:
                m = RESULT_RE.search(open(dom, encoding="utf-8", errors="replace").read())
                if m or proc.poll() is not None:
                    break
                time.sleep(0.25)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    if not m:
        m = RESULT_RE.search(open(dom, encoding="utf-8", errors="replace").read())
    if not m:
        return None, "no results div after 120s\n" + open(err, encoding="utf-8", errors="replace").read()[-600:]
    body = (m.group(1).replace("&amp;", "&").replace("&lt;", "<")
            .replace("&gt;", ">").replace("&quot;", '"'))
    return json.loads(body), None


def run_all(chrome, page, scenarios, asset_brk=None):
    fails, total, live = [], 0, None
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "recipe_costing_under_test.html")
        open(path, "w", encoding="utf-8").write(page)
        shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(td, "assets"))
        if asset_brk:
            ap = os.path.join(td, asset_brk[0])
            a = open(ap, encoding="utf-8").read()
            if asset_brk[1] not in a:
                sys.exit("check_recipe_costing: break target not found: " + asset_brk[1])
            open(ap, "w", encoding="utf-8").write(a.replace(asset_brk[1], asset_brk[2]))
        for scen in scenarios:
            res, err = run_scenario(chrome, path, scen)
            if res is None:
                fails.append("%s: harness never reported\n%s" % (scen, err))
                continue
            total += len(res["log"])
            fails += ["%s: %s" % (scen, x) for x in res["fails"]]
            live = res.get("live") or live
    return fails, total, live


def fetch_live_table(table, q):
    """One read-only GET of a live table, with the page's own key."""
    src = open(os.path.join(ROOT, PAGE), encoding="utf-8").read()
    sb = re.search(r"var SB='([^']+)'", src).group(1)
    sk = re.search(r"SK='([^']+)'", src).group(1)
    req = urllib.request.Request(sb + "/rest/v1/" + table + "?" + q + "&location=eq.Tempest", method="GET",
                                 headers={"apikey": sk, "Authorization": "Bearer " + sk})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_live():
    """One read-only GET of the live Recipes rows, with the page's own key and query."""
    src = open(os.path.join(ROOT, PAGE), encoding="utf-8").read()
    sb = re.search(r"var SB='([^']+)'", src).group(1)
    sk = re.search(r"SK='([^']+)'", src).group(1)
    q = "select=id,name,category,station,status,ingredients&location=eq.Tempest&order=name.asc"
    req = urllib.request.Request(sb + "/rest/v1/Recipes?" + q, method="GET",
                                 headers={"apikey": sk, "Authorization": "Bearer " + sk})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def expected_flat(rows):
    out = []
    for r in rows:
        if r.get("status") == "archived":
            continue
        for l in re.split(r"\r?\n", r.get("ingredients") or ""):
            t = re.sub(r"\s+", " ", l).strip()
            if t:
                out.append([r["id"], bool(re.match(r"^—.+—$", t)), t])
    return out


def main():
    chrome = find_chrome()
    if not chrome:
        sys.exit("check_recipe_costing: no Chrome found. Set CHROME=/path/to/chrome.")
    if "--live" in sys.argv:
        if os.environ.get("CI"):
            sys.exit("check_recipe_costing: --live is local only, never in CI")
        rows = fetch_live()
        want_r = int(os.environ.get("LIVE_RECIPES", "47"))
        want_l = int(os.environ.get("LIVE_LINES", "371"))
        want_h = int(os.environ.get("LIVE_HEADERS", "13"))
        live = {"recipes": want_r, "lines": want_l, "headers": want_h,
                "ids": [r["id"] for r in rows if r.get("status") != "archived"],
                "expect": expected_flat(rows)}
        # Slice 7: the costing tables too, read-only, so real links render
        ld = {"costs": fetch_live_table("ingredient_costs", "select=id,name,order_item_id,pack_qty,pack_unit,pack_price,active&limit=1000"),
              "orders": fetch_live_table("order_items", "select=id,name,vendor&active=eq.true&limit=1000"),
              "links": fetch_live_table("recipe_lines", "select=id,recipe_id,line_text,occurrence,component,qty,unit,ingredient_cost_id,sub_recipe_id,skip,linked_name,active&active=eq.true&limit=1000"),
              "convs": fetch_live_table("ingredient_conversions", "select=*"),
              "yields": fetch_live_table("recipe_yields", "select=*"),
              "rconvs": fetch_live_table("recipe_conversions", "select=*")}
        active_ids = {r["id"] for r in rows if r.get("status") != "archived"}
        flat = {(e[0], e[2]) for e in live["expect"] if not e[1]}
        live["linked"] = len([k for k in ld["links"] if (k["recipe_id"], k["line_text"]) in flat])
        fails, total, got = run_all(chrome, build_page(rows, live, livedata=ld), ["live"])
        if fails:
            print("recipe costing guard (live): %d failure(s) of %d assertions\n" % (len(fails), total))
            for x in fails:
                print("  " + x)
            return 1
        print("recipe costing guard (live): clean - %d recipes, %d lines, %d part headers rendered, %d linked, %s house recipes offered, Meyer Lemon Aioli: %s, no writes (%d assertions)"
              % (got["recipes"], got["lines"], got["headers"], live["linked"], got.get("offered"), got.get("mla"), total))
        return 0

    fails, total, _ = run_all(chrome, build_page(RECIPES), SCENARIOS)
    caught = 0
    for b in BREAKS:
        name, old, new, scens = b[:4]
        if len(b) > 4:
            bf, _, _ = run_all(chrome, build_page(RECIPES), scens, asset_brk=(b[4], old, new))
        else:
            bf, _, _ = run_all(chrome, build_page(RECIPES, brk=(old, new)), scens)
        if bf:
            caught += 1
        else:
            fails.append("break not caught: " + name)
    if fails:
        print("recipe costing guard: %d failure(s) of %d assertions\n" % (len(fails), total))
        for x in fails:
            print("  " + x)
        print("\nsee docs/recipe-costing.md, Slice 2")
        return 1
    print("recipe costing guard: clean (%d assertions, %d scenarios, %d breaks caught, %s)" % (total, len(SCENARIOS), caught, PAGE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
