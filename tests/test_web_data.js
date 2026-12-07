// Run with: node tests/test_web_data.js
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('web/app.js','utf8');
const page=fs.readFileSync('web/index.html','utf8');
const desktopScript=page.match(/<script\b[^>]*\bsrc="\/desktop-transport\.js"[^>]*>/);
assert(desktopScript && !/\b(async|defer)\b/.test(desktopScript[0]) &&
  desktopScript.index<page.indexOf('rel="stylesheet"'),
  'Identify the desktop shell before styling and first paint');
const transport=fs.readFileSync('web/desktop-transport.js','utf8');
for(const isDesktop of [true,false]){
  const dataset={};
  vm.runInNewContext(transport,{
    window:isDesktop?{__TAURI__:{core:{}}}:{},
    document:{documentElement:{dataset}},
  });
  assert.equal(Object.hasOwn(dataset,'desktop'),isDesktop);
}
const model={view:'analysis',range:'7',start:'2026-10-17',end:'2026-10-23',today:'2026-10-23',year:2026,half:2};
const requests=[],painted=[];
const {focusText, focusLanguage}=require("../web/locale.js");
const context=vm.createContext({focusText,focusLanguage,model,AbortController,Date,Map,Set,Promise,
  paint:()=>painted.push(model.summary?.tag),
  requestAnimationFrame:setImmediate,cancelAnimationFrame:clearImmediate,
  paintEvents:()=>{},paintStatus:()=>{},notify:()=>{},$:()=>null,
  request:(url,options,signal)=>new Promise((resolve,reject)=>requests.push({url,signal,resolve,reject})),
});
vm.runInContext(`let loadGeneration=0,statusGeneration=0,eventRequest,actionBusy=false;
const dayDate=value=>new Date(value+'T00:00:00+08:00');
const addDays=(value,n)=>new Date(dayDate(value).getTime()+n*86400000+28800000).toISOString().slice(0,10);
const reportURL=(a,b,inputs=false)=>'/api/report?start='+a+'&end='+b+(inputs?'&inputs=1':'');
`+source.slice(source.indexOf('function halfYearRange('),source.indexOf('function paintHeatmap('))+
source.slice(source.indexOf('const loadedURLs='),source.indexOf('async function refreshStatus(')),context);
vm.runInContext(source.slice(source.indexOf('const eventLimit='),source.indexOf('const eventLabels=')),context);
vm.runInContext(source.slice(source.indexOf('async function refreshStatus('),source.indexOf('async function route('))+
  source.slice(source.indexOf('async function toggle('),source.indexOf('async function exportCSV(')),context);

async function flush(){
  await new Promise(resolve=>setImmediate(resolve));
  await new Promise(resolve=>setImmediate(resolve));
}
async function run(){
  const first=context.loadData();
  assert.equal(requests.length,3);
  assert(!requests.some(r=>r.url.includes('/api/activity')||r.url.includes('inputs=1')));
  assert(requests.some(r=>r.url.includes('start=2026-07-01')));
  requests[0].resolve({tag:'week'});await flush();
  assert.equal(model.summary.tag,'week','Primary data must render before the heatmap finishes');
  assert(painted.includes('week'));
  const beforeSiblingResults=painted.length;
  requests[1].resolve({tag:'prior'});requests[2].resolve({tag:'half'});await first;await flush();
  assert.equal(painted.length,beforeSiblingResults+1,'Results in the same frame share one paint');
  await context.loadData();assert.equal(requests.length,3,'Unchanged selection should not refetch');

  model.start=model.end='2026-10-18';model.range='custom';
  const second=context.loadData();
  assert.equal(requests.length,5,'Date change should only load summary and comparison');
  assert.equal(model.summary,null,'Do not show a previous period under the new date');
  model.start=model.end='2026-10-19';
  const third=context.loadData();
  assert(requests[4].signal.aborted,'Obsolete comparison should be aborted');
  assert.equal(requests.length,6,'New comparison should reuse the prior in-flight summary URL');
  requests[5].resolve({tag:'new'});await flush();
  requests[3].resolve({tag:'old'});requests[4].resolve({tag:'obsolete'});
  await Promise.all([second,third]);
  assert.equal(model.summary.tag,'new','Slow old result must not overwrite latest selection');
  assert.equal(model.prior.tag,'old');assert.equal(model.annual.tag,'half');

  const polling=context.loadData({refresh:true});
  assert.equal(requests.length,7,'Polling should refresh only the current half, not historical selected dates');
  requests[6].resolve({tag:'live half'});await polling;
  assert.equal(model.summary.tag,'new');

  model.start=model.end='2026-10-20';const failed=context.loadData();
  requests[7].reject(new Error('summary failed'));requests[8].resolve({tag:'prior ok'});await failed;
  assert.equal(model.summary,null);assert.equal(model.summaryError,true);
  assert.equal(model.annual.tag,'live half');
  const retry=context.loadData();requests[9].resolve({tag:'recovered'});await retry;
  assert.equal(model.summaryError,false);assert.equal(model.summary.tag,'recovered');

  const refresh=context.loadData({refresh:true});
  const join=context.loadData();
  assert.equal(requests.length,11,'An interaction must join the existing refresh, not duplicate it');
  requests[10].resolve({tag:'joined refresh'});await Promise.all([refresh,join]);
  assert.equal(model.annual.tag,'joined refresh','A still relevant refresh must not be discarded');

  model.view='behavior';
  assert.equal(context.dataPlan().inputSummary,'/api/input-summary?start=2026-10-20&end=2026-10-20');
  assert.equal(Object.keys(context.dataPlan()).length,1);
  model.eventFilter='all';
  const allEvents=context.loadEvents(true);
  model.eventFilter='mouse';
  const mouseEvents=context.loadEvents(true);
  assert(requests[11].signal.aborted);
  assert(requests[12].url.endsWith('&view=activity&category=mouse'));
  requests[12].resolve({items:Array.from({length:100},(_,id)=>({id}))});await mouseEvents;
  requests[11].resolve({items:[{id:'stale'}]});await allEvents;
  assert.equal(model.events.length,100);
  assert.equal(model.events[0].id,0);

  const reload=context.loadEvents();
  requests[13].resolve({items:[{id:101}]});await reload;
  assert.equal(model.events.length,1,'Refreshing replaces the previous results');
  assert.equal(model.events[0].id,101);
  model.view='settings';assert.equal(Object.keys(context.dataPlan()).length,0);
  model.connected=true;
  model.status={app:'focus-time',settings:{paused:false}};
  const staleStatus=context.refreshStatus();
  const pause=context.toggle();
  assert.equal(requests[15].url,'/api/pause');
  requests[15].resolve({app:'focus-time',settings:{paused:true}});await pause;
  requests[14].resolve({app:'focus-time',settings:{paused:false}});await staleStatus;
  assert(model.status.settings.paused,'A status read started before pause must not overwrite the new state');
  console.log('Data flow checks passed: scoped reads, progressive rendering, in-flight reuse, race/abort handling, live-only polling and recovery.');
}
run().catch(error=>{console.error(error);process.exitCode=1;});
