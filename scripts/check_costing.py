#!/usr/bin/env python3
"""
Behaviour guard for the Recipe Costing picker (tempest_costing.html, slice 1).

Slice 1's promise is that nothing is ever picked for you and that what you
save is the row you tapped. That promise is invisible to check_styling.py and
untestable against the live database - ingredient_costs is a production table
and the whole point of the slice is the write path.

So: load the REAL page, neutralise the site-password gate in the <head>,
replace XMLHttpRequest with a stub BEFORE the page's own <script> parses (so
api() can only ever reach a fixture and no request can leave the machine),
then drive it with headless Chrome and assert on real DOM clicks.

    python3 scripts/check_costing.py

Exit 0 = clean. Exit 1 = a regression, with the failing assertion named.

Each scenario is one Chrome run: the page decides its fixture from the URL
hash, runs its assertions, and parks the results in #harnessResults, which
--dump-dom hands back. --virtual-time-budget fast-forwards the setTimeout()s
the page uses for focus, so the suite finishes without wall-clock sleeps.

The page runs STYLED. assets/ is copied into the temp directory beside it,
so its relative assets/kitchen.css link resolves; the first check in the "ok"
scenario fails if it ever stops resolving. Before that fix every run was
unstyled, and a CSS rule that hid the picker or the chosen line - the two
things slice 1 exists to show - would have passed. Assertions on inline
style.display and field values never needed CSS; the "css:" ones do.

Layout traps (see docs/costing-bulk-entry.md, "How to verify without
touching live data"): --window-size does not set the layout viewport, so
measure widths inside a width:390px wrapper; a position:fixed modal escapes
that wrapper and vh follows the real window, so modal HEIGHT cannot be
measured here at all - judge it from a screenshot in a tall window. The
"css:" checks here are visibility and tap-target height, which neither trap
touches.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

# Overridable so this runs somewhere other than one particular Mac - CI has
# Chrome on PATH under a different name entirely.
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]
PAGE = "tempest_costing.html"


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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCENARIOS = ("ok", "slow", "fail", "empty", "ledgerslow", "ledgerfail",
             "inflight", "retry",
             # slice 2 - mistakes can be undone
             "relink", "retired", "histfail", "magnitude",
             # slice 3 - every price has a provenance
             "provenance",
             # slice 4 - the write path cannot double-fire
             "slice4",
             # slice 4, third review of #154 - written to fail on 32be40e
             "r3_lookfirst", "r3_editunconfirmed", "r3_known409", "r3_thirdtry",
             "r3_relinkshow", "r3_late2",
             # slice 5 - find the item fast
             "slice5",
             # slice 6 - run the run
             "slice6",
             # the reviews of PR #157 (slice 6)
             "r6_count", "r6_run",
             # B4.3 Recipe Costing, slice 1 - the price list notices a rename
             "renamed",
             # B4.3 Recipe Costing, slice 7 - the Ingredients | Recipes tabs, and the ask
             "tabs", "leave", "hold")

# B4.3 slice 7: deliberate breaks of the tabs and the ask, each of which must
# be caught by the scenarios named
BREAKS = [
    ("the ask skipped in invoice mode", "  if(invMode!=='invoice')return true;", "  return true;", ("leave",)),
    ("the ask shown in Setting up", "  if(invMode!=='invoice')return true;          // Setting up: the link just goes\n", "", ("leave",)),
    ("Go to Recipes leaving with the ask still open",
     "document.getElementById('leaveModal').classList.remove('show');goTo(RECIPES_URL);}",
     "goTo(RECIPES_URL);document.getElementById('leaveModal').classList.remove('show');}", ("leave",)),
    ("Stay changing the invoice", "function stayHere(){", "function stayHere(){invMode='manual';", ("leave",)),
    # ruling 9: the hold
    ("the hold removed from the tab", "  if(stillSaving()){if(e)e.preventDefault();showHold('tabRecipes','Recipes');return false;}\n", "", ("hold",)),
    ("the hold removed from ← Home", "  if(!stillSaving())return true;", "  return true;", ("hold",)),
    ("the hold ignoring histOut", "return Object.keys(savingKey).length>0||Object.keys(histOut).length>0;", "return Object.keys(savingKey).length>0;", ("hold",)),
    ("the hold still on after everything has settled", "function stillSaving(){return ", "function stillSaving(){return true||", ("hold",)),
    ("a tab under 44px", ".cost-tabs .mode-btn{min-height:44px;", ".cost-tabs .mode-btn{min-height:30px;", ("tabs",)),
]

# ---------------------------------------------------------------- fixtures --
# Two "Slab bacon" rows on purpose: the whole of slice 1 is that the id we
# POST is the id of the row that was tapped, and a name-matched harness would
# pass while the page saved against the wrong vendor.
ORDER_ITEMS = [
    {"id": 169, "location": "Tempest", "name": "Slab bacon", "vendor": "Asia Intl",
     "unit": "CS", "sort_order": 1, "active": True},
    {"id": 88, "location": "Tempest", "name": "Slab bacon", "vendor": "Birite",
     "unit": "CS", "sort_order": 1, "active": True},
    {"id": 12, "location": "Tempest", "name": "Distilled white vinegar",
     "vendor": "Birite", "unit": "EA", "sort_order": 2, "active": True},
    # slice 2: these two are held only by RETIRED ledger rows, so the picker
    # must offer them as fresh - retiring a mis-linked row is the repair, and
    # it must not remove the guide item forever.
    {"id": 77, "location": "Tempest", "name": "Butter", "vendor": "Birite",
     "unit": "CS", "sort_order": 3, "active": True},
    {"id": 44, "location": "Tempest", "name": "Cornstarch", "vendor": "Birite",
     "unit": "EA", "sort_order": 4, "active": True},
]
INGREDIENT_COSTS = [
    # linked but unpriced - must stay in the picker, marked "needs price"
    {"id": 501, "location": "Tempest", "order_item_id": 12,
     "name": "Distilled white vinegar", "invoice_alias": None, "pack_qty": None,
     "pack_unit": None, "pack_price": None, "active": True},
    {"id": 502, "location": "Tempest", "order_item_id": None, "name": "Sea salt",
     "invoice_alias": None, "pack_qty": 2, "pack_unit": "lb", "pack_price": 10,
     "active": True},
    # retired AND priced: must not hide guide item 77 from the picker
    {"id": 503, "location": "Tempest", "order_item_id": 77, "name": "Butter",
     "invoice_alias": None, "pack_qty": 36, "pack_unit": "lb", "pack_price": 108,
     "active": False},
    # retired AND unpriced: must not show as "needs price" and tap through
    # into a retired row (m10)
    {"id": 504, "location": "Tempest", "order_item_id": 44, "name": "Cornstarch",
     "invoice_alias": None, "pack_qty": None, "pack_unit": None,
     "pack_price": None, "active": False},
]

# ------------------------------------------------------------ page surgery --

GATE_RE = re.compile(
    r"<script>\s*//\s*Site-password gate.*?</script>", re.S)

HARNESS = r"""
<script>
/* ---- test harness: installed BEFORE the page script parses ---- */
(function(){
  var SCEN=(location.hash||'#ok').slice(1);
  var ORDER_ITEMS=__ORDER_ITEMS__, COSTS=__COSTS__;
  var reqs=[], deferred=[], nextId=900;
  /* The ledger is stateful, like the real table: a GET answers with what
     existed when it was SENT, so a slow GET is genuinely stale by the time it
     lands. A static fixture would hide the M-a bug (a superseded load wiping
     a row saved after it was sent). */
  var server=JSON.parse(JSON.stringify(COSTS));
  function snap(){return JSON.stringify(server);}
  window.__h={scen:SCEN,reqs:reqs,fails:[],log:[],confirms:0,confirmReturn:true,
    /* per-request overrides, consumed in order: 'err' fails now, 'defer'
       holds the response, 'defer-err' holds a failure, 'defer-empty' holds
       an empty-but-successful guide */
    nextGuide:[],nextLedger:[],
    /* every ingredient_costs write fails (after being held, in inflight) */
    failWrites:false,
    /* slice 2: the price-history POST fails while the ledger write succeeds */
    failHistory:false,
    /* m39: hold every price-history POST open, so a second save can be made
       INSIDE the debt-payment window. Without this the payment always
       resolves before the next save and the duplicate can never be seen. */
    deferHistory:false,
    /* m45: what the price-history GET answers with */
    histRows:[],
    /* Slice 4: per-write fates for ingredient_costs POST/PATCH, consumed in
       order. 'lost' - the table takes it, the answer never comes (onerror);
       'hang' - the table takes it and nothing answers until timeoutAll();
       'drop' - lost before the table (onerror, nothing written);
       'reject' - the server says no (400); 'conflict' - 409, nothing written;
       'gateway' - the table takes it and a gateway answers 502;
       'late' - no answer, and the write lands only on landLate().
       roundPrices: the table stores pack_price to the cent, as numeric(,2)
       would.
       nextHistWrite does the same for price-history POSTs ('lost', 'hang',
       'drop'), plus 'late' - no answer, and the row lands only on landLate(). */
    nextWrite:[],nextHistWrite:[],
    /* Slice 4: the price-history table, stateful. A lookup (a GET naming an
       effective_date) reads it; openHist's GET still reads histRows. */
    histServer:[],
    /* what confirm() was actually asked - the magnitude check has to SAY
       what it is warning about, or it is just a speed bump */
    confirmMsgs:[]};
  if(SCEN==='retry'){window.__h.nextGuide.push('err');window.__h.nextLedger.push('defer');}
  /* B4.3 slice 1: order item 169 renamed IN PLACE on the Orders page, so the
     price row saved as "Heirloom tomato" now shows under "Arrow cabbage";
     row 506 differs from its item's name only by case and spacing - not a
     rename. Scenario-local, so no other scenario's counts move. */
  if(SCEN==='renamed'){
    ORDER_ITEMS=JSON.parse(JSON.stringify(ORDER_ITEMS));
    ORDER_ITEMS.forEach(function(o){if(o.id===169)o.name='Arrow cabbage';});
    server.push({id:505,location:'Tempest',order_item_id:169,name:'Heirloom tomato',invoice_alias:null,
                 pack_qty:10,pack_unit:'lb',pack_price:30,active:true});
    server.push({id:506,location:'Tempest',order_item_id:88,name:'slab  BACON',invoice_alias:null,
                 pack_qty:5,pack_unit:'lb',pack_price:20,active:true});
  }
  function planned(q,ok,empty){
    var p=q.shift();
    if(p==='err')return {err:true};
    if(p==='defer')return {defer:true,res:ok};
    if(p==='defer-err')return {defer:true,res:{err:true}};
    if(p==='defer-empty')return {defer:true,res:empty};
    return ok;
  }

  function route(m,u,body){
    if(m==='GET'&&u.indexOf('/order_items')>-1){
      if(SCEN==='fail')return {err:true};
      if(SCEN==='empty')return {status:200,text:'[]'};
      var guide={status:200,text:JSON.stringify(ORDER_ITEMS)};
      if(SCEN==='slow')return {defer:true,res:guide};
      return planned(window.__h.nextGuide,guide,{status:200,text:'[]'});
    }
    if(m==='GET'&&u.indexOf('/ingredient_costs')>-1){
      /* M1: the ledger arrives in the SECOND request. A picker that calls
         itself loaded on the first one offers priced items as new. */
      if(SCEN==='ledgerfail')return {err:true};
      /* slice 4: filtered like PostgREST, so a lookup's query is tested, not
         just the page's own matching - name=eq. is case-sensitive there */
      var rows=JSON.parse(snap()),qs=u.split('?')[1]||'';
      qs.split('&').forEach(function(kv){
        var m=kv.match(/^(id|order_item_id|name|active)=(eq|is)\.(.*)$/);if(!m)return;
        var f=m[1],v=decodeURIComponent(m[3]);
        rows=rows.filter(function(r){
          if(m[2]==='is')return v==='null'?r[f]==null:String(r[f])===v;
          if(f==='name')return r.name===v;
          if(f==='active')return String(!!r.active)===v;
          return String(r[f])===v;});
      });
      var ledger={status:200,text:JSON.stringify(rows)};
      if(SCEN==='ledgerslow')return {defer:true,res:ledger};
      return planned(window.__h.nextLedger,ledger,ledger);
    }
    if(m==='GET'&&u.indexOf('/ingredient_price_history')>-1){
      /* slice 4 lookups order by id; openHist orders by effective_date. They
         are answered like PostgREST: filtered, ordered and limited. */
      if(u.indexOf('order=id.')>-1){
        var icq=Number((u.match(/ingredient_cost_id=eq\.(\d+)/)||[])[1]);
        var gt=u.match(/id=gt\.(\d+)/),lim=u.match(/limit=(\d+)/);
        var hs=window.__h.histServer.filter(function(h){return h.ingredient_cost_id===icq&&(!gt||h.id>Number(gt[1]));});
        hs.sort(function(x,y){return u.indexOf('order=id.desc')>-1?y.id-x.id:x.id-y.id;});
        if(lim)hs=hs.slice(0,Number(lim[1]));
        return planned(window.__h.nextLedger,{status:200,text:JSON.stringify(hs)},null);
      }
      return {status:200,text:JSON.stringify(window.__h.histRows)};
    }
    if(m==='POST'&&u.indexOf('/ingredient_costs')>-1){
      var fate=window.__h.nextWrite.shift();
      if(fate==='drop')return {err:true};
      if(fate==='reject')return {status:400,text:'{"message":"rejected"}'};
      if(fate==='conflict')return {status:409,text:'{"code":"23505"}'};
      var row=JSON.parse(JSON.stringify(body));row.id=nextId++;
      if(window.__h.roundPrices&&row.pack_price!=null)row.pack_price=Math.round(row.pack_price*100)/100;
      var added=window.__h.failWrites?{err:true}:{status:201,text:JSON.stringify([row])};
      /* 'late': no answer, and the row lands only on landLate() - after the
         page has timed out and looked */
      if(fate==='late'){lateOps.push(function(){server.push(row);});return {hang:true};}
      if(!window.__h.failWrites)server.push(row);
      if(fate==='lost')return {err:true};
      if(fate==='hang')return {hang:true};
      if(fate==='gateway')return {status:502,text:'<html>Bad gateway</html>'};
      /* B2: hold the write open so the harness can cancel, or open another
         item, before the callback runs. */
      if(SCEN==='inflight')return {defer:true,res:added};
      return added;
    }
    if(m==='PATCH'&&u.indexOf('/ingredient_costs')>-1){
      var pf=window.__h.nextWrite.shift();
      if(pf==='drop')return {err:true};
      if(pf==='reject')return {status:400,text:'{"message":"rejected"}'};
      if(pf==='conflict')return {status:409,text:'{"code":"23505"}'};
      var p=JSON.parse(JSON.stringify(body));p.id=Number((u.match(/id=eq\.(\d+)/)||[])[1]);
      var applyP=function(){for(var k=0;k<server.length;k++)
        if(server[k].id===p.id)for(var f in p)server[k][f]=p[f];};
      if(pf==='late'){lateOps.push(applyP);return {hang:true};}
      if(!window.__h.failWrites)applyP();
      /* like PostgREST's return=representation: the WHOLE row as it now stands,
         not just the fields sent (review 3 of #154: an echo of only the sent
         fields meant no test could see a saved row lose its `active`) */
      var whole=null;for(var w=0;w<server.length;w++)if(server[w].id===p.id)whole=server[w];
      var patched=window.__h.failWrites?{err:true}:{status:200,text:JSON.stringify([whole||p])};
      if(pf==='lost')return {err:true};
      if(pf==='hang')return {hang:true};
      if(SCEN==='inflight')return {defer:true,res:patched};
      return patched;
    }
    if(m==='POST'&&u.indexOf('/ingredient_price_history')>-1){
      /* failHistory is the SERVER saying no (400): nothing written, and an
         answer that says so. A 5xx is 'unknown' to the page (a gateway error
         can follow a commit); a lost answer is nextHistWrite's 'lost'. */
      if(window.__h.failHistory){var hr={status:400,text:'{"message":"failed"}'};
        if(window.__h.deferHistory)return {defer:true,res:hr};return hr;}
      var hfate=window.__h.nextHistWrite.shift();
      if(hfate==='drop')return {err:true};
      var hrow=JSON.parse(JSON.stringify(body));hrow.id=window.__h.histServer.length+1;
      /* 'late': no answer, and the row lands only when landLate() says - after
         the page has timed out and looked */
      if(hfate==='late'){lateRows.push(hrow);return {hang:true};}
      window.__h.histServer.push(hrow);
      if(hfate==='lost')return {err:true};
      if(hfate==='hang')return {hang:true};
      var logged={status:201,text:JSON.stringify([hrow])};
      if(window.__h.deferHistory)return {defer:true,res:logged};
      return logged;
    }
    if(m==='POST')return {status:201,text:'[]'};
    return {status:200,text:'[]'};
  }

  function Fake(){this.status=0;this.responseText='';}
  Fake.prototype.open=function(m,u){this._m=m;this._u=u;};
  Fake.prototype.setRequestHeader=function(){};
  Fake.prototype.send=function(b){
    var self=this,parsed=null;
    if(b){try{parsed=JSON.parse(b);}catch(e){}}
    reqs.push({m:this._m,u:this._u,body:parsed,timeout:this.timeout});
    var r=route(this._m,this._u,parsed);
    /* slice 4: no answer until the page's own timeout would fire */
    if(r&&r.hang){hung.push(self);return;}
    var deliver=function(res){
      if(res.err){if(self.onerror)self.onerror();return;}
      self.status=res.status;self.responseText=res.text;
      if(self.onload)self.onload();
    };
    if(r&&r.defer){deferred.push(function(){deliver(r.res);});return;}
    setTimeout(function(){deliver(r);},0);
  };
  window.XMLHttpRequest=Fake;
  var hung=[],lateRows=[],lateOps=[];
  window.__h.landLate=function(){while(lateRows.length){var h=lateRows.shift();
    h.id=window.__h.histServer.length+1;window.__h.histServer.push(h);}
    while(lateOps.length)lateOps.shift()();};
  /* slice 4: fire the page's timeout on everything left hanging */
  window.__h.timeoutAll=function(){var d=hung.slice();hung.length=0;
    for(var i=0;i<d.length;i++)if(d[i].ontimeout)d[i].ontimeout();};
  window.__h.hungCount=function(){return hung.length;};
  /* slice 4: the table as it stands, and a row written by someone else */
  window.__h.serverRows=function(){return JSON.parse(snap());};
  window.__h.serverPush=function(row){server.push(JSON.parse(JSON.stringify(row)));};
  /* r3: change a row behind the page's back, as another device would */
  window.__h.serverSet=function(id,f){for(var k=0;k<server.length;k++)if(server[k].id===id)for(var x in f)server[k][x]=f[x];};
  window.__h.releaseDeferred=function(){var d=deferred.slice();deferred.length=0;
    for(var i=0;i<d.length;i++)d[i]();};
  /* release only the oldest held response - the first save, not the second */
  window.__h.releaseOne=function(){var f=deferred.shift();if(f)f();};

  var realConfirm=window.confirm;
  window.confirm=function(msg){window.__h.confirms++;
    window.__h.confirmMsgs.push(String(msg==null?'':msg));
    return window.__h.confirmReturn;};
})();
</script>
"""

RUNNER = r"""
<script>
(function(){
  var H=window.__h, F=H.fails;
  var ORDER_ITEM_COUNT=__ORDER_ITEM_COUNT__;
  function ok(name,cond,extra){if(!cond)F.push(name+(extra?' :: '+extra:''));H.log.push((cond?'PASS ':'FAIL ')+name);}
  function $(id){return document.getElementById(id);}
  function pickRows(){return Array.prototype.slice.call($('pickList').querySelectorAll('.pick-row'));}
  function rowFor(vendor,name){
    var rs=pickRows();
    for(var i=0;i<rs.length;i++){
      var v=rs[i].querySelector('.pick-v'),n=rs[i].querySelector('.pick-n');
      if(v&&n&&v.textContent===vendor&&n.textContent===name)return rs[i];
    }
    return null;
  }
  function posts(){return H.reqs.filter(function(r){return r.m==='POST'&&r.u.indexOf('/ingredient_costs')>-1;});}
  function hist(){return H.reqs.filter(function(r){return r.m==='POST'&&r.u.indexOf('/ingredient_price_history')>-1;});}
  function set(id,v){var e=$(id);e.value=v;e.dispatchEvent(new Event('input',{bubbles:true}));}
  function shown(){return $('editModal').className.indexOf('show')>-1;}
  function toast(){return $('toast').textContent;}
  function count(){return $('countTag').textContent;}
  /* really on screen: laid out, not display:none / visibility:hidden, and a
     real tap target. Only true when kitchen.css has loaded AND not hidden it. */
  function visible(el){
    if(!el)return false;
    var r=el.getBoundingClientRect(),cs=getComputedStyle(el);
    return r.height>0&&r.width>0&&cs.visibility!=='hidden'&&cs.display!=='none'&&Number(cs.opacity)>0;
  }

  var steps=[];
  function step(fn){steps.push(fn);}
  function run(){
    if(!steps.length){
      var out=document.createElement('div');out.id='harnessResults';
      out.textContent=JSON.stringify({scen:H.scen,fails:F,log:H.log});
      document.body.appendChild(out);return;
    }
    var fn=steps.shift();
    try{fn();}catch(e){F.push('threw in step: '+(e&&e.message));}
    setTimeout(run,0);
  }

  /* unlock manager mode through the real gate. The PIN is read out of the
     page's own variable and never printed anywhere. */
  step(function(){ $('gateInput').value=MANAGER_PIN; $('gateInput')
      .dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true})); });

  /* ---- B4.3 slice 7: the tabs and the ask ---- */
  /* the selectors kitchen.css's @media print block sets display:none, read
     from the file by the guard (a file:// page cannot read cssRules) */
  var PRINT_HIDE=__PRINT_HIDE__;
  function printHidden(el){for(var e=el;e&&e.matches;e=e.parentElement)if(PRINT_HIDE.some(function(q){try{return e.matches(q);}catch(x){return false;}}))return true;return false;}
  var NAV=[];
  document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a');
    if(a){NAV.push({href:a.getAttribute('href'),let:!e.defaultPrevented});e.preventDefault();}});
  var WENT=[];
  function onlyGets(label){ok(label+': no request but a GET', H.reqs.every(function(r){return r.m==='GET';}), JSON.stringify(H.reqs.filter(function(r){return r.m!=='GET';}).map(function(r){return r.m+' '+r.u;})));
    ok(label+': window.confirm never called', H.confirms===0, 'confirms='+H.confirms);}
  if(H.scen==='tabs'){
    step(function(){});
    step(function(){
      var nav=document.querySelector('nav.cost-tabs'),items=nav?nav.children:[];
      ok('tabs: the bar is a nav.mode-toggle.cost-tabs labelled Recipe Costing', !!nav&&nav.classList.contains('mode-toggle')&&nav.getAttribute('aria-label')==='Recipe Costing');
      ok('tabs: Ingredients then Recipes', items.length===2&&items[0].textContent==='Ingredients'&&items[1].textContent==='Recipes');
      ok('tabs: Ingredients is current, filled, and not a link', items[0].tagName==='SPAN'&&items[0].classList.contains('active')&&items[0].getAttribute('aria-current')==='page');
      ok('tabs: Recipes links to the Recipes page', items[1].tagName==='A'&&items[1].getAttribute('href')==='tempest_recipe_costing.html');
      ok('tabs: both at least 44px tall', items.length===2&&items[0].getBoundingClientRect().height>=44&&items[1].getBoundingClientRect().height>=44, items.length?items[0].getBoundingClientRect().height+'/'+items[1].getBoundingClientRect().height:'');
      ok('tabs: the bar is visible on screen', visible(nav));
      ok('tabs: the bar is hidden in print', !!nav&&printHidden(nav));
      ok('tabs: the bar sits right under the header row', !!nav&&nav.previousElementSibling&&nav.previousElementSibling.classList.contains('header-row'));
      ok('PIN once: the gate writes the flag the Recipes page reads', sessionStorage.getItem('boxkitchen_mgr')==='1');
      boot();
      ok('PIN once: with the flag (as the Recipes page writes it) this page opens without the gate', $('gate').classList.contains('hide'));
      sessionStorage.removeItem('boxkitchen_mgr');boot();
      ok('PIN once: a locked page still shows its gate', !$('gate').classList.contains('hide'));
      sessionStorage.setItem('boxkitchen_mgr','1');$('gate').classList.add('hide');
      onlyGets('tabs');
    });
  }
  if(H.scen==='leave'){
    var snap=function(){return JSON.stringify([invMode,invRef,invDate,invFolded,runCounts]);},before;
    var askShown=function(){return $('leaveModal').classList.contains('show');};
    step(function(){});
    step(function(){
      goTo=function(u){WENT.push({u:u,askOpen:askShown()});};
      ok('leave: starts in Setting up', invMode==='manual');
      $('tabRecipes').click();
      ok('leave: in Setting up the tab just goes, no ask', NAV.length===1&&NAV[0].let&&NAV[0].href==='tempest_recipe_costing.html'&&!askShown(), JSON.stringify(NAV));
      // Stephen's phone-check taps: open an item, Working an invoice, type TEST, Cancel
      openEdit(502);
    });
    step(function(){ $('invInvoiceBtn').click(); set('invRef','TEST'); });
    step(function(){ closeEdit(); });
    step(function(){
      ok('leave: (an invoice is set)', invMode==='invoice'&&invRef==='TEST', invMode+' '+invRef);
      before=snap();
      $('tabRecipes').click();
      ok('leave: in invoice mode the tab does not go', NAV.length===2&&!NAV[1].let&&WENT.length===0, JSON.stringify(NAV));
      ok('leave: the ask shows', askShown()&&visible($('leaveModal')));
      var m=$('leaveModal').querySelector('.modal');
      ok('leave: a dialog, modal, labelled by its title', m.getAttribute('role')==='dialog'&&m.getAttribute('aria-modal')==='true'&&$(m.getAttribute('aria-labelledby')).textContent==='Go to Recipes?');
      var want="You're working invoice TEST ("+shortDate(invDate)+"). Going to Recipes clears it here; set it again when you come back.";
      ok('leave: the words, with the number and date', $('leaveBody').textContent===want, $('leaveBody').textContent);
      var bs=$('leaveModal').querySelectorAll('.modal-btns button');
      ok('leave: Stay first (cancel), Go to Recipes second (save, not danger)', bs.length===2&&bs[0].id==='leaveStay'&&bs[0].classList.contains('cancel')&&bs[1].textContent==='Go to Recipes'&&bs[1].classList.contains('save')&&!bs[1].classList.contains('danger'));
      ok('leave: Stay takes focus', document.activeElement===$('leaveStay'));
      ok('leave: the ask is hidden in print', printHidden($('leaveModal')));
      $('leaveStay').click();
      ok('leave: Stay closes the ask', !askShown());
      ok('leave: Stay changes nothing (mode, number, date, fold, run count)', snap()===before, snap()+' vs '+before);
      ok('leave: focus back on the Recipes tab', document.activeElement===$('tabRecipes'));
      $('tabRecipes').click();
      $('leaveModal').dispatchEvent(new MouseEvent('click',{bubbles:true}));
      ok('leave: a backdrop tap is Stay', !askShown()&&snap()===before&&WENT.length===0&&document.activeElement===$('tabRecipes'));
      $('tabRecipes').click();
      $('leaveGo').click();
      ok('leave: Go to Recipes goes to the Recipes page', WENT.length===1&&WENT[0].u==='tempest_recipe_costing.html', JSON.stringify(WENT));
      ok('leave: the ask is closed BEFORE it leaves', WENT.length===1&&WENT[0].askOpen===false);
      // no number yet
      openEdit(502);
    });
    step(function(){ set('invRef',''); });
    step(function(){
      closeEdit();
      $('tabRecipes').click();
      ok('leave: the no-number words', $('leaveBody').textContent==="You're working an invoice with no number yet ("+shortDate(invDate)+"). Going to Recipes clears it here; set it again when you come back.", $('leaveBody').textContent);
      $('leaveStay').click();
      var nh=NAV.length;$('homeLink').click();
      ok('leave: ← Home never asks (invoice set, nothing saving): it just goes', NAV.length===nh+1&&NAV[nh].let&&!$('leaveModal').classList.contains('show'));
      onlyGets('leave');
    });
  }

  if(H.scen==='hold'){
    var hsnap=function(){return JSON.stringify([invMode,invRef,invDate,invFolded,runCounts]);},hb,hn;
    var hShown=function(){return $('leaveModal').classList.contains('show');};
    var HOLD='A price is still saving. Leaving now can lose its price history. Wait until it says saved, then tap ';
    var settle=function(){step(function(){});step(function(){});step(function(){});step(function(){});};
    step(function(){});
    step(function(){ goTo=function(u){WENT.push({u:u});}; openEdit(502); });
    step(function(){ set('fPrice','21'); H.nextWrite.push('hang'); H.nextHistWrite.push('hang'); $('saveBtn').click(); });
    settle();
    step(function(){
      closeEdit();
      ok('hold: (a price save is still out after Cancel)', Object.keys(savingKey).length>0, JSON.stringify(savingKey));
      hb=hsnap(); hn=H.reqs.length; var nav0=NAV.length;
      $('tabRecipes').click();
      ok('hold: Recipes does not leave', WENT.length===0&&NAV.length===nav0+1&&!NAV[nav0].let);
      ok('hold: Recipes shows the hold', hShown()&&$('leaveTitle').textContent==='Still saving'&&$('leaveBody').textContent===HOLD+'Recipes again.', $('leaveBody').textContent);
      ok('hold: only OK, no Go to Recipes', $('leaveStay').textContent==='OK'&&!visible($('leaveGo')));
      ok('hold: OK takes focus', document.activeElement===$('leaveStay'));
      $('leaveStay').click();
      ok('hold: OK closes it and changes nothing', !hShown()&&hsnap()===hb);
      ok('hold: focus back on the Recipes tab', document.activeElement===$('tabRecipes'));
      $('homeLink').click();
      ok('hold: ← Home does not leave', NAV.length===nav0+2&&!NAV[nav0+1].let);
      ok('hold: ← Home shows the hold, ending then tap ← Home again', hShown()&&$('leaveBody').textContent===HOLD+'← Home again.', $('leaveBody').textContent);
      $('leaveStay').click();
      ok('hold: OK from ← Home changes nothing, focus back on ← Home', !hShown()&&hsnap()===hb&&document.activeElement===$('homeLink'));
      ok('hold: the hold sends no request', H.reqs.length===hn, (H.reqs.length-hn)+' new');
      H.timeoutAll();
    });
    settle();
    step(function(){
      ok('hold: (the price has answered, its history row is still out)', Object.keys(savingKey).length===0&&Object.keys(histOut).length>0, JSON.stringify([savingKey,histOut]));
      var nav0=NAV.length;$('tabRecipes').click();
      ok('hold: a history row still out still holds', hShown()&&$('leaveTitle').textContent==='Still saving'&&!NAV[nav0].let&&WENT.length===0);
      $('leaveStay').click();
      H.timeoutAll();
    });
    settle();
    step(function(){
      ok('hold: (everything has settled)', Object.keys(savingKey).length===0&&Object.keys(histOut).length===0, JSON.stringify([savingKey,histOut]));
      var nav0=NAV.length;$('tabRecipes').click();
      ok('hold: settled, Setting up - Recipes just goes', NAV.length===nav0+1&&NAV[nav0].let&&!hShown());
      $('homeLink').click();
      ok('hold: settled - ← Home goes, no ask', NAV.length===nav0+2&&NAV[nav0+1].let&&!hShown());
      openEdit(502);
    });
    step(function(){ $('invInvoiceBtn').click(); set('invRef','INV1'); });
    step(function(){ set('fPrice','22'); H.nextWrite.push('hang'); $('saveBtn').click(); });
    settle();
    step(function(){
      closeEdit();
      $('tabRecipes').click();
      ok('hold: invoice mode with a save out - the hold comes first, not the invoice ask', hShown()&&$('leaveTitle').textContent==='Still saving'&&!visible($('leaveGo')));
      $('leaveStay').click();
      H.timeoutAll();
    });
    settle();
    step(function(){
      ok('hold: (settled again)', !stillSaving(), JSON.stringify([savingKey,histOut]));
      $('tabRecipes').click();
      ok('hold: settled in invoice mode - ruling 4\'s ask, with Go to Recipes', hShown()&&$('leaveTitle').textContent==='Go to Recipes?'&&$('leaveStay').textContent==='Stay'&&visible($('leaveGo')));
      $('leaveStay').click();
      var nav0=NAV.length;$('homeLink').click();
      ok('hold: settled in invoice mode - ← Home goes with no invoice ask', NAV[nav0].let&&!hShown());
      ok('hold: window.confirm never called', H.confirms===0, 'confirms='+H.confirms);
      ok('hold: no write but the two price saves and their history rows', H.reqs.filter(function(r){return r.m!=='GET';}).every(function(r){return /ingredient_costs|ingredient_price_history/.test(r.u);}));
    });
  }

  if(H.scen==='slow'){
    /* slice 1: the picker is opened while the order-guide GET is still in flight. */
    step(function(){ openAdd(); });
    step(function(){
      var t=$('pickList').textContent;
      ok('slow: says loading', /Loading/i.test(t), t);
      ok('slow: does not claim an empty guide', t.indexOf('No order-guide items match')<0, t);
      ok('slow: no Custom row while loading', !$('pickList').querySelector('.pick-custom'));
      ok('slow: nothing tappable while loading', pickRows().length===0);
    });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      ok('slow: open picker fills in when data lands', !!rowFor('Asia Intl','Slab bacon'));
      ok('slow: Custom appears once loaded', !!$('pickList').querySelector('.pick-custom'));
      ok('slow: Custom is last', pickRows()[pickRows().length-1].className.indexOf('pick-custom')>-1);
    });
  }

  if(H.scen==='fail'){
    step(function(){ openAdd(); });
    step(function(){
      var t=$('pickList').textContent;
      ok('fail: shows an error', /didn|error|load/i.test(t)&&$('pickList').querySelector('.pick-error'), t);
      ok('fail: does not say "no match"', t.indexOf('No order-guide items match')<0, t);
      ok('fail: offers Retry', !!$('pickList').querySelector('.pick-retry'));
    });
    step(function(){ H.reqs.length=0; $('pickList').querySelector('.pick-retry').click(); });
    step(function(){
      ok('fail: Retry re-runs init()', H.reqs.some(function(r){return r.u.indexOf('/order_items')>-1;}));
    });
  }

  if(H.scen==='empty'){
    step(function(){ openAdd(); });
    step(function(){
      var t=$('pickList').textContent;
      ok('empty: says the guide is empty', /guide is empty/i.test(t), t);
      ok('empty: not the filter message', t.indexOf('No order-guide items match')<0, t);
      ok('empty: Custom still offered', !!$('pickList').querySelector('.pick-custom'));
    });
  }

  if(H.scen==='ledgerslow'){
    /* M1: the guide lands in the first request, the ledger in the second.
       In the gap costRowFor() finds nothing, so a priced item is offered as
       new - and saving it POSTs a duplicate the unique index rejects, which
       reads to the user as "Add failed - try again", forever. */
    step(function(){ openAdd(); });
    step(function(){
      var t=$('pickList').textContent;
      ok('M1: says loading until the ledger lands', /Loading/i.test(t), t);
      ok('M1: nothing tappable before the ledger lands', pickRows().length===0);
      ok('M1: no Custom row before the ledger lands', !$('pickList').querySelector('.pick-custom'));
      ok('M1: does not claim an empty guide', t.indexOf('No order-guide items match')<0, t);
    });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      ok('M1: the picker fills in when the ledger lands', !!rowFor('Asia Intl','Slab bacon'));
      ok('M1: the ledger is applied, not ignored',
         !!rowFor('Birite','Distilled white vinegar').querySelector('.pick-badge'));
      ok('M1: Custom appears once both have landed', !!$('pickList').querySelector('.pick-custom'));
    });
  }

  if(H.scen==='ledgerfail'){
    /* M1: a ledger failure gets the same error-with-Retry the guide failure
       already has - never a picker that looks usable. */
    step(function(){ openAdd(); });
    step(function(){
      var t=$('pickList').textContent;
      ok('M1: a failed ledger shows an error', !!$('pickList').querySelector('.pick-error'), t);
      ok('M1: a failed ledger offers Retry', !!$('pickList').querySelector('.pick-retry'));
      ok('M1: a failed ledger is not tappable', pickRows().length===0);
      ok('M1: a failed ledger does not say "no match"',
         t.indexOf('No order-guide items match')<0, t);
    });
    step(function(){ H.reqs.length=0; $('pickList').querySelector('.pick-retry').click(); });
    step(function(){
      ok('M1: Retry re-runs init()', H.reqs.some(function(r){return r.u.indexOf('/order_items')>-1;}));
    });
  }

  if(H.scen==='inflight'){
    /* B2: every write here is held open until releaseDeferred(). The callback
       must use the id captured when the request was sent, never the shared
       editId, which by then belongs to whatever the user did next. */

    /* both fixture GETs have to have landed before an id means anything -
       each takes a tick, and so does each step. */
    step(function(){});
    step(function(){ ok('inflight: fixtures loaded', items.length===4, 'items='+items.length); });

    /* (a) save, then Cancel before the response */
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','999'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){ closeEdit(); });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      var hp=hist();
      ok('B2: cancel-before-response still logs a price', hp.length===1, 'saw '+hp.length);
      ok('B2: cancelled save logs against 502, not null',
         hp[0]&&hp[0].body.ingredient_cost_id===502,
         hp[0]&&JSON.stringify(hp[0].body.ingredient_cost_id));
      var it=findItem(502);
      ok('B2: the cancelled save still updates its own row', it&&Number(it.pack_price)===999,
         it&&String(it.pack_price));
    });

    /* (b) save, then open ANOTHER item before the response */
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','777'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){ openEdit(501); });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      var hp=hist();
      ok('B2: item A price does not land on item B',
         hp[0]&&hp[0].body.ingredient_cost_id===502,
         hp[0]&&JSON.stringify(hp[0].body.ingredient_cost_id));
      ok('B2: item A row is the one updated', findItem(502)&&Number(findItem(502).pack_price)===777,
         String(findItem(502)&&findItem(502).pack_price));
      ok('B2: item B row is untouched', findItem(501)&&findItem(501).pack_price==null,
         JSON.stringify(findItem(501)&&findItem(501).pack_price));
      /* B-new: A's response must not close B, which is what is on screen */
      ok('B-new: A\'s response leaves B open', shown()&&editId===501, 'shown='+shown()+' editId='+editId);
      ok('B-new: B\'s name is still in the field', $('fName').value==='Distilled white vinegar', $('fName').value);
      ok('B-new: the toast names A, not "Saved"', toast()==='✓ Sea salt saved', toast());
    });

    /* (c) the ADD branch, same sequence */
    step(function(){ H.reqs.length=0; closeEdit(); openAdd(); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ set('fQty','40'); set('fUnit','lb'); set('fPrice','120'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){ closeEdit(); });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      var p=posts(), hp=hist();
      ok('B2: the add wrote once', p.length===1, 'saw '+p.length);
      ok('B2: the add logs a price', hp.length===1, 'saw '+hp.length);
      ok('B2: the add logs against the new row, not null',
         hp[0]&&typeof hp[0].body.ingredient_cost_id==='number',
         hp[0]&&JSON.stringify(hp[0].body.ingredient_cost_id));
      ok('B-new: a cancelled add\'s toast names it', toast()==='✓ Slab bacon (Asia Intl) added', toast());
    });

    /* B-new (d): the mispick corrected mid-save. Save Birite Slab bacon, then
       move to Distilled white vinegar and type its numbers. The first response
       must not close the second item, clear what was typed, or claim success
       for what is on screen. Slice 4 locks Change while a save is out (m19),
       so the way on is Cancel and + Add - Cancel stays live (Stephen,
       2026-09-29). This block used to go through Change. */
    step(function(){ H.reqs.length=0; closeEdit(); openAdd(); });
    step(function(){ rowFor('Birite','Slab bacon').click(); });
    step(function(){ set('fQty','12'); set('fUnit','lb'); set('fPrice','88.50'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('B-new: Save says it is saving', $('saveBtn').textContent==='Saving…'&&$('saveBtn').disabled,
         $('saveBtn').textContent+' disabled='+$('saveBtn').disabled);
    });
    step(function(){
      ok('s4: Change is locked while the save is out', $('pickChange').disabled===true);
      $('pickChange').click();
    });
    step(function(){
      ok('s4: and pressing it anyway changes nothing', pickId===88&&visible($('pickChosen')),
         'pickId='+pickId);
      ok('s4: Cancel stays live mid-save', !$('editModal').querySelector('.modal-btn.cancel').disabled);
      $('editModal').querySelector('.modal-btn.cancel').click();
    });
    step(function(){
      ok('s4: and closes the modal', !shown());
      openAdd();
    });
    step(function(){
      ok('B-new: after Cancel and + Add, Save is live again', $('saveBtn').disabled===false&&$('saveBtn').textContent==='Save',
         $('saveBtn').textContent+' disabled='+$('saveBtn').disabled);
    });
    step(function(){ rowFor('Birite','Distilled white vinegar').click(); });
    step(function(){
      ok('B-new: picked the second item', editId===501, String(editId));
      set('fQty','4'); set('fUnit','gal'); set('fPrice','19.96');
    });
    step(function(){ H.releaseOne(); });
    step(function(){
      ok('B-new: the first response does not close the second item', shown(), 'modal closed');
      ok('B-new: still showing the second item', editId===501&&$('pickChosenN').textContent==='Distilled white vinegar',
         'editId='+editId+' chosen='+$('pickChosenN').textContent);
      ok('B-new: the second item\'s qty survives', $('fQty').value==='4', $('fQty').value);
      ok('B-new: the second item\'s unit survives', $('fUnit').value==='gal', $('fUnit').value);
      ok('B-new: the second item\'s price survives', $('fPrice').value==='19.96', $('fPrice').value);
      ok('B-new: the toast names the first item', toast()==='✓ Slab bacon (Birite) added', toast());
      ok('B-new: the first item is in the ledger', !!costRowFor(88));
      ok('B-new: Save is live for the second item', $('saveBtn').disabled===false);
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      var p=H.reqs.filter(function(r){return r.m==='PATCH';});
      ok('B-new: the second save wrote the second item', p.length===1&&/id=eq\.501/.test(p[0].u),
         p.map(function(x){return x.u;}).join(','));
      ok('B-new: the second item\'s own response closes it', !shown());
      ok('B-new: and names it', toast()==='✓ Distilled white vinegar (Birite) saved', toast());
    });

    /* B-new (e): a FAILED save, then Cancel, and a different item on screen
       when the failure lands. The toast names the item that failed; the item
       on screen is untouched. Between them: reopening the failing item and
       saving again must not send a second write while the first is out. */
    function patches(){return H.reqs.filter(function(r){return r.m==='PATCH';});}
    step(function(){ H.reqs.length=0; H.failWrites=true; openEdit(502); });
    step(function(){ set('fPrice','555'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ set('fPrice','556'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('B-new: no second write for an item still saving', patches().length===1, 'saw '+patches().length);
      /* slice 4: reopened while its write is out, the row's Save is locked and
         says so - it used to take the tap and answer with a toast */
      ok('s4: reopened mid-save, Save says it is saving', $('saveBtn').disabled&&$('saveBtn').textContent==='Saving…',
         $('saveBtn').textContent+' disabled='+$('saveBtn').disabled);
      ok('B-new: the typed value stays', $('fPrice').value==='556', $('fPrice').value);
    });
    step(function(){ closeEdit(); openEdit(costRowFor(169).id); });
    step(function(){ set('fPrice','130'); });
    step(function(){ H.releaseDeferred(); H.failWrites=false; });
    step(function(){
      ok('B-new: the failure names the item that failed', toast()==='⚠ Sea salt failed — try again', toast());
      ok('B-new: the failure does not close the other item', shown()&&editId===costRowFor(169).id,
         'shown='+shown()+' editId='+editId);
      ok('B-new: the other item\'s typed value survives', $('fPrice').value==='130', $('fPrice').value);
      ok('B-new: the failed row is not changed locally', Number(findItem(502).pack_price)===777,
         String(findItem(502).pack_price));
    });
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ set('fPrice','556'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      ok('B-new: the retry goes through', !shown()&&Number(findItem(502).pack_price)===556,
         String(findItem(502).pack_price));
    });
  }

  if(H.scen==='retry'){
    /* M-a. The first load's guide fails and its ledger is held. Retry starts
       a second load, which succeeds; an item is saved; THEN the first load's
       ledger lands. It predates the save. If it is applied, the saved row
       vanishes, the count reads zero, and re-adding hits the unique index. */
    step(function(){ openAdd(); });
    step(function(){ ok('M-a: first load shows Retry', !!$('pickList').querySelector('.pick-retry')); });
    step(function(){ $('pickList').querySelector('.pick-retry').click(); });
    step(function(){});
    step(function(){ ok('M-a: Retry loads the picker', !!rowFor('Asia Intl','Slab bacon')); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ set('fQty','40'); set('fUnit','lb'); set('fPrice','120'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){ ok('M-a: the save landed', !!costRowFor(169)&&/^3 items/.test(count()), count()); });
    step(function(){ H.releaseDeferred(); });
    step(function(){
      ok('M-a: a superseded ledger does not wipe the saved row', !!costRowFor(169), 'items='+items.length);
      ok('M-a: the count is not reset', count()==='3 items · 2 priced', count());
      ok('M-a: the stale ledger raised no error', ledgerLoaded&&!ledgerError);
    });
    step(function(){ openAdd(); });
    step(function(){ ok('M-a: the saved item stays out of the picker', !rowFor('Asia Intl','Slab bacon')); closeEdit(); });

    /* the guide's error path: a superseded guide failure lands late */
    step(function(){ H.nextGuide.push('defer-err'); init(); init(); });
    step(function(){});
    step(function(){ H.releaseDeferred(); });
    step(function(){ openAdd(); });
    step(function(){
      ok('M-a: a superseded guide failure is ignored', !guideError&&!$('pickList').querySelector('.pick-error'));
      ok('M-a: the picker still works after it', !!rowFor('Birite','Slab bacon'));
      closeEdit();
    });

    /* the guide's success path: a superseded EMPTY guide lands late */
    step(function(){ H.nextGuide.push('defer-empty'); init(); init(); });
    step(function(){});
    step(function(){ H.releaseDeferred(); });
    step(function(){
      ok('M-a: a superseded guide does not replace the guide', orderItems.length===ORDER_ITEM_COUNT, 'orderItems='+orderItems.length);
    });

    /* the ledger's error path */
    step(function(){ H.nextLedger.push('defer-err'); init(); });
    step(function(){ init(); });
    step(function(){});
    step(function(){ H.releaseDeferred(); });
    step(function(){
      ok('M-a: a superseded ledger failure is ignored', ledgerLoaded&&!ledgerError);
      ok('M-a: the ledger survives it', !!costRowFor(169)&&count()==='3 items · 2 priced', count());
    });
  }

  /* ---------------------------------------------------------- SLICE 2 --
     "Mistakes can be undone". Four guards, one per promise. */

  if(H.scen==='relink'){
    /* (1) RE-LINK ON EDIT. openEdit() hid pickWrap, so a row bound to the
       wrong guide item could never be corrected - only retired, which (2)
       then blocked that guide item forever. */
    step(function(){});
    step(function(){ ok('relink: fixtures loaded', items.length===4, 'items='+items.length); });

    step(function(){ openEdit(502); });
    step(function(){
      ok('S2-1: edit shows the picker at all', visible($('pickWrap')),
         'display='+$('pickWrap').style.display);
      ok('S2-1: edit shows what the row is linked to', visible($('pickChosen')));
      ok('S2-1: an off-guide row says so', $('pickChosenV').textContent==='Off-guide items',
         $('pickChosenV').textContent);
      ok('S2-1: the chosen line names the row', $('pickChosenN').textContent==='Sea salt',
         $('pickChosenN').textContent);
      ok('S2-1: Change is reachable on an edit', visible($('pickChange')));
    });
    step(function(){ $('pickChange').click(); });
    step(function(){
      ok('S2-1: Change opens the chooser', visible($('pickChoose')));
      /* a guide item already held by an ACTIVE row is not a legal re-link
         target - the partial unique index would reject it */
      ok('S2-1: a guide item held by an active row is not offered',
         !rowFor('Birite','Distilled white vinegar'));
      ok('S2-1: a free guide item is offered', !!rowFor('Birite','Slab bacon'));
    });
    step(function(){
      /* the numbers must survive: the price is RIGHT, the link is WRONG -
         that is the whole repair */
      ok('S2-1: Change on an edit keeps the qty', $('fQty').value==='2', $('fQty').value);
      ok('S2-1: Change on an edit keeps the unit', $('fUnit').value==='lb', $('fUnit').value);
      ok('S2-1: Change on an edit keeps the price', $('fPrice').value==='10', $('fPrice').value);
      $('pickFilter').focus();   // m74: as after typing in the filter
      rowFor('Birite','Slab bacon').click();
    });
    step(function(){
      ok('m74: a re-link pick lands focus on the item\'s Change too',
         document.activeElement===$('pickChange'),
         document.activeElement&&(document.activeElement.id||document.activeElement.tagName));
      ok('S2-1: re-linking takes the tapped id', pickId===88, String(pickId));
      ok('S2-1: re-linking renames to the new item', $('fName').value==='Slab bacon',
         $('fName').value);
      ok('S2-1: re-linking shows the new vendor', $('pickChosenV').textContent==='Birite',
         $('pickChosenV').textContent);
      ok('S2-1: re-linking still keeps the numbers',
         $('fQty').value==='2'&&$('fUnit').value==='lb'&&$('fPrice').value==='10',
         $('fQty').value+'/'+$('fUnit').value+'/'+$('fPrice').value);
      H.reqs.length=0;
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      var pt=H.reqs.filter(function(r){return r.m==='PATCH';});
      ok('S2-1: the re-link is written', pt.length===1, 'saw '+pt.length);
      ok('S2-1: it PATCHes the row being edited', pt[0]&&/id=eq\.502/.test(pt[0].u), pt[0]&&pt[0].u);
      ok('S2-1: it writes the new order_item_id', pt[0]&&pt[0].body.order_item_id===88,
         pt[0]&&JSON.stringify(pt[0].body.order_item_id));
      ok('S2-1: it writes the new name', pt[0]&&pt[0].body.name==='Slab bacon',
         pt[0]&&JSON.stringify(pt[0].body.name));
      ok('S2-1: it keeps the price it was repairing', pt[0]&&Number(pt[0].body.pack_price)===10,
         pt[0]&&JSON.stringify(pt[0].body.pack_price));
    });

    /* re-link the other way: a linked row can be sent off-guide */
    step(function(){ H.reqs.length=0; openEdit(501); });
    step(function(){
      ok('S2-1: a linked row shows its vendor', $('pickChosenV').textContent==='Birite',
         $('pickChosenV').textContent);
      $('pickChange').click();
    });
    step(function(){ $('pickList').querySelector('.pick-custom').click(); });
    step(function(){
      ok('S2-1: Custom unlinks the row', pickId==='custom', String(pickId));
      ok('S2-1: unlinking re-enables the name field', $('fName').disabled===false);
      set('fName','White vinegar (off guide)'); set('fQty','4'); set('fUnit','gal'); set('fPrice','20');
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      var pt=H.reqs.filter(function(r){return r.m==='PATCH';});
      ok('S2-1: unlinking writes a null order_item_id', pt[0]&&pt[0].body.order_item_id===null,
         pt[0]&&JSON.stringify(pt[0].body.order_item_id));
      ok('S2-1: unlinking keeps the typed name',
         pt[0]&&pt[0].body.name==='White vinegar (off guide)', pt[0]&&JSON.stringify(pt[0].body.name));
    });

    /* a pending re-link is unsaved work: the backdrop must ask */
    step(function(){ H.confirms=0; openEdit(502); });
    step(function(){ $('pickChange').click(); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ $('editModal').click(); });
    step(function(){
      ok('S2-1: discarding a pending re-link asks first', H.confirms===1, 'confirms='+H.confirms);
    });

    /* m31: Save while the chooser is open. pickId==null meaning "link
       unchanged" is right, but the screen is asking for a pick, so it must
       not be done in silence. No link is ever guessed. */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; H.confirmReturn=false;
                     openEdit(502); });
    step(function(){ $('pickChange').click(); });
    step(function(){
      ok('m31: the chooser really is what is on screen', visible($('pickChoose')));
      ok('m31: and it is asking for a pick', /Tap the item this row should be linked to/
         .test($('pickHint').textContent), $('pickHint').textContent);
      $('saveBtn').click();
    });
    step(function(){
      ok('m31: saving on the chooser does not keep the link silently',
         H.confirms===1, 'confirms='+H.confirms);
      ok('m31: it says plainly that the link is unchanged',
         /link/i.test(H.confirmMsgs[0]||'')&&/unchanged/i.test(H.confirmMsgs[0]||''),
         H.confirmMsgs[0]);
      ok('m31: it names the link being kept', (H.confirmMsgs[0]||'').indexOf('Slab bacon')>-1,
         H.confirmMsgs[0]);
      ok('m31: answering No writes nothing',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===0);
      ok('m31: answering No leaves the chooser up', visible($('pickChoose')));
    });
    step(function(){ H.confirms=0; H.confirmReturn=true; $('saveBtn').click(); });
    step(function(){
      var pt=H.reqs.filter(function(r){return r.m==='PATCH';});
      ok('m31: answering Yes saves with the original link', pt.length===1, 'saw '+pt.length);
      ok('m31: and the link really is the original one',
         pt[0]&&pt[0].body.order_item_id===88, pt[0]&&JSON.stringify(pt[0].body.order_item_id));
    });
    /* an off-guide row is linked to nothing, so the question must not name a
       link that does not exist */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; H.confirmReturn=false;
                     openEdit(501); });
    step(function(){
      ok('m31: the off-guide row really is off-guide', findItem(501).order_item_id==null,
         String(findItem(501).order_item_id));
      $('pickChange').click();
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('m31: an off-guide row is asked about too', H.confirms===1, 'confirms='+H.confirms);
      ok('m31: and it is not described as linked to anything',
         /off the order guide/.test(H.confirmMsgs[0]||'')&&
         !/stays linked to/.test(H.confirmMsgs[0]||''), H.confirmMsgs[0]);
    });

    /* and a resolved chooser saves without asking anything */
    step(function(){ H.reqs.length=0; H.confirms=0; openEdit(502); });
    step(function(){ $('pickChange').click(); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('m31: a resolved chooser asks nothing', H.confirms===0, 'confirms='+H.confirms);
      ok('m31: a resolved chooser writes the new link',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1);
    });

    /* m42 THE QUESTION MUST NOT BE CONFIDENTLY WRONG ABOUT WHAT IT KEEPS.
       m38 fixed the order_item_id == null half. The other half is a row
       LINKED to a guide item orderById cannot resolve - the guide item was
       deactivated while the ledger row still points at it, which init()'s
       active=eq.true guarantees, or guideError is set, which hits every
       linked row at once. There `label` falls back to the typed name and the
       question read "stays linked to Old ketchup" while the chosen line on
       the same screen read "Off-guide items". Injected here the way the live
       table produces it: a ledger row whose guide id is not in the guide. */
    step(function(){
      items.push({id:505,location:'Tempest',order_item_id:999,name:'Old ketchup',
                  invoice_alias:null,pack_qty:1,pack_unit:'gal',pack_price:8,active:true});
      render();
      ok('m42: the injected row really is linked but unresolvable',
         findItem(505).order_item_id===999&&!orderById[999], 'orderById[999]='+orderById[999]);
      H.reqs.length=0; H.confirms=0; H.confirmMsgs.length=0; H.confirmReturn=false;
      openEdit(505);
    });
    step(function(){ $('pickChange').click(); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      var msg=H.confirmMsgs.join(' | ');
      ok('m42: it still asks before keeping an unresolved link', H.confirms===1,
         'confirms='+H.confirms);
      ok('m42: it does not claim a link to the typed name',
         msg.indexOf('linked to Old ketchup')<0, msg);
      ok('m42: nor does it claim the row is off the order guide',
         msg.indexOf('off the order guide')<0, msg);
      ok('m42: it says the link cannot be shown', /cannot show/i.test(msg), msg);
      ok('m42: answering No writes nothing', H.reqs.length===0,
         JSON.stringify(H.reqs.map(function(r){return r.m;})));
      /* the measured contradiction: the chosen line says the row is off-guide
         while the question said it stays linked to a named item */
      ok('m42: it does not contradict the chosen line',
         $('pickChosenV').textContent==='Off-guide items'&&
         !/stays linked to/.test(msg),
         'chosenV='+$('pickChosenV').textContent+' msg='+msg);
      H.confirmReturn=true;
    });
  }

  if(H.scen==='retired'){
    /* (2) RETIRED ROWS STOP BLOCKING THE PICKER. Retiring a mis-linked row
       is the documented repair; costedOrderIds() counted retired rows, so
       the repair removed that guide item from + Add forever. */
    step(function(){});
    step(function(){ ok('retired: fixtures loaded', items.length===4, 'items='+items.length); });
    step(function(){ openAdd(); });
    step(function(){
      ok('S2-2: a guide item held only by a RETIRED priced row is offered again',
         !!rowFor('Birite','Butter'));
      ok('S2-2: a guide item held only by a RETIRED unpriced row is offered again',
         !!rowFor('Birite','Cornstarch'));
      /* m10: it must be offered as FRESH, not as an existing row to edit */
      ok('S2-2: the retired unpriced row is not labelled "needs price"',
         !rowFor('Birite','Cornstarch').querySelector('.pick-badge'));
      ok('S2-2: the retired priced row is not labelled "needs price"',
         !rowFor('Birite','Butter').querySelector('.pick-badge'));
      /* the ACTIVE unpriced row still is - slice 1's promise is untouched */
      ok('S2-2: an active unpriced row is still marked',
         !!rowFor('Birite','Distilled white vinegar').querySelector('.pick-badge'));
      H.reqs.length=0;
      rowFor('Birite','Cornstarch').click();
    });
    step(function(){
      ok('S2-2: tapping it starts a new row, not the retired one', pickId===44, String(pickId));
      ok('S2-2: tapping it does not open the retired row', editId===null, String(editId));
      set('fQty','1'); set('fUnit','lb'); set('fPrice','3.50');
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('S2-2: the add is not refused as already costed', posts().length===1, 'saw '+posts().length);
      ok('S2-2: it adds against the right guide item', posts()[0]&&posts()[0].body.order_item_id===44,
         posts()[0]&&String(posts()[0].body.order_item_id));
      ok('S2-2: no "already costed" toast', toast().indexOf('already costed')<0, toast());
    });
    /* and the retired PRICED one, which used to vanish from the list entirely */
    step(function(){ H.reqs.length=0; openAdd(); });
    step(function(){ rowFor('Birite','Butter').click(); });
    step(function(){ set('fQty','36'); set('fUnit','lb'); set('fPrice','110'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('S2-2: re-adding a retired-and-priced guide item works',
         posts().length===1&&posts()[0].body.order_item_id===77,
         'posts='+posts().length+' toast='+toast());
    });

    /* m41 RESTORE IS NOW A ROUTE TO TWO ACTIVE ROWS ON ONE GUIDE ITEM. The
       step above left an ACTIVE row on guide item 77; retired row 503 still
       points at 77. Restore had no confirm and no legality check, so the
       PATCH went out, the partial unique index rejected it, and the page said
       "update failed, try again" about a state that can never succeed. Before
       slice 2 this was unreachable, because retiring blocked the guide item
       from + Add at all. */
    step(function(){ H.reqs.length=0; H.confirms=0; openEdit(503); });
    step(function(){
      ok('m41: the retired row still points at the taken guide item',
         findItem(503).order_item_id===77, String(findItem(503).order_item_id));
      ok('m41: and that guide item is held by an ACTIVE row now',
         !!costRowFor(77)&&costRowFor(77).id!==503,
         costRowFor(77)&&String(costRowFor(77).id));
      $('retireBtn').click();
    });
    step(function(){});
    step(function(){
      ok('m41: an illegal restore sends nothing', H.reqs.length===0,
         JSON.stringify(H.reqs.map(function(r){return r.m+' '+r.u;})));
      ok('m41: the row stays retired', findItem(503).active===false,
         String(findItem(503).active));
      ok('m41: it says why rather than "try again"',
         /cannot restore/i.test(toast())&&toast().indexOf('try again')<0, toast());
      /* must name the row IN THE WAY, not merely contain its name - a success
         toast ("Butter restored") contains it too, which is m32's :717 defect */
      ok('m41: and it names the row in the way',
         /\u201cButter\u201d already costs/.test(toast()), toast());
      ok('m41: it reads as a refusal, not a success',
         $('toast').className.indexOf('err')>-1, $('toast').className);
    });
    /* a LEGAL restore is untouched: retire the active row, then restore 503 */
    step(function(){ H.confirmReturn=true; openEdit(costRowFor(77).id); });
    step(function(){ $('retireBtn').click(); });
    step(function(){});
    step(function(){ H.reqs.length=0; openEdit(503); });
    step(function(){ $('retireBtn').click(); });
    step(function(){});
    step(function(){
      ok('m41: a legal restore still goes through',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1&&findItem(503).active===true,
         'patches='+H.reqs.filter(function(r){return r.m==='PATCH';}).length+
         ' active='+findItem(503).active);
      ok('m41: and confirms itself', /restored/i.test(toast()), toast());
    });

  }

  if(H.scen==='histfail'){
    /* (3) logPrice GETS A CALLBACK. The ledger write is the source of truth
       and is never rolled back - but a price with no trail must not pass in
       silence. */
    step(function(){});
    step(function(){ H.failHistory=true; openEdit(502); });
    step(function(){ set('fPrice','14'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      var pt=H.reqs.filter(function(r){return r.m==='PATCH';});
      ok('S2-3: the ledger write still happens', pt.length===1, 'saw '+pt.length);
      ok('S2-3: the history write was attempted', hist().length===1, 'saw '+hist().length);
      ok('S2-3: the price is not rolled back', Number(findItem(502).pack_price)===14,
         String(findItem(502).pack_price));
    });
    step(function(){
      ok('S2-3: a failed history write is surfaced', /histor/i.test(toast()), toast());
      ok('S2-3: the failure names the item', toast().indexOf('Sea salt')>-1, toast());
      ok('S2-3: it reads as a warning, not a success',
         $('toast').className.indexOf('err')>-1, $('toast').className);
    });
    /* and when it succeeds, it says nothing extra */
    step(function(){ H.failHistory=false; H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','15'); });
    step(function(){ $('saveBtn').click(); });
    /* the history POST answers a tick after the save does - without this the
       "quiet" assertion passes before the toast it is looking for could have
       appeared, and a logPrice that always complains would sail through */
    step(function(){});
    step(function(){
      ok('S2-3: a successful history write stays quiet', /histor/i.test(toast())===false, toast());
      ok('S2-3: the save still confirms itself', /saved/i.test(toast()), toast());
      /* m32: both assertions above pass if logPrice never fires at all. This
         is the one that does not - and a logPrice that never fires is
         exactly what m24 was.
         TWO rows, not one: the $14 save above failed its history write, so
         this save pays that debt at $14 as well as recording its own $15.
         Before m40 it wrote one row, at $15, and dropped the $14 - which was
         really PATCHed into the ledger and really was in effect. */
      ok('S2-3: a successful history write actually happens', hist().length===2,
         'saw '+hist().length);
      ok('m40: and it pays the owed row as well as its own',
         hist().map(function(r){return Number(r.body.pack_price);}).sort().join(',')==='14,15',
         JSON.stringify(hist().map(function(r){return r.body.pack_price;})));
    });

    /* m24 THE RECOVERY, end to end. The doc claimed re-saving the same price
       wrote the missing row; it wrote nothing, because priceChanged compares
       the form against a stored row the PATCH had already overwritten. The
       only thing that worked was $11 -> $12 -> $11, which puts a price that
       was never in effect into the trail. */
    step(function(){ H.failHistory=true; H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','21'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m24: the failing save still writes the ledger',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1);
      ok('m24: the history row was attempted and failed', hist().length===1, 'saw '+hist().length);
      ok('m24: and the failure is surfaced', /histor/i.test(toast()), toast());
    });
    /* history healthy again; re-save the SAME price, changing nothing */
    step(function(){ H.failHistory=false; H.reqs.length=0; openEdit(502); });
    step(function(){
      ok('m24: the re-save really is of the same price', $('fPrice').value==='21',
         $('fPrice').value);
      $('saveBtn').click();
    });
    step(function(){});
    step(function(){
      ok('m24: re-saving an unchanged price writes the OWED history row',
         hist().length===1, 'saw '+hist().length);
      ok('m24: the owed row carries the price actually in effect',
         hist()[0]&&Number(hist()[0].body.pack_price)===21,
         hist()[0]&&JSON.stringify(hist()[0].body.pack_price));
      /* m46: this was hist().every(...) alone, and [].every() is true, so it
         passed vacuously under the very fault it sits beside — a logPrice
         that never fires. The length check is what makes it bite. */
      ok('m24: no fabricated price was needed to get there',
         hist().length>0&&hist().every(function(r){return Number(r.body.pack_price)===21;}),
         JSON.stringify(hist().map(function(r){return r.body.pack_price;})));
      ok('m24: the recovery is quiet once it works', /histor/i.test(toast())===false, toast());
    });
    /* the debt is now paid: an unchanged save must go back to writing nothing */
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m24: once paid, an unchanged save writes no history row',
         hist().length===0, 'saw '+hist().length);
      ok('m24: but it still saves the ledger row',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1);
    });

    /* m40 THE CORRECTION. The debt used to hold `true`, so it said a row was
       owed and never WHICH. Correcting a price you have just been told did
       not record - the obvious next action - wrote one row at the NEW price
       and cleared the debt, and the old price, which really was PATCHed into
       the ledger and really was in effect, lost its row with no notice.
       Row 502 currently holds 21 with no debt. */
    step(function(){ H.failHistory=true; H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','21.50'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m40: the failing save left a debt owed', hist().length===1&&/histor/i.test(toast()),
         'hist='+hist().length+' '+toast());
      ok('m40: and the failed price is live in the ledger',
         Number(findItem(502).pack_price)===21.5, String(findItem(502).pack_price));
    });
    /* now CORRECT it to a different price, history healthy */
    step(function(){ H.failHistory=false; H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','30'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){});
    step(function(){
      var prices=hist().map(function(r){return Number(r.body.pack_price);});
      /* BOTH rows: the price that was really in effect, and the one that is
         now. Neither is fabricated - each was PATCHed into the ledger. */
      ok('m40: correcting a price does not discard the failed one',
         prices.indexOf(21.5)>-1, JSON.stringify(prices));
      ok('m40: and the corrected price is recorded too',
         prices.indexOf(30)>-1, JSON.stringify(prices));
      ok('m40: exactly two rows, one per price that was in effect',
         hist().length===2, 'saw '+hist().length+' '+JSON.stringify(prices));
      ok('m40: no price that was never in effect', prices.every(function(v){
         return v===21.5||v===30;}), JSON.stringify(prices));
    });
    /* and the debt is genuinely gone, not merely quiet */
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m40: both debts are paid, so an unchanged save writes nothing',
         hist().length===0, 'saw '+hist().length);
    });

    /* m39 THE PAYMENT WINDOW. done() frees savingKey before calling logPrice
       and the debt clears only on the payment's RESPONSE, so every save made
       while a payment was in flight fired another payment - two identical
       rows, same price, same date, from the one action the m24 fix tells the
       user to take, on the network that caused the failure. */
    step(function(){ H.failHistory=true; H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','40'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m39: the debt is owed before the window opens', hist().length===1, 'saw '+hist().length);
      /* history healthy, but now HELD: the payment stays in flight */
      H.failHistory=false; H.deferHistory=true; H.reqs.length=0;
      openEdit(502);
    });
    step(function(){ $('saveBtn').click(); });          // pays the debt, held
    step(function(){});
    step(function(){
      ok('m39: the payment is in flight', hist().length===1, 'saw '+hist().length);
      ok('m39: and Save is live again, so a second save is reachable',
         $('saveBtn').disabled===false, 'disabled='+$('saveBtn').disabled);
      openEdit(502);
    });
    step(function(){ $('saveBtn').click(); });          // the second save
    step(function(){});
    step(function(){
      ok('m39: a save inside the payment window does not pay the debt twice',
         hist().length===1, 'saw '+hist().length);
      H.releaseDeferred();
    });
    step(function(){});
    step(function(){
      var prices=hist().map(function(r){return Number(r.body.pack_price);});
      ok('m39: one owed row, not two identical ones', hist().length===1,
         'saw '+hist().length+' '+JSON.stringify(prices));
      ok('m39: and it records the price that was owed', prices[0]===40,
         JSON.stringify(prices));
      H.deferHistory=false;
    });

    /* m43 THE TIGHTENED GUARD. m26 dropped the `packPrice != null` guard so a
       removal would record; that also made a pack edit on a NEVER-priced row
       write a null-price row, while the identical edit through + Add wrote
       nothing. Row 501 is linked and unpriced. */
    step(function(){ H.reqs.length=0; openEdit(501); });
    step(function(){ set('fQty','4'); set('fUnit','gal'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m43: a pack edit on a never-priced row writes the ledger row',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1);
      ok('m43: and writes NO null-price history row', hist().length===0,
         'saw '+hist().length+' '+JSON.stringify(hist().map(function(r){return r.body;})));
    });
    /* m26 is untouched by the tightening: removing a REAL price still records */
    step(function(){ H.reqs.length=0; H.confirmReturn=true; openEdit(502); });
    step(function(){ set('fPrice',''); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m43: removing a real price still records a null-price row',
         hist().length===1&&hist()[0].body.pack_price===null,
         'saw '+hist().length+' '+JSON.stringify(hist().map(function(r){return r.body.pack_price;})));
    });

    /* m45 A NULL-PRICE ROW MUST NOT END IN AN ARROW POINTING AT NOTHING.
       m34 fixed the price half ($0.00 -> "no price"); openHist() still emitted
       the pack parenthetical whenever pack_qty was truthy, and uc is '' when
       the price is null, so m26's own primary row read "no price (2 lb -> )". */
    step(function(){
      H.histRows=[{id:9,ingredient_cost_id:502,pack_price:null,pack_qty:2,
                   pack_unit:'lb',source:'manual',effective_date:'2026-09-23'},
                  {id:8,ingredient_cost_id:502,pack_price:10,pack_qty:2,
                   pack_unit:'lb',source:'manual',effective_date:'2026-09-20'}];
      openEdit(502);
    });
    step(function(){ openHist(); });
    step(function(){});
    step(function(){
      var rows=$('histBody').querySelectorAll('.hist-row');
      var t0=rows[0]?rows[0].textContent:'';
      ok('m45: the null-price row still reads "no price"', /no price/.test(t0), t0);
      ok('m45: and no arrow pointing at nothing', t0.indexOf('\u2192')<0, t0);
      ok('m45: but it keeps its pack size', /2 lb/.test(t0), t0);
      /* a priced row is unaffected - the arrow is still there when it means something */
      var t1=rows[1]?rows[1].textContent:'';
      ok('m45: a priced row still shows its unit cost', t1.indexOf('\u2192')>-1&&/\$5\.00/.test(t1), t1);
      H.histRows=[];
    });

    /* m43 / m37: the debt on a REMOVAL row. m37 declined the tightening
       because it "would make the m24 debt on a removal row unpayable
       forever"; round 8's doc asserts that is unsound. Assert it, do not
       argue it. Give 502 a real price first, then fail its removal. */
    step(function(){ H.failHistory=false; H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','12'); set('fQty','2'); set('fUnit','lb'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){ H.failHistory=true; H.reqs.length=0; H.confirmReturn=true; openEdit(502); });
    step(function(){ set('fPrice',''); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m43: a failed removal attempted a history row', hist().length===1, 'saw '+hist().length);
      ok('m43: and it failed, leaving a debt', /histor/i.test(toast()), toast());
      ok('m43: the ledger price really is gone', findItem(502).pack_price==null,
         String(findItem(502).pack_price));
    });
    /* history healthy; re-save the removal UNCHANGED. Under m37's claim this
       writes nothing forever, because priceChanged is now false on both sides. */
    step(function(){ H.failHistory=false; H.reqs.length=0; openEdit(502); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m43: the debt on a removal row IS payable', hist().length===1, 'saw '+hist().length);
      ok('m43: and it pays it as a null price', hist()[0]&&hist()[0].body.pack_price===null,
         hist()[0]&&JSON.stringify(hist()[0].body));
    });
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m43: and once a removal debt is paid it goes quiet', hist().length===0, 'saw '+hist().length);
    });

    /* m20: the slice-2 table said "a unit-only edit writes a history
       row". Row 501 has never had a price. Does it still? */
    step(function(){ H.reqs.length=0; openEdit(501); });
    step(function(){
      /* the unit must really CHANGE, or this asserts nothing - 501 was left
         on "gal" by the m43 block above and re-typing it is not an edit */
      ok('m20: (precondition) the never-priced row is not already on qt',
         $('fUnit').value!=='qt', $('fUnit').value);
      set('fUnit','qt');
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m20: a unit-only edit on a NEVER-PRICED row writes NO history row',
         hist().length===0, 'saw '+hist().length);
      ok('m20: (control) the ledger row still took the edit',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1&&
         findItem(501).pack_unit==='qt', String(findItem(501).pack_unit));
    });
    /* and on a priced row, which is what m20 was actually about */
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','10'); set('fQty','2'); set('fUnit','lb'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){ H.reqs.length=0; H.confirmReturn=true; openEdit(502); });
    step(function(){ set('fUnit','oz'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m20: a unit-only edit on a PRICED row still writes one',
         hist().length===1, 'saw '+hist().length);
    });

    /* m40 / sameVals: a debt owed with qty null, discharged by a save of qty 0 */
    step(function(){ H.failHistory=true; H.reqs.length=0; openEdit(501); });
    step(function(){ set('fQty',''); set('fUnit','gal'); set('fPrice','9'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('m40: a debt can be recorded with a null qty',
         hist().length===1&&hist()[0].body.pack_qty===null,
         hist()[0]&&JSON.stringify(hist()[0].body));
      H.failHistory=false; H.reqs.length=0; openEdit(501);
    });
    step(function(){ set('fQty','0'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      var qs=hist().map(function(r){return r.body.pack_qty;});
      ok('m40: a null-qty debt is NOT discharged by a qty-0 write',
         hist().length===2, 'rows='+hist().length+' qtys='+JSON.stringify(qs));
    });
  }

  if(H.scen==='magnitude'){
    /* (4) MAGNITUDE CHECK ON EDIT, and m20: priceChanged was blind to a
       unit-only edit - the single change that most reliably swings unit
       cost (lb -> oz is 16x) wrote no history row at all. */
    step(function(){});

    /* m20 first: a unit-only edit must write history */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; openEdit(502); });
    step(function(){ set('fUnit','oz'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('m20: a unit-only edit writes a history row', hist().length===1, 'saw '+hist().length);
      ok('m20: the history row carries the new unit',
         hist()[0]&&hist()[0].body.pack_unit==='oz', hist()[0]&&JSON.stringify(hist()[0].body.pack_unit));
      ok('S2-4: a unit-only edit asks before saving', H.confirms===1, 'confirms='+H.confirms);
      ok('S2-4: the question names both units',
         /lb/.test(H.confirmMsgs[0]||'')&&/oz/.test(H.confirmMsgs[0]||''), H.confirmMsgs[0]);
    });

    /* a 20x price jump must ask, and No must not write */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; H.confirmReturn=false;
                     openEdit(502); });
    step(function(){ set('fPrice','200'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('S2-4: a 20x unit cost asks first', H.confirms===1, 'confirms='+H.confirms);
      ok('S2-4: the question names the item', (H.confirmMsgs[0]||'').indexOf('Sea salt')>-1,
         H.confirmMsgs[0]);
      ok('S2-4: the question shows the old and new unit cost',
         /5\.00/.test(H.confirmMsgs[0]||'')&&/100\.00/.test(H.confirmMsgs[0]||''), H.confirmMsgs[0]);
      ok('S2-4: answering No writes nothing',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===0);
      ok('S2-4: answering No keeps the modal open', shown());
      ok('S2-4: answering No leaves Save usable', $('saveBtn').disabled===false);
    });
    /* 1/10th is the other side of the same gate */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; H.confirmReturn=true;
                     closeEdit(); openEdit(502); });
    step(function(){ set('fPrice','0.40'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('S2-4: a 1/10th unit cost asks too', H.confirms===1, 'confirms='+H.confirms);
      ok('S2-4: answering Yes does write',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1);
    });
    /* an ordinary price move must NOT ask - a gate that always fires is a
       gate nobody reads */
    step(function(){ H.reqs.length=0; H.confirms=0; openEdit(502); });
    step(function(){ set('fPrice','0.44'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('S2-4: an ordinary price change does not ask', H.confirms===0, 'confirms='+H.confirms);
      ok('S2-4: an ordinary price change still saves',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===1);
    });
    /* an ADD has nothing to compare against, so it must never ask */
    step(function(){ H.reqs.length=0; H.confirms=0; openAdd(); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ set('fQty','1'); set('fUnit','lb'); set('fPrice','9999'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('S2-4: an add never asks - there is no previous cost', H.confirms===0,
         'confirms='+H.confirms);
      ok('S2-4: the add is written', posts().length===1, 'saw '+posts().length);
    });

    /* m26: clearing the price is the largest possible change to it, and the
       one edit a ratio cannot see (newUC is null). Slice 2 is the slice that
       says when the gate fires, so it fires here too - and the removal is
       recorded, as a history row with a null price. */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; H.confirmReturn=false;
                     openEdit(502); });
    step(function(){ set('fPrice',''); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('m26: wiping a price asks first', H.confirms===1, 'confirms='+H.confirms);
      ok('m26: the question says the price is being removed',
         /remove/i.test(H.confirmMsgs[0]||''), H.confirmMsgs[0]);
      ok('m26: the question names the item', (H.confirmMsgs[0]||'').indexOf('Sea salt')>-1,
         H.confirmMsgs[0]);
      ok('m26: answering No writes nothing',
         H.reqs.filter(function(r){return r.m==='PATCH';}).length===0);
    });
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmReturn=true; $('saveBtn').click(); });
    step(function(){});
    step(function(){
      var pt=H.reqs.filter(function(r){return r.m==='PATCH';});
      ok('m26: answering Yes removes the price', pt.length===1&&pt[0].body.pack_price===null,
         pt[0]&&JSON.stringify(pt[0].body.pack_price));
      ok('m26: removing a price is recorded in the history', hist().length===1,
         'saw '+hist().length);
      ok('m26: the history row records it as no price',
         hist()[0]&&hist()[0].body.pack_price===null,
         hist()[0]&&JSON.stringify(hist()[0].body.pack_price));
    });
  }

  if(H.scen==='ok'){
    /* nothing is ever selected on your behalf */
    step(function(){ openAdd(); });
    step(function(){
      /* M-c: the suite once ran with no stylesheet at all. .pick-list's
         overflow-y:auto exists only in kitchen.css. */
      ok('css: kitchen.css is loaded', getComputedStyle($('pickList')).overflowY==='auto',
         'overflowY='+getComputedStyle($('pickList')).overflowY);
      var r=rowFor('Asia Intl','Slab bacon');
      ok('css: a pick row is really on screen', visible(r));
      ok('css: a pick row is a 44px tap target', r&&r.getBoundingClientRect().height>=44,
         r&&String(r.getBoundingClientRect().height));
      ok('css: the filter computes to 16px', getComputedStyle($('pickFilter')).fontSize==='16px',
         getComputedStyle($('pickFilter')).fontSize);
    });
    step(function(){
      /* Stephen, 2026-10-07: half-gallons are bought by the half-gallon */
      ok('ok: the unit list offers 1/2 gal', [].some.call($('unitList').options,function(o){return o.value==='1/2 gal';}));
      ok('ok: nothing picked on open', pickId===null);
      ok('ok: chooser shown, no chosen row', $('pickChosen').style.display==='none');
      ok('ok: unpriced linked row is reachable', !!rowFor('Birite','Distilled white vinegar'));
      ok('ok: unpriced linked row is marked',
         !!rowFor('Birite','Distilled white vinegar').querySelector('.pick-badge'));
      ok('ok: filter message only with a filter',
         $('pickList').textContent.indexOf('No order-guide items match')<0);
    });
    step(function(){ H.reqs.length=0; $('saveBtn').click(); });
    step(function(){
      ok('ok: saving with no pick writes nothing', posts().length===0);
      ok('ok: still no pick after a blocked save', pickId===null);
    });

    /* slice 1, rule 1: the app never chooses an item on your behalf - not on
       open, and not on any keystroke in the filter. Typing narrows the list;
       it never picks the survivor, even when only one survives. */
    step(function(){ set('pickFilter','asia'); });
    step(function(){
      ok('slice1: filtering to one row picks nothing', pickId===null);
      ok('slice1: filtering leaves the chooser up', $('pickChosen').style.display==='none');
      ok('slice1: the filter really did narrow', pickRows().length<4, 'rows='+pickRows().length);
      ok('slice1: filtering fills no field', $('fName').value===''&&$('fQty').value==='');
    });
    step(function(){ set('pickFilter','vinegar'); });
    step(function(){
      ok('slice1: re-filtering picks nothing', pickId===null);
      ok('slice1: re-filtering leaves the chooser up', $('pickChosen').style.display==='none');
    });
    step(function(){ set('pickFilter',''); });
    step(function(){
      ok('slice1: clearing the filter picks nothing', pickId===null);
      ok('slice1: clearing the filter leaves the chooser up', $('pickChosen').style.display==='none');
      ok('slice1: all rows back after clearing', !!rowFor('Asia Intl','Slab bacon'));
    });

    /* B1: an unpriced linked row opens its edit - and must still say WHICH
       item that is. Both Slab bacons unpriced would otherwise open the same
       modal reading only "Slab bacon". */
    step(function(){ $('pickFilter').focus(); rowFor('Birite','Distilled white vinegar').click(); });
    step(function(){
      ok('B1: needs-price tap keeps the chosen line', $('pickWrap').style.display!=='none',
         'pickWrap display='+$('pickWrap').style.display);
      ok('B1: needs-price tap shows the chosen row', $('pickChosen').style.display!=='none');
      ok('B1: needs-price tap keeps the vendor', $('pickChosenV').textContent==='Birite',
         $('pickChosenV').textContent);
      ok('B1: needs-price tap keeps the name',
         $('pickChosenN').textContent==='Distilled white vinegar', $('pickChosenN').textContent);
      ok('B1: needs-price tap opens that ledger row', editId===501, String(editId));
      ok('css: the chosen line is really on screen', visible($('pickChosen')));
      ok('css: the chosen vendor is really on screen', visible($('pickChosenV')));
      /* m74: the tapped row is gone, so focus goes to the item's Change */
      ok('m74: a needs-price tap lands focus on the item\'s Change',
         document.activeElement===$('pickChange'),
         document.activeElement&&(document.activeElement.id||document.activeElement.tagName));
    });
    step(function(){ closeEdit(); });

    /* slice 1: Change clears the numbers with the pick, so one item's pack
       price can never be carried onto another. */
    step(function(){ openAdd(); });
    step(function(){
      rowFor('Asia Intl','Slab bacon').click();
    });
    step(function(){
      set('fQty','40'); set('fUnit','lb'); set('fPrice','120'); set('fAlias','SLAB BCN 40#');
    });
    step(function(){ $('pickChosen').querySelector('.pick-change').click(); });
    step(function(){
      ok('slice1: Change clears the pick', pickId===null);
      ok('slice1: Change clears qty', $('fQty').value==='', $('fQty').value);
      ok('slice1: Change clears unit', $('fUnit').value==='', $('fUnit').value);
      ok('slice1: Change clears price', $('fPrice').value==='', $('fPrice').value);
      ok('slice1: Change clears alias', $('fAlias').value==='', $('fAlias').value);
      ok('slice1: Change returns to the chooser', $('pickChosen').style.display==='none');
    });

    /* the id we POST is the id of the row that was tapped - Asia Intl 169 */
    /* m74: focus in the filter first, as after typing in it - the list and
       the filter both hide on the pick, and focus must not go with them */
    step(function(){ H.reqs.length=0; $('pickFilter').focus(); rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){
      ok('css: the chosen line after a new pick is on screen', visible($('pickChosen')));
      ok('ok: tapping picks that row', pickId===169);
      /* m74: not the page, and not Pack qty - a button raises no phone keyboard */
      ok('m74: a pick lands focus on the item\'s Change, not the page',
         document.activeElement===$('pickChange'),
         document.activeElement&&(document.activeElement.id||document.activeElement.tagName));
      /* m76: and landing there says which item was picked, vendor first */
      var ds=($('pickChange').getAttribute('aria-describedby')||'').split(/\s+/);
      ok('m76: the item Change is described by the vendor and the name it holds',
         ds.join(' ')==='pickChosenV pickChosenN'&&$('pickChosenV').textContent==='Asia Intl'
         &&$('pickChosenN').textContent==='Slab bacon', ds.join(' '));
      ok('ok: unit is never auto-filled', $('fUnit').value==='');
      ok('ok: the order unit CS is never borrowed', $('fUnit').value!=='CS');
      ok('ok: name is filled from the tapped row', $('fName').value==='Slab bacon');
      set('fQty','40'); set('fPrice','120');
    });
    /* M3: slice 1 says unit is a required field. "40 . $120" with no unit
       previews "$3.00 / unit" and costs every recipe below it wrongly. */
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('M3: a unit-less save writes nothing', posts().length===0, 'saw '+posts().length);
      ok('M3: a unit-less save keeps the modal open', $('editModal').className.indexOf('show')>-1);
      ok('M3: a unit-less save keeps the pick', pickId===169);
      ok('M3: a unit-less save keeps the numbers', $('fQty').value==='40'&&$('fPrice').value==='120');
      ok('M3: the save button is usable again', $('saveBtn').disabled===false);
      set('fUnit','lb');
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      var p=posts();
      ok('ok: one write for one save', p.length===1, 'saw '+p.length);
      ok('ok: Asia Intl row saves order_item_id 169', p[0]&&p[0].body.order_item_id===169,
         p[0]&&String(p[0].body.order_item_id));
      ok('M3: the typed unit is what saves', p[0]&&p[0].body.pack_unit==='lb',
         p[0]&&JSON.stringify(p[0].body.pack_unit));
      ok('ok: modal closed after save', $('editModal').className.indexOf('show')<0);
      ok('B-new: the toast names the item', toast()==='✓ Slab bacon (Asia Intl) added', toast());
      /* slice 1: closeEdit leaves nothing behind */
      ok('slice1: pickId cleared on close', pickId===null);
      ok('slice1: fields cleared on close', $('fName').value===''&&$('fQty').value===''&&$('fPrice').value==='');
      ok('slice1: fName re-enabled on close', $('fName').disabled===false);
      ok('slice1: filter cleared on close', $('pickFilter').value==='');
      ok('slice1: chosen display reset on close', $('pickChosen').style.display==='none');
    });

    /* and the other Slab bacon - Birite 88 */
    step(function(){ H.reqs.length=0; openAdd(); });
    step(function(){
      ok('ok: the priced row drops out of the picker', !rowFor('Asia Intl','Slab bacon'));
      rowFor('Birite','Slab bacon').click();
    });
    step(function(){
      ok('ok: tapping the second row picks 88', pickId===88);
      set('fQty','12'); set('fUnit','lb'); set('fPrice','88.50');
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      var p=posts();
      ok('ok: Birite row saves order_item_id 88', p[0]&&p[0].body.order_item_id===88,
         p[0]&&String(p[0].body.order_item_id));
      ok('ok: the second save carries its own unit', p[0]&&p[0].body.pack_unit==='lb');
    });

    /* slice 1: tapping the backdrop no longer discards typed values */
    step(function(){ H.confirms=0; openEdit(502); });
    step(function(){
      ok('slice1: edit populates the name', $('fName').value==='Sea salt');
      $('editModal').click();
    });
    step(function(){
      ok('slice1: untouched edit does not prompt', H.confirms===0, 'confirms='+H.confirms);
      ok('slice1: untouched edit closes', $('editModal').className.indexOf('show')<0);
    });
    step(function(){ H.confirms=0; openEdit(502); });
    step(function(){ set('fPrice','999'); $('editModal').click(); });
    step(function(){
      ok('slice1: a changed field does prompt', H.confirms===1, 'confirms='+H.confirms);
    });
    /* slice 1: a fresh Add with nothing typed must not prompt either */
    step(function(){ H.confirms=0; openAdd(); });
    step(function(){ $('editModal').click(); });
    step(function(){ ok('slice1: empty Add does not prompt', H.confirms===0, 'confirms='+H.confirms); });
  }

  /* ---------------- slice 3: every price has a provenance ---------------- */
  if(H.scen==='provenance'){
    function lastHist(){var h=hist();return h.length?h[h.length-1].body:null;}
    function refs(){return hist().map(function(r){return r.body.invoice_ref;});}
    function srcs(){return hist().map(function(r){return r.body.source;});}
    function dates(){return hist().map(function(r){return r.body.effective_date;});}
    var TODAY=null;
    var SETUP_BAR=null,FOLDED_BAR=null;    // m29: the bar's height in each state

    step(function(){ TODAY=today(); });

    /* (1) THE STICKY HEADER. "Always visible without scrolling" is a layout
       claim, so assert the layout: really on screen, really sticky, and above
       the content it has to stay in front of. */
    step(function(){ openAdd(); });
    step(function(){
      var bar=$('invBar'),cs=getComputedStyle(bar);
      ok('s3-1: the invoice bar is really on screen', visible(bar));
      ok('s3-1: and it is sticky, so scrolling the modal cannot lose it',
         cs.position==='sticky', cs.position);
      ok('s3-1: it sits above the content that scrolls under it',
         Number(cs.zIndex)>0, cs.zIndex);
      ok('s3-1: it is the first thing in the modal',
         $('editModal').querySelector('.modal').firstElementChild===bar,
         $('editModal').querySelector('.modal').firstElementChild.className);
      ok('s3-1: it is inside the modal, so it scrolls with nothing else',
         $('editTitle').compareDocumentPosition(bar)&Node.DOCUMENT_POSITION_PRECEDING);
      SETUP_BAR=bar.getBoundingClientRect().height;
      /* Sticky sticks at the scroller's PADDING edge, so the old -22px top
         margin over .modal's padding held the bar 22px down: over the top
         8px of the title in every state, with a strip above it for scrolled
         content to show through. */
      var mr=$('editModal').querySelector('.modal').getBoundingClientRect(),
          br=bar.getBoundingClientRect(),hr=$('editTitle').getBoundingClientRect();
      ok('css: the bar sits flush with the top of the modal',
         br.top-mr.top<=1.5, (br.top-mr.top)+'px down');
      ok('css: and covers none of the title',
         hr.top>=br.bottom-0.5, 'title top '+hr.top+', bar bottom '+br.bottom);
    });
    step(function(){ $('editModal').querySelector('.modal').scrollTop=100; });
    step(function(){
      var m=$('editModal').querySelector('.modal'),
          mr=m.getBoundingClientRect(),br=$('invBar').getBoundingClientRect();
      ok('css: (the modal really scrolled)', m.scrollTop>0, m.scrollTop);
      ok('css: scrolled, the bar is still flush, so nothing shows above it',
         br.top-mr.top<=1.5, (br.top-mr.top)+'px down');
      m.scrollTop=0;
    });

    /* (2) SETTING UP IS THE DEFAULT, and it invents no invoice. */
    step(function(){
      ok('s3-2: setting up is the default mode', invMode==='manual', invMode);
      ok('s3-2: and the toggle says so', $('invSetupBtn').className.indexOf('on')>-1,
         $('invSetupBtn').className);
      ok('s3-2: no invoice fields are demanded', $('invFields').style.display==='none');
      ok('s3-2: and it says what it will record', /no invoice/i.test($('invSay').textContent),
         $('invSay').textContent);
    });
    step(function(){ H.reqs.length=0; pickItem(88); });
    step(function(){ set('fQty','20'); set('fUnit','lb'); set('fPrice','150'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      var b=lastHist();
      ok('s3-2: setting up records a history row', hist().length===1, 'saw '+hist().length);
      ok('s3-2: as source manual', b&&b.source==='manual', b&&b.source);
      ok('s3-2: with NO invented invoice number', b&&b.invoice_ref===null,
         b&&JSON.stringify(b.invoice_ref));
      ok('s3-2: dated today', b&&b.effective_date===TODAY, b&&b.effective_date);
    });

    /* (3) WORKING AN INVOICE. The number is the one you set, and the date is
       the INVOICE's own - a stack of last month's invoices used to record as
       the day they were typed. */
    step(function(){ H.reqs.length=0; setInvMode('invoice'); });
    step(function(){
      ok('s3-3: invoice mode shows its fields', $('invFields').style.display!=='none');
      ok('s3-3: and the toggle moved', $('invInvoiceBtn').className.indexOf('on')>-1&&
         $('invSetupBtn').className.indexOf('on')<0,
         $('invSetupBtn').className+' / '+$('invInvoiceBtn').className);
      ok('s3-3: the date is never left empty', $('invDate').value!=='', $('invDate').value);
    });
    /* the invoice number is REQUIRED here: source 'invoice' with a null ref
       claims the price came off paper and gives no way to find the paper */
    step(function(){ invRef=''; syncInvBar(); H.reqs.length=0; openEdit(502); });
    step(function(){ set('fPrice','77'); });
    /* The invoice fields are on screen here: the modal is open on 502 in
       invoice mode. Measured anywhere the modal is closed, every box is 0. */
    step(function(){
      /* B1 (#135): kitchen.css's .modal input[type="text"] is 0.95rem = 15.2px
         and out-specifies an unqualified .inv-input, (0,2,1) beating (0,1,0)
         whatever the source order. At 15.2px iOS zooms the page the moment this
         field takes focus - in the primary control of this slice. The styling
         guard cannot see this; it is arithmetic on a computed style. */
      ok('css: the invoice number field computes to >= 16px, or iOS zooms (#135)',
         parseFloat(getComputedStyle($('invRef')).fontSize)>=16,
         getComputedStyle($('invRef')).fontSize);
      ok('css: and so does the invoice date field',
         parseFloat(getComputedStyle($('invDate')).fontSize)>=16,
         getComputedStyle($('invDate')).fontSize);
      /* M3: the control that decides what every subsequent price claims about
         its origin. The Risks table wants >= 44px; this was 38. */
      ok('css: the Setting up button is a 44px tap target',
         $('invSetupBtn').getBoundingClientRect().height>=44,
         $('invSetupBtn').getBoundingClientRect().height);
      ok('css: and so is Working an invoice',
         $('invInvoiceBtn').getBoundingClientRect().height>=44,
         $('invInvoiceBtn').getBoundingClientRect().height);
      /* mismatched controls side by side: these were 44 and 52. */
      ok('css: the number and date fields are the same height',
         Math.abs($('invRef').getBoundingClientRect().height-
                  $('invDate').getBoundingClientRect().height)<1,
         $('invRef').getBoundingClientRect().height+' vs '+
         $('invDate').getBoundingClientRect().height);
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('s3-3: invoice mode with no number saves NOTHING',
         H.reqs.length===0, JSON.stringify(H.reqs.map(function(r){return r.m+' '+r.u;})));
      ok('s3-3: and it says which field is missing', /invoice number/i.test(toast()), toast());
    });
    /* M1: the DATE was gated by nothing. provNow() falls back to today() when it
       is empty, so a number with an emptied date box wrote a row stamped
       'invoice'/the ref/TODAY, with the box visibly empty and the toast reading
       "saved" - "an empty date silently falling back to today" is the exact bug
       this mode exists to fix. Gated now, the way the number is. */
    step(function(){
      set('invRef','SR-88214');
      $('invDate').value=''; $('invDate').dispatchEvent(new Event('change',{bubbles:true}));
    });
    step(function(){
      ok('s3-6: an emptied invoice date is not spoken as today',
         $('invSay').textContent.indexOf(TODAY)<0, $('invSay').textContent);
      H.reqs.length=0; $('saveBtn').click();
    });
    step(function(){});
    step(function(){
      ok('s3-6: invoice mode with no date saves NOTHING',
         H.reqs.length===0, JSON.stringify(H.reqs.map(function(r){return r.m+' '+r.u;})));
      ok('s3-6: and no row was stamped with today under an invoice number',
         hist().length===0, JSON.stringify(dates()));
      ok('s3-6: and it says which field is missing', /invoice date/i.test(toast()), toast());
    });
    /* That gate reads the invDate VARIABLE, and the date field refreshed it on
       `change` alone while the number field beside it refreshes on every
       keystroke. A box emptied before `change` fired would then still save under
       the date the variable was last told about - the box and the value
       disagreeing, which is the shape the gate exists to close. Both events are
       wired now, so this drives `input` on its own and nothing else. */
    step(function(){
      set('invRef','SR-88214');
      $('invDate').value='2026-08-04';
      $('invDate').dispatchEvent(new Event('change',{bubbles:true}));
    });
    step(function(){
      $('invDate').value='';
      $('invDate').dispatchEvent(new Event('input',{bubbles:true}));
    });
    step(function(){
      ok('s3-6: an emptied box is noticed on input alone, not only on change',
         /invoice date/i.test($('invSay').textContent), $('invSay').textContent);
      ok('s3-6: and the bar stops speaking the date it was last told',
         $('invSay').textContent.indexOf('2026-08-04')<0, $('invSay').textContent);
      H.reqs.length=0; $('saveBtn').click();
    });
    step(function(){});
    step(function(){
      ok('s3-6: so the save is refused on input alone too',
         H.reqs.length===0, JSON.stringify(H.reqs.map(function(r){return r.m+' '+r.u;})));
      ok('s3-6: and no row was written under the emptied box stale date',
         hist().length===0, JSON.stringify(dates()));
    });
    step(function(){
      set('invRef','SR-88214');
      $('invDate').value='2026-08-04'; $('invDate').dispatchEvent(new Event('change',{bubbles:true}));
    });
    step(function(){
      ok('s3-3: the bar names the invoice it is filing against',
         $('invSay').textContent.indexOf('SR-88214')>-1, $('invSay').textContent);
      H.reqs.length=0; $('saveBtn').click();
    });
    step(function(){});
    step(function(){
      var b=lastHist();
      ok('s3-3: the invoice save records a history row', hist().length===1, 'saw '+hist().length);
      ok('s3-3: as source invoice', b&&b.source==='invoice', b&&b.source);
      ok('s3-3: carrying the invoice number', b&&b.invoice_ref==='SR-88214',
         b&&JSON.stringify(b.invoice_ref));
      ok('s3-3: dated the INVOICE, not today', b&&b.effective_date==='2026-08-04',
         b&&b.effective_date);
      ok('s3-3: and today is not what was written', TODAY!=='2026-08-04');
    });

    /* (4) SET ONCE AND IT HOLDS. Not per session, not per item: one invoice
       is typed once, three means changing it twice. */
    step(function(){ closeEdit(); });
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){
      ok('s3-4: the mode survives closing the modal', invMode==='invoice', invMode);
      ok('s3-4: and so does the number', $('invRef').value==='SR-88214', $('invRef').value);
      ok('s3-4: and the invoice date', $('invDate').value==='2026-08-04', $('invDate').value);
      set('fPrice','88');
    });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      var b=lastHist();
      ok('s3-4: the next item files against the same invoice, untyped',
         b&&b.invoice_ref==='SR-88214'&&b.effective_date==='2026-08-04',
         b&&JSON.stringify([b.invoice_ref,b.effective_date]));
    });

    /* (5) THE DEBT AND THE INVOICE. historyOwed holds the values a row owes;
       provenance is now part of what a row SAYS. A debt owed under one invoice
       and paid after the mode changed records the invoice it was OWED under -
       the price really was in effect and really was established by that paper,
       and stamping it with whatever is in the bar at payment time would
       attribute a price to an invoice it never appeared on. That is the
       fabricated-row class m24 and m40 exist to keep out of this table. */
    step(function(){
      H.failHistory=true; H.reqs.length=0;
      set('invRef','INV-A'); $('invDate').value='2026-08-01';
      $('invDate').dispatchEvent(new Event('change',{bubbles:true}));
      openEdit(502);
    });
    step(function(){ set('fPrice','60'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('s3-5: the invoice-A save failed its history write',
         hist().length===1&&/histor/i.test(toast()), 'hist='+hist().length+' '+toast());
      ok('s3-5: and it is owed under invoice A',
         (historyOwed[502]||[]).length===1&&historyOwed[502][0].prov.ref==='INV-A',
         JSON.stringify(historyOwed[502]));
    });
    /* pick up the NEXT invoice, then re-save the row unchanged */
    step(function(){
      H.failHistory=false; H.reqs.length=0;
      set('invRef','INV-B'); $('invDate').value='2026-09-02';
      $('invDate').dispatchEvent(new Event('change',{bubbles:true}));
      openEdit(502);
    });
    step(function(){
      ok('s3-5: the re-save really is of the same price', $('fPrice').value==='60',
         $('fPrice').value);
      $('saveBtn').click();
    });
    step(function(){});
    step(function(){});
    step(function(){
      var r=refs(),d=dates();
      ok('s3-5: the owed row is paid under the invoice it was OWED under',
         r.indexOf('INV-A')>-1, JSON.stringify(r));
      ok('s3-5: and it keeps invoice A’s own date',
         hist().filter(function(x){return x.body.invoice_ref==='INV-A';})
               .every(function(x){return x.body.effective_date==='2026-08-01';}),
         JSON.stringify(d));
      ok('s3-5: the save’s own row is filed under invoice B',
         r.indexOf('INV-B')>-1, JSON.stringify(r));
      ok('s3-5: two rows, one per invoice the price was filed under',
         hist().length===2, 'saw '+hist().length+' '+JSON.stringify(r));
      ok('s3-5: no row claims an invoice it was never entered under',
         r.every(function(x){return x==='INV-A'||x==='INV-B';}), JSON.stringify(r));
      ok('s3-5: and every row says where it came from',
         srcs().every(function(x){return x==='invoice';}), JSON.stringify(srcs()));
    });
    /* both debts really are discharged, not merely quiet */
    step(function(){ H.reqs.length=0; openEdit(502); });
    step(function(){ $('saveBtn').click(); });
    step(function(){});
    step(function(){
      ok('s3-5: both are paid, so an unchanged save writes nothing',
         hist().length===0, 'saw '+hist().length+' '+JSON.stringify(refs()));
      ok('s3-5: and no debt is left behind', !historyOwed[502],
         JSON.stringify(historyOwed[502]));
    });

    /* (6) #140: the reference has been written since before slice 1 and has
       never been shown. A row that says "invoice" without saying WHICH is not
       a provenance. */
    step(function(){
      H.histRows=[{id:9,ingredient_cost_id:502,pack_price:60,pack_qty:2,pack_unit:'lb',
                   source:'invoice',invoice_ref:'SR-88214',effective_date:'2026-08-04'},
                  {id:8,ingredient_cost_id:502,pack_price:10,pack_qty:2,pack_unit:'lb',
                   source:'manual',invoice_ref:null,effective_date:'2026-09-20'}];
      openEdit(502);
    });
    step(function(){ openHist(); });
    step(function(){});
    step(function(){
      var rows=$('histBody').querySelectorAll('.hist-row');
      var t0=rows[0]?rows[0].textContent:'',t1=rows[1]?rows[1].textContent:'';
      ok('#140: the price history shows the invoice reference',
         t0.indexOf('SR-88214')>-1, t0);
      ok('#140: and it is really on screen, not merely in the markup',
         visible(rows[0]&&rows[0].querySelector('.hinv')),
         rows[0]&&rows[0].innerHTML);
      ok('#140: the source is still shown beside it', /invoice/.test(t0), t0);
      ok('#140: a manual row shows no reference and invents none',
         t1.indexOf('SR-88214')<0&&!(rows[1]&&rows[1].querySelector('.hinv')), t1);
      ok('#140: and the manual row still reads as manual', /manual/.test(t1), t1);
      /* the edit modal lost its top padding to seat the bar; this one has no
         bar and must keep it */
      ok('css: the price-history modal keeps its top padding',
         getComputedStyle($('histModal').querySelector('.modal')).paddingTop==='22px',
         getComputedStyle($('histModal').querySelector('.modal')).paddingTop);
      H.histRows=[];
    });

    /* (7) m29: A SET INVOICE FOLDS TO ONE LINE. Full, the bar is 146px and
       took the simplest invoice-mode edit past the fold on an 844px iPhone
       (778px of content against 743). Folded it is one row. It folds as the
       modal CLOSES and never while it is open: a bar that shrank as you
       finished typing would slide the picker up under your next tap, and a
       tap on a list row is a pick.
       A real tap on Cancel or Save takes focus out of the bar first; .click()
       does not, and an earlier step's save gate left focus in #invDate. With
       focus there, m83's !inBar() correctly refuses to fold ("being typed
       in"), and every height below would measure the wrong state. So leave
       the bar as a tap leaves it, and say so before measuring. */
    step(function(){ closeHist();
      var a=document.activeElement;if(a&&inBar())a.blur();
      ok('m29: (focus has left the invoice bar, as a tap on Cancel leaves it)', !inBar(),
         document.activeElement&&(document.activeElement.id||document.activeElement.tagName));
      closeEdit(); H.reqs.length=0; openEdit(502); });
    step(function(){
      FOLDED_BAR=$('invBar').getBoundingClientRect().height;
      ok('m29: a set invoice opens folded to one line', visible($('invSet')));
      ok('m29: with the controls out of the way',
         !visible($('invModeRow'))&&!visible($('invFields'))&&!visible($('invSay')));
      ok('m29: the folded line names the invoice number',
         $('invSetV').textContent.indexOf('INV-B')>-1, $('invSetV').textContent);
      ok('m29: and the invoice date',
         $('invSetV').textContent.indexOf('2026-09-02')>-1, $('invSetV').textContent);
      ok('m29: its Change is a 44px tap target',
         $('invChange').getBoundingClientRect().height>=44,
         $('invChange').getBoundingClientRect().height);
      ok('m29: folded, a set invoice takes less room than setting up does',
         SETUP_BAR!=null&&FOLDED_BAR<SETUP_BAR, FOLDED_BAR+' vs '+SETUP_BAR);
    });
    /* folding changes what is on screen, never what is filed */
    step(function(){ set('fPrice','66'); H.reqs.length=0; $('saveBtn').click(); });
    step(function(){});
    step(function(){
      var b=lastHist();
      ok('m29: a save from the folded bar files under the invoice it shows',
         b&&b.source==='invoice'&&b.invoice_ref==='INV-B'&&b.effective_date==='2026-09-02',
         b&&JSON.stringify([b.source,b.invoice_ref,b.effective_date]));
    });
    /* Change is a way in, not a reset */
    step(function(){ openEdit(502); });
    step(function(){ $('invChange').click(); });
    step(function(){
      ok('m29: Change opens the full bar',
         visible($('invModeRow'))&&visible($('invFields'))&&!visible($('invSet')));
      ok('m29: and keeps the invoice it folded',
         $('invRef').value==='INV-B'&&$('invDate').value==='2026-09-02',
         $('invRef').value+' / '+$('invDate').value);
      ok('m29: and the mode', invMode==='invoice', invMode);
      ok('m29: open, the bar is taller than folded - the fold is what bought the room',
         FOLDED_BAR!=null&&$('invBar').getBoundingClientRect().height>FOLDED_BAR,
         $('invBar').getBoundingClientRect().height+' vs '+FOLDED_BAR);
      /* m68: the Change just pressed is hidden, so focus must go somewhere
         on purpose - the mode button, never a text box (no phone keyboard) */
      var a=document.activeElement;
      ok('m68: (the invoice mode button is on screen)', visible($('invInvoiceBtn')));
      ok('m68: focus lands on the invoice mode button, not the page',
         a===$('invInvoiceBtn'), a&&(a.id||a.tagName));
      /* m72: and the ring can be seen there. .inv-mode clips anything drawn
         outside the button, and the button is ink-filled, so the ring must be
         inset and not ink. */
      var fs=getComputedStyle($('invInvoiceBtn'));
      ok('m72: (the landed focus shows its ring)', a.matches(':focus-visible'));
      ok('m72: the ring is drawn inside the button, where the toggle cannot clip it',
         parseFloat(fs.outlineOffset)<=-(parseFloat(fs.outlineWidth)), fs.outlineOffset+' / '+fs.outlineWidth);
      ok('m72: and stands out against the ink fill',
         fs.outlineStyle!=='none'&&fs.outlineColor!==fs.backgroundColor, fs.outlineColor+' on '+fs.backgroundColor);
      /* m73: the state the fill shows is spoken too */
      ok('m73: a screen reader hears that invoice mode is on',
         $('invInvoiceBtn').getAttribute('aria-pressed')==='true'&&$('invSetupBtn').getAttribute('aria-pressed')==='false',
         $('invInvoiceBtn').getAttribute('aria-pressed')+' / '+$('invSetupBtn').getAttribute('aria-pressed'));
      /* m67: the two Change buttons are told apart by name */
      ok('m67: the invoice Change is named for the invoice',
         $('invChange').getAttribute('aria-label')==='Change invoice', $('invChange').getAttribute('aria-label'));
      ok('m67: the item Change is named for the item',
         $('pickChange').getAttribute('aria-label')==='Change item', $('pickChange').getAttribute('aria-label'));
    });
    /* a whole invoice typed into an OPEN modal does not fold under your finger */
    step(function(){ set('invRef','INV-C'); });
    step(function(){
      ok('m29: typing a whole invoice does not fold the bar while the modal is open',
         !visible($('invSet'))&&visible($('invFields')));
    });
    /* nor does tapping into another item from inside the open modal: that is
       openEdit() running with the modal already up, and a fold there would
       move the list the moment after a pick */
    step(function(){ closeEdit(); openAdd(); });
    step(function(){
      ok('m29: a new Add opens folded too', visible($('invSet')));
      $('invChange').click();
    });
    step(function(){ rowFor('Birite','Distilled white vinegar').click(); });
    step(function(){
      ok('m29: (the tap really opened the unpriced row)', editId===501, 'editId='+editId);
      ok('m29: opening another item inside the open modal does not fold the bar',
         !visible($('invSet'))&&visible($('invFields')));
    });
    /* closing is the boundary, not saving */
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ ok('m29: Cancel folds it as surely as a save does', visible($('invSet'))); });
    /* an invoice with no number never folds: the save gate focuses #invRef,
       and a gate that says "enter the number" while hiding the box to enter it
       in is no gate */
    step(function(){ $('invChange').click(); });
    step(function(){ set('invRef',''); closeEdit(); openEdit(502); });
    step(function(){
      ok('m29: an invoice with no number never folds',
         !visible($('invSet'))&&visible($('invRef')));
      $('saveBtn').click();
    });
    step(function(){
      ok('m29: so the gate focuses a field that is on screen',
         document.activeElement===$('invRef')&&visible($('invRef')),
         document.activeElement&&document.activeElement.id);
    });
    /* setting up never folds, even with a whole invoice still held from
       before: its toggle stays one tap away */
    step(function(){ set('invRef','INV-C'); });
    step(function(){ $('invSetupBtn').click(); closeEdit(); openEdit(502); });
    step(function(){
      ok('m29: (a whole invoice is still held while setting up)',
         invMode==='manual'&&invRef==='INV-C'&&invDate==='2026-09-02', invMode+' '+invRef+' '+invDate);
      ok('m29: setting up never folds', !visible($('invSet'))&&visible($('invModeRow')));
    });

    /* (8) m66: A SPACE TYPED IN AN INVOICE NUMBER STAYS. invChanged() trims,
       and syncInvBar() wrote the trimmed value back into the box on every
       keystroke - so a space was eaten the moment it was typed, while it was
       still the last character: "SR 88214" typed straight through was filed
       as "SR88214", which is not the number on the paper. Typed here one key
       at a time, the way a person does; set() in one go is a paste, and a
       pasted space always survived. */
    function typeInto(id,s){var e=$(id);for(var i=0;i<s.length;i++){e.value+=s[i];
      e.dispatchEvent(new Event('input',{bubbles:true}));}}
    step(function(){ setInvMode('invoice'); $('invRef').value=''; invChanged(); });
    step(function(){ typeInto('invRef','SR 88214'); });
    step(function(){
      ok('m66: a space typed mid-number stays in the box',
         $('invRef').value==='SR 88214', JSON.stringify($('invRef').value));
      ok('m66: and in the number that will be filed', invRef==='SR 88214', JSON.stringify(invRef));
      ok('m66: and the bar says it as typed',
         $('invSay').textContent.indexOf('SR 88214')>-1, $('invSay').textContent);
    });
    /* a key at the START of the number: the box keeps what was typed and the
       caret stays where the key put it. Rewriting the box moved the caret to
       the end. Only the edges of the FILED number are trimmed. */
    step(function(){
      var e=$('invRef'); e.value=' '+e.value; e.setSelectionRange(1,1);
      e.dispatchEvent(new Event('input',{bubbles:true}));
    });
    step(function(){
      var e=$('invRef');
      ok('m66: a leading space typed is left in the box', e.value===' SR 88214', JSON.stringify(e.value));
      ok('m66: the caret stays where the key put it', e.selectionStart===1, 'caret at '+e.selectionStart);
      ok('m66: but the number filed is trimmed at its edges', invRef==='SR 88214', JSON.stringify(invRef));
    });
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','67'); H.reqs.length=0; $('saveBtn').click(); });
    step(function(){});
    step(function(){
      var b=lastHist();
      ok('m66: it is filed with its space, as on the paper',
         b&&b.invoice_ref==='SR 88214', b&&JSON.stringify(b.invoice_ref));
    });
    step(function(){ openEdit(502); });
    step(function(){
      ok('m66: (the next item opened folded)', visible($('invSet')));
      ok('m66: and the folded line shows the number with its space',
         $('invSetV').textContent.indexOf('SR 88214,')===0, $('invSetV').textContent);
    });

    /* (9) m69: TYPING IN EITHER BOX NEVER WRITES THE DATE BOX. A date with
       one part cleared or being retyped reports value '' - and writing ''
       back makes Chrome clear the other two parts, so overtyping the month
       of a set date wiped the whole date. Segment editing cannot be driven
       from here (it needs real key events), so this counts what caused it:
       writes to the box's value while the user is typing. */
    function spyWrites(id){
      var e=$(id), d=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value'), n={c:0};
      Object.defineProperty(e,'value',{configurable:true,
        get:function(){return d.get.call(e);}, set:function(v){n.c++;d.set.call(e,v);}});
      return n;
    }
    function unspy(id){delete $(id).value;}
    var dateW;
    step(function(){ unfoldInv(); set('invDate','2026-08-04'); });
    step(function(){
      dateW=spyWrites('invDate');
      /* what Chrome reports mid-edit: a part cleared, so no whole date */
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call($('invDate'),'');
      $('invDate').dispatchEvent(new Event('input',{bubbles:true}));
    });
    step(function(){
      ok('m69: a half-edited date is not written back while it is edited', dateW.c===0,
         dateW.c+' write(s)');
      ok('m69: (the page knows the date is not whole)', invDate==='', JSON.stringify(invDate));
      typeInto('invRef','X');
    });
    step(function(){
      ok('m69: typing the invoice number leaves a half-typed date alone', dateW.c===0,
         dateW.c+' write(s)');
      unspy('invDate');
      $('invRef').value='SR 88214'; invChanged();
      invDate=''; setInvMode('invoice');
    });
    step(function(){
      ok('m69: a date the page sets still reaches the box', $('invDate').value===today(),
         JSON.stringify($('invDate').value));
    });

    /* (10) m71: RUNS OF SPACE FILE AS ONE. A double tap, a tab, or a
       non-breaking space pasted from a PDF would otherwise file one paper
       invoice under refs that differ only in spacing. The box is left alone
       while typing (m66) and tidied when you leave it. */
    step(function(){ $('invRef').value=''; invChanged(); typeInto('invRef','SR  88214'); });
    step(function(){
      ok('m71: a double space typed files as one', invRef==='SR 88214', JSON.stringify(invRef));
      ok('m71: the box is not rewritten while typing', $('invRef').value==='SR  88214',
         JSON.stringify($('invRef').value));
      $('invRef').dispatchEvent(new Event('blur'));
    });
    step(function(){
      ok('m71: leaving the box shows the number as it files', $('invRef').value==='SR 88214',
         JSON.stringify($('invRef').value));
      set('invRef',' SR \t88214 ');
    });
    step(function(){
      ok('m71: pasted odd spaces file as one plain space', invRef==='SR 88214', JSON.stringify(invRef));
      /* Enter fires `change` mid-number in desktop Chrome (measured with real
         keys): "SR ", Enter, "88214". Tidying on `change` filed "SR88214". */
      $('invRef').value=''; invChanged(); typeInto('invRef','SR ');
      $('invRef').dispatchEvent(new Event('change',{bubbles:true}));
      typeInto('invRef','88214');
    });
    step(function(){
      ok('m71: Enter partway through keeps the space', invRef==='SR 88214', JSON.stringify(invRef));
      set('invDate','2026-08-04');
      openEdit(502);
    });
    step(function(){ set('fPrice','68'); H.reqs.length=0; $('saveBtn').click(); });
    step(function(){});
    step(function(){
      var b=lastHist();
      ok('m71: and is filed that way', b&&b.invoice_ref==='SR 88214', b&&JSON.stringify(b.invoice_ref));
      /* m70: an invoice number is not prose - no autocorrect, no ". " for a
         double space, and capitals by default, as printed, on an iPhone */
      var r=$('invRef');
      ok('m70: iOS autocorrect is off on the invoice number', r.getAttribute('autocorrect')==='off',
         r.getAttribute('autocorrect'));
      ok('m70: the keyboard offers capitals, as the number is printed',
         r.getAttribute('autocapitalize')==='characters', r.getAttribute('autocapitalize'));
      ok('m70: and spellcheck', r.spellcheck===false, String(r.spellcheck));
    });
  }

  if(H.scen==='slice4'){
    /* SLICE 4: THE WRITE PATH CANNOT DOUBLE-FIRE. A write whose answer is
       lost may still have landed; "failed - try again" then made the retry a
       duplicate. Each case below loses, holds or refuses an answer on purpose
       and checks what the page says and what the table ends up holding. */
    function wait(n){for(var i=0;i<(n||4);i++)step(function(){});}
    function gets(t){return H.reqs.filter(function(r){return r.m==='GET'&&r.u.indexOf('/'+t)>-1;});}
    function patches(){return H.reqs.filter(function(r){return r.m==='PATCH';});}
    function rowsNamed(n){return H.serverRows().filter(function(r){return r.name===n;});}
    function held(){return H.histServer;}
    step(function(){});
    step(function(){ ok('s4: fixtures loaded', items.length===4, 'items='+items.length); });

    /* (1) another device already costs the guide item: the POST is refused
       (409), the page looks, finds that row, and shows it - no "failed", and
       no history row claiming our numbers */
    step(function(){ H.serverPush({id:600,location:'Tempest',order_item_id:169,name:'Slab bacon',
      invoice_alias:null,pack_qty:40,pack_unit:'lb',pack_price:99,active:true}); });
    step(function(){ openAdd(); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ set('fQty','40'); set('fUnit','lb'); set('fPrice','120');
      H.reqs.length=0; H.nextWrite.push('conflict'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('s4: every request carries the 15s limit', H.reqs.length>0&&H.reqs.every(function(r){return r.timeout===15000;}),
         H.reqs.map(function(r){return r.timeout;}).join(','));
      ok('s4: a 409 is looked up, not reported failed', gets('ingredient_costs').length===1,
         'lookups='+gets('ingredient_costs').length);
      ok('s4: it says the item is already costed', toast()==='⚠ Slab bacon (Asia Intl) is already costed — it saved from another try or device', toast());
      ok('s4: and shows the row that holds it', costRowFor(169)&&costRowFor(169).id===600, JSON.stringify(costRowFor(169)));
      ok('s4: someone else\'s row gets no history row of ours', hist().length===0, 'hist='+hist().length);
      ok('s4: and the lock is released', !$('saveBtn').disabled);
    });

    /* (2) the answer to an add is lost after the table took it: the page looks,
       finds its own row, and says "added" - once, with one history row */
    step(function(){ closeEdit(); openAdd(); });
    step(function(){ rowFor('Birite','Slab bacon').click(); });
    step(function(){ set('fQty','12'); set('fUnit','lb'); set('fPrice','88.50');
      H.reqs.length=0; H.nextWrite.push('lost'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('s4: a lost add is looked up', gets('ingredient_costs').length===1, 'lookups='+gets('ingredient_costs').length);
      ok('s4: and reported added, not failed', toast()==='✓ Slab bacon (Birite) added', toast());
      ok('s4: the modal closes as on any save', !shown());
      ok('s4: one row in the table', H.serverRows().filter(function(r){return r.order_item_id===88;}).length===1);
      ok('s4: and in the list', !!costRowFor(88));
      ok('s4: one history row, for the numbers saved', hist().length===1&&Number(hist()[0].body.pack_price)===88.5,
         JSON.stringify(hist().map(function(h){return h.body.pack_price;})));
    });

    /* (3) an edit that hangs: nothing answers, and every other control in the
       modal is locked until the 15s limit fires (m19). Then the page looks,
       finds the PATCH landed, and says so. */
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','11'); H.reqs.length=0; H.nextWrite.push('hang'); $('saveBtn').click(); });
    wait(2);
    step(function(){
      ok('s4: a hung save holds', H.hungCount()===1&&shown(), 'hung='+H.hungCount());
      ok('s4: Save says it is saving', $('saveBtn').disabled&&$('saveBtn').textContent==='Saving…');
      ok('s4: Retire is locked', $('retireBtn').disabled===true);
      ok('s4: Price history is locked', $('histBtn').disabled===true);
      ok('s4: Change is locked', $('pickChange').disabled===true);
      ok('s4: the list is locked', $('pickList').classList.contains('is-saving')&&$('pickList').getAttribute('aria-busy')==='true');
      ok('css: a locked list takes no taps', getComputedStyle($('pickList')).pointerEvents==='none',
         getComputedStyle($('pickList')).pointerEvents);
      ok('css: a locked Retire reads as locked', getComputedStyle($('retireBtn')).color===getComputedStyle($('pickList').querySelector('.pick-n')||$('retireBtn')).color,
         getComputedStyle($('retireBtn')).color);
      /* m19: pressing them anyway starts nothing */
      toggleActive(); openHist(); changePick();
    });
    step(function(){
      ok('m19: Retire mid-save sends no second write', patches().length===1, 'patches='+patches().length);
      ok('m19: Price history mid-save does not open', !$('histModal').classList.contains('show'));
      ok('m19: Change mid-save does not reset the pick', visible($('pickChosen')));
      H.timeoutAll();
    });
    wait();
    step(function(){
      ok('s4: after the limit the page looks', gets('ingredient_costs').length===1, 'lookups='+gets('ingredient_costs').length);
      ok('s4: finds the edit landed, and says saved', toast()==='✓ Sea salt saved', toast());
      ok('s4: the list has the new price', findItem(502)&&Number(findItem(502).pack_price)===11, JSON.stringify(findItem(502)));
      ok('s4: the price change has its history row', hist().length===1&&Number(hist()[0].body.pack_price)===11,
         'hist='+hist().length);
    });
    step(function(){ openEdit(502); });
    step(function(){
      ok('s4: and everything unlocks', !$('saveBtn').disabled&&!$('retireBtn').disabled&&!$('histBtn').disabled&&!$('pickChange').disabled&&
         !$('pickList').classList.contains('is-saving'));
    });

    /* (4) the server says no (400): known not written, so "failed" is true and
       nothing is looked up */
    step(function(){ set('fPrice','12'); H.reqs.length=0; H.nextWrite.push('reject'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('s4: a refusal is reported failed', toast()==='⚠ Sea salt failed — try again', toast());
      ok('s4: without a lookup', gets('ingredient_costs').length===0, 'lookups='+gets('ingredient_costs').length);
      ok('s4: the modal stays with the typed price', shown()&&$('fPrice').value==='12');
    });

    /* (5) a history write whose answer is lost after it landed: looked up, found,
       no debt and no warning - so the next save cannot write it again */
    step(function(){ H.reqs.length=0; H.nextHistWrite.push('lost'); $('saveBtn').click(); });
    wait(6);
    step(function(){
      ok('s4: a lost history answer is looked up', gets('ingredient_price_history').length===1,
         'lookups='+gets('ingredient_price_history').length);
      ok('s4: and found, so the save reads clean', toast()==='✓ Sea salt saved', toast());
      ok('s4: with no debt left', !historyOwed[502], JSON.stringify(historyOwed[502]));
      ok('s4: one history row at 12', held().filter(function(h){return h.ingredient_cost_id===502&&Number(h.pack_price)===12;}).length===1);
    });
    step(function(){ openEdit(502); });
    step(function(){ H.reqs.length=0; $('saveBtn').click(); });
    wait();
    step(function(){
      ok('s4: an unchanged re-save writes no second copy', hist().length===0&&
         held().filter(function(h){return h.ingredient_cost_id===502&&Number(h.pack_price)===12;}).length===1,
         'new='+hist().length);
    });

    /* (6) m17: a Custom add lost, AND the lookup fails: the page cannot know,
       says so, and the retry looks before it writes - one row, not two */
    step(function(){ openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Smoked paprika'); set('fQty','1'); set('fUnit','lb'); set('fPrice','9');
      H.reqs.length=0; H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('s4: an add that cannot be confirmed says so',
         toast()==='⚠ Could not confirm Smoked paprika saved — check the connection, then tap Save again', toast());
      ok('s4: and stays open to try again', shown()&&!$('saveBtn').disabled);
      ok('s4: (the row did land)', rowsNamed('Smoked paprika').length===1);
      H.reqs.length=0; $('saveBtn').click();
    });
    wait();
    step(function(){
      ok('m17: the retry looks first', gets('ingredient_costs').length===1, 'lookups='+gets('ingredient_costs').length);
      ok('m17: and writes nothing more', posts().length===0, 'posts='+posts().length);
      ok('m17: one Smoked paprika in the table', rowsNamed('Smoked paprika').length===1, 'rows='+rowsNamed('Smoked paprika').length);
      ok('m17: it says added', toast()==='✓ Smoked paprika added', toast());
      ok('m17: and its one history row is written now', hist().length===1&&Number(hist()[0].body.pack_price)===9, 'hist='+hist().length);
    });

    /* (7) the same, but the retry carries different numbers: the first try's
       row is the one in the table, so it is kept, logged under ITS numbers,
       and the page says so rather than writing a second row */
    step(function(){ openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Chili flakes'); set('fQty','1'); set('fUnit','lb'); set('fPrice','7');
      H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
    wait();
    step(function(){ set('fPrice','8'); H.reqs.length=0; $('saveBtn').click(); });
    wait();
    step(function(){
      ok('s4: a retry with new numbers writes no second row', posts().length===0&&rowsNamed('Chili flakes').length===1,
         'posts='+posts().length+' rows='+rowsNamed('Chili flakes').length);
      ok('s4: says the first try had saved', toast()==='⚠ Chili flakes had already saved, with the numbers from an earlier try. Open it to change them.', toast());
      ok('s4: logs the price that is really in the table', hist().length===1&&Number(hist()[0].body.pack_price)===7,
         JSON.stringify(hist().map(function(h){return h.body.pack_price;})));
    });

    /* (8) lost BEFORE the table: looked up, not there, "failed" - and the retry
       still looks first, finds nothing, and writes exactly once */
    step(function(){ openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Maldon salt'); set('fQty','1'); set('fUnit','lb'); set('fPrice','6');
      H.reqs.length=0; H.nextWrite.push('drop'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('s4: lost before the table: looked up', gets('ingredient_costs').length===1);
      ok('s4: not there, so failed is true', toast()==='⚠ Maldon salt failed — try again', toast());
      ok('s4: (nothing landed)', rowsNamed('Maldon salt').length===0);
      H.reqs.length=0; $('saveBtn').click();
    });
    wait();
    step(function(){
      ok('s4: the retry looks, then writes once', gets('ingredient_costs').length===1&&posts().length===1,
         'lookups='+gets('ingredient_costs').length+' posts='+posts().length);
      ok('s4: one Maldon salt', rowsNamed('Maldon salt').length===1);
      ok('s4: added', toast()==='✓ Maldon salt added', toast());
    });

    /* (9) m30: two rows re-linked to one guide item at once. The first holds
       the target while it is out; the second is refused. */
    step(function(){ openEdit(502); });
    step(function(){ $('pickChange').click(); });
    step(function(){ rowFor('Birite','Cornstarch').click(); });
    step(function(){ H.reqs.length=0; H.nextWrite.push('hang'); $('saveBtn').click(); });
    step(function(){ closeEdit(); openEdit(501); });
    step(function(){ $('pickChange').click(); });
    step(function(){ rowFor('Birite','Cornstarch').click(); });
    step(function(){ set('fQty','1'); set('fUnit','lb'); set('fPrice','3'); $('saveBtn').click(); });
    step(function(){
      ok('m30: a second re-link to the same item is refused', patches().length===1, 'patches='+patches().length);
      ok('m30: and says why', toast()==='⚠ Cornstarch (Birite) is still saving', toast());
      closeEdit(); H.timeoutAll();
    });
    wait();
    step(function(){ ok('m30: the first re-link lands', findItem(502)&&findItem(502).order_item_id===44, JSON.stringify(findItem(502))); });

    /* (10) m52: two retired rows on one guide item, both restored at once. The
       first holds the item; the second is refused rather than failing at the
       unique index with "update failed". */
    step(function(){ H.serverPush({id:506,location:'Tempest',order_item_id:77,name:'Butter',invoice_alias:null,
      pack_qty:36,pack_unit:'lb',pack_price:110,active:false}); init(); });
    wait();
    step(function(){ ok('m52: (both retired Butter rows loaded)', !!findItem(503)&&!!findItem(506)); showRetired=true; render(); openEdit(503); });
    step(function(){ H.reqs.length=0; H.nextWrite.push('hang'); toggleActive(); });
    step(function(){ closeEdit(); openEdit(506); });
    step(function(){ toggleActive(); });
    step(function(){
      ok('m52: a second restore on the same item is refused', patches().length===1, 'patches='+patches().length);
      ok('m52: and says why', toast()==='⚠ Butter (Birite) is still saving', toast());
      closeEdit(); H.timeoutAll();
    });
    wait();
    step(function(){
      ok('m52: the first restore lands, found by lookup', findItem(503)&&findItem(503).active===true, JSON.stringify(findItem(503)));
      ok('m52: and says so', toast()==='✓ Butter (Birite) restored', toast());
    });

    /* (11) m15, m44: a reload sent before a save lands after it. The stale list
       must not undo the save. */
    step(function(){ H.nextLedger.push('defer'); init(); });
    step(function(){ openEdit(501); });
    step(function(){ set('fQty','1'); set('fUnit','gal'); set('fPrice','5'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('m15: (the save landed first)', findItem(501)&&Number(findItem(501).pack_price)===5);
      H.releaseDeferred();
    });
    wait();
    step(function(){
      ok('m15: a stale reload keeps the saved row', findItem(501)&&Number(findItem(501).pack_price)===5,
         JSON.stringify(findItem(501)));
      ok('m44: and its link', findItem(501)&&findItem(501).order_item_id===12, JSON.stringify(findItem(501)&&findItem(501).order_item_id));
      ok('m15: the other rows still load', !!findItem(502)&&!!findItem(600));
    });

    /* ---- from the review of #154 ---- */
    function histFor(id){return held().filter(function(h){return h.ingredient_cost_id===id;});}

    /* R1: $11, $12, $11 on one day, the last one lost BEFORE the table. An
       identical row further back is not proof - only the newest can be. */
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ set('fPrice','21'); $('saveBtn').click(); });
    wait();
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','22'); $('saveBtn').click(); });
    wait();
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','21'); H.nextHistWrite.push('drop'); $('saveBtn').click(); });
    wait(6);
    step(function(){
      var h=histFor(502);
      ok('R1: an older identical row is not taken as the lost one', !!historyOwed[502],
         JSON.stringify(historyOwed[502]));
      ok('R1: and it says it could not confirm', /^⚠ .+ saved, but its price history could not be confirmed$/.test(toast()), toast());
      ok('R1: (the trail still ends on 22)', h.length&&Number(h[h.length-1].pack_price)===22);
    });
    step(function(){ openEdit(502); });
    step(function(){ $('saveBtn').click(); });
    wait(6);
    step(function(){
      var h=histFor(502);
      ok('R1: the next save pays it, and the trail ends on 21', Number(h[h.length-1].pack_price)===21&&!historyOwed[502],
         JSON.stringify(h.map(function(x){return x.pack_price;})));
    });

    /* R6: the history write times out, the look finds nothing, and THEN it
       lands. Paying the debt looks at rows since, finds it, and writes none. */
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','23'); H.nextHistWrite.push('late'); $('saveBtn').click(); });
    wait(2);
    step(function(){ H.timeoutAll(); });
    wait(4);
    step(function(){
      ok('R6: owed, and marked unsure', historyOwed[502]&&historyOwed[502][0].unsure===true, JSON.stringify(historyOwed[502]));
      H.landLate();
    });
    step(function(){ openEdit(502); });
    step(function(){ H.reqs.length=0; $('saveBtn').click(); });
    wait(6);
    step(function(){
      ok('R6: paying looks first, finds the late row, writes none', hist().length===0&&histFor(502).filter(function(h){return Number(h.pack_price)===23;}).length===1,
         'new='+hist().length+' at23='+histFor(502).filter(function(h){return Number(h.pack_price)===23;}).length);
      ok('R6: and the debt clears', !historyOwed[502], JSON.stringify(historyOwed[502]));
    });

    /* R2: a Custom retry typed with other capitals still finds the first try */
    step(function(){ closeEdit(); openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','maldon flakes'); set('fQty','1'); set('fUnit','lb'); set('fPrice','4');
      H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
    wait();
    step(function(){ set('fName','Maldon Flakes'); H.reqs.length=0; $('saveBtn').click(); });
    wait();
    step(function(){
      var n=H.serverRows().filter(function(r){return (r.name||'').toLowerCase()==='maldon flakes';}).length;
      ok('R2: other capitals do not make a second row', posts().length===0&&n===1, 'posts='+posts().length+' rows='+n);
    });

    /* R3: a gateway 502 AFTER the table took the add is looked up, not failed */
    step(function(){ openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Fennel seed'); set('fQty','1'); set('fUnit','lb'); set('fPrice','5');
      H.reqs.length=0; H.nextWrite.push('gateway'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('R3: a 502 is looked up', gets('ingredient_costs').length===1, 'lookups='+gets('ingredient_costs').length);
      ok('R3: and the landed add says added', toast()==='✓ Fennel seed added', toast());
      ok('R3: one row', rowsNamed('Fennel seed').length===1);
    });

    /* R4: a reload brings in the first try's row; the retry still finds it as
       ours rather than skipping a row the page now knows */
    step(function(){ openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Celery salt'); set('fQty','1'); set('fUnit','lb'); set('fPrice','6');
      H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
    wait();
    step(function(){ init(); });
    wait();
    step(function(){ ok('R4: (the reload brought the row in)', items.some(function(r){return r.name==='Celery salt';}));
      H.reqs.length=0; $('saveBtn').click(); });
    wait();
    step(function(){
      ok('R4: the retry writes no second row', posts().length===0&&rowsNamed('Celery salt').length===1,
         'posts='+posts().length+' rows='+rowsNamed('Celery salt').length);
      ok('R4: and says added', toast()==='✓ Celery salt added', toast());
    });

    /* R5: Cancel, reopen the same row mid-write: when the write lands the
       reopened modal shows what landed, so Save cannot write the old price
       back; and a Retire that lands flips the button to Restore */
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ set('fPrice','31'); H.nextWrite.push('hang'); $('saveBtn').click(); });
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){
      ok('R5: (reopened mid-write: locked, showing the old price)', $('saveBtn').disabled&&$('fPrice').value!=='31', $('fPrice').value);
      H.timeoutAll();
    });
    wait();
    step(function(){
      ok('R5: when it lands the reopened modal shows the new price', shown()&&$('fPrice').value==='31', $('fPrice').value);
      ok('R5: and unlocks', !$('saveBtn').disabled);
    });
    step(function(){ H.nextWrite.push('hang'); H.confirmReturn=true; toggleActive(); });
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){
      ok('R5: (reopened mid-retire, it still reads Retire)', $('retireBtn').textContent==='Retire');
      /* R7: a locked Retire/Restore reads as locked, whatever kitchen.css
         says about .link-btn.retire / .restore */
      var cs=getComputedStyle($('retireBtn'));
      ok('R7: a locked Retire reads as locked (dashed edge)', cs.borderTopStyle==='dashed', cs.borderTopStyle);
      H.timeoutAll();
    });
    wait();
    step(function(){
      ok('R5: when the retire lands the button reads Restore', $('retireBtn').textContent==='Restore', $('retireBtn').textContent);
      ok('R5: (and the row is retired)', findItem(502)&&findItem(502).active===false);
      H.nextWrite.push('hang'); toggleActive();
    });
    step(function(){
      var cs=getComputedStyle($('retireBtn'));
      ok('R7: a locked RESTORE reads as locked too - the rule wins the cascade',
         $('retireBtn').disabled&&cs.borderTopStyle==='dashed'&&cs.color===getComputedStyle(document.documentElement).getPropertyValue('--faint').trim()
           ||($('retireBtn').disabled&&cs.borderTopStyle==='dashed'&&cs.color==='rgb(169, 167, 160)'),
         cs.borderTopStyle+' '+cs.color);
      H.timeoutAll();
    });
    wait();

    /* R8: Price history stays shut until the history row a save owes is in */
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ set('fPrice','32'); H.nextHistWrite.push('hang'); $('saveBtn').click(); });
    wait(2);
    step(function(){ openEdit(502); });
    step(function(){
      ok('R8: Price history is locked while the history row is out', $('histBtn').disabled===true);
      openHist();
    });
    step(function(){
      ok('R8: and does not open', !$('histModal').classList.contains('show'));
      H.timeoutAll();
    });
    wait(4);
    step(function(){ ok('R8: it unlocks when the history row settles', $('histBtn').disabled===false); });

    /* ---- from the second review of #154 ---- */
    /* Q1: reopened mid-write and something typed: the untouched fields still
       take what landed, so Save cannot write the old price back */
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ set('fPrice','41'); H.nextWrite.push('hang'); $('saveBtn').click(); });
    step(function(){ closeEdit(); openEdit(502); });
    step(function(){ set('fAlias','SEA SALT 2#'); H.timeoutAll(); });
    wait();
    step(function(){
      ok('Q1: a typed field is kept', $('fAlias').value==='SEA SALT 2#', $('fAlias').value);
      ok('Q1: an untouched field takes what landed', $('fPrice').value==='41', $('fPrice').value);
      H.reqs.length=0; $('saveBtn').click();
    });
    wait();
    step(function(){
      var pt=patches();
      ok('Q1: so Save does not write the old price back', pt.length===1&&Number(pt[0].body.pack_price)===41,
         pt.map(function(x){return x.body.pack_price;}).join(','));
    });

    /* Q2: one item's history rows go out one at a time. A debt and a new price
       together: the debt's write times out and lands late, after the new one -
       and paying it later finds it rather than writing it twice. */
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','51'); H.failHistory=true; $('saveBtn').click(); });
    wait();
    step(function(){ H.failHistory=false; ok('Q2: (51 is owed)', owedIndex(502,51,num(findItem(502).pack_qty),findItem(502).pack_unit,
      {source:'manual',ref:null,date:today()})>-1, JSON.stringify(historyOwed[502])); openEdit(502); });
    step(function(){ set('fPrice','53'); H.reqs.length=0; H.nextHistWrite.push('late'); $('saveBtn').click(); });
    wait(2);
    step(function(){
      ok('Q2: the second history write waits for the first', hist().length===1, 'sent='+hist().length);
      H.timeoutAll();
    });
    wait(6);
    step(function(){
      ok('Q2: then the new price goes', hist().length===2, 'sent='+hist().length);
      H.landLate();
    });
    step(function(){ openEdit(502); });
    step(function(){ H.reqs.length=0; $('saveBtn').click(); });
    wait(6);
    step(function(){
      ok('Q2: paying finds the late 51 and writes none', histFor(502).filter(function(h){return Number(h.pack_price)===51;}).length===1,
         JSON.stringify(histFor(502).map(function(h){return h.pack_price;})));
      ok('Q2: and the debt clears', !historyOwed[502], JSON.stringify(historyOwed[502]));
    });

    /* Q3: an edit that times out, looks unwritten, then commits. A reload
       shows it - and it gets its history row then, not never. */
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','61'); H.nextWrite.push('late'); $('saveBtn').click(); });
    wait(2);
    step(function(){ H.timeoutAll(); });
    wait();
    step(function(){
      ok('Q3: (looked, not there: failed)', /failed — try again$/.test(toast()), toast());
      H.landLate(); closeEdit(); init();
    });
    wait(6);
    step(function(){
      ok('Q3: the reload shows the late price', Number(findItem(502).pack_price)===61, JSON.stringify(findItem(502)));
      ok('Q3: and it has its history row', histFor(502).filter(function(h){return Number(h.pack_price)===61;}).length===1);
    });
    /* ...and the other way to meet it: the next save looks first */
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','62'); H.nextWrite.push('late'); $('saveBtn').click(); });
    wait(2);
    step(function(){ H.timeoutAll(); });
    wait();
    step(function(){ H.landLate(); openEdit(502); });
    step(function(){ set('fPrice','63'); $('saveBtn').click(); });
    wait(8);
    step(function(){
      var h=histFor(502).map(function(x){return Number(x.pack_price);});
      ok('Q3: a save after a late landing logs the late price first', h.indexOf(62)>-1&&h.indexOf(63)>h.indexOf(62), JSON.stringify(h));
    });

    /* Q4: a guide-item add that lands late, then a reload: its first price
       gets its history row, and the retry is refused as already costed */
    step(function(){ openEdit(600); });
    step(function(){ H.confirmReturn=true; toggleActive(); });
    wait();
    step(function(){ ok('Q4: (169 is free again)', !costRowFor(169)); openAdd(); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ set('fQty','40'); set('fUnit','lb'); set('fPrice','140'); H.nextWrite.push('late'); $('saveBtn').click(); });
    wait(2);
    step(function(){ H.timeoutAll(); });
    wait();
    step(function(){ H.landLate(); init(); });
    wait(6);
    step(function(){
      var r=costRowFor(169);
      ok('Q4: the reload shows the late add', r&&Number(r.pack_price)===140, JSON.stringify(r));
      ok('Q4: and its first price has its history row', r&&histFor(r.id).filter(function(h){return Number(h.pack_price)===140;}).length===1);
    });

    /* Q5: loads get 60s; writes and look-ups keep 15s */
    step(function(){ H.reqs.length=0; init(); });
    wait();
    step(function(){
      var loads=H.reqs.filter(function(r){return r.m==='GET';});
      ok('Q5: a load waits 60s', loads.length>=2&&loads.every(function(r){return r.timeout===60000;}),
         loads.map(function(r){return r.timeout;}).join(','));
    });

    /* Q6: a table that rounds to the cent: a landed Custom add with 12.345 is
       still recognised, not written twice */
    step(function(){ closeEdit(); H.roundPrices=true; openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Saffron'); set('fQty','1'); set('fUnit','g'); set('fPrice','12.345');
      H.reqs.length=0; H.nextWrite.push('lost'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('Q6: a rounded landing is recognised', toast()==='✓ Saffron added'&&rowsNamed('Saffron').length===1,
         toast()+' rows='+rowsNamed('Saffron').length);
      H.roundPrices=false;
    });

    /* Q7: opening a row whose write is still out, from the picker: focus goes
       to Cancel, the one live control, not to the locked Change */
    step(function(){ openEdit(501); });
    step(function(){ set('fPrice','7'); H.nextWrite.push('hang'); $('saveBtn').click(); });
    step(function(){ closeEdit(); openAdd(); });
    step(function(){ pickExisting(501,12); });
    step(function(){
      ok('Q7: a locked row opens with focus on Cancel', document.activeElement===$('editModal').querySelector('.modal-btn.cancel'),
         document.activeElement&&(document.activeElement.id||document.activeElement.className));
      H.timeoutAll();
    });
    wait();
  }

  /* ==== third review of #154: scenarios written to FAIL if the finding is real ==== */
  if(H.scen.indexOf('r3_')===0){
    function wait(n){for(var i=0;i<(n||4);i++)step(function(){});}
    function gets(t){return H.reqs.filter(function(r){return r.m==='GET'&&r.u.indexOf('/'+t)>-1;});}
    function patches(){return H.reqs.filter(function(r){return r.m==='PATCH';});}
    function rowsNamed(n){return H.serverRows().filter(function(r){return r.name===n;});}
    function srv(id){return H.serverRows().filter(function(r){return r.id===id;})[0];}
    function histFor(id){return H.histServer.filter(function(h){return h.ingredient_cost_id===id;});}
    function prices(id){return JSON.stringify(histFor(id).map(function(h){return Number(h.pack_price);}));}
    step(function(){});
    step(function(){ ok('r3: fixtures loaded', items.length===4, 'items='+items.length); });

    /* A. After a network-failed edit, the retry's look-first step is not a
       write in flight: nothing is locked, Save never reads Saving..., and
       Cancel during it drops the save without a word. */
    if(H.scen==='r3_lookfirst'){
      step(function(){ openEdit(502); });
      step(function(){ set('fPrice','15'); H.nextWrite.push('drop'); $('saveBtn').click(); });
      wait();
      step(function(){
        ok('A: (a plain network failure: failed - try again)', toast()==='⚠ Sea salt failed — try again', toast());
        ok('A: (and it is now remembered in unsureEdit)', !!unsureEdit[502], JSON.stringify(unsureEdit));
        H.reqs.length=0; H.nextLedger.push('defer'); $('saveBtn').click();
      });
      step(function(){
        ok('A: (the retry is looking first)', gets('ingredient_costs').length===1, 'gets='+gets('ingredient_costs').length);
        ok('A: while it looks, Save reads Saving... and is locked', $('saveBtn').disabled&&$('saveBtn').textContent==='Saving…',
           'disabled='+$('saveBtn').disabled+' text='+$('saveBtn').textContent);
        ok('A: while it looks, Retire is locked', $('retireBtn').disabled, 'retire live');
        ok('A: while it looks, Price history is locked', $('histBtn').disabled, 'hist live');
        ok('A: while it looks, Change is locked', $('pickChange').disabled, 'change live');
        closeEdit();   // Cancel - which on any other save lets the write finish and report
        H.releaseDeferred();
      });
      wait(6);
      step(function(){
        ok('A: after Cancel the save still goes out (as every other save does)', patches().length===1,
           'patches='+patches().length+' table price='+srv(502).pack_price+' toast='+toast());
      });
      /* A2. Retire during the look: the look's snapshot re-lands the row as ACTIVE */
      step(function(){ openEdit(502); });
      step(function(){ set('fPrice','17'); H.nextWrite.push('late'); $('saveBtn').click(); });
      wait(2);
      step(function(){ H.timeoutAll(); });
      wait();
      step(function(){
        ok('A2: (looked, not there: failed)', /failed — try again$/.test(toast()), toast());
        H.landLate();                        // the 17 commits after all
        H.reqs.length=0; H.nextLedger.push('defer'); $('saveBtn').click();   // retry: look first (held)
      });
      /* fix round: the look is part of the save now, so Retire is locked out
         of the race entirely (this used to assert the Retire went out) */
      step(function(){ H.confirmReturn=true; $('retireBtn').click(); toggleActive(); });
      wait();
      step(function(){
        ok('A2: Retire during the look is refused', patches().length===0&&srv(502).active===true,
           'patches='+patches().length+' table active='+srv(502).active);
        H.releaseDeferred();
      });
      wait(6);
      step(function(){
        ok('A2: the look finds the late 17 and the save completes on it', toast()==='✓ Sea salt saved'&&
           Number(findItem(502).pack_price)===17&&findItem(502).active!==false, toast()+' '+JSON.stringify(findItem(502)));
        ok('A2: with one history row for 17', histFor(502).filter(function(h){return Number(h.pack_price)===17;}).length===1, prices(502));
      });
    }

    /* B. An edit whose answer is lost AND whose look fails is not remembered:
       a reload that shows it landed logs nothing, and a re-save with other
       numbers leaves the landed price out of the trail. (An add in the same
       state IS remembered - R4 / Q4.) */
    if(H.scen==='r3_editunconfirmed'){
      step(function(){ openEdit(502); });
      step(function(){ set('fPrice','15'); H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
      wait();
      step(function(){
        ok('B: (could not confirm)', /^⚠ Could not confirm Sea salt saved/.test(toast()), toast());
        ok('B: (the PATCH did land)', Number(srv(502).pack_price)===15, JSON.stringify(srv(502)));
        ok('B: (the list still shows the old price)', Number(findItem(502).pack_price)===10);
        ok('B: the unconfirmed edit is remembered, as an unconfirmed add is', !!unsureEdit[502], JSON.stringify(unsureEdit));
        closeEdit(); init();
      });
      wait(6);
      step(function(){
        ok('B: (the reload shows the landed 15)', Number(findItem(502).pack_price)===15);
        ok('B: and the landed 15 gets its history row', histFor(502).filter(function(h){return Number(h.pack_price)===15;}).length===1, prices(502));
      });
      /* B2. no reload: re-save with other numbers */
      step(function(){ openEdit(501); });
      step(function(){ set('fQty','1'); set('fUnit','gal'); set('fPrice','5'); H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
      wait();
      step(function(){
        ok('B2: (could not confirm; 5 is in the table)', /^⚠ Could not confirm/.test(toast())&&Number(srv(501).pack_price)===5, toast());
        set('fPrice','6'); $('saveBtn').click();
      });
      wait(6);
      step(function(){
        ok('B2: (6 saved)', Number(srv(501).pack_price)===6, JSON.stringify(srv(501)));
        ok('B2: the 5 that was in the ledger is in the trail too (as Q3 does for a late landing)',
           histFor(501).filter(function(h){return Number(h.pack_price)===5;}).length===1, prices(501));
      });
    }

    /* C. A 409 whose holder is a row this page already knows (here: retired
       here, restored on another device) is never found - theRow() skips rows
       in items[] - so it says "failed - try again", and every retry 409s. */
    if(H.scen==='r3_known409'){
      step(function(){ H.serverSet(503,{active:true}); openAdd(); });
      step(function(){ rowFor('Birite','Butter').click(); });
      step(function(){ set('fQty','36'); set('fUnit','lb'); set('fPrice','115');
        H.reqs.length=0; H.nextWrite.push('conflict'); $('saveBtn').click(); });
      wait();
      step(function(){
        ok('C: (409 looked up)', gets('ingredient_costs').length===1);
        ok('C: a 409 is not reported "failed - try again"', !/failed — try again$/.test(toast()), toast());
        ok('C: it shows the row that holds the item', !!costRowFor(77)&&costRowFor(77).id===503, JSON.stringify(costRowFor(77)));
        H.nextWrite.push('conflict'); $('saveBtn').click();
      });
      wait();
      step(function(){ ok('C: (and the retry says it again)', true, toast()); });
      /* C2. one device: a Restore times out, looks, reads "failed", then lands */
      step(function(){ closeEdit(); showRetired=true; render(); openEdit(504); });
      step(function(){ H.nextWrite.push('late'); toggleActive(); });
      wait(2);
      step(function(){ H.timeoutAll(); });
      wait();
      step(function(){
        ok('C2: (restore: looked, not there)', /update failed, try again$/.test(toast()), toast());
        H.landLate(); closeEdit(); openAdd();
      });
      step(function(){ rowFor('Birite','Cornstarch').click(); });
      step(function(){ set('fQty','1'); set('fUnit','lb'); set('fPrice','3'); H.nextWrite.push('conflict'); $('saveBtn').click(); });
      wait();
      step(function(){
        ok('C2: the late-restored row is found, not "failed - try again"', !/failed — try again$/.test(toast()), toast());
      });
    }

    /* D. `unsure` remembers only the FIRST try. Try 1 never lands; try 2
       (new numbers) lands but cannot be confirmed; try 3 (new numbers again)
       matches neither and writes again. */
    if(H.scen==='r3_thirdtry'){
      step(function(){ openAdd(); });
      step(function(){ pickCustom(); });
      step(function(){ set('fName','Star anise'); set('fQty','1'); set('fUnit','lb'); set('fPrice','5');
        H.nextWrite.push('drop'); $('saveBtn').click(); });
      wait();
      step(function(){
        ok('D: (try 1 never landed: failed)', toast()==='⚠ Star anise failed — try again', toast());
        set('fPrice','6'); H.nextWrite.push('lost'); H.nextLedger.push('pass'); H.nextLedger.push('err'); $('saveBtn').click();
      });
      wait();
      step(function(){
        ok('D: (try 2 landed, could not confirm)', /^⚠ Could not confirm Star anise saved/.test(toast())&&rowsNamed('Star anise').length===1,
           toast()+' rows='+rowsNamed('Star anise').length);
        set('fPrice','6.50'); H.reqs.length=0; $('saveBtn').click();
      });
      wait();
      step(function(){
        ok('D: try 3 writes no second Star anise', rowsNamed('Star anise').length===1,
           'rows='+rowsNamed('Star anise').length+' toast='+toast());
      });
      /* D2. the same on a guide item: the unique index stops a second row,
         but try 2's price is in the ledger with no history row */
      step(function(){ closeEdit(); openAdd(); });
      step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
      step(function(){ set('fQty','40'); set('fUnit','lb'); set('fPrice','100'); H.nextWrite.push('drop'); $('saveBtn').click(); });
      wait();
      step(function(){ set('fPrice','110'); H.nextWrite.push('lost'); H.nextLedger.push('pass'); H.nextLedger.push('err'); $('saveBtn').click(); });
      wait();
      step(function(){ set('fPrice','111'); H.nextWrite.push('conflict'); $('saveBtn').click(); });
      wait(6);
      step(function(){
        var r=H.serverRows().filter(function(x){return x.order_item_id===169;})[0];
        ok('D2: (try 2 is the row: 110)', r&&Number(r.pack_price)===110, JSON.stringify(r));
        ok('D2: and 110 has its history row', r&&histFor(r.id).filter(function(h){return Number(h.pack_price)===110;}).length===1,
           (r?prices(r.id):'no row')+' toast='+toast());
      });
    }

    /* E. Reopened mid re-link, something typed: when the re-link lands the
       fields move to the new item but the chosen line still names the old one */
    if(H.scen==='r3_relinkshow'){
      step(function(){ openEdit(501); });
      step(function(){ $('pickChange').click(); });
      step(function(){ rowFor('Birite','Slab bacon').click(); });
      step(function(){ set('fQty','1'); set('fUnit','gal'); set('fPrice','5'); H.nextWrite.push('hang'); $('saveBtn').click(); });
      step(function(){ closeEdit(); openEdit(501); });
      step(function(){
        ok('E: (reopened locked, on the old link)', $('saveBtn').disabled&&$('pickChosenN').textContent==='Distilled white vinegar', $('pickChosenN').textContent);
        set('fAlias','WHITE VIN 4/1'); H.timeoutAll();
      });
      wait();
      step(function(){
        ok('E: (the re-link landed)', findItem(501).order_item_id===88, JSON.stringify(findItem(501)));
        ok('E: the reopened modal names the item it is now linked to', $('pickChosenN').textContent==='Slab bacon',
           'chosen line="'+$('pickChosenV').textContent+' / '+$('pickChosenN').textContent+'" name field="'+$('fName').value+'"');
      });
    }

    /* F. (real-network class) An edit that lands late AFTER the retry's
       look-first said it had not: unsureEdit is dropped, the retry writes,
       then the late one overwrites it. */
    if(H.scen==='r3_late2'){
      step(function(){ openEdit(502); });
      step(function(){ set('fPrice','81'); H.nextWrite.push('late'); $('saveBtn').click(); });
      wait(2);
      step(function(){ H.timeoutAll(); });
      wait();
      step(function(){ ok('F: (failed)', /failed — try again$/.test(toast()), toast()); set('fPrice','82'); $('saveBtn').click(); });
      wait(6);
      step(function(){ ok('F: (82 saved)', toast()==='✓ Sea salt saved', toast()); H.landLate(); init(); });
      wait(6);
      step(function(){
        /* fix round: a write landing after a later one wins at the table, which
           no page code can prevent - recorded as a limit. What the page owes is
           that the price that won is in the trail. */
        ok('F: if the late one wins, it is in the trail', Number(srv(502).pack_price)===82||
           histFor(502).filter(function(h){return Number(h.pack_price)===81;}).length===1, prices(502));
      });
    }
  }

  /* ------- B4.3 Recipe Costing slice 1: the price list notices a rename ------- */
  if(H.scen==='renamed'){
    function rowById(id){var rs=$('listBody').querySelectorAll('.ing-row');
      for(var i=0;i<rs.length;i++)if((rs[i].getAttribute('onclick')||'')==='openEdit('+id+')')return rs[i];return null;}
    function mark(id){var r=rowById(id);return r?r.querySelector('.ing-renamed'):null;}
    function patches(){return H.reqs.filter(function(r){return r.m==='PATCH'&&r.u.indexOf('/ingredient_costs')>-1;});}
    step(function(){});
    step(function(){
      var m=mark(505);
      ok('R5: loading a renamed row writes nothing by itself',
         H.reqs.filter(function(r){return r.m!=='GET';}).length===0);
      ok('R1: a renamed row is marked', !!m);
      ok('R1: the mark names what it was priced as',
         m&&m.textContent==='renamed on the order guide — priced as Heirloom tomato', m&&m.textContent);
      ok('R1: the row still shows the current name',
         rowById(505)&&rowById(505).querySelector('.ing-name').textContent==='Arrow cabbage');
      var probe=document.createElement('div');probe.style.background='var(--yellow)';document.body.appendChild(probe);
      var yellow=getComputedStyle(probe).backgroundColor;probe.remove();
      ok('R1: the mark is the yellow highlighter, not red',
         m&&getComputedStyle(m).backgroundColor===yellow, m&&getComputedStyle(m).backgroundColor+' vs '+yellow);
      ok('R1: the mark is really on screen', visible(m));
      ok('R1: case and spacing alone are not a rename', rowById(506)&&!mark(506));
      ok('R1: an unrenamed linked row is untouched', rowById(501)&&!mark(501));
      ok('R1: an off-guide row is untouched', rowById(502)&&!mark(502));
      ok('R1: only one row is marked', $('listBody').querySelectorAll('.ing-renamed').length===1,
         'saw '+$('listBody').querySelectorAll('.ing-renamed').length);
    });
    /* opening it asks nothing; saving it asks once, and No writes nothing */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; H.confirmReturn=false; openEdit(505); });
    step(function(){ ok('R2: opening a marked row asks nothing', H.confirms===0, 'confirms='+H.confirms);
                     set('fPrice','31'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('R2: saving a marked row asks once', H.confirms===1, 'confirms='+H.confirms);
      ok('R2: the question names both names',
         H.confirmMsgs[0]==='This price was saved for Heirloom tomato. Is it right for Arrow cabbage?', H.confirmMsgs[0]);
      ok('R2: answering No writes nothing', patches().length===0, 'saw '+patches().length);
      ok('R2: answering No keeps the modal open', shown());
      ok('R2: answering No leaves Save usable', $('saveBtn').disabled===false);
      ok('R2: answering No leaves the mark', !!mark(505));
    });
    /* Yes saves, the name is re-written from the guide, and the mark clears */
    step(function(){ H.reqs.length=0; H.confirms=0; H.confirmMsgs=[]; H.confirmReturn=true; $('saveBtn').click(); });
    step(function(){
      var p=patches();
      ok('R3: answering Yes asks once and writes once', H.confirms===1&&p.length===1, 'confirms='+H.confirms+' patches='+p.length);
      ok('R3: the save writes the current guide name', p[0]&&p[0].body.name==='Arrow cabbage', p[0]&&p[0].body.name);
      ok('R3: and the typed price', p[0]&&Number(p[0].body.pack_price)===31);
      ok('R3: the mark is gone after the save', !mark(505));
    });
    /* an unmarked row never asks */
    step(function(){ closeEdit(); H.reqs.length=0; H.confirms=0; openEdit(506); });
    step(function(){ set('fPrice','21'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('R4: a case-only difference saves without asking', H.confirms===0, 'confirms='+H.confirms);
      ok('R4: and writes', patches().length===1);
    });
    step(function(){ closeEdit(); H.reqs.length=0; H.confirms=0; openEdit(502); });
    step(function(){ set('fPrice','11'); });
    step(function(){ $('saveBtn').click(); });
    step(function(){
      ok('R4: an off-guide row saves without asking', H.confirms===0, 'confirms='+H.confirms);
      ok('R4: and writes', patches().length===1);
      ok('R5: that save is the only write since the last reset',
         H.reqs.filter(function(r){return r.m!=='GET'&&r.u.indexOf('/ingredient_costs')>-1;}).length===1);
    });
  }

  if(H.scen==='slice5'){
    /* SLICE 5: FIND THE ITEM FAST. Word by word, in any order, across vendor,
       name and the invoice names already entered - in the + Add filter and the
       main list - with a count, and a plain statement when nothing matches. */
    function filt(q){set('pickFilter',q);}
    function names(){return pickRows().filter(function(r){return !r.classList.contains('pick-custom');})
      .map(function(r){return r.querySelector('.pick-v').textContent+'/'+r.querySelector('.pick-n').textContent;});}
    step(function(){});
    step(function(){ ok('s5: fixtures loaded', items.length===4, 'items='+items.length); openAdd(); });
    var listTop=null;
    step(function(){ listTop=$('pickList').getBoundingClientRect().top; filt('vinegar birite'); });
    step(function(){
      ok('s5: words match in any order', names().join()==='Birite/Distilled white vinegar', names().join());
      ok('s5: with a count of what is offered', $('pickCount').textContent==='1 of 5 match', $('pickCount').textContent);
      ok('css: the count is on screen', visible($('pickCount')));
      /* review of #155: the count line holds its height, so the list does not
         jump down under a finger on the first letter */
      ok('css: typing does not move the list', Math.abs($('pickList').getBoundingClientRect().top-listTop)<0.5,
         listTop+' -> '+$('pickList').getBoundingClientRect().top);
      ok('s5: the count is not read out on every keystroke', !$('pickCount').hasAttribute('aria-live'));
      filt('bacon');
    });
    step(function(){
      ok('s5: one word, both vendors', names().length===2&&$('pickCount').textContent==='2 of 5 match', names().join()+' / '+$('pickCount').textContent);
      filt('bacon birite');
    });
    step(function(){
      ok('s5: a vendor word narrows it to that vendor', names().join()==='Birite/Slab bacon', names().join());
      filt('  BIRITE   bacon ');
    });
    step(function(){
      ok('s5: case and spacing do not matter', names().join()==='Birite/Slab bacon', names().join());
      /* an invoice name entered on a ledger row bridges the paper to the guide */
      findItem(501).invoice_alias='WHT VIN 4/1 GAL'; findItem(503).invoice_alias='BUTTER UNSLTD 36#';
      filt('wht vin');
    });
    step(function(){
      ok('s5: an invoice name finds its guide item', names().join()==='Birite/Distilled white vinegar', names().join());
      filt('unsltd');
    });
    step(function(){
      /* review of #155: rows are retired for being linked to the wrong item, so
         a retired row's invoice name must NOT steer a search to that item */
      ok('s5: a retired row\'s invoice name does not find its old item', names().indexOf('Birite/Butter')<0, names().join());
      filt('4/1 gal birite');
    });
    step(function(){
      ok('s5: invoice-name words mix with vendor words', names().join()==='Birite/Distilled white vinegar', names().join());
      filt('zzz');
    });
    step(function(){
      ok('s5: nothing matching is said plainly', $('pickList').textContent.indexOf('No order-guide items match “zzz”.')>-1, $('pickList').textContent);
      ok('s5: with the count at zero', $('pickCount').textContent==='0 of 5 match', $('pickCount').textContent);
      ok('s5: Custom is still offered', !!$('pickList').querySelector('.pick-custom'));
      filt('');
    });
    step(function(){
      ok('s5: no filter: how many there are to choose from', $('pickCount').textContent==='5 to choose from', $('pickCount').textContent);
      ok('s5: and everything offered', names().length===5, names().join());
      /* review of #155: an item already priced is not offered to price again,
         but a search that names it - usually by its invoice name - shows it to
         update, instead of "no match" and a nudge toward a duplicate Custom */
      var v=findItem(501);v.pack_qty=4;v.pack_unit='gal';v.pack_price=19.96;
      filt('wht vin');
    });
    step(function(){
      var pr=$('pickList').querySelectorAll('.pick-priced');
      ok('s5: a priced item found by its invoice name is shown to update', pr.length===1&&pr[0].textContent.indexOf('Distilled white vinegar')>-1,
         $('pickList').textContent);
      ok('s5: marked as priced', pr[0]&&pr[0].querySelector('.pick-badge').textContent==='priced — update');
      ok('s5: and not as "no match"', $('pickList').textContent.indexOf('No order-guide items match')<0, $('pickList').textContent);
      ok('s5: it is not counted as one to price', $('pickCount').textContent==='0 of 4 match', $('pickCount').textContent);
      filt('');
    });
    step(function(){
      ok('s5: priced items stay out of the unfiltered list', $('pickList').querySelectorAll('.pick-priced').length===0);
      filt('wht vin');
    });
    step(function(){ $('pickList').querySelector('.pick-priced').click(); });
    step(function(){
      ok('s5: tapping it opens that row to update', shown()&&editId===501, 'editId='+editId);
      closeEdit();
    });
    /* the main list */
    step(function(){ set('search','salt sea'); });
    step(function(){
      var shownRows=$('listBody').querySelectorAll('.ing-row');
      ok('s5: main list: words in any order', shownRows.length===1&&shownRows[0].textContent.indexOf('Sea salt')>-1, $('listBody').textContent);
      ok('s5: main list: the count says how many match', /· 1 of 2 match$/.test(count()), count());
      set('search','wht gal');
    });
    step(function(){
      ok('s5: main list: by invoice name', $('listBody').textContent.indexOf('Distilled white vinegar')>-1&&$('listBody').querySelectorAll('.ing-row').length===1,
         $('listBody').textContent);
      set('search','zzz');
    });
    step(function(){
      ok('s5: main list: nothing matching is said plainly', $('listBody').textContent.indexOf('No costed items match “zzz”.')>-1, $('listBody').textContent);
      ok('s5: no retired hint when no retired item matches', $('listBody').textContent.indexOf('retired')<0, $('listBody').textContent);
      set('search','butter');
    });
    step(function(){
      ok('s5: a search only a retired item matches says so', $('listBody').textContent.indexOf('A retired item matches — tap Show retired.')>-1,
         $('listBody').textContent);
      showRetired=true; render();
    });
    step(function(){
      ok('s5: with Show retired, the count base includes them', /· 1 of 4 match$/.test(count()), count());
      showRetired=false; set('search','');
    });
    step(function(){ ok('s5: main list: no search, no match count', !/match/.test(count()), count()); });
  }

  if(H.scen==='slice6'){
    /* SLICE 6: RUN THE RUN. Save & next saves, waits for it to land, then opens
       a fresh + Add keeping the filter text and the invoice bar - so a run of
       items needs no re-typing - with a count of what has been saved on the
       invoice. */
    function wait(n){for(var i=0;i<(n||4);i++)step(function(){});}
    function onChooser(){return shown()&&visible($('pickChoose'))&&!visible($('pickChosen'));}
    step(function(){});
    step(function(){ ok('s6: fixtures loaded', items.length===4, 'items='+items.length);
      setInvMode('invoice'); set('invRef','SR-88214'); set('invDate','2026-10-02'); openAdd(); });
    step(function(){
      /* m2: three buttons at phone width - the run's button on its own row */
      var n=$('nextBtn').getBoundingClientRect(),c=$('editModal').querySelector('.modal-btn.cancel').getBoundingClientRect(),
          sv=$('saveBtn').getBoundingClientRect();
      ok('css: Save & next is on screen', visible($('nextBtn')));
      ok('css: Save & next has its own row, above Cancel and Save', n.bottom<=c.top-8&&n.bottom<=sv.top-8, n.bottom+' vs '+c.top+'/'+sv.top);
      ok('css: and spans the width of both', n.width>=(sv.right-c.left)-1, n.width+' vs '+(sv.right-c.left));
      ok('css: Save and Cancel do not wrap', sv.height<=56&&c.height<=56, sv.height+'/'+c.height);
      ok('css: Save & next is a 44px tap target', n.height>=44, String(n.height));
      ok('s6: no count before anything is saved', $('runCount').textContent==='', $('runCount').textContent);
      ok('m82: the count is a status line, read out when it changes', $('runCount').getAttribute('role')==='status');
      set('pickFilter','bacon');
    });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ set('fQty','40'); set('fUnit','lb'); set('fPrice','120'); H.reqs.length=0; H.nextWrite.push('hang'); $('nextBtn').click(); });
    wait(2);
    step(function(){
      /* wait, then show (Stephen, 2026-10-06): nothing moves until it lands */
      ok('s6: while it saves, the item stays on screen', visible($('pickChosen'))&&$('fPrice').value==='120');
      ok('s6: both save buttons are locked', $('nextBtn').disabled&&$('saveBtn').disabled&&$('saveBtn').textContent==='Saving…');
      /* m81: count the list builds the landing does - closeEdit() draws one,
         and the next ＋ Add should draw one more, with the filter already in */
      H.renders=0;var realRP=window.renderPick;
      window.renderPick=function(){H.renders++;return realRP.apply(this,arguments);};
      H.unwrapRP=function(){window.renderPick=realRP;};
      H.timeoutAll();
    });
    wait();
    step(function(){
      ok('s6: when it lands, the next item: a fresh + Add', onChooser()&&editId==null&&pickId==null&&$('editTitle').textContent==='Add costed item',
         'editId='+editId+' pickId='+pickId+' title='+$('editTitle').textContent);
      ok('s6: the filter text is kept', $('pickFilter').value==='bacon', $('pickFilter').value);
      /* the item just priced is no longer offered to price - with the filter
         still naming it, it shows only as slice 5's "priced - update" row */
      ok('s6: and applied to the list', !!rowFor('Birite','Slab bacon')&&!rowFor('Birite','Slab bacon').classList.contains('pick-priced')&&
         !!rowFor('Asia Intl','Slab bacon')&&rowFor('Asia Intl','Slab bacon').classList.contains('pick-priced'), $('pickList').textContent);
      ok('s6: every value field is cleared', ['fQty','fUnit','fPrice','fAlias','fName'].every(function(id){return $(id).value==='';}));
      ok('s6: the invoice bar is kept', invMode==='invoice'&&invRef==='SR-88214'&&invDate==='2026-10-02', invMode+' '+invRef+' '+invDate);
      ok('s6: and folded, as between any two items', visible($('invSet')));
      ok('s6: the count says one saved on the invoice', $('runCount').textContent==='1 saved on SR-88214 (Oct 2) since this page opened', $('runCount').textContent);
      ok('s6: it was saved under the invoice', (function(){var h=hist();return h.length===1&&h[0].body.invoice_ref==='SR-88214';})());
      ok('m81: the next item adds one list build to closeEdit() and no more', H.renders<=2, 'renders='+H.renders);
      H.unwrapRP();
      /* m82: a keystroke in the bar that changes nothing rewrites nothing - a
         rewritten live region can be read out again on every key */
      var n0=$('runCount').firstChild; set('invRef','SR-88214');
      ok('m82: the count line is not rewritten when it says the same', $('runCount').firstChild===n0&&!!n0);
    });
    /* a second item of the run */
    step(function(){ rowFor('Birite','Slab bacon').click(); });
    step(function(){ set('fQty','12'); set('fUnit','lb'); set('fPrice','88.50'); $('nextBtn').click(); });
    wait();
    step(function(){
      ok('s6: a second Save & next', onChooser()&&$('pickFilter').value==='bacon');
      ok('s6: counts two on the invoice', $('runCount').textContent==='2 saved on SR-88214 (Oct 2) since this page opened', $('runCount').textContent);
      ok('s6: and nothing is left to price under "bacon"', $('pickCount').textContent==='0 of 3 match', $('pickCount').textContent);
    });
    /* m77: correct a line already saved - the count is of items, not saves */
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ ok('m77: (the priced row opens to update)', editId!=null&&$('fPrice').value==='120', 'editId='+editId);
      set('fPrice','112'); $('nextBtn').click(); });
    wait();
    step(function(){
      ok('m77: (the correction saved, and moved on)', onChooser()&&findItem(H.serverRows().filter(function(r){return r.order_item_id===169;})[0].id).pack_price===112);
      ok('m77: correcting a line is still one line', $('runCount').textContent==='2 saved on SR-88214 (Oct 2) since this page opened', $('runCount').textContent);
    });
    /* a failure stays on its item, as Save does */
    step(function(){ set('pickFilter','vinegar'); });
    step(function(){ rowFor('Birite','Distilled white vinegar').click(); });
    step(function(){ set('fQty','4'); set('fUnit','gal'); set('fPrice','19.96'); H.nextWrite.push('reject'); $('nextBtn').click(); });
    wait();
    step(function(){
      ok('s6: a failed Save & next stays on the item', shown()&&editId===501&&$('fPrice').value==='19.96', 'editId='+editId);
      ok('s6: and says so', toast()==='⚠ Distilled white vinegar (Birite) failed — try again', toast());
      ok('s6: and does not count it', $('runCount').textContent==='2 saved on SR-88214 (Oct 2) since this page opened', $('runCount').textContent);
      $('nextBtn').click();
    });
    wait();
    step(function(){
      ok('s6: Save & next from an edit goes on to + Add too', onChooser()&&$('editTitle').textContent==='Add costed item'&&$('pickFilter').value==='vinegar');
      ok('s6: three on the invoice', $('runCount').textContent==='3 saved on SR-88214 (Oct 2) since this page opened', $('runCount').textContent);
    });
    /* a new invoice starts a new count; setting up has its own */
    step(function(){ unfoldInv(); set('invRef','SR-90001'); });
    step(function(){
      ok('s6: a new invoice in the bar starts a new count', $('runCount').textContent==='', $('runCount').textContent);
      $('invSetupBtn').click();
    });
    step(function(){ set('pickFilter',''); pickCustom(); });
    step(function(){ set('fName','Smoked paprika'); set('fQty','1'); set('fUnit','lb'); set('fPrice','9'); $('nextBtn').click(); });
    wait();
    step(function(){
      ok('s6: setting up counts since the page was opened', $('runCount').textContent==='1 saved setting up since this page opened', $('runCount').textContent);
      setInvMode('invoice'); set('invRef','SR-88214');
    });
    step(function(){
      ok('s6: and the first invoice\'s count is still its own', $('runCount').textContent==='3 saved on SR-88214 (Oct 2) since this page opened', $('runCount').textContent);
      set('invDate','2026-10-01');
    });
    step(function(){
      ok('m80: another date on the same number counts on its own, and says nothing yet', $('runCount').textContent==='', $('runCount').textContent);
      set('invDate','2026-10-02');
    });
    step(function(){
      ok('m80: back to the date, back to its count', $('runCount').textContent==='3 saved on SR-88214 (Oct 2) since this page opened', $('runCount').textContent);
    });
    /* plain Save still closes */
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Cumin'); set('fQty','1'); set('fUnit','lb'); set('fPrice','8'); $('saveBtn').click(); });
    wait();
    step(function(){ ok('s6: plain Save still closes the window', !shown()); });
  }

  if(H.scen==='r6_count'){
    /* THE REVIEW OF PR #157. m78: Save & next moves on only from a save that
       landed as typed. m79: every landing this page learns of is counted -
       the four places a row is found landed other than done(). */
    function wait(n){for(var i=0;i<(n||4);i++)step(function(){});}
    function cnt(){return $('runCount').textContent;}
    function says(n){return n+' saved on SR-1 (Oct 2) since this page opened';}
    step(function(){});
    step(function(){ ok('r6: fixtures loaded', items.length===4, 'items='+items.length);
      setInvMode('invoice'); set('invRef','SR-1'); set('invDate','2026-10-02'); openAdd(); });

    /* (1) an earlier try landed with other numbers, found by the look a retry
       makes first: the warning ends the run, and the line it filed counts */
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Chili flakes'); set('fQty','1'); set('fUnit','lb'); set('fPrice','7');
      H.nextWrite.push('lost'); H.nextLedger.push('err'); $('nextBtn').click(); });
    wait();
    step(function(){ ok('r6: (the first try could not be confirmed, and stays)', shown()&&$('fPrice').value==='7', toast());
      set('fPrice','8'); $('nextBtn').click(); });
    wait();
    step(function(){
      ok('r6: (it says the first try had saved)', toast()==='⚠ Chili flakes had already saved, with the numbers from an earlier try. Open it to change them.', toast());
      ok('m78: that warning closes, as Save does - the run does not move on past it', !shown(),
         'shown='+shown()+' title='+$('editTitle').textContent);
      ok('m79: the earlier try\'s line is counted', cnt()===says(1), cnt());
    });

    /* (2) an add that could not be confirmed, found landed by a reload */
    step(function(){ openAdd(); });
    step(function(){ pickCustom(); });
    step(function(){ set('fName','Smoked paprika'); set('fQty','1'); set('fUnit','lb'); set('fPrice','9');
      H.nextWrite.push('lost'); H.nextLedger.push('err'); $('nextBtn').click(); });
    wait();
    step(function(){ ok('r6: (not confirmed, not counted yet)', shown()&&cnt()===says(1), cnt());
      closeEdit(); init(); });
    wait();
    step(function(){ ok('m79: a reload that finds an add landed counts it', cnt()===says(2), cnt()); });

    /* (3) an edit that could not be confirmed, found landed by the look the
       next save makes first - and that next save then refused */
    step(function(){ openEdit(502); });
    step(function(){ set('fPrice','11'); H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
    wait();
    step(function(){ ok('r6: (the edit could not be confirmed)', shown()&&cnt()===says(2), cnt()+' / '+toast());
      set('fPrice','12'); H.nextWrite.push('reject'); $('saveBtn').click(); });
    wait();
    step(function(){
      ok('r6: (the second try was refused, and stays)', shown()&&toast()==='⚠ Sea salt failed — try again', toast());
      ok('m79: the first try, found landed by the look, is counted', cnt()===says(3), cnt());
      closeEdit();
    });

    /* (4) an edit that could not be confirmed, found landed by a reload */
    step(function(){ openEdit(501); });
    step(function(){ set('fQty','4'); set('fUnit','gal'); set('fPrice','19.96'); H.nextWrite.push('lost'); H.nextLedger.push('err'); $('saveBtn').click(); });
    wait();
    step(function(){ ok('r6: (not confirmed)', shown()&&cnt()===says(3), cnt()+' / '+toast());
      closeEdit(); init(); });
    wait();
    step(function(){ ok('m79: a reload that finds an edit landed counts it', cnt()===says(4), cnt()); });
  }

  if(H.scen==='r6_run'){
    /* THE SECOND REVIEW OF PR #157. m83: a save landing while the next
       invoice number is being typed neither folds the bar nor takes focus out
       of it. m84: Save & next and the count live only in a run. And the two
       paths the first round left untested: Cancel during Save & next, and the
       invoice changed while a save is out. */
    function wait(n){for(var i=0;i<(n||4);i++)step(function(){});}
    function onChooser(){return shown()&&visible($('pickChoose'))&&!visible($('pickChosen'));}
    function cnt(){return $('runCount').textContent;}
    function says(n){return n+' saved on SR-88214 (Oct 2) since this page opened';}
    function box(){return $('editModal').querySelector('.modal');}
    step(function(){});
    step(function(){ ok('r6b: fixtures loaded', items.length===4, 'items='+items.length);
      setInvMode('invoice'); set('invRef','SR-88214'); set('invDate','2026-10-02'); openAdd(); });
    step(function(){ set('pickFilter','bacon'); });
    step(function(){ rowFor('Asia Intl','Slab bacon').click(); });
    step(function(){ set('fQty','40'); set('fUnit','lb'); set('fPrice','120'); H.nextWrite.push('hang'); $('nextBtn').click(); });
    wait(2);
    /* (1) while it saves, the next invoice's number is started */
    step(function(){ unfoldInv(); $('invRef').focus(); set('invRef','SR-9');
      ok('r6b: (typing the next number while the save is out)', document.activeElement===$('invRef')&&invRef==='SR-9'&&$('nextBtn').disabled);
      H.timeoutAll(); });
    wait(60);   /* past openAdd()'s 120ms focus */
    step(function(){
      ok('r6b: (the save landed and the run moved on)', onChooser()&&$('pickFilter').value==='bacon');
      ok('m83: the bar being typed in is not folded on the half-typed number', visible($('invFields'))&&!visible($('invSet')));
      ok('m83: and the focus stays in it', document.activeElement===$('invRef'), document.activeElement&&document.activeElement.id);
      ok('r6b: the save in flight was filed under the invoice it was made on', hist().length===1&&hist()[0].body.invoice_ref==='SR-88214');
      set('invRef','SR-88214');
    });
    step(function(){
      ok('r6b: and counted there, not under the number in the bar when it landed', cnt()===says(1), cnt());
      $('invRef').blur();
    });
    /* (2) Cancel during Save & next: the save finishes and counts, and the
       window stays shut */
    step(function(){ rowFor('Birite','Slab bacon').click(); });
    step(function(){ set('fQty','12'); set('fUnit','lb'); set('fPrice','88.50'); H.nextWrite.push('hang'); $('nextBtn').click(); });
    wait(2);
    step(function(){ closeEdit(); H.timeoutAll(); });
    wait();
    step(function(){
      ok('r6b: Cancel during Save & next stays closed when the save lands', !shown());
      ok('r6b: and the save still counts', cnt()===says(2), cnt());
    });
    /* (3) m84: an edit from the main list is not a run */
    step(function(){ openEdit(502); });
    step(function(){
      ok('m84: an edit from the main list has no Save & next', shown()&&!visible($('nextBtn'))&&visible($('saveBtn')));
      ok('m84: and no run count', !visible($('runCount')));
      closeEdit(); openAdd();
    });
    step(function(){ ok('m84: ＋ Add has both', visible($('nextBtn'))&&visible($('runCount')));
      set('pickFilter','vinegar'); });
    step(function(){ rowFor('Birite','Distilled white vinegar').click(); });
    step(function(){
      ok('m84: an item opened from inside ＋ Add is part of the run', editId===501&&visible($('nextBtn'))&&visible($('runCount')), 'editId='+editId);
      box().scrollTop=150;
      ok('m84: (the window is scrolled down)', box().scrollTop>0, String(box().scrollTop));
      set('fQty','4'); set('fUnit','gal'); set('fPrice','19.96'); $('nextBtn').click();
    });
    wait();
    step(function(){
      ok('m84: the next item opens at the top of the window', onChooser()&&box().scrollTop===0, String(box().scrollTop));
    });
    /* (4) m84: a run's edit re-shown by a save landing late keeps its run */
    step(function(){ rowFor('Birite','Distilled white vinegar').click(); });
    step(function(){ set('fPrice','21'); H.nextWrite.push('hang'); $('saveBtn').click(); });
    wait(2);
    step(function(){ closeEdit(); openAdd(); });
    step(function(){ set('pickFilter','vinegar'); });
    step(function(){ rowFor('Birite','Distilled white vinegar').click(); });
    step(function(){ ok('r6b: (reopened while its save is still out)', editId===501&&$('saveBtn').disabled&&visible($('nextBtn')));
      H.timeoutAll(); });
    wait();
    step(function(){
      ok('r6b: (the landed save re-showed the row)', shown()&&editId===501&&$('fPrice').value==='21', $('fPrice').value);
      ok('m84: and it is still part of the run', visible($('nextBtn'))&&visible($('runCount')));
    });
  }

  if(document.readyState==='complete')setTimeout(run,0);
  else window.addEventListener('load',function(){setTimeout(run,0);});
})();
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


def build_page(brk=None):
    src = open(os.path.join(ROOT, PAGE), encoding="utf-8").read()
    if brk:
        if brk[0] not in src:
            sys.exit("check_costing: break target not found: " + brk[0])
        src = src.replace(brk[0], brk[1])

    # 1. neutralise the site-password gate - it redirects to index.html before
    #    a single assertion could run.
    src, n = GATE_RE.subn("<!-- gate neutralised by check_costing.py -->", src)
    if n != 1:
        sys.exit("check_costing: could not find the site-password gate in " + PAGE)

    # 2. the stub must be parsed BEFORE the page script, or api() captures the
    #    real XMLHttpRequest and a test could reach the network.
    marker = "<script>\nvar SB="
    if marker not in src:
        sys.exit("check_costing: could not find the page script in " + PAGE)
    harness = (HARNESS.replace("__ORDER_ITEMS__", json.dumps(ORDER_ITEMS))
                      .replace("__COSTS__", json.dumps(INGREDIENT_COSTS)))
    src = src.replace(marker, harness + marker, 1)

    # 3. no network, ever: the webfont links would otherwise leave the machine
    #    and headless Chrome blocks on them until it times out.
    src = re.sub(r'<link rel="preconnect"[^>]*>\s*', '', src)
    src = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\s*', '', src)

    # 4. assertions go last, so they see the page exactly as it ships.
    src = src.replace("</body>",
                      RUNNER.replace("__ORDER_ITEM_COUNT__", str(len(ORDER_ITEMS))).replace("__PRINT_HIDE__", json.dumps(print_hide()))
                      + "</body>", 1)
    return src


RESULT_RE = re.compile(r'<div id="harnessResults">(.*?)</div>', re.S)


def run_scenario(chrome, path, scen):
    """One Chrome per scenario, harvested rather than waited on.

    --dump-dom writes the finished DOM to stdout and then, on this machine,
    the browser process does not exit. So: stream stdout to a file, poll it
    for the results div, and kill Chrome as soon as it is there. A run that
    never produces the div is a real failure, not a slow machine.
    """
    url = "file://" + path + "#" + scen
    dom = os.path.join(os.path.dirname(path), "dom-" + scen + ".html")
    err = os.path.join(os.path.dirname(path), "err-" + scen + ".txt")
    with open(dom, "w") as fo, open(err, "w") as fe:
        proc = subprocess.Popen(
            [chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--no-first-run", "--disable-extensions",
             "--disable-background-networking", "--disable-component-update",
             "--disable-default-apps", "--disable-sync",
             "--user-data-dir=" + os.path.join(os.path.dirname(path), "cd-" + scen),
             "--virtual-time-budget=8000", "--dump-dom", url],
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


def main():
    chrome = find_chrome()
    if not chrome:
        sys.exit("check_costing: no Chrome found. Set CHROME=/path/to/chrome.")
    page = build_page()
    fails, total = [], 0
    caught = 0
    if not os.environ.get('ONLY'):
        for name, old, new, scens in BREAKS:
            with tempfile.TemporaryDirectory() as td:
                path = os.path.join(td, "costing_under_test.html")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(build_page((old, new)))
                shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(td, "assets"))
                bad = False
                for scen in scens:
                    res, err = run_scenario(chrome, path, scen)
                    if res is None or res["fails"]:
                        bad = True
                if bad:
                    caught += 1
                else:
                    fails.append("break not caught: " + name)
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "costing_under_test.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
        # the page links assets/kitchen.css relatively; without this copy
        # every scenario runs unstyled and no CSS fault can be caught
        shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(td, "assets"))
        # ONLY=a,b runs just those scenarios - for a fix round, not for CI
        for scen in (os.environ['ONLY'].split(',') if os.environ.get('ONLY') else SCENARIOS):
            res, err = run_scenario(chrome, path, scen)
            if res is None:
                fails.append("%s: harness never reported\n%s" % (scen, err))
                continue
            total += len(res["log"])
            fails += ["%s: %s" % (scen, x) for x in res["fails"]]

    if fails:
        print("costing guard: %d failure(s) of %d assertions\n" % (len(fails), total))
        for x in fails:
            print("  " + x)
        print("\nsee docs/costing-bulk-entry.md, slice 1")
        return 1
    print("costing guard: clean (%d assertions, %d scenarios, %d breaks caught, %s)" % (total, len(SCENARIOS), caught, PAGE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
