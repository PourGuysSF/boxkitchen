#!/usr/bin/env python3
"""
Behaviour guard for the weekly staff schedule (tempest_schedule.html).

Slice 2's promises (scenario "mgr"): every write happens only in manager mode, as
an upsert whose method, table, on_conflict, Prefer header and body are asserted
exactly; nothing changed = no request; a double tap sends one; a failure keeps
the picker open with the reason and changes nothing on the page; a retry sends
the same upsert on the same key; a quiet reload in flight cannot paint over a
save; both text boxes measure 16px; the empty-box count is right.

Slice 1's promises: the page only ever READS; a week renders right in both the
Day and the Week view (a shift, OFF, REQUEST, Training and an empty box each
read differently, and empty never reads as OFF); the right dates sit under the
right days across a month end (Nov 29 - Dec 5, 2026) and a year end (Dec 27,
2026 - Jan 2, 2027); a retired person shows only in a week where they have a
box; text from the database is escaped; "Updated ..." shows the latest save
and hides when there is none; a failed load offers Try again.

As check_inventory.py does it: load the REAL page, neutralise the site-password
redirect, install a stub XMLHttpRequest (and a fixed clock) BEFORE the page's
own <script> parses, drive it in headless Chrome and assert on the DOM and on
every request. Nothing can leave the machine.

Chrome runs with TZ=America/Los_Angeles and the clock at 5:30 PM, when UTC is
already tomorrow: a date key built with toISOString() would land a day late.

    python3 scripts/check_schedule.py          # ONLY=ok,monthend to run a few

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
PAGE = "tempest_schedule.html"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCENARIOS = ("ok", "monthend", "yearend", "fail", "empty", "mgr", "copy", "dst", "print", "people", "peoplefail", "add", "edit", "standing")


def find_chrome():
    env = os.environ.get("CHROME")
    if env:
        return env if os.path.exists(env) else shutil.which(env)
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(n)
        if found:
            return found
    return None

# ---------------------------------------------------------------- fixtures --
# Served in the order the page asks for (crew, then sort_order).
PEOPLE = [
    {"id": 1, "location": "Tempest", "name": "Jose V.", "crew": "day", "sort_order": 10, "active": True},
    {"id": 2, "location": "Tempest", "name": "Rubidia", "crew": "day", "sort_order": 20, "active": True},
    {"id": 3, "location": "Tempest", "name": "Tom <b>&amp;</b> Co", "crew": "day", "sort_order": 30, "active": True},
    {"id": 5, "location": "Tempest", "name": "Eddy V.", "crew": "night", "sort_order": 10, "active": True},
    {"id": 6, "location": "Tempest", "name": "Pablo", "crew": "night", "sort_order": 20, "active": True},
    # retired: a box only in the week of Nov 8
    {"id": 9, "location": "Tempest", "name": "Old Timer", "crew": "night", "sort_order": 90, "active": False},
]
SHIFTS = [
    # Tuesday 11/17
    {"person_id": 1, "work_date": "2026-11-17", "kind": "shift", "shift_text": "9am-3pm", "training": False, "updated_at": "2026-11-14T23:12:00Z"},
    {"person_id": 2, "work_date": "2026-11-17", "kind": "off", "shift_text": None, "training": False, "updated_at": "2026-11-14T22:00:00Z"},
    {"person_id": 5, "work_date": "2026-11-17", "kind": "shift", "shift_text": "4pm-CL", "training": True, "updated_at": "2026-11-14T22:00:00Z"},
    {"person_id": 6, "work_date": "2026-11-17", "kind": "request", "shift_text": None, "training": False, "updated_at": "2026-11-14T22:00:00Z"},
    # Sunday 11/15: a shift with markup in it
    {"person_id": 1, "work_date": "2026-11-15", "kind": "shift", "shift_text": "10am<i>-</i>4pm & on", "training": False, "updated_at": "2026-11-14T21:00:00Z"},
    # a cleared box (kind null) is empty, and its save time still counts
    {"person_id": 3, "work_date": "2026-11-18", "kind": None, "shift_text": None, "training": False, "updated_at": "2026-11-13T21:00:00Z"},
    # week of Oct 25: history for the quick buttons
    {"person_id": 2, "work_date": "2026-10-26", "kind": "shift", "shift_text": "11am-CL", "training": False, "updated_at": "2026-10-24T20:00:00Z"},
    {"person_id": 2, "work_date": "2026-10-27", "kind": "shift", "shift_text": "11am-CL", "training": False, "updated_at": "2026-10-24T20:00:00Z"},
    {"person_id": 2, "work_date": "2026-10-28", "kind": "shift", "shift_text": "11am-CL", "training": False, "updated_at": "2026-10-24T20:00:00Z"},
    {"person_id": 6, "work_date": "2026-10-26", "kind": "shift", "shift_text": "6pm-CL", "training": False, "updated_at": "2026-10-24T20:00:00Z"},
    {"person_id": 6, "work_date": "2026-10-27", "kind": "shift", "shift_text": "6pm-CL", "training": False, "updated_at": "2026-10-24T20:00:00Z"},
    {"person_id": 5, "work_date": "2026-10-28", "kind": "shift", "shift_text": "6pm-CL", "training": False, "updated_at": "2026-10-24T20:00:00Z"},
    {"person_id": 1, "work_date": "2026-10-28", "kind": "off", "shift_text": None, "training": False, "updated_at": "2026-10-24T20:00:00Z"},
    # week of Nov 8: the retired person's box
    {"person_id": 9, "work_date": "2026-11-10", "kind": "shift", "shift_text": "5pm-CL", "training": False, "updated_at": "2026-11-07T20:00:00Z"},
]
NOTES = [
    {"location": "Tempest", "note_date": "2026-11-17", "note": "49ers <home> & party", "updated_at": "2026-11-15T01:45:00Z"},
    {"location": "Tempest", "note_date": "2026-11-19", "note": "   ", "updated_at": "2026-11-13T20:00:00Z"},
]
STANDING = [
    {"id": 1, "location": "Tempest", "label": "Trash out by 8pm", "weekdays": [0, 2, 4], "sort_order": 10, "active": True},
    {"id": 2, "location": "Tempest", "label": "Compost out", "weekdays": [1], "sort_order": 20, "active": True},
    {"id": 3, "location": "Tempest", "label": "Retired note", "weekdays": [2], "sort_order": 30, "active": False},
]
# the clock each scenario runs at, local (Los Angeles) time: y, m(0-based), d, h, min
CLOCKS = {
    "ok": [2026, 10, 17, 17, 30],        # Tue Nov 17, 5:30 PM = already Wed in UTC
    "monthend": [2026, 11, 1, 17, 30],   # Tue Dec 1
    "yearend": [2026, 11, 31, 17, 30],   # Thu Dec 31 = already 2027 in UTC
    "fail": [2026, 10, 17, 9, 0],
    "empty": [2026, 10, 17, 9, 0],
    "mgr": [2026, 10, 17, 17, 30],
    "copy": [2026, 10, 17, 17, 30],     # Tue Nov 17: Nov 22 - 28 is the empty week to fill
    "dst": [2026, 10, 1, 17, 30],       # Sun Nov 1, the day the clocks went back
    "print": [2026, 10, 17, 17, 30],    # Tue Nov 17; then on to Nov 29 - Dec 5 (month end)
    "people": [2026, 10, 17, 17, 30],   # Slice 5: People & notes, manager
    "peoplefail": [2026, 10, 17, 17, 30],
    "add": [2026, 10, 17, 17, 30],
    "edit": [2026, 10, 17, 17, 30],
    "standing": [2026, 10, 17, 17, 30],
}

GATE_RE = re.compile(r"window\.location\.replace\('index\.html'\)")

HARNESS = r"""
<script>
/* ---- test harness: installed BEFORE the page script parses ---- */
(function(){
  var SCEN=(location.hash||'#ok').slice(1);
  var FX=__FIXTURES__;
  try{localStorage.removeItem('boxkitchen_schedule_view');}catch(e){}
  /* manager mode is entered as staff do after the PIN once: the session flag, then the switch. The PIN is never typed. */
  try{if(['mgr','copy','dst','print','people','peoplefail','add','edit','standing'].indexOf(SCEN)>=0)sessionStorage.setItem('boxkitchen_mgr','1');else sessionStorage.removeItem('boxkitchen_mgr');}catch(e){}
  /* a fixed clock: new Date() and Date.now() say the scenario's moment */
  var RD=Date,c=FX.clocks[SCEN],NOW=new RD(c[0],c[1],c[2],c[3],c[4]).getTime();
  function FD(){
    if(!(this instanceof FD))return new RD(NOW).toString();
    if(!arguments.length)return new RD(NOW);
    var a=[null].concat(Array.prototype.slice.call(arguments));
    return new (Function.prototype.bind.apply(RD,a))();
  }
  FD.prototype=RD.prototype;FD.now=function(){return NOW;};FD.parse=RD.parse;FD.UTC=RD.UTC;
  window.Date=FD;

  if(SCEN==='copy'){
    /* a retired person's shift last week (not copied), a cleared box in the empty week (filled by merge),
       and a future week whose only filled box is the retired person's (never offered) */
    FX.shifts=FX.shifts.concat([
      {person_id:9,work_date:'2026-11-16',kind:'shift',shift_text:'5pm-CL',training:false,updated_at:'2026-11-14T20:00:00Z'},
      {person_id:1,work_date:'2026-11-24',kind:null,shift_text:null,training:false,updated_at:'2026-11-14T20:00:00Z'},
      {person_id:9,work_date:'2026-12-08',kind:'shift',shift_text:'5pm-CL',training:false,updated_at:'2026-11-14T20:00:00Z'}]);
  }
  if(SCEN==='edit'){
    /* Pablo: a shift Thu 11/19, OFF Fri 11/20, a cleared box Sat 11/21 (not counted) */
    FX.shifts=FX.shifts.concat([
      {person_id:6,work_date:'2026-11-19',kind:'shift',shift_text:'5pm-CL',training:false,updated_at:'2026-11-14T20:00:00Z'},
      {person_id:6,work_date:'2026-11-20',kind:'off',shift_text:null,training:false,updated_at:'2026-11-14T20:00:00Z'},
      {person_id:6,work_date:'2026-11-21',kind:null,shift_text:null,training:false,updated_at:'2026-11-14T20:00:00Z'}]);
  }
  var T={schedule_people:SCEN==='empty'?[]:FX.people,schedule_shifts:SCEN==='empty'?[]:FX.shifts,
         schedule_day_notes:SCEN==='empty'?[]:FX.notes,schedule_standing:FX.standing};
  var reqs=[],plan={schedule_people:SCEN==='fail'?['err']:[]},held=[],stamp=0;
  /* write fates, consumed in order: 'err0' no answer; 'e400' refused; 'hold' answer kept until release();
     'lost' written, then the answer is lost (onerror) */
  window.__h={scen:SCEN,reqs:reqs,fails:[],log:[],tables:T,plan:plan,nextWrite:[],
    release:function(){var h=held.splice(0);h.forEach(function(f){f();});return h.length;},
    releaseLast:function(){var f=held.pop();if(f)f();return !!f;}};

  function table(u){var m=u.match(/\/rest\/v1\/([a-z_]+)/);return m?m[1]:'';}
  function params(u){var out=[],s=u.split('?')[1]||'';s.split('&').forEach(function(kv){var i=kv.indexOf('=');if(i>0)out.push([kv.slice(0,i),decodeURIComponent(kv.slice(i+1))]);});return out;}
  function match(r,k,v){
    if(k==='select'||k==='order'||k==='limit')return true;
    if(!(k in r))return true;
    var x=r[k];
    if(v.indexOf('eq.')===0)return String(x)===v.slice(3);
    if(v.indexOf('gte.')===0)return String(x)>=v.slice(4);
    if(v.indexOf('lte.')===0)return String(x)<=v.slice(4);
    if(v.indexOf('in.(')===0)return v.slice(4,-1).split(',').indexOf(String(x))>=0;
    return true;
  }
  function Stub(){this.readyState=0;this.status=0;this.responseText='';this.timeout=0;}
  Stub.prototype.open=function(m,u){this.m=m;this.u=u;};
  Stub.prototype.setRequestHeader=function(k,v){(this.hd=this.hd||{})[k]=v;};
  Stub.prototype.send=function(body){
    var self=this,t=table(this.u),q=params(this.u);
    reqs.push({m:this.m,t:t,u:this.u,body:body,prefer:(this.hd||{}).Prefer||null});
    if(this.m==='POST'&&(t==='schedule_shifts'||t==='schedule_day_notes')){
      var wf=window.__h.nextWrite.shift()||'ok';
      var go=function(){
        if(wf==='err0'){self.onerror&&self.onerror();return;}
        if(wf==='e400'){self.status=400;self.responseText='{"message":"bad"}';self.onload&&self.onload();return;}
        var parsed=JSON.parse(body),list=Array.isArray(parsed)?parsed:[parsed],keys=t==='schedule_shifts'?['person_id','work_date']:['location','note_date'];
        var out=list.map(function(b){
          var row=T[t].filter(function(r){return keys.every(function(k){return r[k]===b[k];});})[0];
          if(!row){row={};T[t].push(row);}
          Object.keys(b).forEach(function(k){row[k]=b[k];});
          row.updated_at=new RD(Date.UTC(2026,10,18,2,0,++stamp)).toISOString();   /* the trigger's job */
          return row;
        });
        if(wf==='lost'){self.onerror&&self.onerror();return;}
        self.status=201;self.responseText=JSON.stringify(out);self.onload&&self.onload();
      };
      if(wf==='hold'){held.push(go);return;}
      setTimeout(go,5);return;
    }
    /* Slice 5: people and standing notes. PATCH id=eq.N applies the body to that row ([] if none);
       POST inserts (id = highest + 1, active unless sent). Same write fates as the box tables. */
    if((this.m==='PATCH'||this.m==='POST')&&(t==='schedule_people'||t==='schedule_standing')){
      var wf2=window.__h.nextWrite.shift()||'ok',meth=this.m;
      var go2=function(){
        if(wf2==='err0'){self.onerror&&self.onerror();return;}
        if(wf2==='e400'){self.status=400;self.responseText='{"message":"bad"}';self.onload&&self.onload();return;}
        var b=JSON.parse(body),out=[];
        if(meth==='PATCH'){
          var idp=q.filter(function(x){return x[0]==='id';})[0],id=idp?Number(idp[1].replace(/^eq\./,'')):NaN;
          var row=T[t].filter(function(r){return r.id===id;})[0];
          if(row){Object.keys(b).forEach(function(k){row[k]=b[k];});out=[row];}
        }else{
          var mx=0;T[t].forEach(function(r){if(r.id>mx)mx=r.id;});
          var nr={id:mx+1,active:true};Object.keys(b).forEach(function(k){nr[k]=b[k];});T[t].push(nr);out=[nr];
        }
        if(wf2==='lost'){self.onerror&&self.onerror();return;}
        self.status=meth==='POST'?201:200;self.responseText=JSON.stringify(out);self.onload&&self.onload();
      };
      if(wf2==='hold'){held.push(go2);return;}
      setTimeout(go2,5);return;
    }
    if(this.m!=='GET'){setTimeout(function(){self.status=405;self.responseText='[]';self.onload&&self.onload();},5);return;}
    var fate=(plan[t]||[]).shift();
    /* rows are taken when ASKED, so a held answer is stale by the time it lands */
    var rows=JSON.parse(JSON.stringify((T[t]||[]).filter(function(r){return q.every(function(p){return match(r,p[0],p[1]);});})));
    var answer=function(){
      if(fate==='err'){self.onerror&&self.onerror();return;}
      self.status=200;self.responseText=JSON.stringify(rows);self.onload&&self.onload();
    };
    if(fate==='hold'){held.push(answer);return;}
    setTimeout(answer,5);
  };
  window.XMLHttpRequest=Stub;
})();
</script>
"""

RUNNER = r"""
<script>
(function(){
  var H=window.__h,F=H.fails;
  function ok(name,cond,extra){if(!cond)F.push(name+(extra!=null?' :: '+extra:''));H.log.push((cond?'PASS ':'FAIL ')+name);}
  function byId(id){return document.getElementById(id);}
  function all(sel,root){return Array.prototype.slice.call((root||document).querySelectorAll(sel));}
  function txt(el){return el?el.textContent.replace(/\s+/g,' ').trim():'';}
  function writes(){return H.reqs.filter(function(r){return r.m!=='GET';});}
  function reads(t){return H.reqs.filter(function(r){return r.m==='GET'&&(!t||r.t===t);});}
  function label(){return txt(byId('weekLabel'));}
  function strip(){return all('#dayStrip .sched-day').map(function(b){return txt(b.querySelector('.dd'));});}
  function dayHead(){return txt(document.querySelector('.sched-dayhead'));}
  function dayRows(){return all('.sched-row').map(function(r){return {name:txt(r.querySelector('.sched-name')),box:r.querySelector('.sched-box')};});}
  function rowFor(n){return dayRows().filter(function(r){return r.name===n;})[0];}
  function notes(){return all('.sched-note').map(txt);}
  function crews(){return all('.cat-label').map(txt);}
  function heads(){return all('#appBody .sched-grid thead th').slice(1);}
  function gridRow(n){return all('#appBody .sched-grid tbody tr').filter(function(tr){return txt(tr.querySelector('th'))===n;})[0];}
  function cells(n){var r=gridRow(n);return r?all('td',r):[];}
  function updated(){return txt(byId('updatedLine'));}
  function expectUpdated(iso){var d=new Date(iso),h=d.getHours(),ap=h<12?'AM':'PM';h=h%12||12;
    return 'Updated '+['Sun','Mon','Tue','Wed','Thu','Fri','Sat'][d.getDay()]+' '+h+':'+String(d.getMinutes()).padStart(2,'0')+' '+ap;}
  function isEmptyBox(el){var s=el&&el.querySelector('.sched-empty');return !!s&&s.getAttribute('aria-label')==='not scheduled yet'&&!/OFF/.test(el.textContent);}

  var steps=[];
  function step(fn){steps.push(fn);}
  function run(){
    if(!steps.length){
      if(['mgr','copy','dst','people','peoplefail','add','edit','standing'].indexOf(H.scen)<0)ok(H.scen+': no request but GET, ever',writes().length===0,JSON.stringify(writes()));
      var out=document.createElement('div');out.id='harnessResults';
      out.textContent=JSON.stringify({scen:H.scen,fails:F,log:H.log});
      document.body.appendChild(out);return;
    }
    var fn=steps.shift(),wait=0;
    try{wait=fn();}catch(e){F.push('threw in step: '+(e&&e.message));}
    setTimeout(run,typeof wait==='number'?wait:0);
  }
  /* wrap the page at phone width, as the other guards do */
  document.body.style.width='390px';

  if(H.scen==='ok'){
    step(function(){return 200;});
    step(function(){
      ok('ok: the week is Sunday to Saturday',label()==='Nov 15 – 21, 2026',label());
      ok('ok: opens on Day view',byId('viewDayBtn').classList.contains('active')&&!byId('viewWeekBtn').classList.contains('active'));
      ok('ok: the day strip is the seven dates',strip().join(',')==='15,16,17,18,19,20,21',strip().join(','));
      var act=all('#dayStrip .sched-day.active'),tod=all('#dayStrip .sched-day.today');
      ok('ok: today is chosen and marked, in local time (5:30 PM is not tomorrow)',act.length===1&&tod.length===1&&act[0]===tod[0]&&txt(act[0].querySelector('.dd'))==='17');
      ok('ok: the day heading',dayHead()==='TUESDAY · MARTES · 11/17',dayHead());
      ok('ok: standing note on its day, day note escaped; other days\' and retired notes absent',
         notes().join('|')==='Trash out by 8pm|49ers <home> & party',notes().join('|'));
      ok('ok: day crew then night crew',crews().join('|')==='DAY CREW|NIGHT CREW',crews().join('|'));
      ok('ok: people in order; retired person absent this week',
         dayRows().map(function(r){return r.name;}).join('|')==='Jose V.|Rubidia|Tom <b>&amp;</b> Co|Eddy V.|Pablo',dayRows().map(function(r){return r.name;}).join('|'));
      ok('ok: a name with markup is text, not markup',all('.sched-name b').length===0);
      var j=rowFor('Jose V.').box,r=rowFor('Rubidia').box,e=rowFor('Eddy V.').box,p=rowFor('Pablo').box,t=rowFor('Tom <b>&amp;</b> Co').box;
      ok('ok: a shift reads as its text, in ink',txt(j)==='9am-3pm'&&!!j.querySelector('.sched-shift'));
      ok('ok: OFF reads OFF, grey',txt(r)==='OFF'&&!!r.querySelector('.sched-off'));
      ok('ok: OFF is grey, the shift is ink',getComputedStyle(r.querySelector('.sched-off')).color!==getComputedStyle(j.querySelector('.sched-shift')).color);
      ok('ok: REQUEST reads REQUEST, on the highlighter',txt(p)==='REQUEST'&&getComputedStyle(p.querySelector('.sched-req')).backgroundColor!=='rgba(0, 0, 0, 0)');
      ok('ok: Training is a word under the shift',txt(e)==='4pm-CLTRAINING'&&!!e.querySelector('.sched-shift + .sched-train'));
      ok('ok: an empty box reads — and says "not scheduled yet", never OFF',isEmptyBox(t)&&txt(t)==='—',t&&t.innerHTML);
      ok('ok: "Updated" is the latest save, notes included, in local time',updated()===expectUpdated('2026-11-15T01:45:00Z'),updated());
      var q=reads('schedule_shifts')[0];
      ok('ok: shifts asked for by every person (retired too) and this week\'s dates',
         !!q&&/person_id=in\.\(1,2,3,5,6,9\)/.test(q.u)&&/work_date=gte\.2026-11-15/.test(q.u)&&/work_date=lte\.2026-11-21/.test(q.u),q&&q.u);
      ok('ok: every read is Tempest\'s',reads().filter(function(r){return r.t!=='schedule_shifts';}).every(function(r){return /location=eq\.Tempest/.test(r.u);}));
      ok('ok: standing notes read active only',/active=eq\.true/.test(reads('schedule_standing')[0].u));
      ok('ok (staff): no box or note buttons anywhere',all('.sched-boxbtn,.sched-cellbtn,.sched-notebtn').length===0);
      ok('ok (staff): no empty-box count',getComputedStyle(byId('mgrCount')).display==='none'&&txt(byId('mgrCount'))==='');
      ok('ok (staff): no People & notes button, nor the screen',!byId('peopleBtn')&&byId('peopleSlot').innerHTML===''&&getComputedStyle(byId('peopleView')).display==='none');
      ok('ok (staff): no drag list',all('.sched-pv-list').length===0);
      ok('ok (staff): exactly Slice 1\'s four reads, no four-week read',reads().length===4&&!reads().some(function(r){return /kind=eq\.shift/.test(r.u);}),reads().map(function(r){return r.t;}).join());
      all('#dayStrip .sched-day')[3].click();
    });
    step(function(){
      ok('ok: picking Wednesday shows Wednesday',dayHead()==='WEDNESDAY · MIERCOLES · 11/18',dayHead());
      ok('ok: a cleared box (kind null) is empty, not OFF',isEmptyBox(rowFor('Tom <b>&amp;</b> Co').box));
      ok('ok: a blank day note shows nothing',notes().length===0,notes().join('|'));
      all('#dayStrip .sched-day')[0].click();
    });
    step(function(){
      var j=rowFor('Jose V.').box;
      ok('ok: shift text with markup is escaped',txt(j)==='10am<i>-</i>4pm & on'&&!j.querySelector('i'),j.innerHTML);
      byId('viewWeekBtn').click();
    });
    step(function(){
      var v=null;try{v=localStorage.getItem('boxkitchen_schedule_view');}catch(e){}
      ok('ok: Week view is remembered on this device',v==='week',v);
      ok('ok: the day strip hides in Week view',getComputedStyle(byId('dayStrip')).display==='none');
      var h=heads().map(txt);
      ok('ok: column headers, English + Spanish + date',h.join('|')==='SUNDAYDOMINGO11/15|MONDAYLUNES11/16|TUESDAYMARTES11/17|WEDNESDAYMIERCOLES11/18|THURSDAYJUEVES11/19|FRIDAYVIERNES11/20|SATURDAYSABADO11/21',h.join('|'));
      ok('ok: only today\'s column header is filled',heads().filter(function(x){return x.classList.contains('today');}).map(txt).join()==='TUESDAYMARTES11/17');
      ok('ok: the name column is pinned',getComputedStyle(document.querySelector('#appBody .sched-grid .sticky')).position==='sticky');
      ok('ok: the grid scrolls inside its box, not the page',document.querySelector('#appBody .sched-gridwrap').scrollWidth>document.querySelector('#appBody .sched-gridwrap').clientWidth&&document.documentElement.scrollWidth<=window.innerWidth+1,
         document.querySelector('#appBody .sched-gridwrap').scrollWidth+' / '+document.documentElement.scrollWidth);
      ok('ok: Jose\'s week: Sun escaped shift, Tue shift',txt(cells('Jose V.')[0])==='10am<i>-</i>4pm & on'&&txt(cells('Jose V.')[2])==='9am-3pm');
      ok('ok: week Tue column: OFF / REQUEST / Training',txt(cells('Rubidia')[2])==='OFF'&&txt(cells('Pablo')[2])==='REQUEST'&&txt(cells('Eddy V.')[2])==='4pm-CLTRAINING');
      ok('ok: an empty box in Week is an empty box labelled "not scheduled yet"',isEmptyBox(cells('Rubidia')[0])&&txt(cells('Rubidia')[0])==='');
      ok('ok: retired person absent from Week too',!gridRow('Old Timer'));
      ok('ok: standing notes on their days only',cells('Trash out by 8pm').map(txt).join('|')==='Trash out by 8pm||Trash out by 8pm||Trash out by 8pm||'&&cells('Compost out').map(txt).join('|')==='|Compost out|||||');
      ok('ok (staff): no buttons in Week either',all('.sched-boxbtn,.sched-cellbtn,.sched-notebtn').length===0);
      ok('ok: day notes row, escaped, blank shows nothing',cells('Games & events').map(txt).join('|')==='||49ers <home> & party||||'&&!document.querySelector('#appBody .sched-grid td home'),cells('Games & events').map(txt).join('|'));
      document.querySelectorAll('.date-arrow')[0].click();
    });
    step(function(){return 100;});
    step(function(){
      ok('ok: ◀ goes back a week',label()==='Nov 8 – 14, 2026',label());
      ok('ok: the retired person shows in a week where they have a box',txt(cells('Old Timer')[2])==='5pm-CL');
      ok('ok: "Updated" follows the week shown',updated()===expectUpdated('2026-11-07T20:00:00Z'),updated());
      document.querySelectorAll('.date-arrow')[0].click();
    });
    step(function(){return 100;});
    step(function(){
      ok('ok: a week with no saves hides "Updated"',updated()==='',updated());
      ok('ok: an empty week still lists the active people, every box empty',cells('Jose V.').length===7&&cells('Jose V.').every(isEmptyBox)&&!gridRow('Old Timer'));
      byId('viewDayBtn').click();
      byId('thisWeekLink').click();
    });
    step(function(){return 100;});
    step(function(){
      ok('ok: This week returns to today',label()==='Nov 15 – 21, 2026'&&dayHead()==='TUESDAY · MARTES · 11/17',label()+' / '+dayHead());
      all('#dayStrip .sched-day')[5].click();
      H.before=reads().length;
      document.dispatchEvent(new Event('visibilitychange'));
    });
    step(function(){return 100;});
    step(function(){
      ok('ok: coming back to the page reloads the week',reads().length>=H.before+4,reads().length+' vs '+H.before);
      ok('ok: ...and keeps the view and the day',byId('viewDayBtn').classList.contains('active')&&dayHead()==='FRIDAY · VIERNES · 11/20',dayHead());
      document.querySelectorAll('.date-arrow')[1].click();
    });
    step(function(){return 100;});
    step(function(){
      ok('ok: ▶ keeps the same weekday',label()==='Nov 22 – 28, 2026'&&dayHead()==='FRIDAY · VIERNES · 11/27',label()+' / '+dayHead());
      ok('ok (staff): no copy button on an empty future week, nor in the HTML at all',!byId('copyBtn')&&byId('copyWrap').innerHTML===''&&getComputedStyle(byId('copyWrap')).display==='none');
      ok('ok (staff): never a copy read (one per week shown, no wider range)',!reads('schedule_shifts').some(function(r){return /work_date=gte\.2026-11-15&work_date=lte\.2026-11-28/.test(r.u);}));
      byId('mgrSwitch').click();
      ok('ok: Manager asks for the PIN',byId('pinModal').classList.contains('show'));
      ok('ok: the PIN box renders at 16px or more',parseFloat(getComputedStyle(byId('pinInput')).fontSize)>=16,getComputedStyle(byId('pinInput')).fontSize);
    });
  }


  if(H.scen==='mgr'){
    var T=H.tables;
    function body(r){return r?JSON.parse(r.body):null;}
    function same(a,b){function k(o){return JSON.stringify(o,Object.keys(o||{}).sort());}return k(a)===k(b);}
    function posts(){return writes();}
    function lastPost(){var w=writes();return w[w.length-1];}
    var PREFER='resolution=merge-duplicates,return=representation';
    function isUpsert(r,t,conflict){return !!r&&r.m==='POST'&&r.t===t&&r.u.split('?')[1]==='on_conflict='+conflict&&r.prefer===PREFER;}
    function box(n){var r=rowFor(n);return r&&r.box;}
    function open(n){var b=box(n);b&&b.click();}
    function picks(){return all('#boxPicks .sched-pick').map(txt);}
    function pressed(){return all('#boxPicks .sched-pick').filter(function(b){return b.getAttribute('aria-pressed')==='true';}).map(txt);}
    function tap(label){var b=all('#boxPicks .sched-pick').filter(function(x){return txt(x)===label;})[0];b&&b.click();return !!b;}
    function modalOpen(id){return byId(id).classList.contains('show');}
    function other(v){var i=byId('boxOther');i.value=v;i.dispatchEvent(new Event('input'));}
    function rowsFor(pid,d){return T.schedule_shifts.filter(function(r){return r.person_id===pid&&r.work_date===d;});}
    var D='2026-11-17',n0;
    step(function(){return 200;});
    step(function(){
      ok('mgr: staff view first, no write and no four-week read',all('.sched-boxbtn').length===0&&!reads().some(function(r){return /kind=eq\.shift/.test(r.u);}));
      byId('mgrSwitch').click();
      ok('mgr: the session flag unlocks without the PIN box',!byId('pinModal').classList.contains('show')&&byId('mgrSwitch').classList.contains('on'));
      return 50;
    });
    step(function(){
      var q=reads().filter(function(r){return /kind=eq\.shift/.test(r.u);});
      ok('mgr: one four-week read, this week and the three before',q.length===1&&/work_date=gte\.2026-10-25/.test(q[0].u)&&/work_date=lte\.2026-11-21/.test(q[0].u)&&/person_id=in\.\(1,2,3,5,6,9\)/.test(q[0].u),q.map(function(r){return r.u;}).join(' '));
      ok('mgr: every box in Day is a button, labelled',dayRows().every(function(r){return r.box.tagName==='BUTTON';})&&box('Pablo').getAttribute('aria-label')==='Change Pablo, Tuesday 11/17');
      ok('mgr: the empty-box count (5 active × 7, 5 filled)',txt(byId('mgrCount'))==='30 boxes not filled yet',txt(byId('mgrCount')));
      ok('mgr: a Games & events line in manager mode',/^Games & events: 49ers <home> & party$/.test(txt(document.querySelector('.sched-notebtn'))),txt(document.querySelector('.sched-notebtn')));
      n0=writes().length;
      open('Jose V.');
    });
    step(function(){
      ok('mgr: the picker title and what the box says now',txt(byId('boxTitle'))==='Jose V. · Tuesday · Martes 11/17'&&txt(byId('boxNow'))==='Now: 9am-3pm',txt(byId('boxTitle'))+' / '+txt(byId('boxNow')));
      ok('mgr: quick buttons, day crew: four-week favourites first, topped up from the defaults, 8 at most',
         picks().join('|')==='OFF|REQUEST|11am-CL|9am-3pm|10am<i>-</i>4pm & on|10am-5pm|10am-3pm|10am-4pm|9am-2pm|9:30am-3pm',picks().join('|'));
      ok('mgr: the current value starts selected',pressed().join()==='9am-3pm',pressed().join());
      var o=byId('boxOther'),n=byId('noteInput');
      ok('mgr: the Other box renders at 16px or more',parseFloat(getComputedStyle(o).fontSize)>=16,getComputedStyle(o).fontSize);
      ok('mgr: Other box attributes',o.maxLength===20&&o.getAttribute('autocomplete')==='off'&&o.getAttribute('autocapitalize')==='off');
      byId('boxSave').click();
    });
    step(function(){return 30;});
    step(function(){
      ok('mgr: nothing changed + Save = no request, picker closes',writes().length===n0&&!modalOpen('boxModal'));
      open('Tom <b>&amp;</b> Co');
    });
    step(function(){
      ok('mgr: an empty box: "Now: empty", nothing selected, Clear disabled',txt(byId('boxNow'))==='Now: empty'&&pressed().length===0&&byId('boxClear').disabled);
      ok('mgr: Training is unusable with nothing selected',byId('boxTrain').disabled);
      byId('boxSave').click();
    });
    step(function(){return 30;});
    step(function(){
      ok('mgr: an empty box + Save with nothing picked = no request',writes().length===n0&&!modalOpen('boxModal'));
      open('Tom <b>&amp;</b> Co');tap('11am-CL');
      ok('mgr: tapping selects, by fill',pressed().join()==='11am-CL'&&getComputedStyle(all('#boxPicks .sched-pick')[2]).backgroundColor!==getComputedStyle(all('#boxPicks .sched-pick')[0]).backgroundColor);
      ok('mgr: a tap alone saves nothing',writes().length===n0);
      byId('boxSave').click();
    });
    step(function(){return 50;});
    step(function(){
      var r=lastPost();
      ok('mgr: a quick shift is one upsert on (person_id, work_date)',writes().length===n0+1&&isUpsert(r,'schedule_shifts','person_id,work_date'),JSON.stringify(r));
      ok('mgr: ...whose body is exactly the box',same(body(r),{person_id:3,work_date:D,kind:'shift',shift_text:'11am-CL',training:false}),r&&r.body);
      ok('mgr: ...and never updated_at',r&&!('updated_at' in body(r)));
      ok('mgr: the box shows it, the picker closed, a toast',txt(box('Tom <b>&amp;</b> Co'))==='11am-CL'&&!modalOpen('boxModal')&&/Saved/.test(txt(byId('toast'))));
      ok('mgr: the count drops by one',txt(byId('mgrCount'))==='29 boxes not filled yet',txt(byId('mgrCount')));
      ok('mgr: "Updated" moves to the save',updated()===expectUpdated(T.schedule_shifts.filter(function(x){return x.person_id===3&&x.work_date===D;})[0].updated_at),updated());
      open('Rubidia');
    });
    step(function(){
      ok('mgr: OFF starts selected; Training unusable on OFF',pressed().join()==='OFF'&&byId('boxTrain').disabled);
      tap('REQUEST');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: REQUEST payload',same(body(lastPost()),{person_id:2,work_date:D,kind:'request',shift_text:null,training:false}),lastPost().body);
      ok('mgr: REQUEST reads REQUEST',txt(box('Rubidia'))==='REQUEST');
      open('Rubidia');tap('OFF');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: OFF payload',same(body(lastPost()),{person_id:2,work_date:D,kind:'off',shift_text:null,training:false}),lastPost().body);
      ok('mgr: one row for the box after three saves',rowsFor(2,D).length===1);
      open('Pablo');
    });
    step(function(){
      ok('mgr: quick buttons, night crew',picks().join('|')==='OFF|REQUEST|6pm-CL|4pm-CL|5pm-CL|10am-4pm|4:30pm-CL|4pm-10',picks().join('|'));
      tap('6pm-CL');
      ok('mgr: Training usable once a shift is picked',!byId('boxTrain').disabled);
      byId('boxTrain').click();
      ok('mgr: Training on is a fill, aria-pressed',byId('boxTrain').getAttribute('aria-pressed')==='true');
      tap('OFF');
      ok('mgr: choosing OFF turns Training off',byId('boxTrain').getAttribute('aria-pressed')==='false'&&byId('boxTrain').disabled);
      tap('6pm-CL');byId('boxTrain').click();byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: shift + Training payload',same(body(lastPost()),{person_id:6,work_date:D,kind:'shift',shift_text:'6pm-CL',training:true}),lastPost().body);
      ok('mgr: Training reads under the shift',txt(box('Pablo'))==='6pm-CLTRAINING');
      open('Jose V.');other('4 pm-cl');
      ok('mgr: typing in Other selects it (quick buttons let go)',pressed().length===0);
      var e=new KeyboardEvent('keydown',{key:'Enter',bubbles:true});byId('boxOther').dispatchEvent(e);return 50;
    });
    step(function(){
      ok('mgr: Other "4 pm-cl" saves as 4pm-CL (Enter = Save)',same(body(lastPost()),{person_id:1,work_date:D,kind:'shift',shift_text:'4pm-CL',training:false}),lastPost().body);
      open('Eddy V.');
      ok('mgr: a box with Training opens with Training on',byId('boxTrain').getAttribute('aria-pressed')==='true'&&pressed().join()==='4pm-CL');
      other('10 AM – 4 PM');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: Other "10 AM – 4 PM" saves as 10am-4pm, Training kept',same(body(lastPost()),{person_id:5,work_date:D,kind:'shift',shift_text:'10am-4pm',training:true}),lastPost().body);
      open('Tom <b>&amp;</b> Co');other(' Off ');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: Other "Off" saves as kind off, not a shift',same(body(lastPost()),{person_id:3,work_date:D,kind:'off',shift_text:null,training:false}),lastPost().body);
      ok('mgr: ...and reads OFF in grey',!!box('Tom <b>&amp;</b> Co').querySelector('.sched-off'));
      open('Tom <b>&amp;</b> Co');other('REQUEST');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: Other "REQUEST" saves as kind request',same(body(lastPost()),{person_id:3,work_date:D,kind:'request',shift_text:null,training:false}),lastPost().body);
      open('Tom <b>&amp;</b> Co');
      ok('mgr: Clear usable on a filled box',!byId('boxClear').disabled);
      byId('boxClear').click();return 50;
    });
    step(function(){
      ok('mgr: Clear sends kind null (the row stays, no delete)',same(body(lastPost()),{person_id:3,work_date:D,kind:null,shift_text:null,training:false})&&isUpsert(lastPost(),'schedule_shifts','person_id,work_date'),lastPost().body);
      ok('mgr: a cleared box reads empty, not OFF',isEmptyBox(box('Tom <b>&amp;</b> Co'))&&rowsFor(3,D).length===1&&rowsFor(3,D)[0].kind===null);
      ok('mgr: the count counts it again',txt(byId('mgrCount'))==='30 boxes not filled yet',txt(byId('mgrCount')));
      /* double tap while in flight */
      n0=writes().length;H.nextWrite.push('hold');
      open('Jose V.');tap('10am-5pm');byId('boxSave').click();byId('boxSave').click();saveBox();
    });
    step(function(){return 30;});
    step(function(){
      ok('mgr: double tap while saving sends exactly one request',writes().length===n0+1,writes().length-n0);
      ok('mgr: buttons disabled while saving',byId('boxSave').disabled&&byId('boxClear').disabled&&all('#boxPicks button').every(function(b){return b.disabled;}));
      byId('boxModal').click();
      ok('mgr: the backdrop cannot close a save in flight',modalOpen('boxModal'));
      H.release();return 30;
    });
    step(function(){
      ok('mgr: the held save lands',txt(box('Jose V.'))==='10am-5pm'&&!modalOpen('boxModal'));
      /* failure: no answer */
      H.nextWrite.push('err0');n0=writes().length;
      open('Rubidia');tap('9am-2pm');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: no answer: picker stays open with the reason',modalOpen('boxModal')&&txt(byId('boxErr'))==='No answer. Check the wifi and try again.'&&byId('boxErr').classList.contains('show'));
      ok('mgr: ...the box on the page unchanged',txt(box('Rubidia'))==='OFF');
      ok('mgr: ...the buttons work again',!byId('boxSave').disabled&&pressed().join()==='9am-2pm');
      H.firstFail=writes()[n0];
      H.nextWrite.push('e400');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr: refused: the error status is shown',modalOpen('boxModal')&&txt(byId('boxErr'))==='Not saved (error 400). Try again.',txt(byId('boxErr')));
      ok('mgr: ...the box on the page still unchanged',txt(box('Rubidia'))==='OFF');
      byId('boxSave').click();return 50;
    });
    step(function(){
      var r=lastPost(),f=H.firstFail;
      ok('mgr: the retry is the same upsert on the same key',!!f&&r.u===f.u&&r.body===f.body&&r.prefer===f.prefer);
      ok('mgr: ...and the box is one row',rowsFor(2,D).length===1&&rowsFor(2,D)[0].shift_text==='9am-2pm'&&txt(box('Rubidia'))==='9am-2pm');
      ok('mgr: the error line is gone after a save',!byId('boxErr').classList.contains('show'));
      /* the quiet-reload race: a reload asks for shifts (stale), a save lands, the stale answer arrives */
      H.plan.schedule_shifts=['hold'];
      document.dispatchEvent(new Event('visibilitychange'));return 30;
    });
    step(function(){
      open('Pablo');tap('5pm-CL');byId('boxSave').click();return 50;
    });
    step(function(){
      ok('mgr (race): the save shows',txt(box('Pablo'))==='5pm-CLTRAINING');
      H.release();return 50;
    });
    step(function(){
      ok('mgr (race): the reload\'s older answer cannot paint over the save',txt(box('Pablo'))==='5pm-CLTRAINING',txt(box('Pablo')));
      /* day notes */
      n0=writes().length;
      document.querySelector('.sched-notebtn').click();
    });
    step(function(){
      var n=byId('noteInput');
      ok('mgr: the note picker opens on the day with its note',modalOpen('noteModal')&&txt(byId('noteTitle'))==='Games & events · Tuesday 11/17'&&n.value==='49ers <home> & party');
      ok('mgr: the note box renders at 16px or more',parseFloat(getComputedStyle(n).fontSize)>=16,getComputedStyle(n).fontSize);
      ok('mgr: note box maxlength 60',n.maxLength===60);
      all('#notePicks .sched-pick').filter(function(b){return txt(b)==='Football';})[0].click();
      ok('mgr: a quick word adds to the text and saves nothing',n.value==='49ers <home> & party Football '&&writes().length===n0);
      n.value='  49ers   home 1:25 ';byId('noteSave').click();return 50;
    });
    step(function(){
      var r=lastPost();
      ok('mgr: a day note is one upsert on (location, note_date), tidied',isUpsert(r,'schedule_day_notes','location,note_date')&&same(body(r),{location:'Tempest',note_date:D,note:'49ers home 1:25'}),JSON.stringify(r));
      ok('mgr: the note shows',txt(document.querySelector('.sched-notebtn'))==='Games & events: 49ers home 1:25');
      document.querySelector('.sched-notebtn').click();byId('noteSave').click();return 30;
    });
    step(function(){
      ok('mgr: an unchanged note + Save = no request',writes().length===n0+1&&!modalOpen('noteModal'));
      document.querySelector('.sched-notebtn').click();byId('noteClear').click();return 50;
    });
    step(function(){
      ok('mgr: Clear sends an empty note',same(body(lastPost()),{location:'Tempest',note_date:D,note:''}),lastPost().body);
      ok('mgr: an empty note offers "+ Add game or event"',txt(document.querySelector('.sched-notebtn'))==='+ Add game or event');
      /* the quick-word space: tap a word, then type where the caret is, as a keyboard would */
      document.querySelector('.sched-notebtn').click();
    });
    step(function(){
      var n=byId('noteInput');
      all('#notePicks .sched-pick').filter(function(b){return txt(b)==='49ers home';})[0].click();
      ok('mgr: a quick word on an empty note ends with one space, caret at the end',n.value==='49ers home '&&n.selectionStart===n.value.length&&n.selectionEnd===n.value.length,JSON.stringify(n.value));
      n.setRangeText('1:25',n.selectionStart,n.selectionEnd,'end');
      byId('noteSave').click();return 50;
    });
    step(function(){
      ok('mgr: quick word + typed "1:25" saves as "49ers home 1:25"',same(body(lastPost()),{location:'Tempest',note_date:D,note:'49ers home 1:25'}),lastPost().body);
      document.querySelector('.sched-notebtn').click();byId('noteClear').click();return 50;
    });
    step(function(){
      ok('mgr: the note is cleared again',txt(document.querySelector('.sched-notebtn'))==='+ Add game or event');
      H.nextWrite.push('err0');
      document.querySelector('.sched-notebtn').click();byId('noteInput').value='Event';byId('noteSave').click();return 50;
    });
    step(function(){
      ok('mgr: a failed note save keeps its picker open with the reason',modalOpen('noteModal')&&txt(byId('noteErr'))==='No answer. Check the wifi and try again.'&&txt(document.querySelector('.sched-notebtn'))==='+ Add game or event');
      byId('noteModal').click();
      ok('mgr: the backdrop closes a picker that is not saving',!modalOpen('noteModal'));
      byId('viewWeekBtn').click();
    });
    step(function(){
      var cb=all('.sched-cellbtn');
      ok('mgr: Week: a button per box (5 × 7) and per day note (7)',cb.length===42,cb.length);
      ok('mgr: Week buttons at least 44px high',cb.every(function(b){return b.getBoundingClientRect().height>=44;}),Math.min.apply(null,cb.map(function(b){return b.getBoundingClientRect().height;})));
      ok('mgr: Week box button labelled',cells('Pablo')[2].querySelector('button').getAttribute('aria-label')==='Change Pablo, Tuesday 11/17');
      cells('Pablo')[0].querySelector('button').click();
    });
    step(function(){
      ok('mgr: a Week box opens the picker for that day',txt(byId('boxTitle'))==='Pablo · Sunday · Domingo 11/15');
      byId('boxModal').click();
      document.querySelectorAll('.date-arrow')[0].click();return 100;
    });
    step(function(){
      ok('mgr: a retired person\'s box is tappable in the week they show',!!cells('Old Timer')[2]&&!!cells('Old Timer')[2].querySelector('button'));
      ok('mgr: the count is active people only',txt(byId('mgrCount'))==='35 boxes not filled yet',txt(byId('mgrCount')));
      byId('mgrSwitch').click();
    });
    step(function(){
      ok('mgr: Manager off: no buttons, no count',all('.sched-boxbtn,.sched-cellbtn,.sched-notebtn').length===0&&getComputedStyle(byId('mgrCount')).display==='none');
      ok('mgr: every write was an upsert to the two box tables',writes().every(function(r){return r.m==='POST'&&(isUpsert(r,'schedule_shifts','person_id,work_date')||isUpsert(r,'schedule_day_notes','location,note_date'));}));
    });
  }


  if(H.scen==='copy'||H.scen==='dst'){
    var T=H.tables;
    function body(r){return r?JSON.parse(r.body):null;}
    function same(a,b){function k(o){return JSON.stringify(o,Object.keys(o||{}).sort());}return k(a)===k(b);}
    function sameSet(a,b){if(!Array.isArray(a)||a.length!==b.length)return false;var x=a.map(function(o){return JSON.stringify(o,Object.keys(o).sort());}).sort(),y=b.map(function(o){return JSON.stringify(o,Object.keys(o).sort());}).sort();return x.join('\n')===y.join('\n');}
    var PREFER='resolution=merge-duplicates,return=representation';
    function isUpsert(r,t,conflict){return !!r&&r.m==='POST'&&r.t===t&&r.u.split('?')[1]==='on_conflict='+conflict&&r.prefer===PREFER;}
    function posts(){return writes();}
    function lastPost(){var w=writes();return w[w.length-1];}
    function modalOpen(id){return byId(id).classList.contains('show');}
    function copyBtn(){return byId('copyBtn');}
    function info(){return txt(byId('copyInfo'));}
    function box(n){var r=rowFor(n);return r&&r.box;}
    function rowsFor(pid,d){return T.schedule_shifts.filter(function(r){return r.person_id===pid&&r.work_date===d;});}
    function arrow(i){document.querySelectorAll('.date-arrow')[i].click();return 100;}
    function inWeek(d){return d>='2026-11-22'&&d<='2026-11-28';}
    /* put Nov 22 - 28 back to empty (the cleared Jose V. box included) and reload quietly */
    function resetWeek(){
      for(var i=T.schedule_shifts.length-1;i>=0;i--)if(inWeek(T.schedule_shifts[i].work_date))T.schedule_shifts.splice(i,1);
      T.schedule_shifts.push({person_id:1,work_date:'2026-11-24',kind:null,shift_text:null,training:false,updated_at:'2026-11-14T20:00:00Z'});
      document.dispatchEvent(new Event('visibilitychange'));return 100;
    }
    var READY='Fill Nov 22 – 28 with Nov 15 – 21: 3 shifts and 1 OFF.';
    var EXPECT=[
      {person_id:1,work_date:'2026-11-22',kind:'shift',shift_text:'10am<i>-</i>4pm & on',training:false},
      {person_id:1,work_date:'2026-11-24',kind:'shift',shift_text:'9am-3pm',training:false},
      {person_id:2,work_date:'2026-11-24',kind:'off',shift_text:null,training:false},
      {person_id:5,work_date:'2026-11-24',kind:'shift',shift_text:'4pm-CL',training:false}];
    var p0,firstFail;
  }

  if(H.scen==='copy'){
    step(function(){return 200;});
    step(function(){
      ok('copy (staff): no copy button on a started week',!copyBtn()&&byId('copyWrap').innerHTML==='');
      byId('mgrSwitch').click();return 50;
    });
    step(function(){
      ok('copy: not offered on a started week (Nov 15 – 21)',label()==='Nov 15 – 21, 2026'&&!copyBtn()&&getComputedStyle(byId('copyWrap')).display==='none');
      arrow(0);return 100;
    });
    step(function(){arrow(0);return 100;});
    step(function(){
      ok('copy: not offered on a past empty week (Nov 1 – 7)',label()==='Nov 1 – 7, 2026'&&!copyBtn()&&txt(byId('mgrCount'))==='35 boxes not filled yet',label()+' / '+txt(byId('mgrCount')));
      byId('thisWeekLink').click();return 100;
    });
    step(function(){
      H.plan.schedule_shifts=['hold'];arrow(1);return 50;
    });
    step(function(){
      ok('copy: not offered while the next week is loading (nor the old count)',label()==='Nov 22 – 28, 2026'&&!copyBtn()&&getComputedStyle(byId('mgrCount')).display==='none');
      H.release();return 100;
    });
    step(function(){
      var b=copyBtn();
      ok('copy: offered on Nov 22 – 28, labelled, even with a cleared box in it',!!b&&txt(b)==='Copy last week (Nov 15 – 21)',b&&txt(b));
      ok('copy: the count counts the cleared box as empty',txt(byId('mgrCount'))==='35 boxes not filled yet',txt(byId('mgrCount')));
      ok('copy: the button is at least 44px high and not tomato',!!b&&b.getBoundingClientRect().height>=44&&getComputedStyle(b).backgroundColor!==getComputedStyle(byId('copyGo')).backgroundColor);
      byId('viewWeekBtn').click();
    });
    step(function(){
      ok('copy: offered in Week view too',!!copyBtn());
      byId('viewDayBtn').click();
      H.plan.schedule_shifts=['err'];arrow(1);return 100;
    });
    step(function(){
      ok('copy: not offered after a failed load',!!document.querySelector('.sched-err')&&!copyBtn()&&getComputedStyle(byId('mgrCount')).display==='none');
      document.querySelector('.sched-err button').click();return 100;
    });
    step(function(){
      var b=copyBtn();
      ok('copy: Nov 29 – Dec 5 is offered (from Nov 22 – 28)',label()==='Nov 29 – Dec 5, 2026'&&!!b&&txt(b)==='Copy last week (Nov 22 – 28)',b&&txt(b));
      p0=posts().length;b&&b.click();return 50;
    });
    step(function(){
      ok('copy: "Nothing to copy" when last week has no shift or OFF; Copy disabled',modalOpen('copyModal')&&info()==='Nothing to copy: Nov 22 – 28 has no shifts or OFF.'&&byId('copyGo').disabled,info());
      byId('copyGo').click();
      ok('copy: ...and pressing it writes nothing',posts().length===p0);
      byId('copyCancel').click();
      arrow(1);return 100;
    });
    step(function(){
      ok('copy: not offered on a future week whose only filled box is a retired person\'s',label()==='Dec 6 – 12, 2026'&&!copyBtn());
      arrow(0);return 100;
    });
    step(function(){arrow(0);return 100;});
    step(function(){
      ok('copy: back on Nov 22 – 28',label()==='Nov 22 – 28, 2026'&&!!copyBtn());
      copyBtn().click();
      ok('copy: the box opens checking, Copy disabled',modalOpen('copyModal')&&info()==='Checking last week…'&&byId('copyGo').disabled,info());
      return 50;
    });
    step(function(){
      var q=reads('schedule_shifts');q=q[q.length-1];
      ok('copy: one read of both weeks, every person',/person_id=in\.\(1,2,3,5,6,9\)/.test(q.u)&&/work_date=gte\.2026-11-15&work_date=lte\.2026-11-28/.test(q.u),q.u);
      ok('copy: the preview counts (REQUEST, cleared and retired left out)',info()===READY,info());
      ok('copy: the grey line says what is not copied',txt(byId('copySub'))==='REQUEST boxes stay empty. Training and games & events are not copied.');
      ok('copy: Copy enabled when ready',!byId('copyGo').disabled);
      byId('copyCancel').click();
      ok('copy: Cancel closes and writes nothing',!modalOpen('copyModal')&&posts().length===p0);
      copyBtn().click();return 50;
    });
    step(function(){
      byId('copyModal').click();
      ok('copy: the backdrop closes and writes nothing',!modalOpen('copyModal')&&posts().length===p0);
      /* failures: no answer, then refused */
      copyBtn().click();return 50;
    });
    step(function(){
      H.nextWrite.push('err0');byId('copyGo').click();return 50;
    });
    step(function(){
      firstFail=lastPost();
      ok('copy: no answer keeps the box open with the reason',modalOpen('copyModal')&&txt(byId('copyErr'))==='No answer. Check the wifi and try again.',txt(byId('copyErr')));
      ok('copy: ...the page is unchanged',txt(byId('mgrCount'))==='35 boxes not filled yet'&&!!copyBtn()&&txt(box('Jose V.'))==='—');
      ok('copy: ...and Copy works again',!byId('copyGo').disabled&&!byId('copyCancel').disabled);
      H.nextWrite.push('e400');byId('copyGo').click();return 50;
    });
    step(function(){
      var r=lastPost();
      ok('copy: refused says the error',modalOpen('copyModal')&&txt(byId('copyErr'))==='Not copied (error 400). Try again.',txt(byId('copyErr')));
      ok('copy: the retry is the same URL, body and Prefer',r!==firstFail&&r.u===firstFail.u&&r.body===firstFail.body&&r.prefer===firstFail.prefer);
      ok('copy: the page is still unchanged',txt(byId('mgrCount'))==='35 boxes not filled yet');
      /* lost answer */
      H.nextWrite.push('lost');p0=posts().length;byId('copyGo').click();return 50;
    });
    step(function(){
      ok('copy (lost): "No answer"',txt(byId('copyErr'))==='No answer. Check the wifi and try again.'&&posts().length===p0+1);
      byId('copyGo').click();return 100;
    });
    step(function(){
      ok('copy (lost): the retry reads, sees the week filled and writes nothing',posts().length===p0+1&&info()==='This week isn’t empty any more, so it can’t be copied over.'&&byId('copyGo').disabled,posts().length+' / '+info());
      ok('copy (lost): the reload shows the copied boxes, no button',txt(box('Jose V.'))==='9am-3pm'&&!copyBtn());
      ok('copy (lost): one row per box',rowsFor(1,'2026-11-24').length===1&&rowsFor(2,'2026-11-24').length===1);
      byId('copyCancel').click();
      return resetWeek();
    });
    step(function(){
      ok('copy: reset week offered again',!!copyBtn()&&txt(byId('mgrCount'))==='35 boxes not filled yet');
      p0=posts().length;copyBtn().click();return 50;
    });
    step(function(){
      ok('copy (started): the preview says ready',info()===READY);
      T.schedule_shifts.push({person_id:6,work_date:'2026-11-24',kind:'shift',shift_text:'6pm-CL',training:false,updated_at:'2026-11-18T01:00:00Z'});
      byId('copyGo').click();return 100;
    });
    step(function(){
      ok('copy (started): no POST, the started message, Copy disabled',posts().length===p0&&info()==='This week isn’t empty any more, so it can’t be copied over.'&&byId('copyGo').disabled,info());
      ok('copy (started): the page reloaded to show that box, no copy button',txt(box('Pablo'))==='6pm-CL'&&!copyBtn());
      byId('copyCancel').click();
      return resetWeek();
    });
    step(function(){
      ok('copy: offered again after the reset',!!copyBtn());
      /* the quiet-reload race: a reload holds the empty week */
      H.plan.schedule_shifts=['hold'];
      document.dispatchEvent(new Event('visibilitychange'));return 30;
    });
    step(function(){
      p0=posts().length;copyBtn().click();return 50;
    });
    step(function(){
      ok('copy: ready again',info()===READY,info());
      H.nextWrite.push('hold');byId('copyGo').click();return 50;
    });
    step(function(){
      byId('copyGo').click();doCopy();
      ok('copy (double tap): exactly one POST',posts().length===p0+1);
      ok('copy: while copying, Copy and Cancel are disabled and it says so',byId('copyGo').disabled&&byId('copyCancel').disabled&&info()==='Copying…');
      byId('copyModal').click();
      ok('copy: ...and the backdrop cannot close it',modalOpen('copyModal'));
      H.releaseLast();return 50;
    });
    step(function(){
      var r=lastPost(),b=body(r);
      ok('copy: one bulk upsert on (person_id, work_date), Slice 2\'s Prefer',isUpsert(r,'schedule_shifts','person_id,work_date'),JSON.stringify(r));
      ok('copy: the payload, as a set (REQUEST, Training, cleared and retired left out)',sameSet(b,EXPECT),r&&r.body);
      ok('copy: every object has five keys, never updated_at',Array.isArray(b)&&b.every(function(o){return Object.keys(o).length===5&&!('updated_at' in o);}));
      ok('copy: box closed, toast "Copied 4 boxes"',!modalOpen('copyModal')&&txt(byId('toast'))==='✓ Copied 4 boxes',txt(byId('toast')));
      H.release();return 50;
    });
    step(function(){
      ok('copy (race): the stale reload cannot paint over the copy',txt(box('Jose V.'))==='9am-3pm'&&txt(box('Rubidia'))==='OFF'&&txt(box('Eddy V.'))==='4pm-CL',txt(box('Jose V.')));
      ok('copy: the button is gone, the count drops (35 − 4)',!copyBtn()&&txt(byId('mgrCount'))==='31 boxes not filled yet',txt(byId('mgrCount')));
      ok('copy: "Updated" moves',updated()===expectUpdated(rowsFor(5,'2026-11-24')[0].updated_at),updated());
      ok('copy: one row per box in the table (Jose V. 11/24 merged)',rowsFor(1,'2026-11-24').length===1&&rowsFor(1,'2026-11-24')[0].kind==='shift'&&rowsFor(1,'2026-11-22').length===1);
      ok('copy: Pablo\'s REQUEST and the retired person stay out of the new week',T.schedule_shifts.filter(function(r){return inWeek(r.work_date)&&(r.person_id===6||r.person_id===9);}).length===0);
      byId('viewWeekBtn').click();
    });
    step(function(){
      ok('copy: the copied shift shows escaped',txt(cells('Jose V.')[0])==='10am<i>-</i>4pm & on'&&!cells('Jose V.')[0].querySelector('i'));
      ok('copy: the retired person is not in the new week',!gridRow('Old Timer'));
      ok('copy: last week\'s day notes do not appear',cells('Games & events').every(function(c){return txt(c)==='+';}),cells('Games & events').map(txt).join('|'));
      byId('viewDayBtn').click();
      arrow(1);return 100;
    });
    step(function(){
      p0=posts().length;copyBtn().click();return 50;
    });
    step(function(){
      ok('copy (month end): preview from Nov 22 – 28',info()==='Fill Nov 29 – Dec 5 with Nov 22 – 28: 3 shifts and 1 OFF.',info());
      byId('copyGo').click();return 100;
    });
    step(function(){
      var b=body(lastPost())||[];
      ok('copy (month end): rows land on 11/29 and 12/1',posts().length===p0+1&&b.map(function(o){return o.work_date;}).sort().join()==='2026-11-29,2026-12-01,2026-12-01,2026-12-01',b.map(function(o){return o.work_date;}).join());
      ok('copy: never a write to the day notes',writes().every(function(r){return r.t==='schedule_shifts';}));
      byId('mgrSwitch').click();
    });
    step(function(){
      ok('copy: Manager off, the button is gone',!copyBtn()&&getComputedStyle(byId('copyWrap')).display==='none');
    });
  }

  if(H.scen==='dst'){
    step(function(){return 200;});
    step(function(){byId('mgrSwitch').click();return 50;});
    step(function(){
      var b=copyBtn();
      ok('dst: this week is offered (Oct 25 – 31)',label()==='Nov 1 – 7, 2026'&&!!b&&txt(b)==='Copy last week (Oct 25 – 31)',label()+' / '+(b&&txt(b)));
      b&&b.click();return 50;
    });
    step(function(){byId('copyGo').click();return 100;});
    step(function(){
      var r=lastPost();
      ok('dst: across the clock change, the dates are 11/2, 11/3 and 11/4',writes().length===1&&sameSet(body(r),[
        {person_id:2,work_date:'2026-11-02',kind:'shift',shift_text:'11am-CL',training:false},
        {person_id:2,work_date:'2026-11-03',kind:'shift',shift_text:'11am-CL',training:false},
        {person_id:2,work_date:'2026-11-04',kind:'shift',shift_text:'11am-CL',training:false},
        {person_id:6,work_date:'2026-11-02',kind:'shift',shift_text:'6pm-CL',training:false},
        {person_id:6,work_date:'2026-11-03',kind:'shift',shift_text:'6pm-CL',training:false},
        {person_id:5,work_date:'2026-11-04',kind:'shift',shift_text:'6pm-CL',training:false},
        {person_id:1,work_date:'2026-11-04',kind:'off',shift_text:null,training:false}]),r&&r.body);
      ok('dst: toast "Copied 7 boxes"',txt(byId('toast'))==='✓ Copied 7 boxes',txt(byId('toast')));
    });
  }

  if(H.scen==='monthend'){
    step(function(){return 200;});
    step(function(){
      ok('monthend: label across months',label()==='Nov 29 – Dec 5, 2026',label());
      ok('monthend: strip dates',strip().join(',')==='29,30,1,2,3,4,5',strip().join(','));
      ok('monthend: today is Tue 12/1',dayHead()==='TUESDAY · MARTES · 12/1',dayHead());
      var q=reads('schedule_shifts')[0];
      ok('monthend: reads Nov 29 to Dec 5',!!q&&/work_date=gte\.2026-11-29/.test(q.u)&&/work_date=lte\.2026-12-05/.test(q.u),q&&q.u);
      ok('monthend: no saves, no "Updated"',updated()==='');
      byId('viewWeekBtn').click();
    });
    step(function(){
      var h=heads().map(function(x){return x.lastChild.textContent;});
      ok('monthend: Week headers carry the right dates',h.join(',')==='11/29,11/30,12/1,12/2,12/3,12/4,12/5',h.join(','));
      ok('monthend: today\'s header is Tuesday 12/1',heads()[2].classList.contains('today'));
      document.querySelectorAll('.date-arrow')[1].click();
    });
    step(function(){return 100;});
    step(function(){ok('monthend: ▶ to the next week',label()==='Dec 6 – 12, 2026',label());});
  }

  if(H.scen==='yearend'){
    step(function(){return 200;});
    step(function(){
      ok('yearend: label across years',label()==='Dec 27, 2026 – Jan 2, 2027',label());
      ok('yearend: strip dates',strip().join(',')==='27,28,29,30,31,1,2',strip().join(','));
      ok('yearend: today is Thu 12/31 (5:30 PM is still 2026 here)',dayHead()==='THURSDAY · JUEVES · 12/31',dayHead());
      var q=reads('schedule_day_notes')[0];
      ok('yearend: reads Dec 27 to Jan 2',!!q&&/note_date=gte\.2026-12-27/.test(q.u)&&/note_date=lte\.2027-01-02/.test(q.u),q&&q.u);
      all('#dayStrip .sched-day')[6].click();
    });
    step(function(){ok('yearend: Saturday is 1/2',dayHead()==='SATURDAY · SABADO · 1/2',dayHead());});
  }

  if(H.scen==='fail'){
    step(function(){return 200;});
    step(function(){
      var b=document.querySelector('.sched-err button');
      ok('fail: a failed load says so and offers Try again, never a blank page',!!b&&/Try again/.test(b.textContent)&&/Couldn/.test(txt(byId('appBody'))));
      ok('fail: no "Updated" on a failed load',updated()==='');
      b&&b.click();
    });
    step(function(){return 200;});
    step(function(){ok('fail: Try again loads the week',dayRows().length===5&&!document.querySelector('.sched-err'),dayRows().length);});
  }

  if(H.scen==='empty'){
    step(function(){return 200;});
    step(function(){
      ok('empty: no people says so',/No one on the schedule yet/.test(txt(byId('appBody'))));
      ok('empty: no shifts asked for when there are no people',reads('schedule_shifts').length===0);
      ok('empty: the print sheet says so too, under its title',/^Tempest Schedule · Nov 15 – 21, 2026No one on the schedule yet\.$/.test(txt(byId('printSheet'))),txt(byId('printSheet')));
    });
  }


  /* --- Slice 4: print, as check_kits.py. Headless Chrome cannot switch to print
     media from inside the page, so printOn() lifts every @media print rule (the
     page's own and kitchen.css's) into a plain <style>, which is what print
     media does; printOff() takes it away. Needs --allow-file-access-from-files. --- */
  var EN=['SUNDAY','MONDAY','TUESDAY','WEDNESDAY','THURSDAY','FRIDAY','SATURDAY'],ES=['DOMINGO','LUNES','MARTES','MIERCOLES','JUEVES','VIERNES','SABADO'];
  function printOn(){
    var css='';
    [].forEach.call(document.styleSheets,function(sh){
      var rules;try{rules=sh.cssRules;}catch(e){F.push('print: cannot read the rules of '+sh.href);return;}
      [].forEach.call(rules,function(r){
        if(r.type===CSSRule.MEDIA_RULE&&/\bprint\b/.test(r.media.mediaText))[].forEach.call(r.cssRules,function(x){css+=x.cssText+'\n';});
      });
    });
    var st=document.createElement('style');st.id='__printSim';st.textContent=css;document.head.appendChild(st);
  }
  function printOff(){var st=byId('__printSim');if(st)st.remove();}
  function vis(e){if(!e||!e.getClientRects().length)return false;return getComputedStyle(e).visibility!=='hidden';}
  function edge(e,side){var cs=getComputedStyle(e);return parseFloat(cs['border'+side+'Width'])>0&&cs['border'+side+'Style']!=='none'&&cs['border'+side+'Color']!=='rgba(0, 0, 0, 0)';}
  function printChecks(tag,o){
    var sheet=byId('printSheet'),btn=byId('printBtn');
    var own=all('head style').filter(function(x){return x.id!=='__printSim';}).map(function(x){return x.textContent;}).join('\n');
    ok(tag+'the page’s own <style> has an @media print block',/@media\s+print\s*\{/.test(own));
    ok(tag+'on screen: the print sheet and title are hidden',!vis(sheet)&&!vis(sheet&&sheet.querySelector('.sched-ptitle')));
    ok(tag+'on screen: the Print week button shows',vis(btn)&&txt(btn)==='Print week'&&btn.tagName==='BUTTON');
    printOn();
    try{
      ok(tag+'in print: the sheet shows, the list is hidden',vis(sheet)&&!vis(byId('appBody')));
      ok(tag+'in print: the title has the week and the year',txt(sheet.querySelector('.sched-ptitle'))==='Tempest Schedule · '+o.label,txt(sheet.querySelector('.sched-ptitle')));
      var hs=all('thead th',sheet).slice(1).map(txt),want=EN.map(function(d,i){return d+ES[i]+o.dates[i];});
      ok(tag+'in print: 7 day columns, English + Spanish + date',hs.join('|')===want.join('|'),hs.join('|'));
      var groups=all('tbody tr.crew th:first-child',sheet).map(txt);
      ok(tag+'in print: both crews and the NOTES rows',groups.join(',')==='DAY CREW,NIGHT CREW,NOTES',groups.join(','));
      ok(tag+'in print: the Games & events row',all('tbody th',sheet).some(function(t){return txt(t)==='Games & events';}));
      var up=sheet.querySelector('.sched-pupdated');
      if(o.updated===false)ok(tag+'in print: no Updated line when nothing in the week was saved',!up);
      else ok(tag+'in print: the Updated line',vis(up)&&/^Updated (Sun|Mon|Tue|Wed|Thu|Fri|Sat) \d{1,2}:\d\d (AM|PM)$/.test(txt(up)),txt(up));
      var mgrOnly=['.sched-cellbtn','.sched-boxbtn','.sched-notebtn','#mgrCount','#copyWrap','#copyModal','#boxModal','#noteModal','#pinModal','#toast','#printBtn','.header','.view-toggle','#dayStrip','.sched-week-bar','#updatedLine','#copyBtn'];
      var seen=mgrOnly.filter(function(sel){return all(sel).some(vis);});
      ok(tag+'in print: nothing manager-only or on-screen-only shows',seen.length===0,seen.join(','));
      ok(tag+'in print: the sheet has no button',!sheet.querySelector('button'));
      ok(tag+'in print: no day is marked today',!sheet.querySelector('.today'));
      var filled=all('body *').filter(function(e){
        if(!vis(e))return false;var cs=getComputedStyle(e),bg=cs.backgroundColor;
        return cs.backgroundImage!=='none'||!(bg==='rgba(0, 0, 0, 0)'||bg==='transparent'||bg==='rgb(255, 255, 255)');
      }).map(function(e){return (e.className||e.tagName)+' '+getComputedStyle(e).backgroundColor;});
      ok(tag+'in print: nothing that prints has a background fill',filled.length===0,filled.slice(0,5).join('; '));
      var bare=all('th,td',sheet).filter(function(c){return !(edge(c,'Top')&&edge(c,'Left')&&edge(c,'Bottom')&&edge(c,'Right'));});
      ok(tag+'in print: every cell has a visible border',all('th,td',sheet).length>0&&bare.length===0,bare.length);
      if(o.states){
        function pcell(n,i){var r=all('tbody tr',sheet).filter(function(tr){return txt(tr.querySelector('th'))===n;})[0];return r?all('td',r)[i]:null;}
        var req=pcell('Pablo',2),off=pcell('Rubidia',2),tr=pcell('Eddy V.',2),emp=pcell('Tom <b>&amp;</b> Co',3);
        ok(tag+'in print: REQUEST is the word, with a border round it',txt(req)==='REQUEST'&&!!req.querySelector('.sched-req')&&['Top','Right','Bottom','Left'].every(function(s){return edge(req.querySelector('.sched-req'),s);}),txt(req));
        ok(tag+'in print: OFF reads OFF',txt(off)==='OFF',txt(off));
        ok(tag+'in print: TRAINING is a word under the shift',txt(tr)==='4pm-CLTRAINING'&&vis(tr.querySelector('.sched-train')),txt(tr));
        ok(tag+'in print: an empty box is a bordered cell with room to write',!!emp&&txt(emp)===''&&emp.getBoundingClientRect().height>=20&&edge(emp,'Top')&&edge(emp,'Left'),emp&&emp.getBoundingClientRect().height);
      }else{
        var cells=all('tbody tr:not(.crew) td',sheet).slice(0,7*o.people);
        ok(tag+'in print: every box of the empty week is blank and bordered',cells.length===7*o.people&&cells.every(function(c){return txt(c)===''&&c.getBoundingClientRect().height>=20&&edge(c,'Top');}),cells.length);
      }
    }finally{printOff();}
    var n=0,orig=window.print,before=H.reqs.length;window.print=function(){n++;};
    try{btn.click();}finally{window.print=orig;}
    ok(tag+'Print week calls window.print() once and sends no request',n===1&&H.reqs.length===before,[n,H.reqs.length-before].join());
  }
  if(H.scen==='print'){
    var WK1={label:'Nov 15 – 21, 2026',dates:['11/15','11/16','11/17','11/18','11/19','11/20','11/21'],states:true};
    step(function(){return 200;});
    step(function(){printChecks('print, day, staff: ',WK1);byId('viewWeekBtn').click();return 50;});
    step(function(){printChecks('print, week, staff: ',WK1);byId('mgrSwitch').click();return 100;});
    step(function(){
      ok('print: manager mode is on (buttons on screen)',all('#appBody .sched-cellbtn').length>0);
      printChecks('print, week, manager: ',WK1);byId('viewDayBtn').click();return 50;
    });
    step(function(){
      ok('print: manager Day view has its buttons on screen',all('#appBody .sched-boxbtn').length>0);
      printChecks('print, day, manager: ',WK1);
      document.querySelector('button[aria-label="Next week"]').click();return 150;
    });
    step(function(){document.querySelector('button[aria-label="Next week"]').click();return 200;});
    step(function(){
      ok('print: on Nov 29 - Dec 5, Copy is offered on screen',vis(byId('copyBtn')));
      /* no box in this week, so the Updated line can only come from what loaded; skip it if none */
      var o={label:'Nov 29 – Dec 5, 2026',dates:['11/29','11/30','12/1','12/2','12/3','12/4','12/5'],states:false,people:5,updated:false};
      printChecks('print, month end, manager: ',o);
      byId('mgrSwitch').click();return 50;
    });
    step(function(){
      printChecks('print, month end, staff: ',{label:'Nov 29 – Dec 5, 2026',dates:['11/29','11/30','12/1','12/2','12/3','12/4','12/5'],states:false,people:5,updated:false});
    });
  }

  /* --- Slice 5: People & notes --- */
  if(['people','peoplefail','add','edit','standing'].indexOf(H.scen)>=0){
    var T5=H.tables;
    function pvNames(c){return all('.sched-pv-list[data-crew="'+c+'"] .sched-pv-row .sched-pv-name').map(txt);}
    function tableOrder(c){return T5.schedule_people.filter(function(p){return p.crew===c&&p.active;}).slice().sort(function(a,b){return a.sort_order-b.sort_order||a.id-b.id;}).map(function(p){return p.name;});}
    function pvLists(){return all('#peopleView .sched-pv-list');}
    function listsOff(){var l=pvLists();return l.length===2&&l.every(function(x){var s=Sortable.get(x);return !!s&&s.option('disabled')===true;});}
    function listsOn(){var l=pvLists();return l.length===2&&l.every(function(x){var s=Sortable.get(x);return !!s&&s.option('disabled')===false;});}
    function pvBtns(){return all('#peopleView button');}
    function dragTo(crew,from,to){
      var list=document.querySelector('.sched-pv-list[data-crew="'+crew+'"]'),rows=all('.sched-pv-row',list),moving=rows[from];
      if(to<from)list.insertBefore(moving,rows[to]);else list.insertBefore(moving,rows[to].nextSibling);
      Sortable.get(list).options.onEnd({item:moving,from:list,to:list,oldIndex:from,newIndex:to});
    }
    function patches(){return writes().filter(function(r){return r.m==='PATCH'&&r.t==='schedule_people';});}
    function toast(){var t=byId('toast');return {text:txt(t),err:t.classList.contains('error'),ok:t.classList.contains('success')};}
    function mgr(){return byId('mgrSwitch').classList.contains('on');}
    function modalOpen5(id){return byId(id).classList.contains('show');}
    function setName(v){var i=byId('personName');i.value=v;i.dispatchEvent(new Event('input'));}
    function pSave(){byId('personSave').click();}
    function pInfo(){return txt(byId('personInfo'));}
    function pErr(){return txt(byId('personErr'));}
    function openAdd(c){var b=all('#peopleView .sched-pv-add').filter(function(x){return txt(x)==='+ Add to '+c+' crew';})[0];b&&b.click();return !!b;}
    function openEdit(n){var b=all('#peopleView .sched-pv-list button').filter(function(x){return x.getAttribute('aria-label')==='Edit '+n;})[0];b&&b.click();return !!b;}
    function crewBtn(c){return document.querySelector('#personCrew .sched-pick[data-crew="'+c+'"]');}
    function postsOf(n){return writes().filter(function(r){return r.m==='POST'&&r.t==='schedule_people'&&JSON.parse(r.body).name===n;});}
    function rowsNamed(n){return T5.schedule_people.filter(function(p){return p.name===n;});}
    function count(){var m=txt(byId('mgrCount')).match(/^(\d+)/);return m?+m[1]:-1;}
    function lastW(){var w=writes();return w[w.length-1];}
    function shownPv(){return getComputedStyle(byId('peopleView')).display!=='none';}
  }
  if(H.scen==='people'){
    var p0,r0,lists0;
    step(function(){return 200;});
    step(function(){
      ok('people: no button before Manager is on',!byId('peopleBtn'));
      byId('mgrSwitch').click();return 50;
    });
    step(function(){
      var b=byId('peopleBtn');
      ok('people: the button shows with Manager on and the week loaded, after Print week',!!b&&txt(b)==='People & notes'&&b.parentNode.id==='peopleSlot'&&b.getBoundingClientRect().height>=44);
      H.plan.schedule_people=['hold'];
      document.querySelector('button[aria-label="Next week"]').click();return 30;
    });
    step(function(){
      ok('people: no button while a week loads',!byId('peopleBtn'));
      H.release();return 100;
    });
    step(function(){
      ok('people: back once the week has loaded',!!byId('peopleBtn'));
      H.plan.schedule_people=['err'];
      document.querySelector('button[aria-label="Previous week"]').click();return 100;
    });
    step(function(){
      ok('people: no button after a failed load',!byId('peopleBtn')&&!!document.querySelector('.sched-err'));
      document.querySelector('.sched-err button').click();return 150;
    });
    step(function(){
      ok('people: Try again brings the week and the button back',label()==='Nov 15 – 21, 2026'&&!!byId('peopleBtn'),label());
      byId('peopleBtn').click();return 30;
    });
    step(function(){
      var hid=['.sched-week-bar','.view-toggle','#dayStrip','#mgrCount','#copyWrap','#appBody','.sched-printwrap','#updatedLine'].filter(function(sel){return all(sel).some(function(e){return getComputedStyle(e).display!=='none';});});
      ok('people: the week controls are hidden',hid.length===0,hid.join(','));
      ok('people: the screen shows',shownPv()&&document.body.classList.contains('sched-editing'));
      ok('people: DAY CREW in order',pvNames('day').join('|')==='Jose V.|Rubidia|Tom <b>&amp;</b> Co',pvNames('day').join('|'));
      ok('people: NIGHT CREW in order, retired absent',pvNames('night').join('|')==='Eddy V.|Pablo',pvNames('night').join('|'));
      var labels=all('#peopleView .cat-label').map(txt);
      ok('people: the four headings',labels.join('|')==='DAY CREW|NIGHT CREW|LEFT|STANDING NOTES',labels.join('|'));
      ok('people: LEFT lists the retired person with the crew',all('.sched-pv-lrow .sched-pv-name').map(txt).join('|')==='Old Timer · Night');
      ok('people: LEFT has Bring back, no grip, and no "retired" class',all('.sched-pv-lrow').every(function(r){return !r.querySelector('.drag-handle')&&/Bring back/.test(txt(r.querySelector('button')));})&&!document.querySelector('#peopleView .retired'));
      ok('people: standing notes with their days',all('.sched-pv-nrow .sched-pv-name').map(txt).join('|')==='Trash out by 8pm · Sun Tue Thu|Compost out · Mon',all('.sched-pv-nrow .sched-pv-name').map(txt).join('|'));
      ok('people: a name with markup is text',!document.querySelector('#peopleView .sched-pv-name b'));
      var rows=all('.sched-pv-list .sched-pv-row');
      ok('people: every crew row has the grip and an Edit button 44px high',rows.length===5&&rows.every(function(r){var g=r.querySelector('.drag-handle'),e=r.querySelector('button');return g&&g.getAttribute('aria-label')==='Drag to reorder'&&e&&e.getAttribute('aria-label')==='Edit '+txt(r.querySelector('.sched-pv-name'))&&e.getBoundingClientRect().height>=44;}));
      var l=pvLists();
      ok('people: one drag list per crew, grabbed by the grip, no shared group',l.length===2&&l.every(function(x){var s=Sortable.get(x),g=s&&s.options.group;return !!s&&s.options.handle==='.drag-handle'&&s.options.draggable==='.sched-pv-row'&&!(g&&g.name);}));
      H.nextWrite.push('hold','hold','hold');
      dragTo('day',2,0);
      var w=patches(),by={};w.forEach(function(r){by[r.u.split('id=eq.')[1]]=r.body;});
      ok('people: Tom to the top saves exactly three rows, renumbered',w.length===3&&writes().length===3&&by['3']==='{"sort_order":10}'&&by['1']==='{"sort_order":20}'&&by['2']==='{"sort_order":30}',JSON.stringify(by));
      ok('people: while saving, every list is off',listsOff());
      ok('people: while saving, every button on the screen is off',pvBtns().length>0&&pvBtns().every(function(b){return b.disabled;}));
      byId('mgrSwitch').click();
      ok('people: Manager off while saving does nothing, says Still saving',mgr()&&shownPv()&&/Still saving/.test(toast().text));
      H.release();return 50;
    });
    step(function(){
      var t=toast();
      ok('people: released, the toast says Order saved',t.ok&&!t.err&&/Order saved/.test(t.text),t.text);
      ok('people: the lists are back on',listsOn()&&pvBtns().every(function(b){return !b.disabled;}));
      ok('people: the screen and the table both read Tom, Jose V., Rubidia',pvNames('day').join('|')==='Tom <b>&amp;</b> Co|Jose V.|Rubidia'&&tableOrder('day').join('|')==='Tom <b>&amp;</b> Co|Jose V.|Rubidia',pvNames('day').join('|')+' / '+tableOrder('day').join('|'));
      var n=writes().length;
      dragTo('day',1,1);
      ok('people: a drop back where it started sends nothing',writes().length===n);
      dragTo('night',1,0);
      var w=patches().slice(3),by={};w.forEach(function(r){by[r.u.split('id=eq.')[1]]=r.body;});
      ok('people: Pablo above Eddy V. saves two rows',w.length===2&&by['6']==='{"sort_order":10}'&&by['5']==='{"sort_order":20}',JSON.stringify(by));
      return 50;
    });
    step(function(){
      var ot=T5.schedule_people.filter(function(p){return p.id===9;})[0];
      ok('people: the retired person keeps their number',ot.sort_order===90&&!ot.active);
      ok('people: night reads Pablo, Eddy V.',pvNames('night').join('|')==='Pablo|Eddy V.'&&tableOrder('night').join('|')==='Pablo|Eddy V.');
      r0=reads().length;
      byId('pvDone').click();return 150;
    });
    step(function(){
      ok('people: Done shows the week again, same week and view',!shownPv()&&!document.body.classList.contains('sched-editing')&&getComputedStyle(byId('appBody')).display!=='none'&&label()==='Nov 15 – 21, 2026'&&byId('viewDayBtn').classList.contains('active'),label());
      ok('people: Done reloads the week',reads().length>r0);
      ok('people: the Day view lists the new order',dayRows().map(function(r){return r.name;}).join('|')==='Tom <b>&amp;</b> Co|Jose V.|Rubidia|Pablo|Eddy V.',dayRows().map(function(r){return r.name;}).join('|'));
      byId('peopleBtn').click();
      lists0=pvLists();
      byId('mgrSwitch').click();return 30;
    });
    step(function(){
      ok('people: Manager off while open closes the screen',!mgr()&&!shownPv()&&!document.body.classList.contains('sched-editing')&&!byId('peopleBtn'));
      ok('people: ...and no drag list is left alive',lists0.length===2&&lists0.every(function(x){return !Sortable.get(x);})&&pvLists().length===0);
      byId('mgrSwitch').click();return 30;
    });
    step(function(){
      byId('peopleBtn').click();
      printOn();
      try{ok('people: printing with the screen open prints the sheet, not the screen',!vis(byId('peopleView'))&&vis(byId('printSheet'))&&!all('#peopleView *').some(vis));}
      finally{printOff();}
      p0=reads().length;
      document.dispatchEvent(new Event('visibilitychange'));return 50;
    });
    step(function(){
      ok('people: coming back to the page while open reads nothing',reads().length===p0&&shownPv(),reads().length-p0);
    });
  }
  if(H.scen==='peoplefail'){
    var g0;
    step(function(){return 200;});
    step(function(){byId('mgrSwitch').click();return 50;});
    step(function(){
      byId('peopleBtn').click();
      g0=reads('schedule_people').length;
      H.nextWrite.push('ok','e400','ok');
      dragTo('day',2,0);return 100;
    });
    step(function(){
      var t=toast();
      ok('peoplefail: a half-saved drag says so',t.err&&/Couldn’t save the order\. Showing what’s saved\./.test(t.text),t.text);
      ok('peoplefail: ...and re-reads the people',reads('schedule_people').length===g0+1);
      ok('peoplefail: the screen shows the table\'s order',pvNames('day').join('|')===tableOrder('day').join('|')&&tableOrder('day').join('|')==='Jose V.|Tom <b>&amp;</b> Co|Rubidia',pvNames('day').join('|')+' / '+tableOrder('day').join('|'));
      ok('peoplefail: the lists unlock',listsOn());
      H.nextWrite.push('e400','ok');
      H.plan.schedule_people=['err'];
      dragTo('night',1,0);return 100;
    });
    step(function(){
      ok('peoplefail: the re-read failing too keeps the lists off',listsOff());
      ok('peoplefail: ...and says to reload',/Couldn’t check what saved\. Check the wifi and reload the page\./.test(txt(byId('pvErr')))&&getComputedStyle(byId('pvErr')).display!=='none',txt(byId('pvErr')));
      ok('peoplefail: ...Edit and Add stay off, Done stays on',all('#peopleView button').every(function(b){return b.id==='pvDone'?!b.disabled:b.disabled;}));
    });
  }
  if(H.scen==='add'){
    var c0,g0,n0;
    step(function(){return 200;});
    step(function(){byId('mgrSwitch').click();return 50;});
    step(function(){
      c0=count();
      byId('peopleBtn').click();
      openAdd('day');
      ok('add: the box opens titled, Day crew picked, no Retire',modalOpen5('personModal')&&txt(byId('personTitle'))==='Add to day crew'&&crewBtn('day').getAttribute('aria-pressed')==='true'&&crewBtn('night').getAttribute('aria-pressed')==='false'&&getComputedStyle(byId('personRetire')).display==='none');
      ok('add: the hint under the name',/As it goes on the wall, e\.g\. Maria G\. No phone numbers\./.test(txt(document.querySelector('#personModal .sched-hint'))));
      ok('add: #personName computes to 16px',getComputedStyle(byId('personName')).fontSize==='16px',getComputedStyle(byId('personName')).fontSize);
      n0=H.reqs.length;
      setName('rubidia');pSave();
      ok('add: an active name is refused',pInfo()==='Rubidia is already on the list.',pInfo());
      setName('old timer');pSave();
      ok('add: a retired name points to Bring back',pInfo()==='Old Timer is under Left. Use Bring back.',pInfo());
      setName('   ');
      ok('add: only spaces → Save off',byId('personSave').disabled);
      ok('add: refusals send nothing',H.reqs.length===n0);
      byId('personCancel').click();
      ok('add: Cancel closes it',!modalOpen5('personModal'));
      openAdd('night');setName('  Maria   G. ');
      g0=reads('schedule_people').length;
      pSave();return 60;
    });
    step(function(){
      var w=writes();
      ok('add: reads the people first',reads('schedule_people').length===g0+1);
      ok('add: one POST, body exactly the five keys',w.length===1&&w[0].m==='POST'&&w[0].t==='schedule_people'&&w[0].u.indexOf('?')<0&&w[0].body==='{"location":"Tempest","name":"Maria G.","crew":"night","sort_order":100,"active":true}',w.map(function(r){return r.body;}).join());
      ok('add: Maria shows last in NIGHT CREW',pvNames('night').join('|')==='Eddy V.|Pablo|Maria G.',pvNames('night').join('|'));
      ok('add: the toast and the box closed',/Added Maria G\./.test(toast().text)&&toast().ok&&!modalOpen5('personModal'));
      byId('pvDone').click();return 150;
    });
    step(function(){
      ok('add: after Done, the count line is 7 higher',count()===c0+7,c0+' → '+count());
      byId('peopleBtn').click();
      openAdd('day');setName('Ana R.');
      H.nextWrite.push('lost');pSave();return 60;
    });
    step(function(){
      ok('add: a lost answer says so, the box stays open',pErr()==='No answer. Check the wifi and try again.'&&modalOpen5('personModal'),pErr());
      pSave();return 60;
    });
    step(function(){
      ok('add: the retry finds Ana and does not POST again',/Added Ana R\./.test(toast().text)&&postsOf('Ana R.').length===1&&rowsNamed('Ana R.').length===1&&rowsNamed('Ana R.')[0].sort_order===40,postsOf('Ana R.').length+' / '+rowsNamed('Ana R.').length);
      ok('add: Ana on screen, last in DAY CREW',pvNames('day').slice(-1)[0]==='Ana R.');
      openAdd('night');setName('Luis P.');
      H.nextWrite.push('err0','e400');pSave();return 60;
    });
    step(function(){
      ok('add: no answer → box open, page unchanged',pErr()==='No answer. Check the wifi and try again.'&&modalOpen5('personModal')&&pvNames('night').indexOf('Luis P.')<0);
      pSave();return 60;
    });
    step(function(){
      ok('add: refused → the reason, page unchanged',pErr()==='Not saved (error 400). Try again.'&&modalOpen5('personModal')&&pvNames('night').indexOf('Luis P.')<0,pErr());
      pSave();return 60;
    });
    step(function(){
      var ps=postsOf('Luis P.');
      ok('add: every Luis POST identical, sort_order 110, and it lands',ps.length===3&&ps.every(function(r){return r.body===ps[0].body;})&&JSON.parse(ps[0].body).sort_order===110&&rowsNamed('Luis P.').length===1&&!modalOpen5('personModal'),ps.map(function(r){return r.body;}).join(' '));
      openAdd('day');setName('Eva S.');
      H.nextWrite.push('hold');pSave();pSave();return 40;
    });
    step(function(){
      savePerson();
      ok('add: a double tap sends one POST',postsOf('Eva S.').length===1);
      ok('add: Save, Cancel and the backdrop locked while saving',byId('personSave').disabled&&byId('personCancel').disabled&&(byId('personModal').click(),modalOpen5('personModal')));
      H.release();return 40;
    });
    step(function(){
      ok('add: released, Eva lands once',rowsNamed('Eva S.').length===1&&!modalOpen5('personModal')&&pvNames('day').slice(-1)[0]==='Eva S.');
      byId('pvDone').click();return 150;
    });
    step(function(){
      H.plan.schedule_people=['hold'];
      document.dispatchEvent(new Event('visibilitychange'));return 20;
    });
    step(function(){
      byId('peopleBtn').click();
      openAdd('night');setName('Rosa M.');pSave();return 60;
    });
    step(function(){
      ok('add: Rosa added while a quiet reload is held',/Added Rosa M\./.test(toast().text));
      H.release();return 100;
    });
    step(function(){
      ok('add: the stale reload paints nothing over it',pvNames('night').join('|')==='Eddy V.|Pablo|Maria G.|Luis P.|Rosa M.'&&pvNames('day').join('|')==='Jose V.|Rubidia|Tom <b>&amp;</b> Co|Ana R.|Eva S.',pvNames('day').join('|')+' / '+pvNames('night').join('|'));
      byId('pvDone').click();return 150;
    });
    step(function(){
      ok('add: the week lists everyone added',['Maria G.','Ana R.','Luis P.','Eva S.','Rosa M.'].every(function(n){return !!rowFor(n);}));
    });
  }
  if(H.scen==='edit'){
    var c22,n1;
    step(function(){return 200;});
    step(function(){byId('mgrSwitch').click();return 50;});
    step(function(){document.querySelector('button[aria-label="Next week"]').click();return 150;});
    step(function(){c22=count();document.querySelector('button[aria-label="Previous week"]').click();return 150;});
    step(function(){
      byId('peopleBtn').click();
      openEdit('Jose V.');
      ok('edit: titled, the name filled, Retire shown',txt(byId('personTitle'))==='Edit Jose V.'&&byId('personName').value==='Jose V.'&&getComputedStyle(byId('personRetire')).display!=='none');
      setName('Jose V');pSave();return 50;
    });
    step(function(){
      var w=lastW();
      ok('edit: a rename sends only the name',writes().length===1&&w.m==='PATCH'&&w.t==='schedule_people'&&/\?id=eq\.1$/.test(w.u)&&w.body==='{"name":"Jose V"}',w&&w.body);
      ok('edit: saved, on screen',toast().text.indexOf('Saved')>=0&&pvNames('day')[0]==='Jose V');
      n1=H.reqs.length;
      openEdit('Pablo');pSave();
      ok('edit: nothing changed → closes, no request',!modalOpen5('personModal')&&H.reqs.length===n1);
      openEdit('Tom <b>&amp;</b> Co');crewBtn('night').click();pSave();return 50;
    });
    step(function(){
      ok('edit: a crew move sends crew and sort_order only',lastW().body==='{"crew":"night","sort_order":100}',lastW().body);
      ok('edit: Tom last in NIGHT CREW',pvNames('night').slice(-1)[0]==='Tom <b>&amp;</b> Co'&&pvNames('day').indexOf('Tom <b>&amp;</b> Co')<0);
      byId('pvDone').click();return 150;
    });
    step(function(){
      ok('edit: after Done, Tom is under Night crew in the week',dayRows().map(function(r){return r.name;}).join('|')==='Jose V|Rubidia|Eddy V.|Pablo|Tom <b>&amp;</b> Co',dayRows().map(function(r){return r.name;}).join('|'));
      byId('peopleBtn').click();
      n1=writes().length;
      H.plan.schedule_shifts=['err'];
      openEdit('Eddy V.');byId('personRetire').click();return 50;
    });
    step(function(){
      ok('edit: the boxes read failing says so',txt(byId('retireBoxes'))==='Couldn’t check Eddy V.’s boxes from tomorrow on.',txt(byId('retireBoxes')));
      ok('edit: ...and Retire stays on',!byId('personSave').disabled&&txt(byId('personSave'))==='Retire');
      byId('personCancel').click();
      ok('edit: Cancel writes nothing',!modalOpen5('personModal')&&writes().length===n1);
      openEdit('Pablo');byId('personRetire').click();return 50;
    });
    step(function(){
      var q=reads('schedule_shifts').slice(-1)[0];
      ok('edit: the boxes read is Pablo\'s from tomorrow',!!q&&/person_id=eq\.6&work_date=gte\.2026-11-18$/.test(q.u),q&&q.u);
      ok('edit: the confirm wording',txt(byId('retireInfo'))==='Retire Pablo? Pablo comes off new weeks and moves to Left. Nothing is deleted; Bring back undoes it.',txt(byId('retireInfo')));
      ok('edit: two boxes listed, the cleared one not',txt(byId('retireBoxes'))==='Pablo still has 2 boxes from tomorrow on: Thu 11/19, Fri 11/20. They stay until you clear them.',txt(byId('retireBoxes')));
      pSave();return 50;
    });
    step(function(){
      ok('edit: Retire sends only active false',lastW().body==='{"active":false}'&&/\?id=eq\.6$/.test(lastW().u),lastW().body);
      ok('edit: Pablo under LEFT',all('.sched-pv-lrow .sched-pv-name').map(txt).indexOf('Pablo · Night')>=0&&pvNames('night').indexOf('Pablo')<0&&/Retired Pablo/.test(toast().text));
      byId('pvDone').click();return 150;
    });
    step(function(){
      ok('edit: Nov 15 – 21 still shows Pablo (Pablo has boxes there)',!!rowFor('Pablo'));
      document.querySelector('button[aria-label="Next week"]').click();return 150;
    });
    step(function(){
      ok('edit: Nov 22 – 28 does not, and its count is 7 lower',!rowFor('Pablo')&&count()===c22-7,c22+' → '+count());
      document.querySelector('button[aria-label="Previous week"]').click();return 150;
    });
    step(function(){
      byId('peopleBtn').click();
      document.querySelector('#peopleView button[aria-label="Bring back Old Timer"]').click();return 50;
    });
    step(function(){
      ok('edit: Bring back sends active and sort_order',lastW().body==='{"active":true,"sort_order":110}'&&/\?id=eq\.9$/.test(lastW().u),lastW().body);
      ok('edit: Old Timer last in NIGHT CREW',pvNames('night').slice(-1)[0]==='Old Timer'&&/Old Timer is back/.test(toast().text));
      openEdit('Rubidia');setName('Rubidia S.');H.nextWrite.push('err0');pSave();return 50;
    });
    step(function(){
      ok('edit: no answer → box open, page unchanged',pErr()==='No answer. Check the wifi and try again.'&&modalOpen5('personModal')&&pvNames('day').indexOf('Rubidia')>=0);
      pSave();return 50;
    });
    step(function(){
      var w=writes().slice(-2);
      ok('edit: the retry sends the identical PATCH and lands',w.length===2&&w[0].u===w[1].u&&w[0].body===w[1].body&&pvNames('day').indexOf('Rubidia S.')>=0,w.map(function(r){return r.body;}).join(' '));
    });
  }
  if(H.scen==='standing'){
    function nRows(){return all('.sched-pv-nrow .sched-pv-name').map(txt);}
    function openN(l){var b=document.querySelector('#peopleView .sched-pv-nrow button[aria-label="Edit '+l+'"]');b&&b.click();return !!b;}
    function day(i){return document.querySelector('#standingDays .sched-pick[data-day="'+i+'"]');}
    function setL(v){var i=byId('standingLabel');i.value=v;i.dispatchEvent(new Event('input'));}
    function sSave(){byId('standingSave').click();}
    function sErr(){return txt(byId('standingErr'));}
    function sOpen(){return modalOpen5('standingModal');}
    function nPatches(id){return writes().filter(function(r){return r.m==='PATCH'&&r.t==='schedule_standing'&&/\?id=eq\.(\d+)$/.exec(r.u)[1]===String(id);});}
    var n0;
    step(function(){return 200;});
    step(function(){byId('mgrSwitch').click();return 50;});
    step(function(){
      byId('peopleBtn').click();
      openN('Compost out');
      ok('standing: titled, words filled, MO on, seven day buttons labelled',sOpen()&&txt(byId('standingTitle'))==='Edit standing note'&&byId('standingLabel').value==='Compost out'&&all('#standingDays .sched-pick').map(txt).join()==='SU,MO,TU,WE,TH,FR,SA'&&day(1).getAttribute('aria-pressed')==='true'&&day(2).getAttribute('aria-pressed')==='false'&&day(2).getAttribute('aria-label')==='Tuesday');
      ok('standing: #standingLabel computes to 16px',getComputedStyle(byId('standingLabel')).fontSize==='16px',getComputedStyle(byId('standingLabel')).fontSize);
      var bt=all('#standingDays .sched-pick').map(function(b){return Math.round(b.getBoundingClientRect().top);});
      ok('standing: the day buttons fit the phone width (they wrap)',getComputedStyle(byId('standingDays')).flexWrap==='wrap'&&all('#standingDays .sched-pick').every(function(b){return b.getBoundingClientRect().right<=byId('standingDays').getBoundingClientRect().right+1;}),bt.join());
      day(2).click();sSave();return 50;
    });
    step(function(){
      var w=writes();
      ok('standing: adding Tuesday sends only the days',w.length===1&&w[0].m==='PATCH'&&/\/schedule_standing\?id=eq\.2$/.test(w[0].u)&&w[0].body==='{"weekdays":[1,2]}',w[0]&&w[0].body);
      ok('standing: the row reads Mon Tue',nRows().indexOf('Compost out · Mon Tue')>=0&&/Saved/.test(toast().text),nRows().join('|'));
      byId('pvDone').click();return 150;
    });
    step(function(){
      ok('standing: Tuesday\'s Day view shows Compost out',notes().indexOf('Compost out')>=0,notes().join('|'));
      byId('viewWeekBtn').click();return 30;
    });
    step(function(){
      ok('standing: the Week grid has Compost under MO and TU',cells('Compost out').map(txt).join('|')==='|Compost out|Compost out||||',cells('Compost out').map(txt).join('|'));
      byId('viewDayBtn').click();
      byId('peopleBtn').click();
      openN('Trash out by 8pm');setL('  Trash   out by 9pm ');sSave();return 50;
    });
    step(function(){
      var w=writes()[writes().length-1];
      ok('standing: new words send only the label, tidied',w.body==='{"label":"Trash out by 9pm"}'&&/id=eq\.1$/.test(w.u),w.body);
      openN('Trash out by 9pm');
      n0=H.reqs.length;
      [0,2,4].forEach(function(i){day(i).click();});
      ok('standing: every day off → Save off',byId('standingSave').disabled);
      day(0).click();setL('   ');
      ok('standing: words emptied → Save off',byId('standingSave').disabled);
      setL('compost out');sSave();
      ok('standing: the same words as another note are refused',txt(byId('standingInfo'))==='There’s already a note called Compost out.'&&sOpen(),txt(byId('standingInfo')));
      ok('standing: ...and nothing is sent',H.reqs.length===n0);
      byId('standingCancel').click();
      document.querySelector('#peopleView .sched-pv-add[onclick*="openStanding"]').click();
      ok('standing: the add box, no Remove',txt(byId('standingTitle'))==='Add a standing note'&&getComputedStyle(byId('standingRemove')).display==='none'&&byId('standingSave').disabled);
      setL('Grease trap');day(4).click();n0=reads('schedule_standing').length;sSave();return 60;
    });
    step(function(){
      var w=writes()[writes().length-1];
      ok('standing: Add reads the notes first',reads('schedule_standing').length===n0+1);
      ok('standing: Add posts the five keys',w.m==='POST'&&w.t==='schedule_standing'&&w.body==='{"location":"Tempest","label":"Grease trap","weekdays":[4],"sort_order":30,"active":true}',w.body);
      ok('standing: Grease trap listed last',nRows().slice(-1)[0]==='Grease trap · Thu'&&/Added/.test(toast().text),nRows().join('|'));
      byId('pvDone').click();return 150;
    });
    step(function(){
      all('#dayStrip .sched-day')[4].click();
      ok('standing: Thursday shows it',notes().indexOf('Grease trap')>=0,notes().join('|'));
      ok('standing: the paper has its row',all('#printSheet tbody th').some(function(t){return txt(t)==='Grease trap';}));
      byId('peopleBtn').click();
      openN('Compost out');byId('standingRemove').click();
      ok('standing: Remove asks first',txt(byId('standingConfirm'))==='Remove Compost out from every week? To get it back, add it again.'&&txt(byId('standingSave'))==='Remove');
      sSave();return 50;
    });
    step(function(){
      var w=writes()[writes().length-1];
      ok('standing: Remove sends only active false',w.body==='{"active":false}'&&/id=eq\.2$/.test(w.u),w.body);
      ok('standing: gone from the screen',nRows().join('|')==='Trash out by 9pm · Sun Tue Thu|Grease trap · Thu'&&/Removed/.test(toast().text),nRows().join('|'));
      byId('pvDone').click();return 150;
    });
    step(function(){
      all('#dayStrip .sched-day')[1].click();
      ok('standing: gone from Monday',notes().indexOf('Compost out')<0,notes().join('|'));
      byId('viewWeekBtn').click();
      ok('standing: gone from the Week grid',!gridRow('Compost out'));
      byId('viewDayBtn').click();
      byId('peopleBtn').click();
      openN('Grease trap');day(5).click();H.nextWrite.push('err0');sSave();return 50;
    });
    step(function(){
      ok('standing: no answer → box open, nothing changes',sErr()==='No answer. Check the wifi and try again.'&&sOpen()&&nRows().indexOf('Grease trap · Thu')>=0,sErr());
      H.nextWrite.push('e400');sSave();return 50;
    });
    step(function(){
      ok('standing: refused → the reason, nothing changes',sErr()==='Not saved (error 400). Try again.'&&sOpen()&&nRows().indexOf('Grease trap · Thu')>=0,sErr());
      H.nextWrite.push('hold');sSave();sSave();saveStanding();
      ok('standing: a double tap sends one request',nPatches(4).length===3);
      ok('standing: locked while saving',byId('standingSave').disabled&&byId('standingCancel').disabled);
      H.release();return 40;
    });
    step(function(){
      var ps=nPatches(4);
      ok('standing: every retry identical, and it lands',ps.every(function(r){return r.body==='{"weekdays":[4,5]}';})&&nRows().indexOf('Grease trap · Thu Fri')>=0&&!sOpen(),ps.map(function(r){return r.body;}).join(' '));
    });
  }
  window.addEventListener('load',function(){setTimeout(run,0);});
})();
</script>
"""


def build_page():
    src = open(os.path.join(ROOT, PAGE), encoding="utf-8").read()
    src, n = GATE_RE.subn("void 0 /* gate neutralised by check_schedule.py */", src)
    if n != 1:
        sys.exit("check_schedule: could not find the site-password redirect in " + PAGE)
    marker = "<script>\nvar SB="
    if marker not in src:
        sys.exit("check_schedule: could not find the page script in " + PAGE)
    fixtures = {"people": PEOPLE, "shifts": SHIFTS, "notes": NOTES, "standing": STANDING, "clocks": CLOCKS}
    src = src.replace(marker, HARNESS.replace("__FIXTURES__", json.dumps(fixtures)) + marker, 1)
    src = re.sub(r'<link rel="preconnect"[^>]*>\s*', '', src)
    src = re.sub(r'<link rel="stylesheet" href="https://fonts[^>]*>\s*', '', src)
    return src.replace("</body>", RUNNER + "</body>", 1)


RESULT_RE = re.compile(r'<div id="harnessResults">(.*?)</div>', re.S)


def run_scenario(chrome, path, scen):
    url = "file://" + path + "#" + scen
    dom = os.path.join(os.path.dirname(path), "dom-" + scen + ".html")
    err = os.path.join(os.path.dirname(path), "err-" + scen + ".txt")
    env = dict(os.environ, TZ="America/Los_Angeles")
    with open(dom, "w") as fo, open(err, "w") as fe:
        proc = subprocess.Popen(
            [chrome, "--headless=new", "--disable-gpu", "--no-sandbox",
             "--no-first-run", "--disable-extensions",
             "--disable-background-networking", "--disable-component-update",
             "--disable-default-apps", "--disable-sync",
             "--host-resolver-rules=MAP * ~NOTFOUND",
             "--user-data-dir=" + os.path.join(os.path.dirname(path), "cd-" + scen),
             "--allow-file-access-from-files",
             "--virtual-time-budget=30000", "--dump-dom", url],
            stdout=fo, stderr=fe, env=env)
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
        sys.exit("check_schedule: no Chrome found. Set CHROME=/path/to/chrome.")
    page = build_page()
    fails, total = [], 0
    scens = os.environ['ONLY'].split(',') if os.environ.get('ONLY') else SCENARIOS
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "schedule_under_test.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
        # the page links assets/kitchen.css and vendor/sortablejs relatively;
        # without these copies every scenario runs unstyled and undraggable
        shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(td, "assets"))
        shutil.copytree(os.path.join(ROOT, "vendor"), os.path.join(td, "vendor"))
        for scen in scens:
            res, err = run_scenario(chrome, path, scen)
            if res is None:
                fails.append("%s: harness never reported\n%s" % (scen, err))
                continue
            total += len(res["log"])
            fails += ["%s: %s" % (scen, x) for x in res["fails"]]
    if fails:
        print("schedule guard: %d failure(s) of %d assertions\n" % (len(fails), total))
        for x in fails:
            print("  " + x)
        print("\nsee docs/schedule.md, Slice 1")
        return 1
    print("schedule guard: clean (%d assertions, %d scenarios, %s)" % (total, len(scens), PAGE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
