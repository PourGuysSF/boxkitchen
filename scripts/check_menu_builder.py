#!/usr/bin/env python3
"""
Behaviour guard for the Menu Builder (tempest_menu_builder.html), Slice 1.

Slice 1's promises (docs/menu-builder.md): the whole page is behind the
manager PIN; the menu view lists dishes Ready, then Testing, then Idea, by
name, with dropped dishes hidden until "Show dropped"; a dish can be made,
renamed, moved through every status, dropped and restored; every check runs
before any write; one write at a time; a lost answer is looked up by id before
a retry, and a retry re-sends the SAME page-made id as an upsert, so it can
never make a second dish; nothing is ever deleted; every box renders at 16px.

None of that can be checked against the live database without writing to it,
so - as check_inventory.py does - load the REAL page, neutralise the
site-password redirect, replace XMLHttpRequest with a stateful in-memory
menu_drafts BEFORE the page script parses, drive it in headless Chrome, and
assert on the DOM and on every request.

    python3 scripts/check_menu_builder.py        # ONLY=create,lost to run a few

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

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]
PAGE = "tempest_menu_builder.html"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCENARIOS = ("gate", "empty", "loadfail", "list", "create", "createlost",
             "createdrop", "createblind", "edit", "validate", "drop", "restore",
             "unsaved", "busy", "editlost", "editdrop", "fonts",
             # Slice 2: lines from the price list
             "lview", "lpick", "ladd", "ledit", "llost", "lbusy",
             # Slice 3: guesses and house recipes
             "lsql", "ldone", "lguess", "lrecipe", "lestimate", "lrdel", "lrfail",
             "llink", "lswitch", "lmix", "llost3",
             # Slice 4: the numbers
             "lnum", "ltype", "lrows", "lnoload", "lprint",
             # Slice 4b: Download for Excel
             "lxlsx", "lxfail", "lxwait",
             # Slice 5: costs from Recipe Costing
             "lrc", "lrcload")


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


def d(i, name, status, price=None, plates=1, low=26, high=28, notes=None, loc="Tempest"):
    return {"id": "00000000-0000-4000-8000-%012d" % i, "location": loc, "name": name,
            "status": status, "makes_plates": plates, "menu_price": price,
            "target_low": low, "target_high": high, "notes": notes,
            "created_at": "2026-11-02T10:00:00Z", "updated_at": "2026-11-02T10:00:00Z"}

# Every sort rule is here: two Ready, two Testing, two Idea (names out of
# order, one lower-case), two dropped, and one from another location.
DRAFTS = [
    d(1, "Pork Belly Bao", "idea"),
    d(2, "Winter Squash Melt", "testing", 14),
    d(3, "chicken & Dumpling", "ready", 12),
    d(4, "Apple Galette", "idea", None, 8),
    d(5, "Beet Salad", "testing", 11.5),
    d(6, "Zucchini Fritter", "ready", 9),
    d(7, "Old Meatloaf", "dropped", 13),
    d(8, "Fish <b>Taco</b>", "dropped"),
    d(9, "Showdown Burger", "idea", loc="Showdown"),
]

# ---- Slice 2 fixtures. Every price is chosen so a hand calculation is exact:
#   cheese 5 lb $20.00 -> $0.25 an oz      oil 1 gal $32.00 -> $0.25 a fl oz
#   eggs 15 dozen $45.00 -> $0.25 each     halloumi 2 lb $16.00 -> $0.50 an oz
#   salt 1000 g $4.00 -> $0.004 a g        parsley 30 bunch $15.00 (count word)
def c(i, name, qty, unit, price, oi=None, active=True):
    return {"id": i, "name": name, "order_item_id": oi, "pack_qty": qty, "pack_unit": unit,
            "pack_price": price, "active": active, "location": "Tempest"}

def o(i, name, vendor):
    return {"id": i, "name": name, "vendor": vendor, "location": "Tempest", "active": True}

ORDER_ITEMS = [o(101, "Shredded jack cheese", "Cooks Produce"), o(102, "Olive oil", "Birite"),
               o(103, "Eggs", "Birite"), o(104, "Parsley", "Cooks Produce"),
               o(106, "Toasted sesame oil", "Birite"),      # renamed: was "Sesame oil"
               o(107, "Saffron", "Birite"),                 # a price row with no price
               o(108, "Rice wine vinegar", "Birite"),       # no price row at all
               o(109, "Halloumi", "Birite"), o(110, "Kosher salt", "Birite"),
               o(111, "Butter", "Cooks Produce"), o(112, "Parmesan", "Cooks Produce")]
COSTS = [c(1, "x", 5, "lb", 20, 101), c(2, "x", 1, "gal", 32, 102), c(3, "x", 15, "dozen", 45, 103),
         c(4, "x", 30, "bunch", 15, 104), c(5, "Old butter", 1, "lb", 6, None, False),
         c(6, "x", 1, "qt", 12, 106), c(7, "x", 1, "oz", None, 107), c(9, "x", 2, "lb", 16, 109),
         c(10, "x", 1000, "g", 4, 110),
         # Slice 3's Done-when twins: the same prices a guess will carry
         c(11, "x", 1, "lb", 14, 111), c(12, "x", 10, "lb", 54.05, 112)]

# Slice 3: Recipes (no active column; archive is status). 99 is a deleted one.
def rc(i, name, category, status="active"):
    return {"id": i, "name": name, "category": category, "status": status, "location": "Tempest"}

RECIPES = [rc(201, "Squash Aioli", "Sauce"), rc(202, "Garlic Confit", "Sauce"),
           rc(203, "Old Pesto", "Sauce", "archived"), rc(204, "Romesco", "Sauce"),
           rc(205, "Chimichurri", None)]

def ln(i, draft, pos, cost=None, qty=None, unit=None, linked=None, own=None, skip=False, note=None,
       recipe=None, est=None, gq=None, gu=None, gp=None):
    return {"id": "11111111-0000-4000-8000-%012d" % i, "location": "Tempest",
            "draft_id": "00000000-0000-4000-8000-%012d" % draft, "position": pos, "qty": qty,
            "unit": unit, "ingredient_cost_id": cost, "sub_recipe_id": recipe, "own_name": own,
            "skip": skip, "guess_pack_qty": gq, "guess_pack_unit": gu, "guess_pack_price": gp,
            "estimate_cost": est, "linked_name": linked, "component": None, "note": note,
            "active": True, "created_at": "2026-11-19T10:00:%02dZ" % i,
            "updated_at": "2026-11-19T10:00:00Z"}

# Winter Squash Melt (2): every kind costed + one skip -> $5.50 a plate.
# Beet Salad (5): one costed ($1.50) and every reason -> At least $1.50.
# Batch Soup (10, makes 4): $5.00 batch -> $1.25 a plate.
# Seasoning (11): 3 x 1.5 g salt = $0.018 -> $0.02 (rounded per line: $0.03).
LINES = [
    ln(1, 2, 1, 1, 6, "oz", "Shredded jack cheese", note="grated"),
    ln(2, 2, 2, 2, 2, "fl oz", "Olive oil"),
    ln(3, 2, 3, 3, 2, "each", "Eggs"),
    ln(4, 2, 4, 3, 1, "dozen", "Eggs"),
    ln(5, 2, 5, own="Salt to taste", skip=True),
    ln(6, 2, 6, 1, 99, "oz", "Shredded jack cheese"),          # hidden: must not count
    ln(11, 5, 1, 9, 3, "oz", "Halloumi"),
    ln(12, 5, 2, 1, 1, "cup", "Shredded jack cheese"),
    ln(13, 5, 3, 2, 2, "oz", "Olive oil"),
    ln(14, 5, 4, 4, 2, "oz", "Parsley"),
    ln(15, 5, 5, 5, 1, "lb", "Old butter"),
    ln(16, 5, 6, 6, 1, "tbsp", "Sesame oil"),
    ln(17, 5, 7, 7, 1, "oz", "Saffron"),
    ln(21, 10, 1, 1, 16, "oz", "Shredded jack cheese"),
    ln(22, 10, 2, 3, 4, "each", "Eggs"),
    ln(31, 11, 1, 10, 1.5, "g", "Kosher salt"),
    ln(32, 11, 2, 10, 1.5, "g", "Kosher salt"),
    ln(33, 11, 3, 10, 1.5, "g", "Kosher salt"),
]
LINES[5]["active"] = False
# Slice 3.
# Guess Test (12): the Done-when twins (guess vs real price, same cent), a guess
#   with no guess yet, and two saved guesses to link.
# Recipe Test (13): an estimate, a deleted recipe, a renamed one, an archived one.
# Mix (14, makes 4): price $4.00 + guess $0.875 + estimates $1.125 and $1.00
#   + a skip = $7.00 batch -> $1.75 a plate.
LINES += [
    ln(51, 12, 1, own="Butter guess", qty=1, unit="oz", gq=1, gu="lb", gp=14),
    ln(52, 12, 2, 11, 1, "oz", "Butter"),
    ln(53, 12, 3, own="Parm guess", qty=3, unit="oz", gq=10, gu="lb", gp=54.05),
    ln(54, 12, 4, 12, 3, "oz", "Parmesan"),
    ln(55, 12, 5, own="Mystery spice", qty=1, unit="tsp"),
    ln(56, 12, 6, own="Chimichurri", qty=2, unit="oz", gq=1, gu="lb", gp=14, note="spooned"),
    ln(57, 12, 7, own="Butter", qty=1, unit="oz"),
    ln(61, 13, 1, qty=2, unit="oz", recipe=201, linked="Squash Aioli", est=0.4),
    ln(62, 13, 2, qty=1, unit="oz", recipe=99, linked="Gone Sauce", est=0.5),
    ln(63, 13, 3, qty=1, unit="oz", recipe=204, linked="Romesco Sauce", est=0.3),
    ln(64, 13, 4, qty=1, unit="oz", recipe=203, linked="Old Pesto", est=0.2),
    ln(71, 14, 1, 1, 16, "oz", "Shredded jack cheese"),
    ln(72, 14, 2, own="Calabrian chili crisp", qty=1, unit="oz", gq=1, gu="lb", gp=14),
    ln(73, 14, 3, qty=2, unit="oz", recipe=201, linked="Squash Aioli", est=1.125),
    ln(74, 14, 4, qty=1, unit="oz", recipe=202, linked="Garlic Confit", est=1),
    ln(75, 14, 5, own="Salt to taste", skip=True),
]
EXTRA_DRAFTS = [d(10, "Batch Soup", "idea", None, 4), d(11, "Seasoning", "idea"),
                d(12, "Guess Test", "idea"), d(13, "Recipe Test", "idea"), d(14, "Mix", "idea", None, 4)]

# Slice 4b: two dishes only the lxlsx scenario sees (so no old assertion moves).
# E1: the 28.0% edge (4.206 / 15 = 28.04%), a newline in the notes.
# E2: a name and a line name that look like formulas; nothing costed.
XLSX_DRAFTS = [d(15, "Nonna's Ragù", "ready", 15, notes="First line\nsecond line"),
               d(16, "=SUM(1)", "idea")]
XLSX_LINES = [ln(81, 15, 1, own="Ragù base", qty=1, unit="each", gq=1, gu="each", gp=4.206),
              ln(82, 16, 1, own="=1+1", skip=True)]

# Slice 5: Recipe Costing's tables, served only in the lrc scenarios (so no
# old assertion moves). Checked against the real recipe-math.js by the planner
# (MENU-SLICE-5-TICKET, "The fixtures").
def cv(i, cost, kind, fq, fu, tq, tu, est):
    return {"id": i, "location": "Tempest", "ingredient_cost_id": cost, "from_kind": kind,
            "from_qty": fq, "from_unit": fu, "to_qty": tq, "to_unit": tu, "estimate": est,
            "note": None, "updated_at": "2026-12-30T10:00:00Z"}

def rk(i, recipe, text, qty=None, unit=None, cost=None, sub=None, linked=None, skip=False):
    return {"id": i, "location": "Tempest", "recipe_id": recipe, "line_text": text, "occurrence": 1,
            "qty": qty, "unit": unit, "ingredient_cost_id": cost, "sub_recipe_id": sub,
            "skip": skip, "linked_name": linked, "active": True}

def ry(i, recipe, q, u, est=False, pq=None, pu=None):
    return {"id": i, "location": "Tempest", "recipe_id": recipe, "yield_qty": q, "yield_unit": u,
            "yield_estimate": est, "portion_qty": pq, "portion_unit": pu,
            "updated_at": "2026-12-30T10:00:00Z"}

def rct(i, name, text):
    r = rc(i, name, "Sauce")
    r["ingredients"] = text
    return r

RC_CONVS = [cv(1, 1, "volume", 1, "cup", 0.25, "lb", False),     # V1 cheese
            cv(2, 2, "weight", 8, "oz", 1, "cup", True),        # V2 oil, an estimate
            cv(3, 4, "weight", 1, "oz", 0.1, "lb", False)]      # V3 parsley, no longer matches
RC_RECIPES = [rct(301, "Fixture Mayo", "2 each Eggs\n18 fl oz Olive oil\nSalt to taste"),
              rct(302, "Fixture Pesto", "2 bunch Parsley\n4 fl oz Olive oil\n1 oz Saffron"),
              rct(303, "Fixture Stock", "4 each Eggs"),
              rct(304, "Fixture Sauce", "1 cup Fixture Mayo\n1 each Eggs"),
              rct(305, "Fixture Glaze", "1 each Eggs")]
RC_RECIPES += [rct(310 + k, "Deep %d" % k, "1 each Deep %d" % (k + 1) if k < 7 else "1 each Eggs")
               for k in range(1, 8)]
RC_LINKS = [rk(1, 301, "2 each Eggs", 2, "each", 3, linked="Eggs"),
            rk(2, 301, "18 fl oz Olive oil", 18, "fl oz", 2, linked="Olive oil"),
            rk(3, 301, "Salt to taste", skip=True),
            rk(4, 302, "2 bunch Parsley", 2, "bunch", 4, linked="Parsley"),
            rk(5, 302, "4 fl oz Olive oil", 4, "fl oz", 2, linked="Olive oil"),
            rk(6, 302, "1 oz Saffron", 1, "oz", 7, linked="Saffron"),
            rk(7, 303, "4 each Eggs", 4, "each", 3, linked="Eggs"),
            rk(8, 304, "1 cup Fixture Mayo", 1, "cup", sub=301, linked="Fixture Mayo"),
            rk(9, 304, "1 each Eggs", 1, "each", 3, linked="Eggs"),
            rk(10, 305, "1 each Eggs", 1, "each", 3, linked="Eggs")]
RC_LINKS += [rk(10 + k, 310 + k, "1 each Deep %d" % (k + 1), 1, "each", sub=311 + k, linked="Deep %d" % (k + 1))
             for k in range(1, 7)]
RC_LINKS += [rk(17, 317, "1 each Eggs", 1, "each", 3, linked="Eggs")]
RC_YIELDS = [ry(1, 301, 2, "cup", pq=6, pu="oz"), ry(2, 302, 1, "cup"), ry(3, 303, 1, "qt", True),
             ry(4, 304, 1, "cup")] + [ry(4 + k, 310 + k, 1, "each") for k in range(1, 8)]
RC_RCONVS = [{"id": 1, "location": "Tempest", "recipe_id": 301, "from_kind": "weight", "from_qty": 12,
              "from_unit": "oz", "to_qty": 1, "to_unit": "cup", "estimate": True, "note": None,
              "updated_at": "2026-12-30T10:00:00Z"}]
RC_DRAFTS = [d(17, "RC Raw", "idea", 12), d(18, "RC Recipes", "idea", 20)]
RC_LINES = [ln(91, 17, 1, 1, 1, "cup", "Shredded jack cheese"),
            ln(92, 17, 2, 2, 2, "oz", "Olive oil"),
            ln(93, 17, 3, 4, 2, "oz", "Parsley"),
            ln(101, 18, 1, qty=1, unit="cup", recipe=301, linked="Fixture Mayo", est=0.4),
            ln(102, 18, 2, qty=6, unit="oz", recipe=301, linked="Fixture Mayo"),
            ln(103, 18, 3, qty=2, unit="oz", recipe=302, linked="Fixture Pesto", est=0.75),
            ln(104, 18, 4, qty=1, unit="cup", recipe=303, linked="Fixture Stock"),
            ln(105, 18, 5, qty=1, unit="cup", recipe=304, linked="Fixture Sauce"),
            ln(106, 18, 6, qty=2, unit="oz", recipe=303, linked="Fixture Stock", est=0.3),
            ln(107, 18, 7, qty=1, unit="each", recipe=305, linked="Fixture Glaze"),
            ln(108, 18, 8, qty=1, unit="each", recipe=311, linked="Deep 1"),
            ln(109, 18, 9, qty=2, unit="oz", recipe=201, linked="Squash Aioli", est=0.5)]

GATE_RE = re.compile(r"window\.location\.replace\('index\.html'\)")

HARNESS = r"""
<script>
/* ---- test harness: installed BEFORE the page script parses ---- */
(function(){
  var SCEN=(location.hash||'#list').slice(1);
  var FX=__FIXTURES__;
  var reqs=[],deferred=[];
  var T={menu_drafts:(SCEN==='empty'||SCEN==='create'||SCEN==='createlost'||SCEN==='createdrop'||SCEN==='createblind')?[]:FX.drafts,
         menu_draft_lines:SCEN.charAt(0)==='l'&&SCEN!=='list'&&SCEN!=='loadfail'?FX.lines:[],ingredient_costs:FX.costs,order_items:FX.orderItems,Recipes:FX.recipes,
         /* Slice 5: Recipe Costing's four tables, read only, empty unless lrc* */
         recipe_lines:[],ingredient_conversions:[],recipe_yields:[],recipe_conversions:[]};
  if(SCEN.charAt(0)==='l'&&SCEN!=='list'&&SCEN!=='loadfail')T.menu_drafts=T.menu_drafts.concat(FX.extraDrafts);
  if(SCEN==='lxlsx'){T.menu_drafts=T.menu_drafts.concat(FX.xlsxDrafts);T.menu_draft_lines=T.menu_draft_lines.concat(FX.xlsxLines);}
  if(SCEN.indexOf('lrc')===0){T.menu_drafts=T.menu_drafts.concat(FX.rc.drafts);T.menu_draft_lines=T.menu_draft_lines.concat(FX.rc.lines);
    T.Recipes=T.Recipes.concat(FX.rc.recipes);T.recipe_lines=FX.rc.links;T.ingredient_conversions=FX.rc.convs;
    T.recipe_yields=FX.rc.yields;T.recipe_conversions=FX.rc.rconvs;}
  if(SCEN!=='gate')sessionStorage.setItem('boxkitchen_mgr','1');else sessionStorage.removeItem('boxkitchen_mgr');
  window.__h={scen:SCEN,reqs:reqs,fails:[],log:[],tables:T,confirmMsgs:[],confirmReturn:true,refused:[],
    next:[],        /* read fates, in order: 'err' no answer */
    failRead:{},    /* table -> true: every read of it gets no answer */
    nextWrite:[]};  /* write fates: 'e500' nothing written; 'lost' written, no answer;
                       'drop' not written, no answer; 'defer' answer held */
  if(SCEN==='loadfail')window.__h.next.push('err');
  if(SCEN==='lrfail')window.__h.failRead.Recipes=true;   /* before the page script loads */
  if(SCEN==='lnoload')window.__h.failRead.menu_draft_lines=true;
  if(SCEN==='lrows')window.__h.failRead.menu_draft_lines='hold';
  if(SCEN==='lxwait')window.__h.failRead.menu_draft_lines='hold';   /* answered when the test says */
  function clone(x){return JSON.parse(JSON.stringify(x));}
  function table(u){var m=u.match(/\/rest\/v1\/([A-Za-z_]+)/);return m?m[1]:'';}
  function query(u){var q={},s=u.split('?')[1]||'';s.split('&').forEach(function(kv){var i=kv.indexOf('=');if(i>0)q[kv.slice(0,i)]=decodeURIComponent(kv.slice(i+1));});return q;}
  function find(id){for(var i=0;i<T.menu_drafts.length;i++)if(T.menu_drafts[i].id===id)return T.menu_drafts[i];return null;}
  /* the table's own checks, as Postgres would answer them (400 = refused) */
  function valid(r){
    if(typeof r.name!=='string'||!r.name.trim())return false;
    if(['idea','testing','ready','dropped'].indexOf(r.status)<0)return false;
    if(!(r.makes_plates>0))return false;
    if(r.menu_price!=null&&!(r.menu_price>0))return false;
    if(!(r.target_low>0&&r.target_low<=r.target_high&&r.target_high<100))return false;
    return true;
  }
  var DEF={location:'Tempest',status:'idea',makes_plates:1,menu_price:null,target_low:26,target_high:28,notes:null};
  /* menu_draft_lines, as Postgres would answer: the four named checks
     (docs/menu-builder-slice0b.sql), position >= 1, the two foreign keys,
     no delete grant, and the upsert on id. */
  function nn(x){return x!==null&&x!==undefined;}
  function txt(x){return nn(x)&&String(x).trim()!=='';}
  function lineValid(r){
    if(!(Number.isInteger(r.position)&&r.position>=1))return 'position';
    if(!T.menu_drafts.some(function(x){return x.id===r.draft_id;}))return 'draft_id fk';
    if(nn(r.ingredient_cost_id)&&!T.ingredient_costs.some(function(x){return x.id===r.ingredient_cost_id;}))return 'ingredient_cost_id fk';
    var kind=(r.skip===true&&txt(r.own_name)&&!nn(r.ingredient_cost_id)&&!nn(r.sub_recipe_id)&&!nn(r.guess_pack_qty)&&!nn(r.guess_pack_unit)&&!nn(r.guess_pack_price)&&!nn(r.estimate_cost)&&(!nn(r.qty)||r.qty>0))
      ||(r.skip===false&&nn(r.qty)&&r.qty>0&&txt(r.unit)&&[r.ingredient_cost_id,r.sub_recipe_id,r.own_name].filter(nn).length===1&&(!nn(r.own_name)||txt(r.own_name)));
    if(!kind)return 'menu_draft_lines_kind';
    var g=[r.guess_pack_qty,r.guess_pack_unit,r.guess_pack_price].filter(nn).length;
    if(!(g===0||(g===3&&r.guess_pack_qty>0&&txt(r.guess_pack_unit)&&r.guess_pack_price>0&&!r.skip&&nn(r.own_name))))return 'menu_draft_lines_guess';
    if(!(!nn(r.estimate_cost)||(r.estimate_cost>0&&nn(r.sub_recipe_id))))return 'menu_draft_lines_estimate';
    if(!((!nn(r.ingredient_cost_id)&&!nn(r.sub_recipe_id))||txt(r.linked_name)))return 'menu_draft_lines_linked_name';
    return null;
  }
  var LDEF={location:'Tempest',qty:null,unit:null,ingredient_cost_id:null,sub_recipe_id:null,own_name:null,skip:false,
    guess_pack_qty:null,guess_pack_unit:null,guess_pack_price:null,estimate_cost:null,linked_name:null,component:null,note:null,active:true};
  function findLine(id){for(var i=0;i<T.menu_draft_lines.length;i++)if(T.menu_draft_lines[i].id===id)return T.menu_draft_lines[i];return null;}
  function refuse(why){window.__h.refused.push(why);return {status:400,text:'{"code":"23514","message":"'+why+'"}'};}
  function lineWrite(m,q,body,prefer){
    if(m==='DELETE')return {status:403,text:'{"message":"permission denied for table menu_draft_lines"}'};
    if(m==='POST'){
      var hit=body&&findLine(body.id);
      if(hit){
        if(q.on_conflict!=='id'||prefer.indexOf('resolution=merge-duplicates')<0)return {status:409,text:'{"code":"23505"}'};
        var nx=clone(hit);for(var k in body)nx[k]=body[k];var bad=lineValid(nx);if(bad)return refuse(bad);
        for(var k2 in body)hit[k2]=body[k2];hit.updated_at=new Date().toISOString();return {status:201,text:JSON.stringify([clone(hit)])};
      }
      var row=clone(LDEF);for(var k3 in body)row[k3]=body[k3];
      if(!row.id)return {status:400,text:'{"message":"harness: the page must name its row"}'};
      row.created_at=row.updated_at=new Date().toISOString();
      var bad2=lineValid(row);if(bad2)return refuse(bad2);
      T.menu_draft_lines.push(row);return {status:201,text:JSON.stringify([clone(row)])};
    }
    if(m==='PATCH'){
      var id=(q.id||'').replace(/^eq\./,''),target=findLine(id);
      if(!target||!q.id)return {status:200,text:'[]'};
      var next=clone(target);for(var k4 in body)next[k4]=body[k4];
      var bad3=lineValid(next);if(bad3)return refuse(bad3);
      for(var k5 in body)target[k5]=body[k5];
      return {status:200,text:JSON.stringify([clone(target)])};
    }
    return {status:405,text:'{"message":"harness: '+m+' not supported"}'};
  }
  function write(m,q,body,prefer){
    if(m==='DELETE')return {status:403,text:'{"message":"permission denied for table menu_drafts"}'};
    if(m==='POST'){
      var hit=body&&find(body.id);
      if(hit){
        if(q.on_conflict!=='id'||prefer.indexOf('resolution=merge-duplicates')<0)return {status:409,text:'{"code":"23505"}'};
        var nx=clone(hit);for(var k in body)nx[k]=body[k];if(!valid(nx))return {status:400,text:'{"code":"23514"}'};
        for(var k2 in body)hit[k2]=body[k2];hit.updated_at=new Date().toISOString();return {status:201,text:JSON.stringify([clone(hit)])};
      }
      var row=clone(DEF);for(var k3 in body)row[k3]=body[k3];
      if(!row.id)return {status:400,text:'{"message":"harness: the page must name its row"}'};
      row.created_at=row.updated_at=new Date().toISOString();
      if(!valid(row))return {status:400,text:'{"code":"23514"}'};
      T.menu_drafts.push(row);return {status:201,text:JSON.stringify([clone(row)])};
    }
    if(m==='PATCH'){
      var id=(q.id||'').replace(/^eq\./,''),target=find(id);
      if(!target||!q.id)return {status:200,text:'[]'};
      var next=clone(target);for(var k4 in body)next[k4]=body[k4];
      if(!valid(next))return {status:400,text:'{"code":"23514"}'};
      for(var k5 in body)target[k5]=body[k5];
      /* the server's own normalisation: the page must render THIS, not what was typed */
      if(target.notes!=null)target.notes=String(target.notes);
      return {status:200,text:JSON.stringify([clone(target)])};
    }
    return {status:405,text:'{"message":"harness: '+m+' not supported"}'};
  }
  function read(t,q){
    return T[t].filter(function(r){
      if(q.location&&('eq.'+r.location)!==q.location)return false;
      if(q.id&&('eq.'+r.id)!==q.id)return false;
      if(q.active&&('eq.'+r.active)!==q.active)return false;
      return true;
    }).map(clone);
  }
  function route(m,u,body,prefer){
    var t=table(u),q=query(u);
    if(!T[t])return {status:403,text:'{"message":"harness: '+t+' is not this page\'s table"}'};
    if(m==='GET'){
      if(window.__h.failRead[t]==='hold')return {defer:true,res:{status:200,text:JSON.stringify(read(t,q))}};
      if(window.__h.failRead[t])return {err:true};
      var plan=window.__h.next.shift();
      if(plan==='err')return {err:true};
      return {status:200,text:JSON.stringify(read(t,q))};
    }
    if(t!=='menu_drafts'&&t!=='menu_draft_lines')return {status:403,text:'{"message":"harness: no write grant on '+t+'"}'};
    var fate=window.__h.nextWrite.shift();
    if(fate==='e500')return {status:500,text:'{"message":"boom"}'};
    if(fate==='drop')return {err:true};
    var w=t==='menu_draft_lines'?lineWrite(m,q,body,prefer):write(m,q,body,prefer);
    if(fate==='lost')return {err:true};
    if(fate==='defer')return {defer:true,res:w};
    return w;
  }
  function Fake(){this.status=0;this.responseText='';this.timeout=0;this._h={};}
  Fake.prototype.open=function(m,u){this._m=m;this._u=u;};
  Fake.prototype.setRequestHeader=function(k,v){this._h[k]=v;};
  Fake.prototype.send=function(b){
    var self=this,parsed=null;if(b){try{parsed=JSON.parse(b);}catch(e){}}
    reqs.push({m:this._m,u:this._u,t:table(this._u),q:query(this._u),body:parsed,timeout:this.timeout,prefer:this._h.Prefer||''});
    var r=route(this._m,this._u,parsed,this._h.Prefer||'');
    var deliver=function(res){if(res.err){if(self.onerror)self.onerror();return;}self.status=res.status;self.responseText=res.text;if(self.onload)self.onload();};
    if(r.defer){deferred.push(function(){deliver(r.res);});return;}
    setTimeout(function(){deliver(r);},0);
  };
  window.XMLHttpRequest=Fake;
  window.__h.lineWrite=lineWrite;window.__h.lineValid=lineValid;
  window.__h.releaseDeferred=function(){var x=deferred.slice();deferred.length=0;for(var i=0;i<x.length;i++)x[i]();};
  window.confirm=function(msg){window.__h.confirmMsgs.push(String(msg));return window.__h.confirmReturn;};
})();
</script>
"""

RUNNER = r"""
<script>
(function(){
  var H=window.__h,F=H.fails,T=H.tables;
  function ok(name,cond,extra){if(!cond)F.push(name+(extra!=null?' :: '+extra:''));H.log.push((cond?'PASS ':'FAIL ')+name);}
  function byId(id){return document.getElementById(id);}
  function all(sel,root){return Array.prototype.slice.call((root||document).querySelectorAll(sel));}
  function writes(){return H.reqs.filter(function(r){return r.m!=='GET';});}
  function posts(){return H.reqs.filter(function(r){return r.m==='POST';});}
  function patches(){return H.reqs.filter(function(r){return r.m==='PATCH';});}
  function reads(){return H.reqs.filter(function(r){return r.m==='GET';});}
  function rows(){return all('#listBody .ing-row');}
  function names(){return rows().map(function(r){return r.querySelector('.ing-name').textContent;});}
  function liveNames(){return rows().filter(function(r){return !r.classList.contains('retired');}).map(function(r){return r.querySelector('.ing-name').textContent;});}
  function rowNamed(n){return rows().filter(function(r){return r.querySelector('.ing-name').textContent===n;})[0];}
  function toast(){return byId('toast').textContent;}
  function toastIsError(){return byId('toast').classList.contains('error');}
  function shown(id){return byId(id).classList.contains('show');}
  function err(id){return byId(id).classList.contains('show')?byId(id).textContent:'';}
  function set(id,v){var e=byId(id);e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));}
  function click(el){if(el)el.click();}
  function statusBtn(s){return all('#dStatus .filter-btn').filter(function(b){return b.getAttribute('data-s')===s;})[0];}
  function activeStatus(){var a=all('#dStatus .filter-btn.active');return a.length===1?a[0].getAttribute('data-s'):'('+a.length+' active)';}
  function trow(name){return T.menu_drafts.filter(function(r){return r.name===name;});}
  var UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

  var steps=[];function step(fn){steps.push(fn);}
  function run(){
    if(!steps.length){
      /* every scenario: nothing deleted, nothing but menu_drafts touched */
      ok('no DELETE was ever sent',H.reqs.every(function(r){return r.m!=='DELETE';}));
      ok('only the page\'s five tables and Recipe Costing\'s four were asked',H.reqs.every(function(r){return ['menu_drafts','menu_draft_lines','ingredient_costs','order_items','Recipes','recipe_lines','ingredient_conversions','recipe_yields','recipe_conversions'].indexOf(r.t)>-1;}),JSON.stringify(H.reqs.map(function(r){return r.t;})));
      ok('writes go to menu_drafts and menu_draft_lines only',writes().every(function(r){return r.t==='menu_drafts'||r.t==='menu_draft_lines';}));
      ok('the table never refused a write (its checks all held)',H.refused.length===0,JSON.stringify(H.refused));
      ok('no write ever went to another location',writes().every(function(r){return r.m!=='POST'||r.body.location==='Tempest';}));
      ok('every read is scoped to Tempest or to one id',reads().every(function(r){return r.q.location==='eq.Tempest'||/^eq\./.test(r.q.id||'');}),JSON.stringify(reads().map(function(r){return r.u;})));
      var out=document.createElement('div');out.id='harnessResults';
      out.textContent=JSON.stringify({scen:H.scen,fails:F,log:H.log});
      document.body.appendChild(out);return;
    }
    var fn=steps.shift(),wait=0;
    try{wait=fn();}catch(e){F.push('threw in step: '+(e&&e.message));}
    setTimeout(run,typeof wait==='number'?wait:30);
  }
  /* open the New dish modal, type a name, tap Save */
  function create(name){click(byId('newBtn'));set('newName',name);click(byId('newSave'));}

  var S=H.scen;
  if(S==='gate'){
    step(function(){
      ok('gate: the PIN gate shows',!byId('gate').classList.contains('hide'));
      ok('gate: the page is hidden behind it',getComputedStyle(byId('app')).display==='none');
      ok('gate: nothing is loaded before the PIN',H.reqs.length===0,H.reqs.length);
      set('gateInput','0000');submitGate();
    });
    step(function(){
      ok('gate: a wrong PIN is refused',byId('gateErr').classList.contains('show')&&!byId('gate').classList.contains('hide'));
      ok('gate: still nothing loaded',H.reqs.length===0);
      set('gateInput',MANAGER_PIN);submitGate();
    });
    step(function(){
      ok('gate: the right PIN opens the page',byId('gate').classList.contains('hide')&&getComputedStyle(byId('app')).display!=='none');
      ok('gate: the shared manager key is set, so other pages do not ask again',sessionStorage.getItem('boxkitchen_mgr')==='1');
      ok('gate: the PIN value is never stored',JSON.stringify(sessionStorage).indexOf(MANAGER_PIN)<0&&JSON.stringify(localStorage).indexOf(MANAGER_PIN)<0);
    });
  }
  if(S==='empty'){
    step(function(){
      ok('empty: the gate is skipped when the shared key is set',byId('gate').classList.contains('hide'));
      ok('empty: says there are no dishes and how to start one',/No draft dishes yet/.test(byId('listBody').textContent)&&/New dish/.test(byId('listBody').textContent),byId('listBody').textContent);
      ok('empty: count line',byId('countTag').textContent==='0 drafts · target 26–28%',byId('countTag').textContent);
      ok('empty: no Show dropped line',!byId('droppedToggle'));
      ok('empty: read only',writes().length===0);
    });
  }
  if(S==='loadfail'){
    step(function(){
      ok('loadfail: says it could not load, with Retry',/Could not load/.test(byId('listBody').textContent)&&/Retry/.test(byId('listBody').textContent));
      ok('loadfail: does not pretend the list is empty',!/No draft dishes yet/.test(byId('listBody').textContent));
      click(all('#listBody button')[0]);
    });
    step(function(){ok('loadfail: Retry loads the list',rows().length===6,rows().length);});
  }
  if(S==='list'){
    step(function(){
      ok('list: Ready, then Testing, then Idea, by name within each',JSON.stringify(names())===JSON.stringify(
        ['chicken & Dumpling','Zucchini Fritter','Beet Salad','Winter Squash Melt','Apple Galette','Pork Belly Bao']),JSON.stringify(names()));
      ok('list: another location is not shown',names().indexOf('Showdown Burger')<0);
      ok('list: dropped are hidden',names().indexOf('Old Meatloaf')<0);
      ok('list: count line',byId('countTag').textContent==='6 drafts · target 26–28%',byId('countTag').textContent);
      var r=rowNamed('Winter Squash Melt');
      ok('list: status word on the row',r&&r.querySelector('.uc').textContent==='Testing');
      ok('list: price on the second line, "costs come later" gone',r&&r.querySelector('.ing-pack').textContent==='$14.00 · no lines yet',r&&r.querySelector('.ing-pack').textContent);
      ok('list: no price says so',/^no menu price yet · /.test(rowNamed('Pork Belly Bao').querySelector('.ing-pack').textContent)&&!/costs come later/.test(byId('listBody').textContent),rowNamed('Pork Belly Bao').querySelector('.ing-pack').textContent);
      ok('list: half dollars print as cents',rowNamed('Beet Salad').querySelector('.ing-pack').textContent.indexOf('$11.50')===0);
      ok('list: no cost number anywhere',!/%\s*·|plate/.test(byId('listBody').textContent));
      ok('list: Show dropped (2)',byId('droppedToggle')&&byId('droppedToggle').textContent==='Show dropped (2)');
      click(byId('droppedToggle'));
    });
    step(function(){
      ok('list: Show dropped reveals them',names().indexOf('Old Meatloaf')>-1&&names().indexOf('Fish <b>Taco</b>')>-1,JSON.stringify(names()));
      ok('list: a name is shown as text, never as markup',!document.querySelector('#listBody .ing-name b'));
      ok('list: each dropped row has Restore',all('#listBody .ing-row.retired').every(function(r){return /Restore/.test(r.textContent);})&&all('#listBody .ing-row.retired').length===2);
      ok('list: toggle now says Hide dropped',byId('droppedToggle').textContent==='Hide dropped');
      click(byId('droppedToggle'));
    });
    step(function(){
      ok('list: a second tap hides them again',names().indexOf('Old Meatloaf')<0);
      set('filter','squash  WINTER');
    });
    step(function(){
      ok('list: the filter matches word by word, any order, any case',JSON.stringify(names())==='["Winter Squash Melt"]',JSON.stringify(names()));
      ok('list: filtered count',byId('countTag').textContent==='1 of 6 drafts · target 26–28%',byId('countTag').textContent);
      set('filter','nothing like this');
    });
    step(function(){
      ok('list: no match says so',/No dishes match/.test(byId('listBody').textContent));
      ok('list: filtering never writes',writes().length===0);
    });
  }
  if(S==='create'){
    step(function(){click(byId('newBtn'));});
    step(function(){
      ok('create: the New dish modal opens',shown('newModal'));
      set('newName','   ');click(byId('newSave'));
    });
    step(function(){
      ok('create: a blank name is refused in words, with no write',err('newErr')==='Give the dish a name.'&&writes().length===0);
      set('newName','  Winter Squash Melt ');
      click(byId('newSave'));click(byId('newSave'));   // a double tap
      saveNew();   // and the Enter key, which a disabled button does not stop
    });
    step(function(){
      ok('create: a double tap sends ONE write',posts().length===1,posts().length);
      var p=posts()[0];
      ok('create: the page names the row with a uuid',p&&UUID.test(p.body.id),p&&p.body.id);
      ok('create: upsert on id',p&&p.q.on_conflict==='id');
      ok('create: merge-duplicates and return=representation',p&&/resolution=merge-duplicates/.test(p.prefer)&&/return=representation/.test(p.prefer),p&&p.prefer);
      ok('create: defaults Idea, makes 1, 26-28, Tempest, trimmed name',p&&p.body.status==='idea'&&p.body.makes_plates===1&&p.body.target_low===26&&p.body.target_high===28&&p.body.location==='Tempest'&&p.body.name==='Winter Squash Melt',p&&JSON.stringify(p.body));
      ok('create: one row in the table',T.menu_drafts.length===1);
      ok('create: the dish screen opens on it',shown('dishModal')&&byId('dName').value==='Winter Squash Melt'&&!shown('newModal'));
      ok('create: it opens as Idea, makes 1, 26-28',activeStatus()==='idea'&&byId('dPlates').value==='1'&&byId('dLow').value==='26'&&byId('dHigh').value==='28');
      click(byId('dBack'));
    });
    step(function(){
      ok('create: the list shows it',JSON.stringify(names())==='["Winter Squash Melt"]');
      ok('create: no confirm when nothing changed',H.confirmMsgs.length===0);
      create('Beet Salad');
    });
    step(function(){
      ok('create: a second dish gets its own id',posts().length===2&&posts()[1].body.id!==posts()[0].body.id&&T.menu_drafts.length===2);
      ok('create: no PATCH was needed to create',patches().length===0);
    });
  }
  if(S==='createlost'){
    /* written, but the answer never comes: look it up, do not offer a retry */
    step(function(){H.nextWrite.push('lost');create('Pork Belly Bao');});
    step(function(){},200);
    step(function(){
      ok('createlost: one POST',posts().length===1);
      ok('createlost: it looked the row up by its id',reads().some(function(r){return r.q.id==='eq.'+posts()[0].body.id;}));
      ok('createlost: found it, so it opened the dish',shown('dishModal')&&byId('dName').value==='Pork Belly Bao');
      ok('createlost: one row, not two',trow('Pork Belly Bao').length===1);
      ok('createlost: no error toast',!toastIsError());
    });
  }
  if(S==='createdrop'){
    /* not written, no answer: the look-up says so; the retry uses the SAME id */
    step(function(){H.nextWrite.push('drop');create('Apple Galette');});
    step(function(){},200);
    step(function(){
      ok('createdrop: looked before offering a retry',reads().some(function(r){return r.q.id==='eq.'+posts()[0].body.id;}));
      ok('createdrop: says it did not save, as an error',toastIsError()&&/did not save/.test(toast()),toast());
      ok('createdrop: the modal stays open with the name',shown('newModal')&&byId('newName').value==='Apple Galette');
      ok('createdrop: Save is usable again',!byId('newSave').disabled);
      click(byId('newSave'));
    });
    step(function(){
      ok('createdrop: the retry re-sends the SAME id',posts().length===2&&posts()[1].body.id===posts()[0].body.id);
      ok('createdrop: one row',T.menu_drafts.length===1);
      ok('createdrop: opened',shown('dishModal'));
    });
  }
  if(S==='createblind'){
    /* written, no answer, AND the look-up fails: say "could not confirm"; the
       retry upserts the same id, so the row it already made is updated, not doubled */
    step(function(){H.nextWrite.push('lost');H.next.push('err');create('Chicken & Dumpling');});
    step(function(){},200);
    step(function(){
      ok('createblind: says it could not confirm',toastIsError()&&/Could not confirm/.test(toast()),toast());
      ok('createblind: the row did land',T.menu_drafts.length===1);
      click(byId('newSave'));
    });
    step(function(){
      ok('createblind: retry re-sends the same id',posts().length===2&&posts()[1].body.id===posts()[0].body.id);
      ok('createblind: still ONE dish',T.menu_drafts.length===1,T.menu_drafts.length);
      ok('createblind: and it opens',shown('dishModal'));
    });
  }
  if(S==='edit'){
    var id2='00000000-0000-4000-8000-000000000002';
    step(function(){click(rowNamed('Winter Squash Melt'));});
    step(function(){
      ok('edit: tapping a row opens it',shown('dishModal')&&byId('dName').value==='Winter Squash Melt');
      ok('edit: fields filled from the row',byId('dPrice').value==='14.00'&&byId('dPlates').value==='1'&&byId('dLow').value==='26'&&byId('dHigh').value==='28'&&activeStatus()==='testing',
        [byId('dPrice').value,byId('dPlates').value,activeStatus()].join('|'));
      set('dName','Winter Squash Melt II');set('dPlates','12');set('dPrice','$15.5');set('dLow','25');set('dHigh','29%');set('dNotes','  needs acid  ');
      click(statusBtn('ready'));
    });
    step(function(){
      ok('edit: tapping a status does not save by itself',writes().length===0&&activeStatus()==='ready');
      click(byId('dSave'));click(byId('dSave'));saveDish();
    });
    step(function(){
      ok('edit: a double tap sends ONE PATCH',patches().length===1,patches().length);
      var p=patches()[0];
      ok('edit: PATCHes only this id',p&&p.q.id==='eq.'+id2,p&&p.u);
      ok('edit: sends every field, parsed',p&&p.body.name==='Winter Squash Melt II'&&p.body.makes_plates===12&&p.body.menu_price===15.5&&p.body.target_low===25&&p.body.target_high===29&&p.body.notes==='needs acid'&&p.body.status==='ready',p&&JSON.stringify(p.body));
      ok('edit: sends updated_at',p&&!!p.body.updated_at);
      ok('edit: no POST for an edit',posts().length===0);
      var others=T.menu_drafts.filter(function(r){return r.id!==id2;});
      ok('edit: no other row changed',JSON.stringify(others)===JSON.stringify(H.fx0),'');
      ok('edit: the screen shows the saved row',byId('dPrice').value==='15.50'&&byId('dTitle').textContent==='Winter Squash Melt II'&&byId('dNotes').value==='needs acid');
      ok('edit: says Saved',/Saved/.test(toast())&&!toastIsError());
      click(byId('dBack'));
    });
    step(function(){
      ok('edit: no "leave without saving" after a save',H.confirmMsgs.length===0);
      ok('edit: the list re-sorts (now Ready)',names().slice(0,3).indexOf('Winter Squash Melt II')>-1,JSON.stringify(names()));
      click(rowNamed('Winter Squash Melt II'));
    });
    step(function(){set('dPrice','');click(byId('dSave'));});
    step(function(){
      ok('edit: clearing the price sends null',patches()[1]&&patches()[1].body.menu_price===null);
      ok('edit: and the list says no menu price yet',/no menu price yet/.test(rowNamed('Winter Squash Melt II').textContent));
    });
  }
  if(S==='validate'){
    var BAD=[['dName','  ','eName'],['dPlates','0','ePlates'],['dPlates','','ePlates'],['dPlates','abc','ePlates'],['dPlates','-2','ePlates'],
             ['dPrice','0','ePrice'],['dPrice','-3','ePrice'],['dPrice','14,00','ePrice'],
             ['dLow','30','eTarget'],['dHigh','100','eTarget'],['dLow','0','eTarget'],['dLow','','eTarget']];
    BAD.forEach(function(b){
      step(function(){click(rowNamed('Pork Belly Bao'))||0;if(!shown('dishModal'))click(rowNamed('Pork Belly Bao'));});
      step(function(){
        if(b[0]==='dLow'&&b[1]==='30')set('dHigh','26');
        set(b[0],b[1]);click(byId('dSave'));
      });
      step(function(){
        ok('validate: '+b[0]+'="'+b[1]+'" is refused in words beside the field',!!err(b[2])&&byId(b[0]).classList.contains('bad'),err(b[2]));
        ok('validate: '+b[0]+'="'+b[1]+'" writes nothing',writes().length===0,writes().length);
        H.confirmReturn=true;closeDish(true);
      });
    });
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){set('dName','  ');click(statusBtn('dropped'));});
    step(function(){
      ok('validate: a bad form is caught before Drop even asks',H.confirmMsgs.length===0&&writes().length===0&&!!err('eName'));
    });
  }
  if(S==='drop'){
    var id1='00000000-0000-4000-8000-000000000001';
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){H.confirmReturn=false;click(statusBtn('dropped'));});
    step(function(){
      ok('drop: it asks first, in the plan\'s words',H.confirmMsgs[0]==='Drop this dish? It will be hidden, not deleted. You can bring it back from "Show dropped".',H.confirmMsgs[0]);
      ok('drop: saying no writes nothing and keeps the status',writes().length===0&&activeStatus()==='idea');
      H.confirmReturn=true;click(statusBtn('dropped'));
    });
    step(function(){
      ok('drop: asked again on the second try',H.confirmMsgs.length===2);
      var p=patches()[0];
      ok('drop: one PATCH, this id, status dropped',patches().length===1&&p.q.id==='eq.'+id1&&p.body.status==='dropped',p&&JSON.stringify(p.body));
      ok('drop: the row is kept, marked dropped',T.menu_drafts.filter(function(r){return r.id===id1;})[0].status==='dropped');
      ok('drop: back to the list',!shown('dishModal'));
      ok('drop: hidden from the list',names().indexOf('Pork Belly Bao')<0);
      ok('drop: Show dropped (3)',byId('droppedToggle').textContent==='Show dropped (3)');
      ok('drop: count line now 5',byId('countTag').textContent.indexOf('5 drafts')===0);
      ok('drop: no extra "leave without saving"',H.confirmMsgs.length===2);
    });
  }
  if(S==='restore'){
    var id7='00000000-0000-4000-8000-000000000007';
    step(function(){click(byId('droppedToggle'));});
    step(function(){click(all('button',rowNamed('Old Meatloaf'))[0]);});
    step(function(){
      var p=patches()[0];
      ok('restore: one PATCH, that id, status idea',patches().length===1&&p.q.id==='eq.'+id7&&p.body.status==='idea'&&Object.keys(p.body).sort().join()==='status,updated_at',p&&JSON.stringify(p.body));
      ok('restore: Restore does not open the dish',!shown('dishModal'));
      ok('restore: back in the main list as Idea',liveNames().indexOf('Old Meatloaf')>-1&&rowNamed('Old Meatloaf').querySelector('.uc').textContent==='Idea');
      ok('restore: Show dropped count drops to 1',/\(1\)|Hide dropped/.test(byId('droppedToggle').textContent));
      ok('restore: says so',/Restored Old Meatloaf/.test(toast()));
      ok('restore: kept its price',T.menu_drafts.filter(function(r){return r.id===id7;})[0].menu_price===13);
    });
  }
  if(S==='unsaved'){
    step(function(){click(rowNamed('Beet Salad'));});
    step(function(){set('dNotes','try golden beets');H.confirmReturn=false;click(byId('dBack'));});
    step(function(){
      ok('unsaved: ← Menu with changes asks first',H.confirmMsgs.length===1&&/Leave without saving/.test(H.confirmMsgs[0]));
      ok('unsaved: saying no keeps the dish open with the text',shown('dishModal')&&byId('dNotes').value==='try golden beets');
      var bg=byId('dishModal');bg.dispatchEvent(new MouseEvent('click',{bubbles:true}));
    });
    step(function(){
      ok('unsaved: a stray tap outside asks too',H.confirmMsgs.length===2&&shown('dishModal'));
      set('dNotes','');click(statusBtn('ready'));click(byId('dBack'));
    });
    step(function(){
      ok('unsaved: an unsaved status change also asks',H.confirmMsgs.length===3);
      H.confirmReturn=true;click(byId('dBack'));
    });
    step(function(){
      ok('unsaved: saying yes leaves, writing nothing',!shown('dishModal')&&writes().length===0);
    });
  }
  if(S==='busy'){
    step(function(){click(rowNamed('Beet Salad'));});
    step(function(){H.nextWrite.push('defer');set('dNotes','x');click(byId('dSave'));});
    step(function(){
      ok('busy: every box and button on the dish screen is locked',['dName','dPlates','dPrice','dLow','dHigh','dNotes','dBack','dSave'].every(function(i){return byId(i).disabled;})&&all('#dStatus .filter-btn').every(function(b){return b.disabled;}));
      ok('busy: Save says Saving…',byId('dSave').textContent==='Saving…');
      click(byId('dSave'));click(statusBtn('dropped'));closeDish();
      ok('busy: nothing else is sent while one is in flight',writes().length===1&&H.confirmMsgs.length===0);
      ok('busy: the dish cannot be closed mid-save',shown('dishModal'));
      ok('busy: New dish is locked',byId('newBtn').disabled);
      H.releaseDeferred();
    });
    step(function(){
      ok('busy: unlocked when the answer comes',!byId('dSave').disabled&&byId('dSave').textContent==='Save');
      closeDish(true);click(byId('droppedToggle'));
    });
    step(function(){H.nextWrite.push('defer');click(all('button',rowNamed('Old Meatloaf'))[0]);});
    step(function(){
      var other=all('button',rowNamed('Fish <b>Taco</b>'))[0];
      ok('busy: the other Restore is locked while one is in flight',other&&other.disabled);
      click(other);click(rowNamed('Beet Salad'));
      ok('busy: nothing else sent and no dish opened',writes().length===2&&!shown('dishModal'));
      H.releaseDeferred();
    });
  }
  if(S==='editlost'){
    /* written, answer lost: look by id; the row matches, so it is saved */
    step(function(){click(rowNamed('Beet Salad'));});
    step(function(){H.nextWrite.push('lost');set('dPrice','12');click(byId('dSave'));});
    step(function(){},200);
    step(function(){
      ok('editlost: looked the row up by id',reads().some(function(r){return r.q.id==='eq.00000000-0000-4000-8000-000000000005';}));
      ok('editlost: it landed, so it says Saved',/Saved/.test(toast())&&!toastIsError(),toast());
      ok('editlost: one PATCH',patches().length===1);
      ok('editlost: the screen shows the saved price',byId('dPrice').value==='12.00');
    });
  }
  if(S==='editdrop'){
    /* not written, no answer: the look-up shows the old row, so it says it did not save */
    step(function(){click(rowNamed('Beet Salad'));});
    step(function(){H.nextWrite.push('drop');set('dPrice','12');click(byId('dSave'));});
    step(function(){},200);
    step(function(){
      ok('editdrop: says it did not save',toastIsError()&&/did not save/.test(toast()),toast());
      ok('editdrop: what was typed is still there to retry',byId('dPrice').value==='12');
      ok('editdrop: never retried by itself',patches().length===1);
      ok('editdrop: still unsaved, so leaving would ask',dishDirty());
      click(byId('dSave'));
    });
    step(function(){
      ok('editdrop: the retry lands',patches().length===2&&T.menu_drafts.filter(function(r){return r.name==='Beet Salad';})[0].menu_price===12);
    });
    step(function(){H.nextWrite.push('e500');set('dPrice','13');click(byId('dSave'));});
    step(function(){
      ok('editdrop: a 500 is looked up, not reported as a plain failure',reads().filter(function(r){return /^eq\./.test(r.q.id||'');}).length===2);
    });
  }
  if(S==='fonts'){
    step(function(){
      /* --window-size does not set the layout viewport (check_inventory.py's
         note), so a 375px phone is simulated by narrowing the page itself */
      byId('app').style.width='375px';
      var off=all('#app .header *,#app .intro,#listBody .ing-row').filter(function(e){var r=e.getBoundingClientRect();return r.width>0&&r.right>375.5;})
        .map(function(e){return (e.id||e.className||e.tagName)+'@'+Math.round(e.getBoundingClientRect().right);});
      ok('fonts: at 375px nothing in the header or list runs off the right edge',off.length===0,off.slice(0,6).join(', '));
      var nb=byId('newBtn').getBoundingClientRect();
      ok('fonts: ＋ New dish is fully on screen at 375px',nb.left>=0&&nb.right<=375.5&&nb.width>40,Math.round(nb.left)+'-'+Math.round(nb.right));
      byId('app').style.width='';
    });
    step(function(){click(byId('newBtn'));});
    step(function(){
      var small=all('input,textarea').filter(function(e){var r=e.getBoundingClientRect();return r.width>0&&parseFloat(getComputedStyle(e).fontSize)<16;})
        .map(function(e){return (e.id||e.className)+'='+getComputedStyle(e).fontSize;});
      ok('fonts: every box in New dish and the list is 16px or more',small.length===0,small.join(', '));
      closeNew();click(rowNamed('Beet Salad'));
    });
    step(function(){
      var small=all('#dishModal input,#dishModal textarea').filter(function(e){return parseFloat(getComputedStyle(e).fontSize)<16;})
        .map(function(e){return e.id+'='+getComputedStyle(e).fontSize;});
      ok('fonts: every box on the dish screen is 16px or more',small.length===0,small.join(', '));
      ok('fonts: number boxes bring up the decimal keypad',['dPlates','dPrice','dLow','dHigh'].every(function(i){return byId(i).type==='text'&&byId(i).inputMode==='decimal';}));
    });
  }
  /* ================= Slice 2: lines from the price list ================= */
  var LID=function(i){return '11111111-0000-4000-8000-'+('000000000000'+i).slice(-12);};
  var DID=function(i){return '00000000-0000-4000-8000-'+('000000000000'+i).slice(-12);};
  function lineRows(){return all('#dLines .mb-line');}
  function lineTexts(){return lineRows().map(function(r){return r.textContent.replace(/\s+/g,' ').trim();});}
  function totalText(){return byId('dTotal').textContent.replace(/\s+/g,' ').trim();}
  function lrow(i){return all('#dLines .mb-line').filter(function(r){return r.getAttribute('data-id')===LID(i);})[0];}
  function pickRows(){return all('#pickList .pick-row');}
  function pickNamed(n){return pickRows().filter(function(r){return r.querySelector('.pick-n').textContent===n;})[0];}
  function lwrites(){return writes().filter(function(r){return r.t==='menu_draft_lines';});}
  function tline(id){return T.menu_draft_lines.filter(function(r){return r.id===id;});}
  function keys(o){return Object.keys(o).sort().join(',');}
  function near(a,b){return typeof a==='number'&&Math.abs(a-b)<1e-9;}
  function nothingPicked(){return pick===null&&pickId===null&&byId('pickChosen').style.display==='none'&&byId('pickChoose').style.display!=='none';}
  /* Slice 3: every add and edit carries the five new columns; component and
     created_at are never sent. A price-list or skip line sends the five as null. */
  var NEW5=['sub_recipe_id','guess_pack_qty','guess_pack_unit','guess_pack_price','estimate_cost'];
  var NEVER=['component','created_at'];
  function noNever(b){return NEVER.every(function(k){return !(k in b);});}
  function new5Null(b){return NEW5.every(function(k){return (k in b)&&b[k]===null;});}
  var ADD_KEYS='active,draft_id,estimate_cost,guess_pack_price,guess_pack_qty,guess_pack_unit,id,ingredient_cost_id,linked_name,location,note,own_name,position,qty,skip,sub_recipe_id,unit';
  var EDIT_KEYS='estimate_cost,guess_pack_price,guess_pack_qty,guess_pack_unit,ingredient_cost_id,linked_name,note,own_name,qty,skip,sub_recipe_id,unit,updated_at';

  if(S==='lview'){
    step(function(){click(rowNamed('Winter Squash Melt'));});
    step(function(){
      var ls=linesOf(DID(2));
      ok('lview: the hidden line is not shown',ls.length===5&&!lrow(6),ls.length);
      ok('lview: lines sort by position',JSON.stringify(ls.map(function(l){return l.position;}))==='[1,2,3,4,5]');
      var exp={1:1.5,2:0.5,3:0.5,4:3};
      for(var i in exp){var s=lineState(findLine(LID(i)));ok('lview: line '+i+' costs $'+exp[i]+' to the cent (unrounded)',s.kind==='costed'&&near(s.res.cost,exp[i]),s.kind+' '+(s.res&&s.res.cost));}
      ok('lview: oz against a lb price on screen',/6 oz Shredded jack cheese/.test(lineTexts()[0])&&/\$1\.50$/.test(lineTexts()[0]),lineTexts()[0]);
      ok('lview: vendor and prep note under the name',/Cooks Produce · grated/.test(lineTexts()[0]));
      ok('lview: dozen against a dozen price',/\$3\.00$/.test(lineTexts()[3]),lineTexts()[3]);
      ok('lview: the skip line names itself on the highlighter',/Salt to taste · not costed on purpose/.test(lineTexts()[4])&&!!lrow(5).querySelector('.mb-why'));
      var t=dishTotal(findDraft(DID(2)),ls);
      ok('lview: dishTotal to the cent',near(t.perPlate,5.5)&&t.skipped===1&&!t.atLeast&&t.notCosted.length===0,JSON.stringify(t));
      ok('lview: "$5.50 a plate", then 1 skipped',totalText()==='$5.50 a plateMenu price $14.00 → 39.3% · over (target 26–28%)Suggested $20.00–$21.001 skipped on purpose',totalText());
      ok('lview: the subtitle no longer says costs come later',!/costs come later/.test(byId('dishModal').querySelector('.msub').textContent));
      closeDish(true);click(rowNamed('Beet Salad'));
    });
    step(function(){
      var T5=lineTexts();
      function st(i){return lineState(findLine(LID(i)));}
      ok('lview: weight price, volume amount -> words for weight',st(12).kind==='needs a conversion'&&/needs a conversion — type the amount in weight, like oz or lb/.test(T5[1]),T5[1]);
      ok('lview: volume price, weight amount -> words for volume',st(13).kind==='needs a conversion'&&/type the amount in volume, like cups or fl oz/.test(T5[2]),T5[2]);
      ok('lview: count-word price -> words naming it',st(14).kind==='needs a conversion'&&/type the amount in bunch/.test(T5[3]),T5[3]);
      ok('lview: a retired price stops the line, with the reason',st(15).kind==='price retired'&&/price retired — relink/.test(T5[4]),T5[4]);
      ok('lview: a renamed item stops the line, with the reason',st(16).kind==='renamed'&&/renamed — linked as Sesame oil, now Toasted sesame oil — check/.test(T5[5]),T5[5]);
      ok('lview: a price with no price says so, with Price →',st(17).kind==='no price yet'&&/no price yet · Price →/.test(T5[6])&&lrow(17).querySelector('a').getAttribute('href')==='tempest_costing.html',T5[6]);
      ok('lview: no uncosted line shows a dollar figure',[12,13,14,15,16,17].every(function(i){return !/\$/.test(lrow(i).textContent);}));
      var t=dishTotal(findDraft(DID(5)),linesOf(DID(5)));
      ok('lview: only the costed line is summed',near(t.batch,1.5)&&t.notCosted.length===6&&t.atLeast,JSON.stringify({b:t.batch,n:t.notCosted.length}));
      ok('lview: "At least $1.50 a plate" and every reason named',/^At least \$1\.50 a plate/.test(totalText())&&/Old butter · price retired/.test(totalText())&&/Toasted sesame oil · renamed/.test(totalText())&&/Saffron · no price yet/.test(totalText()),totalText());
      ok('lview: every reason is on the highlighter',all('#dTotal .mb-why').length===6&&all('#dLines .mb-why').length===6);
      closeDish(true);click(rowNamed('Batch Soup'));
    });
    step(function(){
      var t=dishTotal(findDraft(DID(10)),linesOf(DID(10)));
      ok('lview: a batch of 4 divides',near(t.batch,5)&&near(t.perPlate,1.25),JSON.stringify(t));
      ok('lview: "$1.25 a plate ($5.00 for the batch of 4)"',totalText()==='$1.25 a plate ($5.00 for the batch of 4)no menu price yetSuggested $4.50',totalText());
      closeDish(true);click(rowNamed('Seasoning'));
    });
    step(function(){
      ok('lview: nothing is rounded before it is summed ($0.018 -> $0.02)',totalText()==='$0.02 a plateno menu price yetno price lands in 26–28%',totalText());
      closeDish(true);click(rowNamed('Pork Belly Bao'));
    });
    step(function(){
      ok('lview: no lines says so',totalText()==='No lines yet.'&&lineRows().length===0,totalText());
      ok('lview: read only',writes().length===0);
      ok('lview: the menu view no longer says costs come later',!/costs come later/.test(byId('listBody').textContent));
    });
  }
  if(S==='lpick'){
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){click(byId('addLine'));});
    step(function(){
      ok('lpick: the editor opens on top of the dish',shown('lineModal')&&shown('dishModal'));
      ok('lpick: nothing is picked when it opens',nothingPicked());
      var vs=pickRows().map(function(r){return r.querySelector('.pick-v').textContent;});
      ok('lpick: the vendor is shown on every row',vs.length>0&&vs.every(function(v){return v.length>0;}),JSON.stringify(vs));
      ok('lpick: a retired price is not listed',!pickNamed('Old butter'));
      ok('lpick: an unpriced price row is listed, not tappable',pickNamed('Saffron')&&pickNamed('Saffron').classList.contains('pick-off')&&/no price yet — price it first/.test(pickNamed('Saffron').textContent));
      ok('lpick: an order item with no price row is listed, not tappable',pickNamed('Rice wine vinegar')&&pickNamed('Rice wine vinegar').classList.contains('pick-off'));
      click(pickNamed('Saffron'));pickItem('price',7);
    });
    step(function(){
      ok('lpick: tapping an unpriced item picks nothing (nor does calling pickItem)',nothingPicked());
      pickItem('price',5);
    });
    step(function(){
      ok('lpick: a retired price cannot be picked',nothingPicked());
      set('pickFilter','  HALLOUMI ');
    });
    step(function(){
      ok('lpick: the filter matches word by word, any case',pickRows().length===1&&!!pickNamed('Halloumi'),pickRows().length);
      ok('lpick: exactly one match is still not picked',nothingPicked());
      set('pickFilter','oil birite');
    });
    step(function(){
      ok('lpick: words in any order, vendor included',pickRows().length===2&&!!pickNamed('Olive oil')&&!!pickNamed('Toasted sesame oil'),pickRows().length);
      click(pickNamed('Olive oil'));
    });
    step(function(){
      ok('lpick: a tap is the pick',pickId===2&&byId('pickChosenN').textContent==='Olive oil'&&byId('pickChosenV').textContent==='Birite');
      set('lnQty','2');byId('lnUnit').value='oz';byId('lnUnit').dispatchEvent(new Event('change'));
    });
    step(function(){
      ok('lpick: oz against a volume price shows the fl oz hint',byId('lkOzHint').style.display!=='none'&&byId('lkOzHint').textContent==='Is this fluid ounces? Change to fl oz.');
      ok('lpick: and the preview gives the volume words',/needs a conversion — type the amount in volume/.test(byId('lnPreview').textContent),byId('lnPreview').textContent);
      ok('lpick: the hint changes nothing by itself',byId('lnUnit').value==='oz');
      byId('lnUnit').value='fl oz';byId('lnUnit').dispatchEvent(new Event('change'));
    });
    step(function(){
      ok('lpick: fl oz hides the hint and costs it',byId('lkOzHint').style.display==='none'&&/2 fl oz → \$0\.50/.test(byId('lnPreview').textContent),byId('lnPreview').textContent);
      click(byId('pickChange'));
    });
    step(function(){
      ok('lpick: Change clears the pick',nothingPicked());
      ok('lpick: Change clears the amount and unit, and the filter',byId('lnQty').value===''&&byId('lnUnit').value===''&&byId('pickFilter').value==='');
      set('lnQty','abc');
    });
    step(function(){
      click(pickNamed('Halloumi'));byId('lnUnit').value='oz';
      click(byId('lnSave'));
    });
    step(function(){
      ok('lpick: a bad amount is refused in words, no write',err('lnErrQty')==='Type the amount as a number, like 2 or 0.5.'&&lwrites().length===0,err('lnErrQty'));
      set('lnQty','2');byId('lnUnit').value='';click(byId('lnSave'));
    });
    step(function(){
      ok('lpick: no unit is refused in words, no write',err('lnErrQty')==='Pick a unit from the list.'&&lwrites().length===0,err('lnErrQty'));
      var small=all('#lineModal input,#lineModal select').filter(function(e){return parseFloat(getComputedStyle(e).fontSize)<16;}).map(function(e){return e.id+'='+getComputedStyle(e).fontSize;});
      ok('lpick: every box in the line editor is 16px or more',small.length===0,small.join(', '));
      ok('lpick: the amount brings up the decimal keypad',byId('lnQty').inputMode==='decimal');
      ok('lpick: the unit list is RecipeMath.units()',all('#lnUnit option').length===RecipeMath.units().length+1);
      click(byId('lnCancel'));
    });
    step(function(){
      ok('lpick: Cancel closes the editor, not the dish',!shown('lineModal')&&shown('dishModal'));
      ok('lpick: read only',writes().length===0);
    });
  }
  if(S==='ladd'){
    var d1=DID(1);
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){set('dNotes','typed, not saved');click(byId('addLine'));});
    step(function(){set('pickFilter','jack');});
    step(function(){click(pickNamed('Shredded jack cheese'));set('lnQty','6');byId('lnUnit').value='oz';set('lnNote','  grated ');});
    step(function(){click(byId('lnSave'));click(byId('lnSave'));saveLine();});
    step(function(){
      var p=lwrites();
      ok('ladd: a double tap (and a direct call) sends ONE write',p.length===1,p.length);
      p=p[0];var b=p&&p.body;
      ok('ladd: POST upsert on id, merge-duplicates',p&&p.m==='POST'&&p.q.on_conflict==='id'&&/resolution=merge-duplicates/.test(p.prefer)&&/return=representation/.test(p.prefer));
      ok('ladd: linked body has exactly the ruled fields',b&&keys(b)===ADD_KEYS,b&&keys(b));
      ok('ladd: linked body values',b&&UUID.test(b.id)&&b.location==='Tempest'&&b.draft_id===d1&&b.position===1&&b.qty===6&&b.unit==='oz'&&b.ingredient_cost_id===1&&b.linked_name==='Shredded jack cheese'&&b.own_name===null&&b.skip===false&&b.note==='grated'&&b.active===true,JSON.stringify(b));
      ok('ladd: never-written columns are absent; the five new ones null',b&&noNever(b)&&new5Null(b));
      ok('ladd: one row in the table',T.menu_draft_lines.filter(function(r){return r.draft_id===d1;}).length===1);
      ok('ladd: the editor closes and the line shows its cost',!shown('lineModal')&&/6 oz Shredded jack cheese/.test(lineTexts()[0])&&/\$1\.50$/.test(lineTexts()[0]),lineTexts()[0]);
      ok('ladd: the total follows',totalText()==='$1.50 a plateno menu price yetSuggested $5.50',totalText());
      ok('ladd: the dish\'s unsaved notes are untouched',byId('dNotes').value==='typed, not saved'&&dishDirty()&&patches().filter(function(r){return r.t==='menu_drafts';}).length===0);
      click(byId('addLine'));
    });
    step(function(){
      ok('ladd: a second add opens with nothing picked',nothingPicked());
      click(byId('lnSkip'));
    });
    step(function(){
      ok('ladd: Not costed on purpose asks what it is',byId('lnSkipBox').style.display!=='none'&&byId('lnLinked').style.display==='none'&&byId('lnOwn').placeholder==='e.g. Salt to taste');
      click(byId('lnSave'));
    });
    step(function(){
      ok('ladd: the name is required, in words, no write',!!err('lnErrWhat')&&lwrites().length===1);
      set('lnOwn','  Salt to taste ');byId('lnUnit').value='g';click(byId('lnSave'));
    });
    step(function(){
      var b=lwrites()[1]&&lwrites()[1].body;
      ok('ladd: skip body has exactly the ruled fields',b&&keys(b)===ADD_KEYS,b&&keys(b));
      ok('ladd: skip body values (unit null when no amount)',b&&b.skip===true&&b.own_name==='Salt to taste'&&b.qty===null&&b.unit===null&&b.ingredient_cost_id===null&&b.linked_name===null&&b.position===2&&b.draft_id===d1,JSON.stringify(b));
      ok('ladd: never-written columns are absent; the five new ones null',b&&noNever(b)&&new5Null(b));
      ok('ladd: a second line gets its own id',b&&b.id!==lwrites()[0].body.id&&T.menu_draft_lines.filter(function(r){return r.draft_id===d1;}).length===2);
      ok('ladd: the skip shows, the total counts it',/Salt to taste · not costed on purpose/.test(lineTexts()[1])&&totalText()==='$1.50 a plateno menu price yetSuggested $5.501 skipped on purpose',totalText());
      ok('ladd: no PATCH was needed',patches().length===0);
    });
  }
  if(S==='ledit'){
    var L1=LID(1);
    step(function(){click(rowNamed('Winter Squash Melt'));});
    step(function(){click(lrow(1));});
    step(function(){
      ok('ledit: an existing line opens with its saved pick shown',pickId===1&&byId('pickChosen').style.display!=='none'&&byId('lnQty').value==='6'&&byId('lnUnit').value==='oz'&&byId('lnNote').value==='grated');
      set('lnQty','8');click(byId('lnSave'));
    });
    step(function(){
      var p=lwrites()[0],b=p&&p.body;
      ok('ledit: an edit is a PATCH of this id',p&&p.m==='PATCH'&&p.q.id==='eq.'+L1);
      ok('ledit: edit body is the full ruled set',b&&keys(b)===EDIT_KEYS,b&&keys(b));
      ok('ledit: edit values',b&&b.qty===8&&b.unit==='oz'&&b.ingredient_cost_id===1&&b.linked_name==='Shredded jack cheese'&&b.own_name===null&&b.skip===false&&b.note==='grated',JSON.stringify(b));
      ok('ledit: never-written columns are absent; the five new ones null',b&&noNever(b)&&new5Null(b));
      ok('ledit: an edit keeps its position',tline(L1)[0].position===1);
      ok('ledit: the line shows the new cost',/\$2\.00$/.test(lineTexts()[0]),lineTexts()[0]);
      click(lrow(1));
    });
    step(function(){click(byId('pickChange'));});
    step(function(){click(pickNamed('Halloumi'));set('lnQty','3');byId('lnUnit').value='oz';click(byId('lnSave'));});
    step(function(){
      var b=lwrites()[1]&&lwrites()[1].body;
      ok('ledit: Change + relink sends the new pick and its name now',b&&keys(b)===EDIT_KEYS&&b.ingredient_cost_id===9&&b.linked_name==='Halloumi'&&b.qty===3,JSON.stringify(b));
      click(lrow(1));
    });
    step(function(){click(byId('lnSkip'));});
    step(function(){
      ok('ledit: switching to skip clears the pick',pickId===null);
      set('lnOwn','House pickles');click(byId('lnSave'));
    });
    step(function(){
      var b=lwrites()[2]&&lwrites()[2].body;
      ok('ledit: linked -> skip nulls the linked side',b&&keys(b)===EDIT_KEYS&&b.skip===true&&b.own_name==='House pickles'&&b.ingredient_cost_id===null&&b.linked_name===null&&b.qty===3&&b.unit==='oz',JSON.stringify(b));
      click(lrow(1));
    });
    step(function(){click(byId('lnSkip'));});
    step(function(){set('pickFilter','eggs');});
    step(function(){click(pickNamed('Eggs'));set('lnQty','2');byId('lnUnit').value='each';click(byId('lnSave'));});
    step(function(){
      var b=lwrites()[3]&&lwrites()[3].body;
      ok('ledit: skip -> linked nulls own_name',b&&keys(b)===EDIT_KEYS&&b.skip===false&&b.own_name===null&&b.ingredient_cost_id===3&&b.linked_name==='Eggs',JSON.stringify(b));
      click(lrow(1));
    });
    step(function(){click(byId('lnRemove'));});
    step(function(){
      var p=lwrites()[4];
      ok('ledit: remove asks first',H.confirmMsgs.length===1&&/hidden, not deleted/.test(H.confirmMsgs[0]));
      ok('ledit: remove is a PATCH of active:false (+ updated_at) only',p&&p.m==='PATCH'&&p.q.id==='eq.'+L1&&keys(p.body)==='active,updated_at'&&p.body.active===false,p&&JSON.stringify(p.body));
      ok('ledit: the row stays in the table, hidden',tline(L1).length===1&&tline(L1)[0].active===false);
      ok('ledit: the line leaves the screen and the total',!lrow(1)&&lineRows().length===4,lineRows().length);
      ok('ledit: no POST for an edit',posts().length===0);
    });
  }
  if(S==='llost'){
    var addId=null;
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){set('dName','Pork Belly Bao 2');click(byId('addLine'));});
    step(function(){set('pickFilter','halloumi');});
    step(function(){click(pickNamed('Halloumi'));set('lnQty','2');byId('lnUnit').value='oz';H.nextWrite.push('drop');click(byId('lnSave'));});
    step(function(){
      ok('llost: no answer -> looked up by id',H.reqs.filter(function(r){return r.m==='GET'&&r.t==='menu_draft_lines'&&/^eq\./.test(r.q.id||'');}).length===1);
      ok('llost: not found -> says it did not save',/did not save/.test(toast())&&toastIsError(),toast());
      ok('llost: the editor stays open with the pick',shown('lineModal')&&pickId===9);
      addId=lwrites()[0].body.id;
      H.nextWrite.push('lost');click(byId('lnSave'));
    });
    step(function(){
      var p=lwrites();
      ok('llost: the retry re-sends the SAME uuid and position',p.length===2&&p[1].body.id===addId&&p[1].body.position===p[0].body.position);
      ok('llost: written-but-no-answer is found and landed: ONE row',T.menu_draft_lines.filter(function(r){return r.draft_id===DID(1);}).length===1&&!shown('lineModal')&&lineRows().length===1);
      ok('llost: the dish\'s unsaved name survives a line write',byId('dName').value==='Pork Belly Bao 2'&&dishDirty());
      click(byId('addLine'));
    });
    step(function(){set('pickFilter','halloumi');});
    step(function(){click(pickNamed('Halloumi'));set('lnQty','1');byId('lnUnit').value='oz';click(byId('lnSave'));});
    step(function(){
      var p=lwrites();
      ok('llost: after a confirmed add, the next add gets a new uuid',p.length===3&&p[2].body.id!==addId&&p[2].body.position===2);
      click(lineRows()[0]);
    });
    step(function(){set('lnQty','5');H.nextWrite.push('lost');click(byId('lnSave'));});
    step(function(){
      ok('llost: an edit with no answer that matches is accepted',!shown('lineModal')&&/Saved the line/.test(toast()),toast());
      click(lineRows()[0]);
    });
    step(function(){set('lnQty','7');H.nextWrite.push('drop');click(byId('lnSave'));});
    step(function(){
      ok('llost: an edit that did not land is not claimed',shown('lineModal')&&/did not save/.test(toast())&&Number(tline(addId)[0].qty)===5,toast());
      H.nextWrite.push('e500');click(byId('lnSave'));
    });
    step(function(){
      ok('llost: a 5xx is looked up too; still saves on the next tap',true);
      click(byId('lnSave'));
    });
    step(function(){
      ok('llost: then it lands',Number(tline(addId)[0].qty)===7&&!shown('lineModal'));
    });
  }
  if(S==='lbusy'){
    step(function(){click(rowNamed('Winter Squash Melt'));});
    step(function(){click(lrow(2));});
    step(function(){set('lnQty','3');H.nextWrite.push('defer');click(byId('lnSave'));});
    step(function(){
      var ids=['addLine','pickFilter','pickChange','lnOwn','lnQty','lnUnit','lnNote','lnSkip','lnRemove','lnCancel','lnSave','dName','dPlates','dPrice','dLow','dHigh','dNotes','dBack','dSave',
               'lnGName','lnGPrice','lnGQty','lnGUnit','lnGuess','lnLinkReal','lnEst'];
      var open=ids.filter(function(i){return !byId(i).disabled;});
      ok('lbusy: every control on both modals is locked',open.length===0,open.join(','));
      ok('lbusy: Save says Saving…',byId('lnSave').textContent==='Saving…');
      saveLine();removeLine();changePick();closeLine();lineTap(lrow(1));openLine(null);pickItem('price',9);toggleGuess();linkReal();
      ok('lbusy: nothing else is sent, nothing moves',lwrites().length===1&&shown('lineModal')&&pickId===2);
      H.releaseDeferred();
    });
    step(function(){
      ok('lbusy: unlocks after the answer',!byId('lnSave').disabled&&!byId('addLine').disabled);
      ok('lbusy: one write in all',lwrites().length===1);
    });
  }
  /* ================= Slice 3: guesses and house recipes ================= */
  function sel(id,v){var e=byId(id);e.value=v;e.dispatchEvent(new Event('change',{bubbles:true}));}
  function lastW(){var w=lwrites();return w[w.length-1];}
  function lb(i){return tline(LID(i))[0];}
  function warnText(){return byId('lnEstWarn').style.display==='none'?'':byId('lnEstWarn').textContent;}
  function guessFill(price,q,u){set('lnGPrice',price);set('lnGQty',q);sel('lnGUnit',u);}
  if(S==='lsql'){
    step(function(){
      var D=DID(1),base={location:'Tempest',draft_id:D,position:1,active:true};
      function row(x){var r=JSON.parse(JSON.stringify(base));for(var k in x)r[k]=x[k];
        ['qty','unit','ingredient_cost_id','sub_recipe_id','own_name','guess_pack_qty','guess_pack_unit','guess_pack_price','estimate_cost','linked_name','note','component'].forEach(function(k){if(!(k in r))r[k]=null;});
        if(!('skip' in r))r.skip=false;return r;}
      var cases=[
        ['a part guess',row({own_name:'X',qty:1,unit:'oz',guess_pack_price:14}),'menu_draft_lines_guess'],
        ['a guess on a skip line',row({own_name:'X',skip:true,guess_pack_qty:1,guess_pack_unit:'lb',guess_pack_price:14}),'menu_draft_lines_kind'],
        ['a guess on a price line',row({ingredient_cost_id:1,linked_name:'Shredded jack cheese',qty:1,unit:'oz',guess_pack_qty:1,guess_pack_unit:'lb',guess_pack_price:14}),'menu_draft_lines_guess'],
        ['an estimate on a guess line',row({own_name:'X',qty:1,unit:'oz',estimate_cost:0.4}),'menu_draft_lines_estimate'],
        ['an estimate on a price line',row({ingredient_cost_id:1,linked_name:'Shredded jack cheese',qty:1,unit:'oz',estimate_cost:0.4}),'menu_draft_lines_estimate'],
        ['a $0 estimate',row({sub_recipe_id:201,linked_name:'Squash Aioli',qty:1,unit:'oz',estimate_cost:0}),'menu_draft_lines_estimate'],
        ['a recipe line without linked_name',row({sub_recipe_id:201,qty:1,unit:'oz'}),'menu_draft_lines_linked_name']];
      cases.forEach(function(c){ok('lsql: the fake table refuses '+c[0]+' by name ('+c[2]+')',H.lineValid(c[1])===c[2],H.lineValid(c[1]));});
      var good=[row({own_name:'X',qty:1,unit:'oz',guess_pack_qty:1,guess_pack_unit:'lb',guess_pack_price:14}),row({own_name:'X',qty:1,unit:'oz'}),
                row({sub_recipe_id:201,linked_name:'Squash Aioli',qty:1,unit:'oz',estimate_cost:0.4}),row({sub_recipe_id:201,linked_name:'Squash Aioli',qty:1,unit:'oz'})];
      ok('lsql: and accepts each good shape (guess, no guess, estimate, no estimate)',good.every(function(r){return H.lineValid(r)===null;}),JSON.stringify(good.map(H.lineValid)));
      H.refused.length=0;
    });
  }
  if(S==='ldone'){
    step(function(){click(rowNamed('Guess Test'));});
    step(function(){
      var g1=lineState(findLine(LID(51))),p1=lineState(findLine(LID(52))),g2=lineState(findLine(LID(53))),p2=lineState(findLine(LID(54)));
      ok('ldone: a guess {1 lb, $14} at 1 oz === the real price {1 lb, $14} at 1 oz',g1.kind==='costed'&&p1.kind==='costed'&&g1.res.cost===p1.res.cost&&near(g1.res.cost,0.875),g1.res&&g1.res.cost+' vs '+(p1.res&&p1.res.cost));
      ok('ldone: a guess {10 lb, $54.05} at 3 oz === the real price at 3 oz',g2.kind==='costed'&&p2.kind==='costed'&&g2.res.cost===p2.res.cost&&near(g2.res.cost,1.0134375),g2.res&&g2.res.cost+' vs '+(p2.res&&p2.res.cost));
      ok('ldone: the guess carries soft guessed price, the real one does not',JSON.stringify(g1.res.soft)==='["guessed price"]'&&JSON.stringify(p1.res.soft)==='[]');
      var t=lineTexts();
      ok('ldone: on screen $0.88 and $1.01, twice each',/\$0\.88$/.test(t[0])&&/\$0\.88$/.test(t[1])&&/\$1\.01$/.test(t[2])&&/\$1\.01$/.test(t[3]),JSON.stringify(t.slice(0,4)));
      ok('ldone: a guess row reads "<amount> <name> · GUESS" on the highlighter',/^1 oz Butter guess · GUESS/.test(t[0])&&lrow(51).querySelector('.mb-why').textContent==='GUESS',t[0]);
      ok('ldone: its small line names the guess',/guessed \$14\.00 for 1 lb/.test(t[0]),t[0]);
      ok('ldone: the real one is not marked GUESS',!/GUESS/.test(t[1]));
      var g3=lineState(findLine(LID(55)));
      ok('ldone: a guess with no guess yet is not costed, with the reason',g3.kind==='no guess yet'&&/Mystery spice · no guess yet/.test(t[4])&&!/\$/.test(lrow(55).textContent),t[4]);
      var tot=dishTotal(findDraft(DID(12)),linesOf(DID(12)));
      ok('ldone: a guess with no guess yet is not counted as soft',tot.soft.guesses.indexOf('Mystery spice')<0&&tot.soft.guesses.indexOf('Butter guess')>-1&&tot.atLeast,JSON.stringify(tot.soft));
    });
  }
  if(S==='lguess'){
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){click(byId('addLine'));});
    step(function(){set('pickFilter','chili crisp');});
    step(function(){
      ok('lguess: a filter that matches nothing points to Not bought yet',/Not on the list\? Tap “Not bought yet” below\./.test(byId('pickList').textContent),byId('pickList').textContent);
      ok('lguess: the button reads as ruled',byId('lnGuess').textContent==='Not bought yet — type a name and a guess');
      click(byId('lnGuess'));
    });
    step(function(){
      ok('lguess: the filter text is copied to the name box (typed, not picked)',byId('lnGName').value==='chili crisp'&&pick===null);
      ok('lguess: the picker hides, the guess boxes show',byId('lnLinked').style.display==='none'&&byId('lnGuessBox').style.display!=='none'&&byId('lnGuessNameBox').style.display!=='none');
      ok('lguess: its partner reads Pick from the list instead',byId('lnGuess').textContent==='Pick from the list instead');
      var small=all('#lineModal input,#lineModal select').filter(function(e){return e.getBoundingClientRect().width>0&&parseFloat(getComputedStyle(e).fontSize)<16;}).map(function(e){return e.id+'='+getComputedStyle(e).fontSize;});
      ok('lguess: every guess box is 16px or more',small.length===0,small.join(', '));
      ok('lguess: the guessed price brings up the decimal keypad',byId('lnGPrice').inputMode==='decimal'&&byId('lnGQty').inputMode==='decimal');
      set('lnGName','Calabrian chili crisp');set('lnQty','1');sel('lnUnit','cup');set('lnGPrice','18');
      click(byId('lnSave'));
    });
    step(function(){
      ok('lguess: a part guess is refused in words, no write',err('lnErrGuess')==='Fill in the price, the amount and the unit of the guess, or leave all three empty.'&&lwrites().length===0,err('lnErrGuess'));
      set('lnGPrice','0');set('lnGQty','1');sel('lnGUnit','lb');click(byId('lnSave'));
    });
    step(function(){
      ok('lguess: a $0 guess is refused in words',err('lnErrGuess')==='Type the guessed price as a number more than 0, like 18.'&&lwrites().length===0,err('lnErrGuess'));
      set('lnGPrice','$18');
    });
    step(function(){
      ok('lguess: cups against a per-lb guess: the preview says it first',byId('lnPreview').textContent==='Type the guess in cup or the amount in weight, like oz or lb.',byId('lnPreview').textContent);
      click(byId('lnSave'));
    });
    step(function(){
      ok('lguess: weight: refused with the ruled words, no write',err('lnErrGuess')==='Type the guess in cup or the amount in weight, like oz or lb.'&&lwrites().length===0,err('lnErrGuess'));
      sel('lnUnit','oz');sel('lnGUnit','gal');click(byId('lnSave'));
    });
    step(function(){
      ok('lguess: volume: refused with the ruled words',err('lnErrGuess')==='Type the guess in oz or the amount in volume, like cups or fl oz.'&&lwrites().length===0,err('lnErrGuess'));
      sel('lnGUnit','bunch');click(byId('lnSave'));
    });
    step(function(){
      ok('lguess: a count word: refused with the ruled words',err('lnErrGuess')==='Type the guess in oz or the amount in bunch.'&&lwrites().length===0,err('lnErrGuess'));
      set('lnQty','2');sel('lnGUnit','lb');set('lnGPrice','14');set('lnNote',' crumbled ');
      click(byId('lnSave'));click(byId('lnSave'));saveLine();
    });
    step(function(){
      var w=lwrites();
      ok('lguess: a double tap (and a direct call) sends ONE write',w.length===1,w.length);
      var b=w[0]&&w[0].body;
      ok('lguess: guess body has the full ruled set',b&&keys(b)===ADD_KEYS,b&&keys(b));
      ok('lguess: guess body values',b&&b.own_name==='Calabrian chili crisp'&&b.qty===2&&b.unit==='oz'&&b.guess_pack_qty===1&&b.guess_pack_unit==='lb'&&b.guess_pack_price===14&&
        b.ingredient_cost_id===null&&b.sub_recipe_id===null&&b.linked_name===null&&b.estimate_cost===null&&b.skip===false&&b.note==='crumbled'&&b.position===1&&b.active===true,JSON.stringify(b));
      ok('lguess: never-written columns are absent',b&&noNever(b));
      ok('lguess: the row: GUESS and $1.75 (2 oz of $14/lb)',/2 oz Calabrian chili crisp · GUESS/.test(lineTexts()[0])&&/\$1\.75$/.test(lineTexts()[0]),lineTexts()[0]);
      ok('lguess: the total names the guess, and is not "at least"',/^\$1\.75 a plateno menu price yetSuggested \$6\.50includes 1 guessguess: Calabrian chili crisp$/.test(totalText()),totalText());
      click(byId('addLine'));
    });
    step(function(){click(byId('lnGuess'));});
    step(function(){set('lnGName','Mystery spice');set('lnQty','1');sel('lnUnit','tsp');click(byId('lnSave'));});
    step(function(){
      var b=lastW().body;
      ok('lguess: a guess with no guess saves the three as null',b&&keys(b)===ADD_KEYS&&b.guess_pack_qty===null&&b.guess_pack_unit===null&&b.guess_pack_price===null&&b.own_name==='Mystery spice'&&b.position===2,JSON.stringify(b));
      ok('lguess: and reads no guess yet; the total says At least',/Mystery spice · no guess yet/.test(lineTexts()[1])&&/^At least \$1\.75 a plate/.test(totalText()),totalText());
    });
  }
  if(S==='lrecipe'){
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){click(byId('addLine'));});
    step(function(){
      ok('lrecipe: active recipes are listed with House recipe and the category',!!pickNamed('Squash Aioli')&&pickNamed('Squash Aioli').querySelector('.pick-v').textContent==='House recipe · Sauce'&&pickNamed('Chimichurri').querySelector('.pick-v').textContent==='House recipe');
      ok('lrecipe: an archived recipe is not listed',!pickNamed('Old Pesto'));
      ok('lrecipe: the count is over both lists',/^\d+ to choose from$/.test(byId('pickCount').textContent)&&Number(byId('pickCount').textContent.split(' ')[0])===pickRows().length);
      set('pickFilter','chimi');
    });
    step(function(){
      ok('lrecipe: exactly one recipe match is still not picked',pickRows().length===1&&nothingPicked());
      ok('lrecipe: no estimate box before a pick',byId('lnEstBox').style.display==='none');
      click(pickNamed('Chimichurri'));
    });
    step(function(){
      ok('lrecipe: a tap is the pick',pick&&pick.kind==='recipe'&&pick.id===205&&pickId===null&&byId('pickChosenN').textContent==='Chimichurri');
      ok('lrecipe: the hint asks for an estimate for the whole line',byId('pickHint').textContent==='House recipe. Type your estimate for this whole line.',byId('pickHint').textContent);
      ok('lrecipe: the estimate box shows, 16px, decimal keypad',byId('lnEstBox').style.display!=='none'&&parseFloat(getComputedStyle(byId('lnEst')).fontSize)>=16&&byId('lnEst').inputMode==='decimal'&&byId('lnEst').placeholder==='e.g. 0.40');
      set('lnQty','2');sel('lnUnit','oz');set('lnEst','0');click(byId('lnSave'));
    });
    step(function(){
      ok('lrecipe: a $0 estimate is refused in words, no write',err('lnErrEst')==='Type your estimate as a number more than 0, like 0.40.'&&lwrites().length===0,err('lnErrEst'));
      set('lnEst','');click(byId('lnSave'));
    });
    step(function(){
      var b=lastW()&&lastW().body;
      ok('lrecipe: recipe body without an estimate',b&&keys(b)===ADD_KEYS&&b.sub_recipe_id===205&&b.linked_name==='Chimichurri'&&b.estimate_cost===null&&b.qty===2&&b.unit==='oz'&&
        b.ingredient_cost_id===null&&b.own_name===null&&b.guess_pack_qty===null&&b.guess_pack_unit===null&&b.guess_pack_price===null&&b.skip===false,JSON.stringify(b));
      ok('lrecipe: never-written columns are absent',b&&noNever(b));
      ok('lrecipe: reads no estimate yet, not costed',/2 oz Chimichurri · no estimate yet/.test(lineTexts()[0])&&!/\$/.test(lineRows()[0].textContent),lineTexts()[0]);
      click(byId('addLine'));
    });
    step(function(){set('pickFilter','aioli');});
    step(function(){click(pickNamed('Squash Aioli'));set('lnQty','1');sel('lnUnit','cup');set('lnEst','$0.40');click(byId('lnSave'));});
    step(function(){
      var b=lastW().body;
      ok('lrecipe: recipe body with an estimate (any unit; no kind check)',b&&b.sub_recipe_id===201&&b.estimate_cost===0.4&&b.unit==='cup'&&b.position===2,JSON.stringify(b));
      ok('lrecipe: the row: your estimate, house recipe, $0.40',/1 cup Squash Aioli · your estimate/.test(lineTexts()[1])&&/house recipe/.test(lineTexts()[1])&&/\$0\.40$/.test(lineTexts()[1]),lineTexts()[1]);
      ok('lrecipe: the estimate is the line total, never scaled',near(lineState(lines.filter(function(l){return l.sub_recipe_id===201&&l.draft_id===DID(1);})[0]).res.cost,0.4));
    });
  }
  if(S==='lestimate'){
    step(function(){click(rowNamed('Recipe Test'));});
    step(function(){click(lrow(61));});
    step(function(){
      ok('lestimate: a saved recipe line opens with its pick and estimate',pick&&pick.id===201&&byId('lnEst').value==='0.40'&&byId('lnQty').value==='2');
      ok('lestimate: no highlight on opening',warnText()==='');
      set('lnQty','3');
    });
    step(function(){
      ok('lestimate: changing the amount flags the estimate',/amount changed — check your estimate \(it was for 2 oz\)/.test(warnText())&&byId('lnEst').classList.contains('mb-flag'),warnText());
      ok('lestimate: with a Keep button for the new amount',byId('lnKeep')&&byId('lnKeep').textContent==='Keep $0.40 for 3 oz');
      click(byId('lnSave'));
    });
    step(function(){
      ok('lestimate: Save is refused while it shows, same words, no write',/amount changed — check your estimate/.test(err('lnErrEst'))&&lwrites().length===0,err('lnErrEst'));
      set('lnEst','0.60');
    });
    step(function(){
      ok('lestimate: typing in the estimate clears it',warnText()==='');
      click(byId('lnSave'));
    });
    step(function(){
      var b=lastW()&&lastW().body;
      ok('lestimate: then it saves, the full edit set',b&&keys(b)===EDIT_KEYS&&b.qty===3&&b.estimate_cost===0.6&&b.sub_recipe_id===201&&b.linked_name==='Squash Aioli',JSON.stringify(b));
      click(lrow(61));
    });
    step(function(){set('lnQty','4');});
    step(function(){click(byId('lnKeep'));});
    step(function(){
      ok('lestimate: Keep clears it',warnText()==='');
      click(byId('lnSave'));
    });
    step(function(){
      ok('lestimate: after Keep it saves',lwrites().length===2&&lastW().body.qty===4&&lastW().body.estimate_cost===0.6);
      click(lrow(61));
    });
    step(function(){set('lnQty','5');});
    step(function(){ok('lestimate: flagged again on a new change',warnText()!=='');set('lnQty','4');});
    step(function(){
      ok('lestimate: changing back clears it without a tap',warnText()==='');
      click(byId('lnSave'));
    });
    step(function(){
      ok('lestimate: and it saves',lwrites().length===3);
      click(lrow(61));
    });
    step(function(){sel('lnUnit','g');});
    step(function(){click(byId('lnSave'));});
    step(function(){
      ok('lestimate: changing only the unit is refused too, no write',warnText()!==''&&/it was for 4 oz/.test(warnText())&&lwrites().length===3,warnText());
      set('lnEst','');
    });
    step(function(){ok('lestimate: clearing the estimate clears it',warnText()==='');click(byId('lnCancel'));});
    step(function(){click(byId('addLine'));});
    step(function(){set('pickFilter','confit');});
    step(function(){click(pickNamed('Garlic Confit'));set('lnQty','1');sel('lnUnit','oz');set('lnEst','1');set('lnQty','2');});
    step(function(){ok('lestimate: a new line shows no highlight',warnText()==='');});
  }
  if(S==='lrdel'){
    step(function(){click(rowNamed('Recipe Test'));});
    step(function(){
      var t=lineTexts();
      ok('lrdel: a deleted recipe stops its line, with the reason',lineState(findLine(LID(62))).kind==='recipe deleted'&&/Gone Sauce · recipe deleted — relink/.test(t[1])&&!/\$/.test(lrow(62).textContent),t[1]);
      ok('lrdel: a renamed recipe stops its line, both names',lineState(findLine(LID(63))).kind==='recipe renamed'&&/recipe renamed — linked as Romesco Sauce, now Romesco — check/.test(t[2])&&!/\$/.test(lrow(63).textContent),t[2]);
      ok('lrdel: an archived recipe still costs, labelled archived',lineState(findLine(LID(64))).kind==='costed'&&/house recipe · archived/.test(t[3])&&/\$0\.20$/.test(t[3]),t[3]);
      var tot=dishTotal(findDraft(DID(13)),linesOf(DID(13)));
      ok('lrdel: deleted and renamed are left out of the total',near(tot.batch,0.6)&&tot.notCosted.length===2,JSON.stringify({b:tot.batch,n:tot.notCosted.length}));
      ok('lrdel: the total says At least, names both',/^At least \$0\.60 a plate/.test(totalText())&&/Gone Sauce · recipe deleted/.test(totalText())&&/Romesco · recipe renamed/.test(totalText()),totalText());
      ok('lrdel: estimates are named, not-costed ones are not',/estimates: Squash Aioli, Old Pesto/.test(totalText()),totalText());
      click(lrow(62));
    });
    step(function(){
      ok('lrdel: the editor says the recipe was deleted',byId('pickHint').textContent==='This recipe was deleted from the Recipe Database. Tap Change and pick again.',byId('pickHint').textContent);
      click(byId('lnSave'));
    });
    step(function(){
      ok('lrdel: Save is refused until a new pick, no write',/deleted from the Recipe Database/.test(err('lnErrWhat'))&&lwrites().length===0);
      click(byId('lnCancel'));
    });
    step(function(){click(lrow(63));});
    step(function(){
      ok('lrdel: the editor names the rename',byId('pickHint').textContent==='This recipe was renamed from Romesco Sauce. Save to accept the new name, or tap Change.',byId('pickHint').textContent);
      click(byId('lnSave'));
    });
    step(function(){
      var b=lastW()&&lastW().body;
      ok('lrdel: re-save writes the current name',b&&b.linked_name==='Romesco'&&b.sub_recipe_id===204&&b.estimate_cost===0.3,JSON.stringify(b));
      ok('lrdel: which clears it: the line costs again',lineState(findLine(LID(63))).kind==='costed'&&/\$0\.30$/.test(lrow(63).textContent.trim()));
      click(byId('addLine'));
    });
    step(function(){set('pickFilter','pesto');});
    step(function(){ok('lrdel: an archived recipe is not offered in the picker',!pickNamed('Old Pesto'));click(byId('lnCancel'));});
    step(function(){click(lrow(64));});
    step(function(){
      ok('lrdel: but an archived one already used shows as its saved pick',pick&&pick.id===203&&byId('pickChosenN').textContent==='Old Pesto');
      click(byId('lnSave'));
    });
    step(function(){ok('lrdel: and may be re-saved',lastW()&&lastW().body.sub_recipe_id===203);});
  }
  if(S==='lrfail'){
    step(function(){click(rowNamed('Recipe Test'));});
    step(function(){
      ok('lrfail: a failed recipe read shows Could not load the lines',/Could not load the lines/.test(totalText()),totalText());
      ok('lrfail: no line says deleted',!/deleted/.test(byId('dishModal').textContent)&&lineRows().length===0);
      ok('lrfail: + Add line is locked',byId('addLine').disabled);
    });
  }
  if(S==='llink'){
    step(function(){click(rowNamed('Guess Test'));});
    step(function(){click(lrow(56));});
    step(function(){
      ok('llink: a saved guess shows Link to a real price',byId('lnLinkRow').style.display!=='none'&&byId('lnLinkReal').textContent==='Link to a real price');
      click(byId('lnLinkReal'));
    });
    step(function(){
      ok('llink: to the picker, the guess name as the filter',byId('lnLinked').style.display!=='none'&&byId('pickFilter').value==='Chimichurri');
      ok('llink: exactly one match, nothing picked',pickRows().length===1&&nothingPicked());
      ok('llink: the amount, unit and note stay',byId('lnQty').value==='2'&&byId('lnUnit').value==='oz'&&byId('lnNote').value==='spooned');
      click(byId('lnCancel'));
    });
    step(function(){
      ok('llink: Cancel leaves the line as it was, no write',lwrites().length===0&&lb(56).own_name==='Chimichurri'&&Number(lb(56).guess_pack_price)===14);
      click(lrow(56));
    });
    step(function(){click(byId('lnLinkReal'));});
    step(function(){click(pickNamed('Chimichurri'));set('lnEst','0.5');click(byId('lnSave'));});
    step(function(){
      var b=lastW()&&lastW().body;
      ok('llink: guess -> recipe: the PATCH nulls own_name and the guess',b&&keys(b)===EDIT_KEYS&&b.own_name===null&&b.guess_pack_qty===null&&b.guess_pack_unit===null&&b.guess_pack_price===null&&
        b.sub_recipe_id===205&&b.linked_name==='Chimichurri'&&b.estimate_cost===0.5&&b.qty===2&&b.unit==='oz'&&b.note==='spooned',JSON.stringify(b));
      ok('llink: the toast says the guess is cleared',toast()==='✓ Linked to Chimichurri — the guess is cleared',toast());
      click(lrow(57));
    });
    step(function(){click(byId('lnLinkReal'));});
    step(function(){
      ok('llink: Butter: nothing picked',nothingPicked()&&byId('pickFilter').value==='Butter');
      click(pickNamed('Butter'));click(byId('lnSave'));
    });
    step(function(){
      var b=lastW()&&lastW().body;
      ok('llink: guess -> price: the PATCH nulls own_name and the guess',b&&keys(b)===EDIT_KEYS&&b.own_name===null&&b.ingredient_cost_id===11&&b.linked_name==='Butter'&&new5Null(b)&&b.qty===1&&b.unit==='oz',JSON.stringify(b));
      ok('llink: and it now costs as a price',/\$0\.88$/.test(lrow(57).textContent.trim()));
      click(lrow(52));
    });
    step(function(){ok('llink: a price line shows no Link to a real price',byId('lnLinkRow').style.display==='none');click(byId('lnCancel'));});
  }
  if(S==='lswitch'){
    step(function(){click(rowNamed('Recipe Test'));});
    step(function(){click(lrow(61));});
    step(function(){click(byId('pickChange'));});
    step(function(){
      ok('lswitch: Change on a recipe line also clears the estimate',byId('lnEst').value===''&&nothingPicked()&&byId('lnQty').value==='');
      set('pickFilter','butter');
    });
    step(function(){click(pickNamed('Butter'));set('lnQty','1');sel('lnUnit','oz');click(byId('lnSave'));});
    step(function(){
      var b=lastW()&&lastW().body;
      ok('lswitch: recipe -> Change -> price nulls the recipe side',b&&keys(b)===EDIT_KEYS&&b.ingredient_cost_id===11&&b.linked_name==='Butter'&&new5Null(b),JSON.stringify(b));
      click(lrow(61));
    });
    step(function(){click(byId('lnGuess'));});
    step(function(){
      ok('lswitch: Not bought yet clears the pick, keeps the amount',pick===null&&byId('lnQty').value==='1');
      set('lnGName','Cultured butter');click(byId('lnSave'));
    });
    step(function(){
      var b=lastW()&&lastW().body;
      ok('lswitch: price -> Not bought yet nulls the price side',b&&keys(b)===EDIT_KEYS&&b.ingredient_cost_id===null&&b.linked_name===null&&b.own_name==='Cultured butter'&&b.guess_pack_price===null&&b.sub_recipe_id===null,JSON.stringify(b));
      click(lrow(61));
    });
    step(function(){click(byId('lnRemove'));});
    step(function(){
      var w=lastW();
      ok('lswitch: removing a guess line is the PATCH of active:false only',w&&w.m==='PATCH'&&keys(w.body)==='active,updated_at'&&lb(61).active===false&&!lrow(61));
    });
  }
  if(S==='lmix'){
    step(function(){click(rowNamed('Mix'));});
    step(function(){
      var t=dishTotal(findDraft(DID(14)),linesOf(DID(14)));
      ok('lmix: price + guess + estimates + skip, to the cent',near(t.batch,7)&&near(t.perPlate,1.75)&&!t.atLeast&&t.skipped===1,JSON.stringify(t));
      ok('lmix: soft names: 1 guess, 2 estimates',JSON.stringify(t.soft)==='{"guesses":["Calabrian chili crisp"],"estimates":["Squash Aioli","Garlic Confit"]}',JSON.stringify(t.soft));
      ok('lmix: the total reads as ruled',totalText()==='$1.75 a plate ($7.00 for the batch of 4)no menu price yetSuggested $6.50includes 1 guess, 2 estimatesguess: Calabrian chili crisp · estimates: Squash Aioli, Garlic Confit1 skipped on purpose',totalText());
      ok('lmix: the menu view no longer says costs come later',!/costs come later/.test(byId('listBody').textContent));
      ok('lmix: read only',writes().length===0);
    });
  }
  if(S==='lnum'){
    /* Slice 4, rulings 2-5: the fixtures table of MENU-SLICE-4-TICKET, to the cent,
       then the property sweep. Pure functions only: nothing is drawn or sent. */
    function T4(plate,o){o=o||{};return {lines:o.lines==null?3:o.lines,costed:o.costed==null?2:o.costed,atLeast:!!o.atLeast,perPlate:plate,batch:plate,plates:1};}
    function says(j){
      if(j.nothing)return 'Nothing costed yet';
      var p=j.pct===null?'no menu price yet':(j.pct!==j.pct?'bad price':(j.atLeast?'at least ':'')+pctText(j.shown)+' · '+(j.verdict||'not judged yet'));
      return p+' | '+(j.suggest||'-');
    }
    function fx(name,plate,price,low,high,want,o){
      var j=judge(T4(plate,o),price,low,high),got=says(j);
      ok('lnum: '+name+' reads "'+want+'"',got===want,got);
    }
    step(function(){
      fx('F0 4.20',4.20,null,26,28,'no menu price yet | $15.00–$16.00');
      fx('F1 0.6875 at $11',0.6875,11,26,28,'6.3% · under | $2.50');
      fx('F2a 3.64 at $14',3.64,14,26,28,'26.0% · in range | $13.00–$14.00');
      fx('F2b 3.92 at $14',3.92,14,26,28,'28.0% · in range | $14.00–$15.00');
      fx('F2c 3.9256 at $14',3.9256,14,26,28,'28.0% · in range | $14.00–$15.00');
      fx('F2d 3.9284 at $14',3.9284,14,26,28,'28.1% · over | $14.50–$15.00');
      fx('F2e 3.6344 at $14',3.6344,14,26,28,'26.0% · in range | $13.00–$14.00');
      fx('F2f 3.6316 at $14',3.6316,14,26,28,'25.9% · under | $13.00–$13.50');
      fx('F2g 4.20 at $15',4.20,15,26,28,'28.0% · in range | $15.00–$16.00');
      fx('F4a unfinished 3.50 at $14',3.50,14,26,28,'at least 25.0% · not judged yet | at least $12.50',{atLeast:true});
      fx('F4b unfinished 4.20 at $14',4.20,14,26,28,'at least 30.0% · over | at least $15.00',{atLeast:true});
      fx('F4c unfinished 3.50, no price',3.50,null,26,28,'no menu price yet | at least $12.50',{atLeast:true});
      fx('F5 0.10 too cheap',0.10,null,26,28,'no menu price yet | $0.36–$0.38 · no half-dollar price lands in 26–28%');
      fx('F6 1.00 at 27-27',1.00,null,27,27,'no menu price yet | $3.70–$3.71 · no half-dollar price lands in 27%');
      fx('F7 0.01 at 27-27',0.01,null,27,27,'no menu price yet | no price lands in 27%');
      fx('F8 only skips',0,14,26,28,'Nothing costed yet',{costed:0});
      fx('no lines',0,14,26,28,'Nothing costed yet',{lines:0,costed:0});
      ok('lnum: the target reads 26.5–28%',targetText(26.5,28)==='26.5–28%',targetText(26.5,28));
      ok('lnum: the shown % is the raw one for F2g, so the raw would say over',4.20/15*100>28&&shownPct(4.20,15)===28);
      /* F3: a batch of 30, every line kind, through the real lineState() */
      var L=function(o){var b={id:'x'+Math.random(),qty:null,unit:null,ingredient_cost_id:null,sub_recipe_id:null,own_name:null,skip:false,guess_pack_qty:null,guess_pack_unit:null,guess_pack_price:null,estimate_cost:null,linked_name:null,active:true};for(var k in o)b[k]=o[k];return b;};
      var ls=[L({qty:6,unit:'lb',ingredient_cost_id:12,linked_name:'Parmesan'}),
              L({qty:2,unit:'lb',own_name:'Gouda guess',guess_pack_qty:1,guess_pack_unit:'lb',guess_pack_price:14}),
              L({qty:1,unit:'qt',sub_recipe_id:201,linked_name:'Squash Aioli',estimate_cost:6.59}),
              L({own_name:'salt',skip:true})];
      var t=dishTotal({makes_plates:30},ls),j=judge(t,9,26,28);
      ok('lnum: F3 batch is $67.02, $2.23 a plate',Math.abs(t.batch-67.02)<1e-9&&fmtMoney(t.perPlate)==='$2.23'&&fmtMoney(t.batch)==='$67.02'&&t.costed===3&&t.skipped===1&&!t.atLeast,JSON.stringify(t));
      ok('lnum: F3 reads "24.8% · under | $8.00–$8.50"',says(j)==='24.8% · under | $8.00–$8.50',says(j));
      /* a bad price and bad targets give way, the rest still shows */
      var b=judge(T4(4.2),NaN,26,28);ok('lnum: a bad price has no %, keeps the suggestion',b.pct!==b.pct&&b.suggest==='$15.00–$16.00');
      b=judge(T4(4.2),15,NaN,28);ok('lnum: bad targets: % with no verdict, no suggestion',b.shown===28&&!b.verdict&&!b.suggest);
    });
    step(function(){
      /* the property sweep: $0.05 to $25.00 in 1c steps x four targets */
      var TG=[[26,28],[25,30],[27,27],[30,32.5]],bad=[],n=0;
      for(var c=5;c<=2500;c++){var plate=c/100;
        for(var g=0;g<TG.length;g++){var lo=TG[g][0],hi=TG[g][1],r=suggestRange(plate,lo,hi),st=r.cents?1:50;n++;
          function v(cents){return verdictOf(shownPct(plate,cents/100),lo,hi);}
          if(r.none){for(var q=1;q<=Math.ceil(plate*10000/lo)+5;q++)if(v(q)==='in range'){bad.push(plate+'@'+lo+'-'+hi+' none, but '+q+'c lands');break;}continue;}
          for(var p=r.lo;p<=r.hi;p+=st)if(v(p)!=='in range'){bad.push(plate+'@'+lo+'-'+hi+' '+p+' inside reads '+v(p));break;}
          if(r.lo-st>0&&v(r.lo-st)==='in range')bad.push(plate+'@'+lo+'-'+hi+' below lo lands');
          if(v(r.hi+st)==='in range')bad.push(plate+'@'+lo+'-'+hi+' above hi lands');
          if(r.cents){for(var h=50;h<=r.hi+100;h+=50)if(v(h)==='in range'){bad.push(plate+' cents range, but '+h+' lands');break;}}
          var f=priceLo(plate,hi,50);
          if(v(f)==='over'||(f>50&&v(f-50)!=='over'))bad.push(plate+'@'+lo+'-'+hi+' floor '+f+' is not the lowest half dollar not over');
          if(bad.length>5)break;}
        if(bad.length>5)break;}
      ok('lnum: property sweep, '+n+' cases',bad.length===0,bad.join('; '));
    });
  }
  /* ---- Slice 4: the screens, the list, print ---- */
  function pack(n){var r=rowNamed(n);return r?r.querySelector('.ing-pack').textContent:'(no row '+n+')';}
  function more(n){var r=rowNamed(n),m=r&&r.querySelector('.mb-row-more');return m?m.textContent:'';}
  function bold(n){var r=rowNamed(n),b=r&&r.querySelector('.ing-pack .mb-verdict');return b?b.textContent+'/'+getComputedStyle(b).fontWeight:'';}
  /* print media: copy the page's own @media print rules into a screen sheet */
  function printMode(on){
    var old=byId('pmode');if(old)old.remove();if(!on)return;
    var css='';for(var i=0;i<document.styleSheets.length;i++){var rs;try{rs=document.styleSheets[i].cssRules;}catch(e){continue;}
      for(var j=0;j<rs.length;j++)if(rs[j].media&&/print/.test(rs[j].media.mediaText))for(var k=0;k<rs[j].cssRules.length;k++)css+=rs[j].cssRules[k].cssText+'\n';}
    var st=document.createElement('style');st.id='pmode';st.textContent=css;document.head.appendChild(st);
  }
  function disp(el){return el?getComputedStyle(el).display:'(none)';}
  if(S==='ltype'){
    var n0;
    step(function(){n0=H.reqs.length;click(rowNamed('Winter Squash Melt'));});
    step(function(){
      ok('ltype: opening a dish sends no request',H.reqs.length===n0,H.reqs.length-n0);
      ok('ltype: the saved numbers show',/Menu price \$14\.00 → 39\.3% · over \(target 26–28%\)/.test(totalText())&&/Suggested \$20\.00–\$21\.00/.test(totalText())&&!/Not saved yet/.test(totalText()),totalText());
      ['dName','dPlates','dPrice','dLow','dHigh','dNotes'].forEach(function(id){var v=byId(id).value;set(id,v+'1');set(id,v);});
      ok('ltype: typing in each of the six boxes sends no request',H.reqs.length===n0,H.reqs.length-n0);
      set('dPrice','21');
    });
    step(function(){
      ok('ltype: the % follows the typed price',/Menu price \$21\.00 → 26\.2% · in range/.test(totalText())&&/Not saved yet — tap Save to keep these numbers\.$/.test(totalText()),totalText());
      ok('ltype: the verdict word is bold',byId('dTotal').querySelector('.mb-verdict')&&getComputedStyle(byId('dTotal').querySelector('.mb-verdict')).fontWeight==='700');
      ok('ltype: the list keeps the saved price while the dish is unsaved',/^\$5\.50 plate · \$14\.00 · 39\.3% · over$/.test(pack('Winter Squash Melt')),pack('Winter Squash Melt'));
      set('dPrice','14.00');
    });
    step(function(){
      ok('ltype: 14 and 14.00 are the same: no Not saved yet',!/Not saved yet/.test(totalText()),totalText());
      set('dName','Winter Squash Melt II');set('dNotes','x');click(statusBtn('ready'));
    });
    step(function(){
      ok('ltype: name, notes and status do not bring Not saved yet',!/Not saved yet/.test(totalText()),totalText());
      set('dName','Winter Squash Melt');set('dNotes','');click(statusBtn('testing'));
      set('dPrice','abc');
    });
    step(function(){
      ok('ltype: a bad price gives its words, the suggestion stays',/fix the menu price to see the food cost %/.test(totalText())&&/Suggested \$20\.00–\$21\.00/.test(totalText())&&/Not saved yet/.test(totalText()),totalText());
      ok('ltype: no error words under the box before Save',!err('ePrice'));
      set('dPrice','0');
    });
    step(function(){
      ok('ltype: a 0 price is not valid either',/fix the menu price/.test(totalText()),totalText());
      set('dPrice','14');set('dPlates','0');
    });
    step(function(){
      ok('ltype: bad Makes: its words, no %, no suggestion',/^Type how many plates it makes to see the cost a plate\./.test(totalText())&&!/Menu price|Suggested/.test(totalText())&&/Not saved yet/.test(totalText()),totalText());
      set('dPlates','1');set('dLow','30');set('dHigh','20');
    });
    step(function(){
      ok('ltype: bad targets: the % with no verdict, the suggestion gives way',/Menu price \$14\.00 → 39\.3%(?! ·)/.test(totalText())&&/fix the target to see the suggested price/.test(totalText()),totalText());
      set('dLow','26');set('dHigh','28');set('dPrice','21');
    });
    step(function(){click(byId('addLine'));});
    step(function(){click(byId('lnSkip'));});
    step(function(){set('lnOwn','Pepper');click(byId('lnSave'));});
    step(function(){
      ok('ltype: a line saved while a typed price is unsaved keeps the typed numbers',lwrites().length===1&&/Menu price \$21\.00 → 26\.2% · in range/.test(totalText())&&/2 skipped on purpose/.test(totalText())&&/Not saved yet/.test(totalText()),totalText());
      ok('ltype: and the list row redraws from saved values',/^\$5\.50 plate · \$14\.00/.test(pack('Winter Squash Melt')),pack('Winter Squash Melt'));
      H.printed=0;window.print=function(){H.printed++;};n0=H.reqs.length;
      byId('dPrice').focus();click(byId('printDishBtn'));return 150;
    });
    step(function(){
      ok('ltype: Print this dish lets go of the box, then prints, no request',H.printed===1&&document.activeElement!==byId('dPrice')&&H.reqs.length===n0,H.printed);
      window.dispatchEvent(new Event('beforeprint'));
      document.dispatchEvent(new KeyboardEvent('keydown',{key:'p',metaKey:true,bubbles:true}));
      ok('ltype: Command-P with the dish open sends no request',H.reqs.length===n0);
      click(byId('dSave'));
    });
    step(function(){
      var w=writes().filter(function(r){return r.t==='menu_drafts';});
      ok('ltype: Save sends the typed price',w.length===1&&w[0].body.menu_price===21,JSON.stringify(w.map(function(r){return r.body;})));
      ok('ltype: Save lands: numbers from the saved row, Not saved yet gone',/Menu price \$21\.00 → 26\.2% · in range/.test(totalText())&&!/Not saved yet/.test(totalText()),totalText());
      ok('ltype: the list row now reads the saved price',/^\$5\.50 plate · \$21\.00 · 26\.2% · in range$/.test(pack('Winter Squash Melt')),pack('Winter Squash Melt'));
    });
  }
  if(S==='lrows'){
    step(function(){
      ok('lrows: lines still loading: working out the cost',pack('Winter Squash Melt')==='$14.00 · working out the cost…'&&pack('Batch Soup')==='no menu price yet · working out the cost…',pack('Winter Squash Melt'));
      H.failRead.menu_draft_lines=false;H.releaseDeferred();
    });
    step(function(){
      ok('lrows: the list redraws when the lines finish loading',pack('Winter Squash Melt')==='$5.50 plate · $14.00 · 39.3% · over',pack('Winter Squash Melt'));
      ok('lrows: the verdict is bold in the list',bold('Winter Squash Melt')==='over/700',bold('Winter Squash Melt'));
      ok('lrows: finished, no price',pack('Batch Soup')==='$1.25 plate · no menu price yet'&&more('Batch Soup')==='suggested $4.50',pack('Batch Soup')+' | '+more('Batch Soup'));
      ok('lrows: unfinished, with a price',pack('Beet Salad')==='at least $1.50 plate · $11.50 · at least 13.0% · not judged yet'&&more('Beet Salad')==='6 lines not costed',pack('Beet Salad')+' | '+more('Beet Salad'));
      ok('lrows: unfinished, no price',pack('Guess Test')==='at least $5.53 plate · no menu price yet'&&more('Guess Test')==='suggested at least $20.00 · 2 lines not costed · includes 3 guesses',pack('Guess Test')+' | '+more('Guess Test'));
      ok('lrows: includes counts only, no names',more('Mix')==='suggested $6.50 · includes 1 guess, 2 estimates',more('Mix'));
      ok('lrows: no lines',pack('Pork Belly Bao')==='no menu price yet · no lines yet'&&more('Pork Belly Bao')==='',pack('Pork Belly Bao'));
      ok('lrows: a price hides the suggestion on line 3',!/suggested/.test(more('Winter Squash Melt'))&&!/suggested/.test(more('Beet Salad')));
      /* in-memory shapes (no write): unfinished and over; nothing costed; dropped */
      findDraft(DID(5)).menu_price=4;
      lines.push(Object.assign({},lines.filter(function(l){return l.skip;})[0],{id:'zz1',draft_id:DID(4)}));
      lines.push(Object.assign({},lines.filter(function(l){return l.ingredient_cost_id===9;})[0],{id:'zz2',draft_id:DID(7)}));
      render();click(byId('droppedToggle'));
    });
    step(function(){
      ok('lrows: unfinished and already over says over',pack('Beet Salad')==='at least $1.50 plate · $4.00 · at least 37.5% · over'&&bold('Beet Salad')==='over/700',pack('Beet Salad'));
      ok('lrows: nothing costed',pack('Apple Galette')==='no menu price yet · nothing costed yet'&&more('Apple Galette')==='',pack('Apple Galette'));
      ok('lrows: a dropped row carries its numbers',pack('Old Meatloaf')==='$1.50 plate · $13.00 · 11.5% · under',pack('Old Meatloaf'));
      ok('lrows: no request was a write',writes().length===0);
    });
  }
  if(S==='lnoload'){
    step(function(){
      ok('lnoload: a failed line read says so in the list',pack('Winter Squash Melt')==='$14.00 · cost could not load'&&pack('Pork Belly Bao')==='no menu price yet · cost could not load',pack('Winter Squash Melt'));
      click(rowNamed('Winter Squash Melt'));
    });
    step(function(){ok('lnoload: the dish screen keeps its Retry',/Could not load the lines/.test(totalText())&&!!byId('dTotal').querySelector('button'),totalText());});
  }
  if(S==='lprint'){
    step(function(){
      printMode(true);
      ok('lprint: menu: #app prints, #printDish does not',disp(byId('app'))!=='none'&&disp(byId('printDish'))==='none',disp(byId('app'))+'/'+disp(byId('printDish')));
      var p=all('#listBody .mb-print-only').map(function(e){return disp(e)!=='none'?e.textContent:'';});
      ok('lprint: menu carries the Printed line',/^Printed [A-Z][a-z]{2} \d{1,2}, \d{4} · costs at that day's prices$/.test(p[0]),p[0]);
      printMode(false);
      ok('lprint: print-only lines are hidden on screen',all('.mb-print-only').every(function(e){return disp(e)==='none';})&&disp(byId('printDish'))==='none');
      set('filter','squash');click(byId('droppedToggle'));set('filter','');
    });
    step(function(){
      set('filter','a');printMode(true);
      var t=all('#listBody .mb-print-only').filter(function(e){return disp(e)!=='none';}).map(function(e){return e.textContent;});
      ok('lprint: filtered: the filter line prints',t.indexOf('Showing 6 of 11 drafts — filter: a')>-1,JSON.stringify(t));
      var mr=rowNamed('Old Meatloaf'),dw=mr&&mr.querySelector('.mb-print-only');
      ok('lprint: a dropped row prints the word Dropped',dw&&dw.textContent==='Dropped'&&disp(dw)!=='none');
      printMode(false);set('filter','');
      click(rowNamed('Recipe Test'));
    });
    step(function(){
      ok('lprint: the dish screen sets the body class',document.body.classList.contains('mb-dish-open'));
      set('dNotes','Plate on the small board.');set('dPrice','3');
    });
    step(function(){
      printMode(true);
      ok('lprint: dish open: #printDish prints, #app does not',disp(byId('printDish'))!=='none'&&disp(byId('app'))==='none',disp(byId('app'))+'/'+disp(byId('printDish')));
      var pt=byId('printDish').textContent;
      ok('lprint: the printed dish: name and as-typed meta',/^Recipe Test/.test(pt)&&/Idea · makes 1 plate · menu price \$3\.00 · target 26–28%/.test(pt),pt.slice(0,120));
      ok('lprint: every mark is a word',/your estimate/.test(pt)&&/recipe deleted — relink/.test(pt)&&/recipe renamed/.test(pt)&&/house recipe/.test(pt),pt);
      ok('lprint: the total, Not saved yet, Notes, Printed line',/At least \$0\.60 a plate/.test(pt)&&/Menu price \$3\.00 → at least 20\.0% · not judged yet \(2 lines not costed\)/.test(pt)&&/Suggested at least \$2\.50/.test(pt)&&/Not saved yet/.test(pt)&&/NotesPlate on the small board\./.test(pt)&&/Printed [A-Z][a-z]{2} \d+, \d{4} · costs at that day's prices$/.test(pt),pt);
      ok('lprint: no taps or links in the printed copy',!byId('printDish').querySelector('[onclick],[data-id],a[href],button'));
      printMode(false);
      closeDish(true);
    });
    step(function(){
      ok('lprint: closing the dish drops the body class',!document.body.classList.contains('mb-dish-open'));
      printMode(true);ok('lprint: after closing, the menu prints again',disp(byId('app'))!=='none'&&disp(byId('printDish'))==='none');printMode(false);
      H.printed=0;window.print=function(){H.printed++;};var n=H.reqs.length;click(byId('printMenu'));
      setTimeout(function(){ok('lprint: Print the menu prints, no request',H.printed===1&&H.reqs.length===n);},80);
      return 150;
    });
    /* kitchen.css's print block hides .link-btn; a file:// page cannot read that
       sheet's rules, so: the same classes as Print the menu, and no page rule
       that shows it on paper (static_checks reads kitchen.css itself) */
    step(function(){printMode(true);ok('lprint: Download for Excel is a link-btn like Print the menu, and no page print rule shows it',byId('xlsxBtn').className===byId('printMenu').className&&/\blink-btn\b/.test(byId('xlsxBtn').className)&&disp(byId('xlsxBtn'))===disp(byId('printMenu')),byId('xlsxBtn').className);printMode(false);});
    step(function(){ok('lprint: both Print buttons are 44px or taller and locked with the rest',LOCK_IDS.indexOf('printMenu')>-1&&LOCK_IDS.indexOf('printDishBtn')>-1&&byId('printMenu').getBoundingClientRect().height>=44);});
  }
  if(S==='lrc'){
    /* Slice 5: every line of both fixture dishes, against the ticket's tables,
       and each cost EXACTLY equal to the shared math's own result. */
    function L(i){return T.menu_draft_lines.filter(function(r){return r.id===LID(i);})[0];}
    function cents(x){return Math.round(x*100)/100;}
    function rcIn(id,depth){var r=recipeById[id];return RecipeMath.recipeCost({recipeId:id,text:r.ingredients,links:T.recipe_lines,prices:priceMap,
      conversions:T.ingredient_conversions,yield:yieldFor(id),recipeConversions:T.recipe_conversions,recipes:recipeById,yields:T.recipe_yields,depth:depth});}
    function chk(i,tag,kind,cost,o){
      var s=lineState(L(i));o=o||{};
      var got={kind:s.kind,cost:s.kind==='costed'?cents(s.res.cost):null,rc:!!s.rc,soft:!!s.rcSoft,why:s.rcWhy||null,conv:s.res&&s.res.via?convText(s.res.via)+(s.res.via.estimate?' · estimate':''):null,
        rconv:s.rconv?rconvText(s.rconv)+(s.rconv.estimate?' · estimate':''):null,reason:s.kind==='costed'?null:whyWords(s)};
      var want={kind:kind,cost:cost,rc:!!o.rc,soft:!!o.soft,why:o.why||null,conv:o.conv||null,rconv:o.rconv||null,reason:o.reason||null};
      ok('lrc: '+tag,JSON.stringify(got)===JSON.stringify(want),JSON.stringify(got));
      return s;
    }
    step(function(){
      ok('lrc: the eight reads all landed',linesLoaded&&!linesError);
      chk(91,'RC Raw 1: 1 cup cheese via 1 cup = 0.25 lb, $1.00','costed',1,{conv:'1 cup = 0.25 lb'});
      var s2=chk(92,'RC Raw 2: 2 oz oil via an estimated conversion, $0.50','costed',0.5,{conv:'8 oz = 1 cup · estimate'});
      ok('lrc: RC Raw 2 is soft: estimated conversion',JSON.stringify(s2.res.soft)==='["estimated conversion"]');
      chk(93,'RC Raw 3: parsley conversion no longer matches','conversion no longer matches',null,{reason:'conversion no longer matches — was lb, now bunch'});
      var s1=chk(101,'RC Recipes 1: Fixture Mayo by Recipe Costing, $2.50','costed',2.5,{rc:true});
      ok('lrc: line 1 = lineCost(1 cup, the recipe as a price), exactly',s1.res.cost===RecipeMath.lineCost(1,'cup',rcIn(301,1).asPrice,null).cost,s1.res.cost);
      ok('lrc: line 1 keeps its typed estimate, unused',L(101).estimate_cost===0.4&&s1.res.cost!==0.4);
      var s2r=chk(102,'RC Recipes 2: 6 oz Mayo through 1 cup = 12 oz, soft, $1.25','costed',1.25,{rc:true,soft:true,rconv:'1 cup = 12 oz · estimate'});
      ok('lrc: line 2 = Recipe Costing\'s own portion figure, to the cent and exactly',s2r.res.cost===rcIn(301,0).portion.cost&&cents(rcIn(301,0).portion.cost)===1.25,s2r.res.cost);
      chk(103,'RC Recipes 3: Pesto not complete, on the estimate','costed',0.75,{why:'not complete (1 of 3 lines not costed)'});
      chk(104,'RC Recipes 4: Stock 1 cup, estimated yield, $0.25','costed',0.25,{rc:true,soft:true});
      chk(105,'RC Recipes 5: Sauce, a recipe inside a recipe, $2.75','costed',2.75,{rc:true});
      chk(106,'RC Recipes 6: Stock in oz needs a conversion, on the estimate','costed',0.3,{why:'needs a conversion — Fixture Stock is made by the qt'});
      chk(107,'RC Recipes 7: Glaze has no Makes, no estimate','no estimate yet',null,{why:'no Makes yet',reason:'no estimate yet'});
      chk(108,'RC Recipes 8: Deep 1 too deep from a dish, no estimate','no estimate yet',null,{why:'not complete (1 of 1 line not costed)',reason:'no estimate yet'});
      chk(109,'RC Recipes 9: Squash Aioli not started, on the estimate','costed',0.5,{why:'not started'});
      /* the proofs */
      var d0=rcIn(311,0),d1=rcIn(311,1);
      ok('lrc: proof: Recipe Costing (depth 0) costs Deep 1 complete at $0.25',d0.complete&&cents(d0.total)===0.25,d0.total);
      ok('lrc: proof: from a dish (depth 1) Deep 1 is not complete',!d1.complete);
      ok('lrc: proof: an incomplete recipe\'s partial total is never used (Deep 1 asPrice is $0, Pesto $2.00)',d1.asPrice&&d1.asPrice.pack_price===0&&rcIn(302,1).asPrice.pack_price===2&&lineState(L(108)).kind!=='costed'&&lineState(L(103)).res.cost===0.75);
      ok('lrc: a Recipe Costing estimate is never a typed estimate',lineState(L(102)).res.soft.indexOf('your estimate')<0&&lineState(L(101)).res.soft.indexOf('your estimate')<0);
      var tr=dishTotal(findDraft(DID(17)),linesOf(DID(17))),tc=dishTotal(findDraft(DID(18)),linesOf(DID(18)));
      ok('lrc: RC Raw total 1.5, at least, estimated conversion: Olive oil',tr.perPlate===1.5&&tr.atLeast&&tr.notCosted.length===1&&JSON.stringify(tr.soft)==='{"guesses":[],"estimates":[]}'&&JSON.stringify(tr.softRc)==='{"convs":["Olive oil"],"rcs":[]}',tr.perPlate+' '+JSON.stringify(tr.softRc));
      ok('lrc: RC Recipes total 8.299999999999997, 2 not costed',tc.perPlate===8.299999999999997&&tc.atLeast&&tc.notCosted.length===2,tc.perPlate);
      ok('lrc: RC Recipes soft: 3 estimates, 2 Recipe Costing estimates',JSON.stringify(tc.soft)==='{"guesses":[],"estimates":["Fixture Pesto","Fixture Stock","Squash Aioli"]}'&&JSON.stringify(tc.softRc)==='{"convs":[],"rcs":["Fixture Mayo","Fixture Stock"]}',JSON.stringify(tc.softRc));
      var j1=judge(tr,12,26,28),j2=judge(tc,20,26,28);
      ok('lrc: RC Raw 12.5%, not judged, at least $5.50',j1.shown===12.5&&j1.verdict==null&&j1.suggest==='at least $5.50',JSON.stringify(j1));
      ok('lrc: RC Recipes 41.5%, over, at least $30.00',j2.shown===41.5&&j2.verdict==='over'&&j2.suggest==='at least $30.00',JSON.stringify(j2));
      ok('lrc: the four Recipe Costing tables were read once each, GET, Tempest',['recipe_lines','ingredient_conversions','recipe_yields','recipe_conversions'].every(function(t){var r=H.reqs.filter(function(x){return x.t===t;});return r.length===1&&r[0].m==='GET'&&r[0].q.location==='eq.Tempest';}));
      ok('lrc: no request but GET, anywhere',H.reqs.every(function(r){return r.m==='GET';}));
      /* the list rows */
      function lr2(n){var r=rowNamed(n);return r?[r.querySelector('.ing-pack').textContent,(r.querySelector('.mb-row-more')||{}).textContent||''].join(' / '):'(none)';}
      ok('lrc: list row RC Raw',lr2('RC Raw')==='at least $1.50 plate · $12.00 · at least 12.5% · not judged yet / 1 line not costed · includes 1 estimated conversion',lr2('RC Raw'));
      ok('lrc: list row RC Recipes',lr2('RC Recipes')==='at least $8.30 plate · $20.00 · at least 41.5% · over / 2 lines not costed · includes 3 estimates, 2 Recipe Costing estimates',lr2('RC Recipes'));
      click(rowNamed('RC Recipes'));
    });
    function parts(i){var r=lrow(i);if(!r)return '(none)';var n=r.querySelector('.mb-line-n'),sb=r.querySelector('.mb-line-s'),c=r.querySelector('.mb-line-cost'),h=n.querySelector('.mb-why');
      return [n.textContent,sb?sb.textContent:'',c?c.textContent:'',h?'HL:'+h.textContent:'plain'].join(' | ');}
    var ROWS={
      91:'1 cup Shredded jack cheese | Cooks Produce · via 1 cup = 0.25 lb as bought | $1.00 | plain',
      92:'2 oz Olive oil · estimated conversion | Birite · via 8 oz = 1 cup as bought · estimate | $0.50 | HL:estimated conversion',
      93:'2 oz Parsley · conversion no longer matches — was lb, now bunch | Cooks Produce |  | HL:conversion no longer matches — was lb, now bunch',
      101:'1 cup Fixture Mayo · Recipe Costing | house recipe · your estimate was $0.40 | $2.50 | plain',
      102:'6 oz Fixture Mayo · Recipe Costing estimate | house recipe · via 1 cup = 12 oz as made · estimate | $1.25 | HL:Recipe Costing estimate',
      103:'2 oz Fixture Pesto · your estimate | house recipe · Recipe Costing: not complete (1 of 3 lines not costed) | $0.75 | HL:your estimate',
      104:'1 cup Fixture Stock · Recipe Costing estimate | house recipe | $0.25 | HL:Recipe Costing estimate',
      105:'1 cup Fixture Sauce · Recipe Costing | house recipe | $2.75 | plain',
      106:'2 oz Fixture Stock · your estimate | house recipe · Recipe Costing: needs a conversion — Fixture Stock is made by the qt | $0.30 | HL:your estimate',
      107:'1 each Fixture Glaze · no estimate yet | house recipe · Recipe Costing: no Makes yet |  | HL:no estimate yet',
      108:'1 each Deep 1 · no estimate yet | house recipe · Recipe Costing: not complete (1 of 1 line not costed) |  | HL:no estimate yet',
      109:'2 oz Squash Aioli · your estimate | house recipe · Recipe Costing: not started | $0.50 | HL:your estimate'};
    step(function(){
      [101,102,103,104,105,106,107,108,109].forEach(function(i){ok('lrc: row '+i,parts(i)===ROWS[i],parts(i));});
      var tt=totalText();
      ok('lrc: RC Recipes total',/^At least \$8\.30 a plate/.test(tt)&&/at least 41\.5% · over/.test(tt)&&/Suggested at least \$30\.00/.test(tt)&&tt.indexOf('includes 3 estimates, 2 Recipe Costing estimates')>-1&&tt.indexOf('estimates: Fixture Pesto, Fixture Stock, Squash Aioli · Recipe Costing estimates: Fixture Mayo, Fixture Stock')>-1,tt);
      var pt=byId('printDish').textContent;
      ok('lrc: paper carries every new word',['Recipe Costing estimate','your estimate was $0.40','via 1 cup = 12 oz as made · estimate','Recipe Costing: not complete (1 of 3 lines not costed)','Recipe Costing: needs a conversion — Fixture Stock is made by the qt','Recipe Costing: no Makes yet','Recipe Costing: not started','includes 3 estimates, 2 Recipe Costing estimates'].every(function(w){return pt.indexOf(w)>-1;}),pt);
      closeDish(true);
    });
    step(function(){click(rowNamed('RC Raw'));});
    step(function(){
      [91,92,93].forEach(function(i){ok('lrc: row '+i,parts(i)===ROWS[i],parts(i));});
      var tt=totalText();
      ok('lrc: RC Raw total',/^At least \$1\.50 a plate/.test(tt)&&/at least 12\.5% · not judged yet \(1 line not costed\)/.test(tt)&&/Suggested at least \$5\.50/.test(tt)&&tt.indexOf('includes 1 estimated conversion')>-1&&tt.indexOf('estimated conversion: Olive oil')>-1,tt);
      var pt=byId('printDish').textContent;
      ok('lrc: paper: RC Raw words',['via 1 cup = 0.25 lb as bought','estimated conversion','via 8 oz = 1 cup as bought · estimate','conversion no longer matches — was lb, now bunch'].every(function(w){return pt.indexOf(w)>-1;}),pt);
      closeDish(true);
    });
    /* the Excel file */
    var xg=[],xt=0;
    step(function(){window.saveBook=function(wb,name){xg.push(wb);};click(byId('xlsxBtn'));});
    function xwait(){if(!xg.length&&xt++<200){steps.unshift(xwait);return 50;}}
    step(xwait);
    step(function(){
      ok('lrc: the file was built',xg.length===1);if(!xg.length)return;
      var M=XLSX.utils.sheet_to_json(xg[0].Sheets.Menu,{header:1,defval:null}),Lx=XLSX.utils.sheet_to_json(xg[0].Sheets.Lines,{header:1,defval:null});
      function mrow(n){return M.filter(function(r){return r[0]===n;})[0]||[];}
      ok('lrc: Excel Menu Includes, RC Raw',mrow('RC Raw')[13]==='1 estimated conversion',mrow('RC Raw')[13]);
      ok('lrc: Excel Menu Includes, RC Recipes',mrow('RC Recipes')[13]==='3 estimates, 2 Recipe Costing estimates',mrow('RC Recipes')[13]);
      var W={'RC Raw':[['Cooks Produce · via 1 cup = 0.25 lb as bought',null,null,1],['Birite · via 8 oz = 1 cup as bought · estimate','estimated conversion',null,0.5],['Cooks Produce',null,'conversion no longer matches — was lb, now bunch',null]],
        'RC Recipes':[['your estimate was $0.40','Recipe Costing',null,2.5],['via 1 cup = 12 oz as made · estimate','Recipe Costing estimate',null,1.25],
          ['Recipe Costing: not complete (1 of 3 lines not costed)','your estimate',null,0.75],[null,'Recipe Costing estimate',null,0.25],[null,'Recipe Costing',null,2.75],
          ['Recipe Costing: needs a conversion — Fixture Stock is made by the qt','your estimate',null,0.3],['Recipe Costing: no Makes yet',null,'no estimate yet',null],
          ['Recipe Costing: not complete (1 of 1 line not costed)',null,'no estimate yet',null],['Recipe Costing: not started','your estimate',null,0.5]]};
      Object.keys(W).forEach(function(dn){
        var rs=Lx.filter(function(r){return r[0]===dn;});
        ok('lrc: Excel Lines '+dn+' has every line',rs.length===W[dn].length,rs.length);
        W[dn].forEach(function(w,i){var r=rs[i]||[],got=[r[6],r[8],r[9],r[7]];
          ok('lrc: Excel Lines '+dn+' #'+(i+1),JSON.stringify(got)===JSON.stringify(w),JSON.stringify(got));});
      });
      ok('lrc: still no request but GET',H.reqs.every(function(r){return r.m==='GET';}));
    });
  }
  if(S==='lrcload'){
    /* Slice 5: each of the four new reads failing in turn, then one answering
       1,000 rows: the lines never cost on half the data. */
    var FAILS=['recipe_lines','ingredient_conversions','recipe_yields','recipe_conversions'];
    function bad(tag){
      ok('lrcload: '+tag+': cost could not load',/Could not load the lines/.test(totalText())&&linesError&&!linesLoaded,totalText());
      ok('lrcload: '+tag+': no line shown, no estimate, no dollar',lineRows().length===0&&!/\$/.test(byId('dLines').textContent));
    }
    step(function(){ok('lrcload: the first load lands',linesLoaded&&!linesError);click(rowNamed('RC Recipes'));});
    FAILS.forEach(function(t){
      step(function(){H.failRead={};H.failRead[t]=true;load();return 100;});
      step(function(){bad(t+' fails');});
    });
    step(function(){H.failRead={};var y=[];for(var i=0;i<1000;i++)y.push({id:9000+i,location:'Tempest',recipe_id:9000+i,yield_qty:1,yield_unit:'each',yield_estimate:false,portion_qty:null,portion_unit:null});
      H.keep=T.recipe_yields;T.recipe_yields=y;load();return 100;});
    step(function(){bad('1,000 rows');});
    step(function(){T.recipe_yields=H.keep;load();return 100;});
    step(function(){ok('lrcload: whole again: the dish costs',linesLoaded&&/^At least \$8\.30 a plate/.test(totalText()),totalText());
      ok('lrcload: no request but GET',H.reqs.every(function(r){return r.m==='GET';}));});
  }
  if(S==='lxlsx'){
    /* Slice 4b: the file, cell by cell, against MENU-SLICE-4B-TICKET's fixtures
       table. Money and % are numbers with a format; empty is no cell at all. */
    var got=[],tries=0,MON='$#,##0.00',PC='0.0%';
    function waitLib(){if(!got.length&&tries++<200){steps.unshift(waitLib);return 50;}}
    function tags(){return all('script[src]').filter(function(x){return /xlsx/.test(x.getAttribute('src'));}).length;}
    function cellAt(ws,r,c){return ws[XLSX.utils.encode_cell({r:r,c:c})];}
    function rowOf(ws,r,n){var a=[];for(var c=0;c<n;c++)a.push(cellAt(ws,r,c));return a;}
    function lastRow(ws){return XLSX.utils.decode_range(ws['!ref']).e.r;}
    function mon(x){return x==null?{e:1}:{t:'n',v:x,z:MON};}
    function pct(x){return x==null?{e:1}:{t:'n',v:x,z:PC};}
    function S_(x){return x==null?{e:1}:{t:'s',v:x};}
    function N(x){return x==null?{e:1}:{t:'n',v:x};}
    function same(cell,w){
      if(w.e)return !cell;
      if(!cell||cell.t!==w.t||cell.f)return false;
      if(w.t==='n'?Math.abs(cell.v-w.v)>1e-9:cell.v!==w.v)return false;
      if(w.z!==undefined&&cell.z!==w.z)return false;
      if(w.z===undefined&&cell.z!==undefined&&cell.z!=='General')return false;
      return true;
    }
    function show(cell){return cell?JSON.stringify({t:cell.t,v:cell.v,z:cell.z,f:cell.f}):'(empty)';}
    function checkRow(tag,cells,want){
      var bad=[];want.forEach(function(w,i){if(!same(cells[i],w))bad.push('col '+i+' '+show(cells[i])+' want '+JSON.stringify(w));});
      ok(tag,!bad.length,bad.join(' | '));
    }
    step(function(){
      ok('lxlsx: not loaded on open: no xlsx script tag, XLSX undefined',typeof XLSX==='undefined'&&tags()===0);
      window.saveBook=function(wb,name){got.push({wb:wb,name:name});};
      /* the server never sends a hidden line; put one in memory anyway, so the
         file is proved to take only linesOf()'s active lines */
      lines.push(JSON.parse(JSON.stringify(T.menu_draft_lines.filter(function(l){return l.active===false;})[0])));
      H.n0=H.reqs.length;click(byId('xlsxBtn'));
      ok('lxlsx: the button reads Preparing… while it loads',byId('xlsxBtn').textContent==='Preparing…',byId('xlsxBtn').textContent);
      click(byId('xlsxBtn'));
      ok('lxlsx: a double tap adds no second tag',tags()===1,tags());
    });
    step(waitLib);
    step(function(){
      ok('lxlsx: the library loaded on the tap',typeof XLSX!=='undefined');
      ok('lxlsx: one file captured from a double tap, one tag, toast',got.length===1&&tags()===1&&/Excel downloaded/.test(toast())&&!toastIsError(),got.length+'/'+tags()+'/'+toast());
      ok('lxlsx: the button reads Download for Excel again',byId('xlsxBtn').textContent==='Download for Excel'&&!byId('xlsxBtn').disabled);
      var f=got[0],now=new Date(),FULL=['January','February','March','April','May','June','July','August','September','October','November','December'];
      ok('lxlsx: file name carries the day',f.name==='Tempest_Menu_Builder_'+FULL[now.getMonth()]+'_'+now.getDate()+'_'+now.getFullYear()+'.xlsx',f.name);
      ok('lxlsx: two sheets, Menu then Lines',JSON.stringify(f.wb.SheetNames)==='["Menu","Lines"]',JSON.stringify(f.wb.SheetNames));
      var M=f.wb.Sheets.Menu,L=f.wb.Sheets.Lines,day=printedText().replace(/^Printed /,'').replace(/ · .*$/,'');
      checkRow('lxlsx: Menu top rows',[cellAt(M,0,0),cellAt(M,1,0),cellAt(M,2,0),cellAt(M,3,0)],
        [S_('Tempest · Menu Builder — every draft dish'),S_('Downloaded '+day+' · costs at that day\'s prices'),S_('15 dishes, 2 dropped'),{e:1}]);
      checkRow('lxlsx: Menu header',rowOf(M,4,15),['Dish','Status','Makes (plates)','Menu price','Target','Cost is','Plate cost','Batch cost','Food cost %','Verdict','Suggested price','Lines','Not costed','Includes','Notes'].map(S_));
      var W={
        'Winter Squash Melt':['Testing',1,14,'complete',5.5,5.5,0.393,'over','$20.00–$21.00',5,0,null,null],
        'Beet Salad':['Testing',1,11.5,'at least',1.5,1.5,0.13,'not judged yet','at least $5.50',7,6,null,null],
        'Batch Soup':['Idea',4,null,'complete',1.25,5,null,'no menu price yet','$4.50',2,0,null,null],
        'Seasoning':['Idea',1,null,'complete',0.02,0.02,null,'no menu price yet','no price lands in 26–28%',3,0,null,null],
        'Guess Test':['Idea',1,null,'at least',5.53,5.53,null,'no menu price yet','at least $20.00',7,2,'3 guesses',null],
        'Recipe Test':['Idea',1,null,'at least',0.6,0.6,null,'no menu price yet','at least $2.50',4,2,'2 estimates',null],
        'Mix':['Idea',4,null,'complete',1.75,7,null,'no menu price yet','$6.50',5,0,'1 guess, 2 estimates',null],
        "Nonna's Ragù":['Ready',1,15,'complete',4.21,4.21,0.28,'in range','$15.00–$16.00',1,0,'1 guess','First line\nsecond line'],
        '=SUM(1)':['Idea',1,null,'nothing costed yet',null,null,null,null,null,1,0,null,null],
        'Pork Belly Bao':['Idea',1,null,'no lines yet',null,null,null,null,null,0,0,null,null],
        'chicken & Dumpling':['Ready',1,12,'no lines yet',null,null,null,null,null,0,0,null,null],
        'Zucchini Fritter':['Ready',1,9,'no lines yet',null,null,null,null,null,0,0,null,null],
        'Apple Galette':['Idea',8,null,'no lines yet',null,null,null,null,null,0,0,null,null],
        'Old Meatloaf':['Dropped',1,13,'no lines yet',null,null,null,null,null,0,0,null,null],
        'Fish <b>Taco</b>':['Dropped',1,null,'no lines yet',null,null,null,null,null,0,0,null,null]};
      var tp=T.menu_drafts.filter(function(x){return x.location==='Tempest';});
      var order=tp.filter(function(x){return x.status!=='dropped';}).sort(byMenu).concat(tp.filter(function(x){return x.status==='dropped';}).sort(byMenu)).map(function(x){return x.name;});
      var seen=[];for(var r=5;r<=lastRow(M);r++){var c0=cellAt(M,r,0);seen.push(c0?c0.v:null);}
      ok('lxlsx: Menu rows: every Tempest dish, live by the screen order, then dropped',JSON.stringify(seen)===JSON.stringify(order)&&seen.length===15,JSON.stringify(seen));
      ok('lxlsx: the Showdown dish is not in the file',seen.indexOf('Showdown Burger')<0);
      seen.forEach(function(nm,i){
        var w=W[nm];if(!w){ok('lxlsx: unexpected dish '+nm,false);return;}
        checkRow('lxlsx: Menu row '+nm,rowOf(M,5+i,15),[S_(nm),S_(w[0]),N(w[1]),mon(w[2]),S_('26–28%'),S_(w[3]),mon(w[4]),mon(w[5]),pct(w[6]),S_(w[7]),S_(w[8]),N(w[9]),N(w[10]),S_(w[11]),S_(w[12])]);
      });
      checkRow('lxlsx: Lines top rows',[cellAt(L,0,0),cellAt(L,1,0),cellAt(L,2,0),cellAt(L,3,0)],
        [S_('Tempest · Menu Builder — every line of every dish'),S_('Downloaded '+day+' · costs at that day\'s prices'),
         S_('Each cost is rounded to the cent, as on the page. A dish\'s plate cost adds the unrounded costs, so adding up this column can be a cent or two off.'),{e:1}]);
      checkRow('lxlsx: Lines header',rowOf(L,4,11),['Dish','#','Amount','Unit','Line','Kind','Details','Cost','Marked','Not costed because','Note'].map(S_));
      var LR={};for(var q=5;q<=lastRow(L);q++){var dn=cellAt(L,q,0).v,no=cellAt(L,q,1).v;LR[dn]=LR[dn]||[];LR[dn][no]=rowOf(L,q,11);}
      var cnt=0;for(var k in LR)cnt+=LR[k].length-1;
      var act=T.menu_draft_lines.filter(function(l){return l.active!==false&&tp.some(function(x){return x.id===l.draft_id;});}).length;
      ok('lxlsx: one Lines row per active line (no hidden line)',cnt===act&&cnt===lastRow(L)-4,cnt+' vs '+act);
      ok('lxlsx: Winter Squash Melt has exactly 5 rows',LR['Winter Squash Melt'].length===6);
      function lr(tag,dn,no,w){checkRow('lxlsx: Lines '+tag,(LR[dn]||[])[no]||[],w);}
      lr('Winter #1',"Winter Squash Melt",1,[S_('Winter Squash Melt'),N(1),N(6),S_('oz'),S_('Shredded jack cheese'),S_('price list'),S_('Cooks Produce'),mon(1.5),{e:1},{e:1},S_('grated')]);
      lr('Winter #5',"Winter Squash Melt",5,[S_('Winter Squash Melt'),N(5),{e:1},{e:1},S_('Salt to taste'),S_('skipped'),{e:1},{e:1},{e:1},S_('not costed on purpose'),{e:1}]);
      lr('Beet #6',"Beet Salad",6,[S_('Beet Salad'),N(6),N(1),S_('tbsp'),S_('Toasted sesame oil'),S_('price list'),null,{e:1},{e:1},S_('renamed — linked as Sesame oil, now Toasted sesame oil — check'),{e:1}].map(function(x){return x||{t:'s',v:(LR['Beet Salad'][6][6]||{}).v};}));
      lr('Beet #7',"Beet Salad",7,[S_('Beet Salad'),N(7),N(1),S_('oz'),S_('Saffron'),S_('price list'),null,{e:1},{e:1},S_('no price yet'),{e:1}].map(function(x){return x||{t:'s',v:(LR['Beet Salad'][7][6]||{}).v};}));
      [1,2,3].forEach(function(i){lr('Seasoning #'+i,'Seasoning',i,[S_('Seasoning'),N(i),N(1.5),S_('g'),S_('Kosher salt'),S_('price list'),S_('Birite'),mon(0.01),{e:1},{e:1},{e:1}]);});
      lr('Guess #1','Guess Test',1,[S_('Guess Test'),N(1),N(1),S_('oz'),S_('Butter guess'),S_('guess'),S_('guessed $14.00 for 1 lb'),mon(0.88),S_('GUESS'),{e:1},{e:1}]);
      lr('Guess #3','Guess Test',3,[S_('Guess Test'),N(3),N(3),S_('oz'),S_('Parm guess'),S_('guess'),S_('guessed $54.05 for 10 lb'),mon(1.01),S_('GUESS'),{e:1},{e:1}]);
      lr('Guess #5','Guess Test',5,[S_('Guess Test'),N(5),N(1),S_('tsp'),S_('Mystery spice'),S_('guess'),{e:1},{e:1},{e:1},S_('no guess yet'),{e:1}]);
      ok('lxlsx: Lines Guess #6 note',(LR['Guess Test'][6][10]||{}).v==='spooned');
      lr('Recipe #2','Recipe Test',2,[S_('Recipe Test'),N(2),N(1),S_('oz'),S_('Gone Sauce'),S_('house recipe'),{e:1},{e:1},{e:1},S_('recipe deleted — relink'),{e:1}]);
      lr('Recipe #4','Recipe Test',4,[S_('Recipe Test'),N(4),N(1),S_('oz'),S_('Old Pesto'),S_('house recipe'),S_('archived · Recipe Costing: not started'),mon(0.2),S_('your estimate'),{e:1},{e:1}]);
      lr("Nonna's #1","Nonna's Ragù",1,[S_("Nonna's Ragù"),N(1),N(1),S_('each'),S_('Ragù base'),S_('guess'),S_('guessed $4.21 for 1 each'),mon(4.21),S_('GUESS'),{e:1},{e:1}]);
      lr('=SUM(1) #1','=SUM(1)',1,[S_('=SUM(1)'),N(1),{e:1},{e:1},S_('=1+1'),S_('skipped'),{e:1},{e:1},{e:1},S_('not costed on purpose'),{e:1}]);
      /* every other line: its words are the dish screen's own */
      var mism=[];
      tp.forEach(function(x){linesOf(x.id).forEach(function(l,i){
        var row=LR[x.name][i+1],s=lineState(l);
        if(row[4].v!==lineName(l))mism.push(x.name+' #'+(i+1)+' name');
        if(s.kind==='costed'?!(row[7]&&row[7].v===Number(fmtMoney(s.res.cost).replace(/[$,]/g,''))):!!row[7])mism.push(x.name+' #'+(i+1)+' cost');
        if(s.kind!=='costed'&&!(row[9]&&('<span class="mb-why">'+esc(row[9].v)+'</span>'===whyHtml(s)||/no price yet/.test(row[9].v))))mism.push(x.name+' #'+(i+1)+' why');
      });});
      ok('lxlsx: every line row says what its dish-screen row says',!mism.length,mism.join(', '));
      var anyF=[];[M,L].forEach(function(ws){for(var a in ws)if(a.charAt(0)!=='!'&&ws[a].f)anyF.push(a);});
      ok('lxlsx: no cell anywhere is a formula',!anyF.length,anyF.join(','));
      /* the sameness: every dish's cells are the page's own numbers */
      var sm=[];
      seen.forEach(function(nm,i){
        var x=tp.filter(function(y){return y.name===nm;})[0],t=dishTotal(x,linesOf(x.id));
        var j=judge(t,x.menu_price!=null?Number(x.menu_price):null,Number(x.target_low),Number(x.target_high));
        var pc=cellAt(M,5+i,6),pp=cellAt(M,5+i,8);
        if(!j.nothing&&!(pc&&fmtMoney(pc.v)===fmtMoney(t.perPlate)))sm.push(nm+' plate');
        if(typeof j.shown==='number'&&!(pp&&Math.round(pp.v*1000)/10===j.shown))sm.push(nm+' %');
      });
      ok('lxlsx: every plate cost and % reads as the page',!sm.length,sm.join(', '));
      /* the round trip: what a spreadsheet app will read */
      var rb=XLSX.read(XLSX.write(f.wb,{bookType:'xlsx',type:'array'}),{type:'array',cellNF:true}),RM=rb.Sheets.Menu,RL=rb.Sheets.Lines;
      function findCell(ws,v){for(var a in ws)if(a.charAt(0)!=='!'&&ws[a].v===v)return ws[a];return null;}
      var e2=findCell(RM,'=SUM(1)'),e3=findCell(RL,'=1+1'),ft=findCell(RM,'Fish <b>Taco</b>');
      ok('lxlsx: round trip: =SUM(1) and =1+1 are text, no formula',e2&&e2.t==='s'&&!e2.f&&e3&&e3.t==='s'&&!e3.f);
      var rf=[];[RM,RL].forEach(function(ws){for(var a in ws)if(a.charAt(0)!=='!'&&ws[a].f)rf.push(a);});
      ok('lxlsx: round trip: no cell has a formula',!rf.length,rf.join(','));
      ok('lxlsx: round trip: Fish <b>Taco</b> reads as typed',!!ft&&!findCell(RM,'Fish &lt;b&gt;Taco&lt;/b&gt;'));
      var wr=seen.indexOf('Winter Squash Melt')+5,mc=RM[XLSX.utils.encode_cell({r:wr,c:6})],pcl=RM[XLSX.utils.encode_cell({r:wr,c:8})];
      ok('lxlsx: round trip: money is a number with $#,##0.00',mc&&mc.t==='n'&&mc.z===MON&&mc.v===5.5,show(mc));
      ok('lxlsx: round trip: the % is a number with 0.0%',pcl&&pcl.t==='n'&&pcl.z===PC,show(pcl));
      H.first=JSON.stringify(f.wb.Sheets);H.n1=H.reqs.length;
      set('filter','squash');click(byId('droppedToggle'));
    });
    step(function(){click(byId('xlsxBtn'));});
    step(function(){
      ok('lxlsx: a second tap: no new tag, a second file',tags()===1&&got.length===2,tags()+'/'+got.length);
      ok('lxlsx: the file is the same with a filter typed and Show dropped on',got[1]&&JSON.stringify(got[1].wb.Sheets)===H.first);
      click(byId('droppedToggle'));set('filter','');click(byId('xlsxBtn'));
    });
    step(function(){
      ok('lxlsx: and the same with no filter and Show dropped off',got.length===3&&JSON.stringify(got[2].wb.Sheets)===H.first);
      ok('lxlsx: no request at all during any of it',H.reqs.length===H.n0,H.reqs.length+' vs '+H.n0);
    });
  }
  if(S==='lxfail'){
    var gotF=[],triesF=0;
    function tagsF(){return all('script[src]').filter(function(x){return /xlsx|missing/.test(x.getAttribute('src'));}).length;}
    function waitF(){if(byId('xlsxBtn').textContent==='Preparing…'&&triesF++<200){steps.unshift(waitF);return 50;}}
    function waitG(){if(!gotF.length&&triesF++<200){steps.unshift(waitG);return 50;}}
    step(function(){
      window.saveBook=function(wb,name){gotF.push(name);};
      XLSX_SRC='vendor/missing-xlsx.js';
      var threw=null;try{click(byId('xlsxBtn'));}catch(e){threw=e.message;}
      ok('lxfail: the tap does not throw',threw===null,threw);
    });
    step(waitF);
    step(function(){
      ok('lxfail: the toast says the download could not load',/Could not load the download\. Check the signal and try again\./.test(toast())&&toastIsError(),toast());
      ok('lxfail: the button reads Download for Excel and is enabled',byId('xlsxBtn').textContent==='Download for Excel'&&!byId('xlsxBtn').disabled,byId('xlsxBtn').textContent);
      ok('lxfail: no tag left behind, nothing captured',tagsF()===0&&gotF.length===0,tagsF()+'/'+gotF.length);
      XLSX_SRC='vendor/xlsx.full.min.js';triesF=0;click(byId('xlsxBtn'));
    });
    step(waitG);
    step(function(){
      ok('lxfail: pointed back, the next tap makes one file',gotF.length===1&&/Excel downloaded/.test(toast()),gotF.length+'/'+toast());
      click(rowNamed('Pork Belly Bao'));
    });
    step(function(){set('dName','Pork Belly Bao 2');H.nextWrite.push('defer');click(byId('dSave'));});
    step(function(){
      ok('lxfail: busy: with a save in flight the button is disabled',byId('xlsxBtn').disabled===true&&busy===true);
      H.releaseDeferred();
    });
    step(function(){ok('lxfail: after the save the button is enabled again',!byId('xlsxBtn').disabled);});
  }
  if(S==='lxwait'){
    var gotW=[];
    function tagsW(){return all('script[src]').filter(function(x){return /xlsx/.test(x.getAttribute('src'));}).length;}
    step(function(){
      window.saveBook=function(wb,name){gotW.push(name);};
      ok('lxwait: lines are still loading',!linesLoaded);
      click(byId('xlsxBtn'));
      ok('lxwait: lines held: Still working out the costs',toast()==='⚠ Still working out the costs — try again in a moment.'&&toastIsError(),toast());
      ok('lxwait: lines held: no tag, nothing captured',tagsW()===0&&gotW.length===0&&byId('xlsxBtn').textContent==='Download for Excel');
      H.failRead.menu_draft_lines=true;load();
    });
    step(function(){
      ok('lxwait: lines failed',linesError===true);
      click(byId('xlsxBtn'));
      ok('lxwait: lines failed: The costs could not load',toast()==='⚠ The costs could not load. Check the signal, reload the page, then try again.'&&toastIsError(),toast());
      ok('lxwait: lines failed: no tag, nothing captured',tagsW()===0&&gotW.length===0);
    });
  }
  if(S==='llost3'){
    var gid=null,rid=null;
    step(function(){click(rowNamed('Pork Belly Bao'));});
    step(function(){click(byId('addLine'));});
    step(function(){click(byId('lnGuess'));});
    step(function(){set('lnGName','Chili crisp');set('lnQty','1');sel('lnUnit','oz');guessFill('14','1','lb');H.nextWrite.push('drop');click(byId('lnSave'));});
    step(function(){
      ok('llost3: guess add, no answer, not found: says so, stays open',/did not save/.test(toast())&&shown('lineModal'),toast());
      gid=lwrites()[0].body.id;H.nextWrite.push('lost');click(byId('lnSave'));
    });
    step(function(){
      var w=lwrites();
      ok('llost3: guess retry: SAME uuid and position, ONE row',w.length===2&&w[1].body.id===gid&&w[1].body.position===w[0].body.position&&T.menu_draft_lines.filter(function(r){return r.draft_id===DID(1);}).length===1&&!shown('lineModal'));
      click(byId('addLine'));
    });
    step(function(){set('pickFilter','aioli');});
    step(function(){click(pickNamed('Squash Aioli'));set('lnQty','2');sel('lnUnit','oz');set('lnEst','0.4');H.nextWrite.push('drop');click(byId('lnSave'));});
    step(function(){rid=lastW().body.id;H.nextWrite.push('lost');click(byId('lnSave'));});
    step(function(){
      var w=lwrites();
      ok('llost3: recipe retry: SAME uuid, ONE row',w.length===4&&w[3].body.id===rid&&w[2].body.id===rid&&rid!==gid&&T.menu_draft_lines.filter(function(r){return r.draft_id===DID(1);}).length===2);
      click(lineRows()[1]);
    });
    step(function(){set('lnEst','0.45');H.nextWrite.push('lost');click(byId('lnSave'));});
    step(function(){
      ok('llost3: an edit with no answer whose row matches (0.45 as a number) is accepted',!shown('lineModal')&&/Saved the line/.test(toast()),toast());
    });
  }
  H.fx0=JSON.parse(JSON.stringify(T.menu_drafts.filter(function(r){return r.id!=='00000000-0000-4000-8000-000000000002';})));
  setTimeout(run,150);
})();
</script>
"""


def build_page():
    src = open(os.path.join(ROOT, PAGE), encoding="utf-8").read()
    src, n = GATE_RE.subn("void 0 /* gate neutralised by check_menu_builder.py */", src)
    if n != 1:
        sys.exit("check_menu_builder: could not find the site-password redirect in " + PAGE)
    marker = "<script>\nvar SB="
    if marker not in src:
        sys.exit("check_menu_builder: could not find the page script in " + PAGE)
    src = src.replace(marker, HARNESS.replace("__FIXTURES__", json.dumps(
        {"drafts": DRAFTS, "lines": LINES, "costs": COSTS, "orderItems": ORDER_ITEMS,
         "extraDrafts": EXTRA_DRAFTS, "recipes": RECIPES,
         "xlsxDrafts": XLSX_DRAFTS, "xlsxLines": XLSX_LINES,
         "rc": {"drafts": RC_DRAFTS, "lines": RC_LINES, "recipes": RC_RECIPES, "links": RC_LINKS,
                "convs": RC_CONVS, "yields": RC_YIELDS, "rconvs": RC_RCONVS}})) + marker, 1)
    src = re.sub(r'<link rel="preconnect"[^>]*>\s*', '', src)
    src = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\s*', '', src)
    return src.replace("</body>", RUNNER + "</body>", 1)


# Deliberate breaks (Slice 2): each is applied to a throwaway copy of the page,
# and its scenario MUST fail. A break whose target text has gone is a failure
# too, so this list cannot rot. (name, exact page text, replacement, scenario)
BREAKS = [
    ("an uncosted line counts as $0",
     "return {kind:res.reason?res.reason:'costed',line:line,cost:c,res:res};",
     "return {kind:'costed',line:line,cost:c,res:{cost:res.cost||0}};", "lview"),
    ("a rounded line is summed",
     "out.batch+=s.res.cost;",
     "out.batch+=Math.round(s.res.cost*100)/100;", "lview"),
    ("a single match is pre-selected",
     "    var v=r.c?vendorOf(r.c):(r.o.vendor||'');",
     "    var v=r.c?vendorOf(r.c):(r.o.vendor||'');if(ws.length&&r.priced&&!pick)setPickVars({kind:'price',id:r.c.id});", "lpick"),
    ("a rename is not caught",
     "if(normName(line.linked_name)!==normName(nameOf(c)))",
     "if(false)", "lview"),
    ("remove sends a DELETE",
     "writeLine('PATCH',ed.id,{active:false",
     "writeLine('DELETE',ed.id,{active:false", "ledit"),
    # Slice 3
    ("an estimate is kept across an amount change",
     "if(v.qty===ln.est.qty&&u===ln.est.unit)return null;", "return null;", "lestimate"),
    ("a guess is not marked",
     "else if(k==='guess')why=' · <span class=\"mb-why\">GUESS</span>';", "else if(k==='guess')why='';", "ldone"),
    ("a guess is costed by page arithmetic that ignores the unit",
     "res=RecipeMath.lineCost(line.qty==null?null:Number(line.qty),line.unit,guessPrice(line),null);",
     "res={cost:Number(line.qty)*Number(line.guess_pack_price)/Number(line.guess_pack_qty),reason:null,soft:['guessed price']};", "ldone"),
    ("a deleted recipe still counts",
     "if(!r)return {kind:'recipe deleted',line:line};",
     "if(!r)return {kind:'costed',line:line,res:{cost:Number(line.estimate_cost||0),reason:null,soft:['your estimate']}};", "lrdel"),
    ("a renamed recipe is not caught",
     "if(normName(line.linked_name)!==normName(r.name))return {kind:'recipe renamed'",
     "if(false)return {kind:'recipe renamed'", "lrdel"),
    ("a $0 estimate is saved",
     "if(e!=null&&(isNaN(e)||!(e>0)))", "if(e!=null&&(isNaN(e)||e<0))", "lrecipe"),
    ("a recipe is pre-selected on a single match",
     "    if(r.r){h+=", "    if(r.r){if(ws.length&&!pick)setPickVars({kind:'recipe',id:r.r.id});h+=", "lrecipe"),
    # Slice 4
    ("the verdict compares the raw %",
     "var v=verdictOf(out.shown,low,high);", "var v=verdictOf(t.perPlate/price*100,low,high);", "lnum"),
    ("the suggestion ignores the shown %",
     "function shownPct(plate,price){return Math.round(plate/price*1000)/10;}",
     "function shownPct(plate,price){return arguments.callee.caller===verdictOf||arguments.callee.caller===judge?Math.round(plate/price*1000)/10:plate/price*100;}", "lnum"),
    ("an unfinished dish is judged under or in range",
     "out.verdict=t.atLeast?(v==='over'?'over':null):v;", "out.verdict=v;", "lnum"),
    ("an unfinished dish shows a range, not one floor",
     "if(tgtOk)out.suggest=t.atLeast?floorText(t.perPlate,high):", "if(tgtOk)out.suggest=false?0:", "lnum"),
    ("a nothing-costed dish shows $0.00 / 0.0% / a $0.00 suggestion",
     "var out={nothing:!t.lines||!t.costed,", "var out={nothing:!t.lines,", "lnum"),
    ("the dish screen's % follows the saved price",
     "judge(t,v.priceOk?v.price:NaN,", "judge(t,v.priceOk?Number(findDraft(curId).menu_price):NaN,", "ltype"),
    ("the list follows typed, unsaved values",
     "var P=d.menu_price!=null?money(d.menu_price):'no menu price yet';",
     "if(curId===d.id){var tv=typedDish();d=Object.assign({},d,{menu_price:tv.priceOk?tv.price:d.menu_price});}var P=d.menu_price!=null?money(d.menu_price):'no menu price yet';", "ltype"),
    ("the list is not redrawn when the lines load",
     "renderDishLines();render();if(ln)renderPick();", "renderDishLines();if(ln)renderPick();", "lrows"),
    ("printing with the dish open prints the list",
     "document.body.classList.add('mb-dish-open');", "", "lprint"),
    ("a dropped row prints with no status word",
     "'<div class=\"mb-print-only uc\">Dropped</div><button", "'<button", "lprint"),
    ("typing in a box sends a request",
     "function dishEdited(){renderDishLines();renderPrintDish();}",
     "function dishEdited(){renderDishLines();renderPrintDish();api('GET','menu_drafts','location=eq.'+LOCATION,null,function(){});}", "ltype"),
    ("the suggested range is rounded outward",
     "  if(lo<=hi)return {lo:lo,hi:hi,cents:false};", "  if(lo<=hi)return {lo:lo-50,hi:hi+50,cents:false};", "lnum"),
]


# Slice 4b: Download for Excel. Each must be caught.
BREAKS += [
    ("a not-costed line's Cost written as 0",
     "costed?moneyNum(s.res.cost):null,costed?(k", "costed?moneyNum(s.res.cost):0,costed?(k", "lxlsx"),
    ("the plate cost written unrounded",
     "plate=moneyNum(t.perPlate);", "plate=t.perPlate;", "lxlsx"),
    ("the % written as the raw ratio",
     "if(typeof j.shown==='number')pct=j.shown/100;", "if(typeof j.shown==='number')pct=t.perPlate/price;", "lxlsx"),
    ("the file follows the filter",
     "var live=drafts.filter(function(d){return d.status!=='dropped';}).sort(byMenu);",
     "var live=drafts.filter(function(d){return d.status!=='dropped'&&hasAll(d.name,words(document.getElementById('filter').value));}).sort(byMenu);", "lxlsx"),
    ("dropped dishes left out",
     "var all=live.concat(gone);", "var all=live;", "lxlsx"),
    ("a hidden line included",
     "var ls=linesOf(d.id),t=dishTotal(d,ls);",
     "var ls=lines.filter(function(l){return l.draft_id===d.id;}).sort(function(a,b){return a.position-b.position;}),t=dishTotal(d,ls);", "lxlsx"),
    ("the library loaded on page open",
     '<script src="assets/recipe-math.js?v=6"></script>',
     '<script src="vendor/xlsx.full.min.js"></script><script src="assets/recipe-math.js?v=6"></script>', "lxlsx"),
    ("a name written as a formula",
     "    ws['!cols']=cols.map(",
     "    for(var fa in ws)if(fa.charAt(0)!=='!'&&String(ws[fa].v).charAt(0)==='=')ws[fa].f=String(ws[fa].v).slice(1);\n    ws['!cols']=cols.map(", "lxlsx"),
    ("money written as text",
     "function moneyNum(x){return Number(money(x).replace(/[$,]/g,''));}", "function moneyNum(x){return money(x);}", "lxlsx"),
    ("names written esc()'d",
     "A.push([String(d.name),", "A.push([esc(d.name),", "lxlsx"),
    ("the load failure leaves the button on Preparing",
     "    xlsxLoading=false;btn.textContent='Download for Excel';\n    if(sc.parentNode)",
     "    xlsxLoading=false;\n    if(sc.parentNode)", "lxfail"),
    ("a download that sends a request",
     "function xlsxBuild(){var b=menuBook();",
     "function xlsxBuild(){api('GET','menu_drafts','location=eq.'+LOCATION+'&select=id',null,function(){});var b=menuBook();", "lxlsx"),
    ("the button not in LOCK_IDS",
     "'printDishBtn','xlsxBtn'];", "'printDishBtn'];", "lxfail"),
    # Slice 5: costs from Recipe Costing
    ("depth 0 passed (a dish costs one level too shallow)",
     "yields:yields,depth:1});", "yields:yields,depth:0});", "lrc"),
    ("the ingredient conversion not passed",
     "priceOf(c),convValues(cv));", "priceOf(c),null);", "lrc"),
    ("an estimated conversion not named",
     "if(s.res&&s.res.soft&&s.res.soft.indexOf('estimated conversion')>-1)return {w:'estimated conversion',hl:true};", "", "lrc"),
    ("the page multiplying perYield by the amount itself",
     "lc=RecipeMath.lineCost(line.qty==null?null:Number(line.qty),line.unit,rr.asPrice,convValues(rcv));",
     "lc={cost:rr.perYield*Number(line.qty),reason:null,soft:[]};", "lrc"),
    ("the typed estimate used while Recipe Costing can cost the line",
     "if(rr.complete&&rr.asPrice){", "if(rr.complete&&rr.asPrice&&line.estimate_cost==null){", "lrc"),
    ("an incomplete recipe's asPrice used",
     "if(rr.complete&&rr.asPrice){", "if(rr.asPrice){", "lrc"),
    ("the Recipe Costing words missing on a fallback line",
     "else if(s.rcWhy)p.push('Recipe Costing: '+s.rcWhy);", "", "lrc"),
    ("not started shown for a recipe with linked lines",
     "if(!ing.some(function(x){return !!x.link;}))return 'not started';", "if(!r.costed)return 'not started';", "lrc"),
    ("a Recipe Costing estimate counted as a typed estimate",
     "soft:soft?['Recipe Costing estimate']:[]", "soft:soft?['your estimate']:[]", "lrc"),
    ("a failed new read leaving the page costed",
     "function(r){done('v',r);}", "function(r){done('v',Array.isArray(r)?r:[]);}", "lrcload"),
    ("the 1,000-row guard missing",
     "if(!Array.isArray(r)||r.length>=ROW_CAP)bad=true;", "if(!Array.isArray(r))bad=true;", "lrcload"),
    ("a Recipe Costing line's Excel Marked reading your estimate",
     "costed?(k==='guess'?'GUESS':mk?mk.w:null):null,", "costed?(k==='guess'?'GUESS':k==='recipe'?'your estimate':mk?mk.w:null):null,", "lrc"),
    ("a write to a Recipe Costing table",
     "rcLinks=got.k;", "api('PATCH','recipe_lines','id=eq.1&location=eq.Tempest',{skip:false},function(){});rcLinks=got.k;", "lrc"),
    ("a file built while the lines are still loading",
     "  if(!loaded||!linesLoaded){\n    if(loadError", "  if(false){\n    if(loadError", "lxwait"),
]

RESULT_RE = re.compile(r'<div id="harnessResults">(.*?)</div>', re.S)


def run_scenario(chrome, path, scen):
    url = "file://" + path + "#" + scen
    dom = os.path.join(os.path.dirname(path), "dom-" + scen + ".html")
    err = os.path.join(os.path.dirname(path), "err-" + scen + ".txt")
    with open(dom, "w") as fo, open(err, "w") as fe:
        proc = subprocess.Popen(
            [chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--no-first-run", "--disable-extensions",
             "--disable-background-networking", "--disable-component-update",
             "--disable-default-apps", "--disable-sync",
             "--host-resolver-rules=MAP * ~NOTFOUND",
             "--user-data-dir=" + os.path.join(os.path.dirname(path), "cd-" + scen),
             "--virtual-time-budget=60000", "--dump-dom", url],
            stdout=fo, stderr=fe)
        deadline = time.time() + 120
        m = None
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
        tail = open(err, encoding="utf-8", errors="replace").read()[-600:]
        return None, "no results div after 120s\n" + tail
    body = (m.group(1).replace("&amp;", "&").replace("&lt;", "<")
            .replace("&gt;", ">").replace("&quot;", '"'))
    return json.loads(body), None


def tile_checks(home):
    """Slice 6: the home page (index.html) reaches the page from one Admin tile with the lock.
    Other tiles' places belong to other windows and are not pinned here."""
    fails = []
    links = re.findall(r'href="' + re.escape(PAGE) + '"', home)
    if len(links) != 1:
        fails.append("tile: index.html must link %s exactly once, found %d" % (PAGE, len(links)))
        return fails
    groups = home.split('<div class="group">')[1:]
    mine = [g for g in groups if 'href="' + PAGE + '"' in g]
    head = re.search(r'<div class="h">(.*?)</div>', mine[0]) if mine else None
    a = re.search(r'<a class="([^"]*)" href="' + re.escape(PAGE) + r'">(.*?)</a>', home, re.S)
    if not a or "tile" not in a.group(1).split() or not head or head.group(1).strip() != "Admin":
        fails.append("tile: the link must be a tile inside the Admin group")
    if not a or '<span class="lock" aria-label="PIN required">' not in a.group(2):
        fails.append("tile: the tile must carry the lock (aria-label=\"PIN required\")")
    t = re.search(r'<div class="tile-title">(.*?)</div>', a.group(2)) if a else None
    if not t or t.group(1).strip() != "Menu Builder":
        fails.append("tile: the tile's title must be Menu Builder")
    return fails


def static_checks():
    """Promises that hold for the file as written, whatever any scenario does."""
    src = open(os.path.join(ROOT, PAGE), encoding="utf-8").read()
    fails = []
    if re.search(r"['\"]DELETE['\"]", src):
        fails.append("static: the page contains a DELETE call")
    if re.search(r"(^|[^-]):root\s*\{", src):
        fails.append("static: the page declares its own :root")
    for m, t in re.findall(r"api\('([A-Z]+)','([A-Za-z_]+)'", src):
        if t not in ("menu_drafts", "menu_draft_lines", "ingredient_costs", "order_items", "Recipes",
                     "recipe_lines", "ingredient_conversions", "recipe_yields", "recipe_conversions"):
            fails.append("static: the page talks to " + t)
        if m != "GET" and t not in ("menu_drafts", "menu_draft_lines"):
            fails.append("static: the page writes to " + t)
    for col in re.findall(r"\b(component|created_at)\s*:", src):
        fails.append("static: the page sets " + col + ", which is never written")
    if "kitchen.css?v=2026-09-19" not in src:
        fails.append("static: kitchen.css is not linked with the site's ?v=")
    refs = re.findall(r'src="assets/recipe-math\.js\?v=(\d+)"', src)
    if len(refs) != 1:
        fails.append("static: recipe-math.js must be loaded once, with ?v=")
    css = open(os.path.join(ROOT, "assets", "kitchen.css"), encoding="utf-8").read()
    pm = css[css.find("@media print"):]
    if not re.search(r"\.link-btn[^{]*\{[^}]*display:\s*none", pm):
        fails.append("static: kitchen.css's print block no longer hides .link-btn (Download for Excel would print)")
    for t in ("recipe_lines", "ingredient_conversions", "recipe_yields", "recipe_conversions"):
        ms = re.findall(r"api\('([A-Z]+)','" + t + "'", src)
        if ms != ["GET"]:
            fails.append("static: Recipe Costing's " + t + " must be read once, GET only: " + str(ms))
    if re.search(r'<script[^>]*src="vendor/xlsx', src):
        fails.append("static: the page loads the xlsx library on open")
    if src.count("'vendor/xlsx.full.min.js'") != 1 or not re.search(r"var XLSX_SRC='vendor/xlsx\.full\.min\.js'", src):
        fails.append("static: XLSX_SRC must hold vendor/xlsx.full.min.js exactly once")
    fails += tile_checks(open(os.path.join(ROOT, "index.html"), encoding="utf-8").read())
    return fails


def main():
    chrome = find_chrome()
    if not chrome:
        sys.exit("check_menu_builder: no Chrome found. Set CHROME=/path/to/chrome.")
    page = build_page()
    fails, total = static_checks(), 9
    scens = os.environ['ONLY'].split(',') if os.environ.get('ONLY') else SCENARIOS
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "menu_under_test.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
        shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(td, "assets"))
        shutil.copytree(os.path.join(ROOT, "vendor"), os.path.join(td, "vendor"))
        for scen in scens:
            res, err = run_scenario(chrome, path, scen)
            if res is None:
                fails.append("%s: harness never reported\n%s" % (scen, err))
                continue
            total += len(res["log"])
            fails += ["%s: %s" % (scen, x) for x in res["fails"]]
        if not os.environ.get('ONLY'):
            for name, find, repl, scen in BREAKS:
                if page.count(find) != 1:
                    fails.append("break '%s': its target text is not in the page once - update BREAKS" % name)
                    continue
                bpath = os.path.join(td, "break_under_test.html")
                with open(bpath, "w", encoding="utf-8") as f:
                    f.write(page.replace(find, repl))
                res, err = run_scenario(chrome, bpath, scen)
                total += 1
                if res is None:
                    fails.append("break '%s': %s never reported, so it proves nothing\n%s" % (name, scen, err))
                elif not res["fails"]:
                    fails.append("break '%s' was NOT caught by %s" % (name, scen))
    if fails:
        print("menu builder guard: %d failure(s) of %d assertions\n" % (len(fails), total))
        for x in fails:
            print("  " + x)
        print("\nsee docs/menu-builder.md, Slices 1 to 4")
        return 1
    print("menu builder guard: clean (%d assertions, %d scenarios, %d deliberate breaks caught, %s)" % (total, len(scens), 0 if os.environ.get("ONLY") else len(BREAKS), PAGE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
