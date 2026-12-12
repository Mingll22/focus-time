'use strict';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
  search:'M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13M16 16l5 5', filter:'M4 7h16M7 12h10M10 17h4',
  home:'M3 10 12 3l9 7M5 9v12h5v-7h4v7h5V9', clock:'M12 8v5l3 2M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0',
  chart:'M5 20V12M12 20V4M19 20V8', mouse:'M12 3v7M7 7h10M7 11a5 5 0 0 1 10 0v5a5 5 0 0 1-10 0z',
  settings:'m10 3-1 3-3 1-2-1-2 4 2 2v3l-2 2 2 4 3-1 3 1 1 2h4l1-3 3-1 2 1 2-4-2-2v-3l2-2-2-4-3 1-3-1-1-2zM16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  pause:'M8 5v14M16 5v14', play:'m8 4 12 8-12 8z', chevron:'m9 5 7 7-7 7', left:'m15 5-7 7 7 7',
  computer:'M3 4h18v13H3zM8 21h8M12 17v4', info:'M12 11v6M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z',
  palette:'M12 3a9 9 0 1 0 0 18h2a2 2 0 0 0 1.4-3.4 1.5 1.5 0 0 1 1-2.6H19c2 0 2-2 2-3a9 9 0 0 0-9-9zM7.5 11h.1M10 7h.1M15 7.5h.1M17.5 11h.1',
  window:'M3 5h18v14H3zM3 9h18M6 7h.1M9 7h.1',
  calendar:'M4 5h16v16H4zM4 10h16M8 3v4M16 3v4M8 14h2M14 14h2M8 18h2',
  keyboard:'M2 6h20v13H2zM5 10h1M9 10h1M13 10h1M17 10h1M5 13h1M9 13h1M13 13h1M17 13h1M7 16h10',
  wheel:'M7 9a5 5 0 0 1 10 0v7a5 5 0 0 1-10 0zM12 7v5', fire:'M12 2c2 7 8 8 8 14a8 8 0 0 1-16 0c0-4 3-6 4-8 0 4 2 5 3 4 2-3 1-6 1-10z',
  camera:'M3 7h4l2-3h6l2 3h4v13H3zM16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  copy:'M8 7h12v13H8zM16 7V4H4v12h4', trash:'M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5', save:'M4 3h14l3 3v15H3V3zM7 3v6h9V3M7 21v-8h10v8',
  menu:'M4 6h16M4 12h16M4 18h16', check:'m5 12 5 5L20 7', refresh:'M20 7a9 9 0 1 0 1 9M20 3v5h-5', close:'m6 6 12 12M18 6 6 18',
  reset:'M3 12a9 9 0 1 1 2.6 6.4M3 4v8h8',
  plus:'M5 12h14M12 5v14', expand:'M9 4H4v5M15 4h5v5M4 15v5h5M20 15v5h-5',
  pencil:'m15 5 4 4M4 20l4-1 12-12-4-4L4 15z',
  image:'M3 5h18v14H3zM3 16l5-5 5 5 3-3 5 5M16 9h.01',
  alert:'m12 3 10 18H2zM12 9v5M12 17v1', target:'M21 12a9 9 0 1 1-9-9M16 12a4 4 0 1 1-4-4M12 12l9-9M16 3h5v5',
  file:'M6 2h8l4 4v16H4V2zM14 2v5h5M8 11h7M8 15h7M8 19h4',
  outline:'M9 5h11M9 12h11M9 19h11M4 5h.01M4 12h.01M4 19h.01',
  tag:'M3 3h8l10 10-8 8L3 11zM7.5 7.5h.01',
  link:'m8 16 8-8M9 6l2-2a5 5 0 0 1 7 7l-2 2M15 18l-2 2a5 5 0 0 1-7-7l2-2',
};
function icon(name) {
  const isInfo = name === 'info' || !paths[name];
  return `<svg class="icon${isInfo?' icon-info':''}" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name] || paths.info}"/>${isInfo?'<circle cx="12" cy="7" r="1.3" fill="currentColor" stroke="none"/>':''}</svg>`;
}
const dot = kind => `<span class="dot ${kind}" aria-hidden="true"></span>`;
const labels = {active:focusText("专注工作"),away:focusText("离开"),locked:focusText("锁屏"),paused:focusText("手动暂停"),offline:focusText("未记录"),unknown:focusText("采集异常")};
const descriptions = {active:focusText("检测到电脑输入活动，短暂的阅读、思考或停顿可能包含在这段时间中。"),away:focusText("连续无输入达到离开阈值，这段时间未计入专注时长。"),locked:focusText("Windows 会话已锁定或断开，这段时间未计入专注时长。"),paused:focusText("你手动暂停了记录。这段时间不计入专注时长，也不保存键鼠事件。"),offline:focusText("这段时间没有连续有效的采集记录，无法判断电脑使用情况。"),unknown:focusText("采集器未能读取有效状态，这段时间不计入专注时长。")};
const week = [focusText("周日"),focusText("周一"),focusText("周二"),focusText("周三"),focusText("周四"),focusText("周五"),focusText("周六")];
const isoToday = () => new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const dayDate = value => new Date(`${value}T00:00:00+08:00`);
const addDays = (value, count) => new Date(dayDate(value).getTime() + count * 86400000 + 8*3600000).toISOString().slice(0,10);
const dateFormatter = new Intl.DateTimeFormat(focusLanguage,{timeZone:'Asia/Shanghai',month:'short',day:'numeric'});
const dateLabel = value => dateFormatter.format(dayDate(value));
const weekday = value => week[new Date(`${value}T12:00:00Z`).getUTCDay()];
const formatCount = value => Number(value || 0).toLocaleString(focusLanguage);
const fmt = value => {if(value == null) return '—'; const s=Math.max(0,Math.floor(value));return s<60?focusText("{0}秒", (s)) : s<3600?focusText("{0}分钟", (Math.floor(s/60))):focusText("{0}小时 {1}分钟", (Math.floor(s/3600)), (Math.floor(s%3600/60)));};
const duration = value => {if(value==null) return '<span class="duration">—</span>'; const s=Math.max(0,Math.floor(value));return `<span class="duration">${s>=3600?`${Math.floor(s/3600)}<small>${focusText("小时")}</small>`:''}${s<60?`${s}<small>${focusText("秒")}</small>`:`${Math.floor(s%3600/60)}<small>${focusText("分钟")}</small>`}</span>`;};
const clockText = value => {if(value==null)return '--:--:--'; const s=Math.max(0,Math.floor(value));return [Math.floor(s/3600),Math.floor(s%3600/60),s%60].map(n=>String(n).padStart(2,'0')).join(':');};
let prefs;try{prefs=JSON.parse(localStorage.getItem('focus-appearance') || '{}');}catch{prefs={};}
prefs={
  theme:['system','dark'].includes(prefs?.theme)?prefs.theme:'light',
  palette:prefs?.palette==='clear'?'clear':'soft',
  hour12:prefs?.hour12===true,
  trendStyle:prefs?.trendStyle==='bar'?'bar':'line',
  hourStyle:prefs?.hourStyle==='line'?'line':'bar',
};
const media=matchMedia('(prefers-color-scheme: dark)');
function applyPrefs(){
  const root=document.documentElement;
  root.dataset.theme=prefs.theme==='system'?(media.matches?'dark':'light'):prefs.theme;
  root.dataset.palette=prefs.palette;
  if(typeof focusDesktop!=='undefined' && focusDesktop){
    void window.__TAURI__.core.invoke('desktop_request',{request:{
      method:'POST',url:'/api/desktop/frame',mime:'application/json',
      body:JSON.stringify({dark:root.dataset.theme==='dark'}),binary:false,
    }}).catch(error=>console.error(focusText("窗口样式更新失败"),error));
  }
}
function storePrefs(){try{localStorage.setItem('focus-appearance',JSON.stringify(prefs));}catch{notify(focusText("显示偏好无法持久保存，当前页面仍已应用。"),true);}applyPrefs();}
media.addEventListener('change',applyPrefs);applyPrefs();
const timeFormats = [false,true].map(hour12=>new Intl.DateTimeFormat(focusLanguage,{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hour12}));
const timeText = timestamp => timeFormats[Number(prefs.hour12)].format(timestamp*1000);
const intervalEndText=timestamp=>Math.abs(timestamp-dayDate(addDays(model.selectedDay,1)).getTime()/1000)<.01?(prefs.hour12?focusText("次日凌晨12"):'24:00'):timeText(timestamp);
const tip = text => `data-tip="${escapeHTML(text)}"`;
const button = (action,text,symbol='',type='soft',extra='') => `<button type="button" class="button ${type}" data-action="${action}" ${extra}>${symbol?icon(symbol):''}${text}</button>`;
const arrow = (action,label,symbol='chevron',extra='') => `<button type="button" class="icon-button" data-action="${action}" aria-label="${label}" ${extra}>${icon(symbol)}</button>`;
const panelHead = (title,right='',subtitle='') => `<div class="panel-head"><div class="panel-title"><h2>${title}</h2>${subtitle?`<span class="subtle">${subtitle}</span>`:''}</div>${right}</div>`;
const settingsSections = [
  ['focus',focusText("专注"),'target'], ['keyboard',focusText("键盘"),'keyboard'], ['mcp','MCP','link'],
  ['export',focusText("导出"),'download'], ['display',focusText("外观"),'palette'],
  ...(typeof focusDesktop !== 'undefined' && focusDesktop ? [['desktop',focusText("应用与窗口"),'window']] : []),
  ['about',focusText("关于"),'info'],
];

const navItems=[['overview','home',focusText("今天")],['analysis','chart',focusText("分析")],['behavior','mouse',focusText("活动")],['draft','camera',focusText("截图")],['settings','settings',focusText("设置")]];
$('#navigation').innerHTML=navItems.map(([id,symbol,label])=>`<a class="nav-link" href="#${id}" data-route="${id}" aria-label="${label}">${icon(symbol)}<span>${label}</span></a>`).join('');

const model={today:isoToday(),view:'overview',settingsSection:'focus',selectedDay:isoToday(),year:Number(isoToday().slice(0,4)),half:Number(isoToday().slice(5,7))<=6?1:2,analysisRangeBeforeDay:null,summaryError:false,range:'1',start:isoToday(),end:isoToday(),status:null,connected:null,summary:null,prior:null,todayReport:null,day:null,annual:null,dayReport:null,inputSummary:null,events:[],eventError:false,recordQuery:'',recordFilter:'all',eventQuery:'',eventFilter:'all',selectedSegment:null,reportError:false,exportStart:addDays(isoToday(),-6),exportEnd:isoToday()};
let loadGeneration=0,statusGeneration=0,notifyTimer,statusTimer,reportTimer,actionBusy=false,dialogReturn,dialogReturnKey,calendarState,rangeDraft,eventRequest;
const renderedMarkup = new WeakMap();
function markup(selector,html){const el=$(selector);if(!el||renderedMarkup.get(el)===html)return;renderedMarkup.set(el,html);const active=document.activeElement;const key=el.contains(active)?active.dataset.focus:null;el.innerHTML=html;if(key){const target=$$('[data-focus]',el).find(n=>n.dataset.focus===key);target?.focus({preventScroll:true});}}
function notify(message,error=false){clearTimeout(notifyTimer);const el=$('#notification');el.textContent=message;el.className=`notification${error?' error':''}`;el.hidden=false;notifyTimer=setTimeout(()=>el.hidden=true,error?8000:3500);}
async function request(path,options={},signal){const controller=new AbortController();const cancel=()=>controller.abort();if(signal?.aborted)controller.abort();else signal?.addEventListener('abort',cancel,{once:true});const timer=setTimeout(()=>controller.abort(),8000);try{const res=await (typeof focusFetch === 'function' ? focusFetch : fetch)(path,{...options,signal:controller.signal,headers:{...(options.body?{'Content-Type':'application/json'}:{}),...options.headers}});if(!res.ok){const body=await res.json().catch(()=>({}));throw Object.assign(new Error(body.error||focusText("请求失败 ({0})", (res.status))),{status:res.status});}return await res.json();}finally{clearTimeout(timer);signal?.removeEventListener('abort',cancel);}}
const reportURL=(a,b)=>`/api/report?start=${a}&end=${b}`;
function comparison(field){if(!model.summary||!model.prior)return '';const before=model.prior[field],now=model.summary[field];if(!model.prior.days.some(d=>d.observed_seconds>0))return `<span>${focusText("上期无记录")}</span>`;if(field==='active_days'){const change=now-before;return `<span class="comparison ${change<0?'negative':''}">${focusText("{0}{1} 天", (change>0?'+':''), (change))}</span><span>${focusText("较上期")}</span>`;}if(!before)return `<span>${focusText("上期无专注")}</span>`;const pct=Math.round((now-before)/before*100);return `<span class="comparison ${pct<0?'negative':''}">${pct>0?'↑ +':pct<0?'↓ ':''}${pct}%</span><span>${focusText("较上期")}</span>`;}
function pageHeading(title,controls=''){
  return `<header class="page-heading"><h1>${title}</h1>${controls}</header>`;
}
function toolbarDialogButton(action,symbol,content,attrs=''){
  return `<button type="button" class="date-button" data-action="${action}" aria-haspopup="dialog" ${attrs}>${icon(symbol)}${content}</button>`;
}
function rangeTabs({chart=false}={}){
  const dayLabel=model.view==='overview'&&model.selectedDay!==model.today?focusText("当天"):focusText("今天");
  const options=[['1',dayLabel],['7',focusText("近七天")],['30',focusText("近一个月")],['year',focusText("今年")]];
  if(chart)options.push(['custom',focusText("自选日期")]);
  return `<div class="segmented range-tabs" role="group" aria-label="${chart?focusText("节奏统计范围"):focusText("日期范围快捷选项")}">${options.map(([v,t])=>`<button type="button" data-action="range" data-value="${v}" aria-pressed="${model.range===v}">${t}</button>`).join('')}</div>`;
}
function periodDates(){
  const start=escapeHTML(model.start),end=escapeHTML(model.end);
  return `<time datetime="${start}">${start}</time><span>${focusText("至")}</span><time datetime="${end}">${end}</time>`;
}
function rangeControls(){
  return `<div class="date-toolbar range-controls" role="group" aria-label="${focusText("统计日期")}">
    ${rangeTabs()}
    ${toolbarDialogButton('range','calendar',`<span class="sr-only">${focusText("自选日期，")}</span><span class="period-dates" id="period-label">${periodDates()}</span>`,
      `data-value="custom" data-focus="date-range" aria-pressed="${model.range==='custom'}" title="${focusText("自选日期")}"`)}
  </div>`;
}
function stats(){const r=model.summary;return `<div class="stats-grid">${[['clock',focusText("总专注时长"),'total_seconds',''],['chart',focusText("日均专注时长"),'average_seconds',''],['calendar',focusText("活跃天数"),'active_days',''],['fire',focusText("最长连续专注"),'longest_seconds','orange']].map(([symbol,name,field,color])=>`<div class="stat"><span class="stat-icon ${color}">${icon(symbol)}</span><div class="stat-body"><div class="stat-name">${name}</div><div class="stat-value">${field==='active_days'?`<span class="duration">${r?r.active_days:'—'}<small>${focusText("天")}</small></span>`:duration(r?.[field])}</div><div class="stat-bottom">${comparison(field)}</div></div></div>`).join('')}</div>`;}
function heatmapSummary(){return `<div class="summary-heatmap">${panelHead(focusText("半年热力图"),`<div class="heatmap-controls"><button class="button quiet" id="exit-day-selection" data-action="exit-day-selection" hidden>${icon('left')}<span>${focusText("返回原范围")}</span></button><div class="year-control">${arrow('half-prev',focusText("前半年"),'left')}<span id="heatmap-year">${focusText("{0}年", (model.year))}</span>${arrow('half-next',focusText("后半年"))}</div></div>`)}<div id="heatmap"></div><p class="stale-note" id="heatmap-note"></p></div>`;}
function dayInputMetrics(counts){
  if(!counts)return null;
  return {
    keyboard:counts.key_down??0,
    clicks:Object.entries(counts).filter(([kind])=>kind.startsWith('mouse_')&&kind.endsWith('_down')).reduce((sum,[,n])=>sum+n,0),
    wheel:(counts.mouse_wheel??0)+(counts.mouse_wheel_horizontal??0),
  };
}
function inputs(counts){
  const metrics=[
    ['keyboard',focusText("键盘输入"),counts?.keyboard],
    ['mouse',focusText("鼠标点击"),counts?.clicks],
    ['wheel',focusText("鼠标滚轮"),counts?.wheel]
  ];
  return `<div class="input-grid">${metrics.map(([symbol,name,n])=>`<div class="input-box"><span class="input-label">${icon(symbol)}${name}</span><div class="input-number">${counts?formatCount(n):'—'}<small>${focusText("次")}</small></div></div>`).join('')}</div>`;
}
function emptyState(title,description,symbol='file'){return `<div class="empty-state">${icon(symbol)}<strong>${title}</strong><p>${description}</p></div>`;}
function dayControls(isToday){
  return `<div class="date-toolbar records-picker" role="group" aria-label="${focusText("查看每日记录")}">
    ${isToday?'':button('return-today',focusText("回到今天"),'','quiet')}
    <div class="day-controls">
      ${arrow('day-prev',focusText("前一天"),'left')}
      ${toolbarDialogButton('pick-day','calendar',`<time datetime="${model.selectedDay}">${model.selectedDay}</time><span class="weekday">${weekday(model.selectedDay)}</span>`,
        'data-focus="pick-day"')}
      ${arrow('day-next',focusText("后一天"),'chevron',isToday?'disabled':'')}
    </div>
  </div>`;
}
function overviewLayout(){const isToday=model.selectedDay===model.today;return `
  ${pageHeading(isToday?focusText("今天"):focusText("当日记录"),dayControls(isToday))}
  <div class="overview-grid workspace-fill">
    ${isToday?`<section class="panel focus-stage" aria-label="${focusText("今日专注进度")}">
      <div class="focus-summary">
        <div class="goal"><div class="ring"><svg viewBox="0 0 200 200" aria-hidden="true"><circle class="ring-track" cx="100" cy="100" r="86"/><circle id="goal-arc" class="ring-value" cx="100" cy="100" r="86" stroke-dasharray="0 541"/></svg><div class="ring-content"><span id="goal-total">${duration(null)}</span><small>${focusText("今日专注时长")}</small></div></div><div class="goal-foot" id="goal-foot"></div></div>
        <div class="focus-context">
          <h2 class="session-label"><span id="session-indicator" class="dot offline" aria-hidden="true"></span><span id="session-label">${focusText("正在连接")}</span></h2>
          <div id="session-clock" class="session-clock">--:--:--</div>
          <div id="session-info" class="session-info">—</div>
        </div>
        <div class="focus-actions">${button('today-detail',focusText("查看时间片段"),'chevron','soft','aria-controls="today-segments" aria-expanded="false"')}<a class="button quiet" href="#settings">${focusText("{0}调整目标", (icon('target')))}</a></div>
      </div>
    </section>`:`<section class="panel history-metrics" aria-label="${focusText("当日专注指标")}"><div id="day-metrics" class="metrics-four"></div></section>`}
    <section class="panel rhythm-panel">${panelHead(model.range==='1'?focusText("当天的节奏"):focusText("最近的节奏"),rangeTabs({chart:true}))}<div class="chart" id="daily-chart"></div><div class="stale-note" id="statistics-note"></div></section>
    <section class="panel day-preview" id="day-records">${panelHead(focusText("当天记录"),timelineLegend())}<div id="timeline"></div><details class="disclosure record-disclosure" id="today-segments"><summary>${focusText("时间片段")} <span id="interval-count"></span>${icon('chevron')}</summary>${collectionToolbar('record')}<div id="interval-table" class="table-scroll"></div></details><details class="disclosure"><summary>${focusText("当日输入与计时说明 {0}", (icon('chevron')))}</summary><div id="input-counts"></div><div class="notice-box" id="detail-notice"></div></details></section>
  </div>`;}
function timelineLegend(){return `<div class="timeline-legend">${[['active',focusText("专注工作")],['away',focusText("离开/锁屏")],['paused',focusText("手动暂停")],['offline',focusText("未记录")]].map(([k,t])=>`<span>${dot(k)}${t}</span>`).join('')}</div>`;}
function settingsRow(label,control,{labelId='',className='',value='',feedbackId=''}={}){
  return `<div class="setting-row${className?' '+className:''}">
    <div class="setting-label${feedbackId?' setting-label-with-feedback':''}">
      <span${labelId?' id="'+labelId+'"':''}>${label}</span>
      ${feedbackId?`<span id="${feedbackId}" class="save-feedback inline-feedback" role="status"></span>`:''}
    </div>
    ${value}
    ${control}
  </div>`;
}
function settingControl(key,title,min,max,step){
  const value=queuedFocusSettings.get(key)??applyingFocusSettings?.[key]??model.status?.settings[key]??(key==='idle_minutes'?5:240);
  return settingsRow(`<label for="${key}">${title}</label>`,`
    <div class="setting-edit">
      <div class="stepper">
        <div class="stepper-controls">
          <button type="button" data-action="step" data-field="${key}" data-step="-${step}" aria-label="${focusText("减少{0}", (title))}">−</button>
          <input id="${key}" name="${key}" type="number" min="${min}" max="${max}" step="1" value="${value}" required aria-describedby="${key}-feedback">
          <button type="button" data-action="step" data-field="${key}" data-step="${step}" aria-label="${focusText("增加{0}", (title))}">+</button>
        </div>
        <span class="unit">${focusText("分钟")}</span>
      </div>
      <input class="range-input" type="range" min="${min}" max="${max}" step="1" value="${value}" data-sync="${key}" aria-label="${focusText("{0}滑块", (title))}">
      <div class="range-labels"><span>${min}</span><span>${max}</span></div>
    </div>
  `,{feedbackId:key+'-feedback'});
}
function appearanceOptions(key,options){const labels={theme:focusText("主题模式"),palette:focusText("配色"),hour12:focusText("时间显示格式")};return `<div class="segmented" aria-label="${labels[key]}">${options.map(([v,t])=>`<button data-action="preference" data-key="${key}" data-value="${v}" aria-pressed="${String(prefs[key])===String(v)}">${t}</button>`).join('')}</div>`;}
function keyIndicatorMenu(key,title,options){
  const id='key-indicator-'+key;
  return settingsRow(title,`
    <details class="filter-menu key-indicator-menu" id="${id}">
      <summary class="key-indicator-select" aria-labelledby="${id}-label ${id}-value" aria-disabled="true" tabindex="-1">
        <span id="${id}-value">${options[0][1]}</span>${icon('chevron')}
      </summary>
      <div class="filter-options" role="group" aria-labelledby="${id}-label">
        ${options.map(([value,label])=>`<button type="button" data-value="${value}" aria-pressed="false">
          <span>${label}</span>${icon('check')}
        </button>`).join('')}
      </div>
    </details>
  `,{labelId:id+'-label'});
}
function settingsGroup(id,title,description,content,hidden=false){
  return `<section class="settings-group" id="${id}" aria-labelledby="${id}-heading"${hidden?' hidden':''}>
    <header class="settings-group-heading">
      <h2 id="${id}-heading"${description?` tabindex="0" aria-description="${escapeHTML(description)}" ${tip(description)}`:''}>${title}</h2>
    </header>
    ${content}
  </section>`;
}
function settingsLayout(){
  return `${pageHeading(focusText("设置"))}
    <div class="panel settings-layout workspace-fill">
      <nav class="settings-nav" aria-label="${focusText("设置分类")}">
        ${settingsSections.map(([id,label,symbol])=>`<a class="settings-link" href="#settings/${id}" data-settings-link="${id}">${icon(symbol)}<span>${label}</span></a>`).join('')}
      </nav>
      <div class="settings-grid">
      <section data-settings-panel="focus" hidden>
        ${settingsGroup('focus-timing',focusText("专注计时"),focusText("设置多久没有操作算作离开，以及每天的专注时长目标。"),`
          <form id="settings-form" ${model.status?'data-initialized="true"':''} novalidate>
          ${settingControl('idle_minutes',focusText("离开阈值"),1,60,1)}
          ${settingControl('daily_goal_minutes',focusText("每日目标"),15,1440,15)}
          </form>
        `)}
      </section>
      <section data-settings-panel="keyboard" hidden>
        ${settingsGroup('keyboard-shortcuts',focusText("快捷键"),focusText("设置在 Windows 中启动截图的组合键。浏览器关闭后仍可使用。"),`
          <form id="hotkey-form">
          ${settingsRow(focusText("截图快捷键"),`
            <button type="button" class="button outline hotkey-capture" id="screenshot-hotkey"
              aria-labelledby="hotkey-title hotkey-capture-label" aria-describedby="hotkey-feedback"
              title="${focusText("录入截图快捷键")}" disabled>
              ${icon('keyboard')}<span id="hotkey-capture-label">${focusText("读取中…")}</span>
            </button>
          `,{labelId:'hotkey-title',feedbackId:'hotkey-feedback'})}
          </form>
        `)}
        ${settingsGroup('keyboard-lock-keys',focusText("锁定键提示"),focusText("切换 Caps Lock、Num Lock 或 Scroll Lock 时，在屏幕上显示按键状态。"),`
        ${settingsRow(focusText("显示提示"),`
          <div class="key-indicator-top-actions">
            <button type="button" id="key-indicator-enable" class="switch" role="switch"
              aria-labelledby="key-indicator-title" aria-describedby="key-indicator-feedback" aria-checked="false" disabled></button>
            ${button('key-indicator-preview',focusText("预览提示"),'','outline','id="key-indicator-preview" disabled')}
          </div>
        `,{labelId:'key-indicator-title',feedbackId:'key-indicator-feedback'})}
        ${keyIndicatorMenu('style',focusText("样式"),[['dark',focusText("深色")],['light',focusText("浅色")],['green',focusText("森林绿")]])}
        ${keyIndicatorMenu('position',focusText("位置"),[
          ['top-left',focusText("左上")],['top-center',focusText("顶部居中")],['top-right',focusText("右上")],
          ['bottom-left',focusText("左下")],['bottom-center',focusText("底部居中")],['bottom-right',focusText("右下")],
        ])}
        ${keyIndicatorMenu('size',focusText("大小"),[['small',focusText("小")],['medium',focusText("标准")],['large',focusText("大")]])}
        `)}
      </section>
      <section id="mcp-settings" data-settings-panel="mcp" hidden>
        ${settingsGroup('mcp-connection',focusText("本机连接"),focusText("开启后，将下方配置复制到 Codex，即可连接本机的 Focus Time。"),`
        ${settingsRow(focusText("开启 MCP"),`
          <button type="button" class="switch" id="mcp-switch" role="switch" aria-labelledby="mcp-switch-label"
            aria-checked="false" disabled></button>
        `,{labelId:'mcp-switch-label',className:'mcp-switch-row'})}
        <div class="mcp-config-head">
          <h3 id="mcp-config-label">config.toml</h3>
          ${arrow('mcp-copy-config',focusText("复制配置"),'copy','id="mcp-copy-config" '+tip(focusText("复制配置"))+' disabled')}
          ${arrow('mcp-retry',focusText("重新读取"),'refresh','id="mcp-retry" '+tip(focusText("重新读取"))+' hidden')}
        </div>
        <pre class="mcp-config" aria-labelledby="mcp-config-label"><code id="mcp-config"></code></pre>
        `)}
        ${settingsGroup('mcp-tools',focusText("工具权限"),focusText("按需允许客户端查询时间轴、更新节点或管理标签。"),`
          <div class="mcp-tool-columns" aria-hidden="true"><span>${focusText("名称")}</span><span>${focusText("描述")}</span><span>${focusText("启用")}</span></div>
          <ul id="mcp-tool-list" aria-labelledby="mcp-tools-heading"></ul>
        `,true)}
      </section>
      <section data-settings-panel="export" hidden>
        ${settingsGroup('report-export',focusText("专注汇总导出"),focusText("按所选日期范围下载每日专注汇总 CSV。"),`
        ${settingsRow(focusText("日期范围"),`
          <div class="export-controls">
            <div class="export-dates">
              <button class="date-button" data-action="export-start" id="export-start">${icon('calendar')}${model.exportStart}</button>
              <span>${focusText("至")}</span>
              <button class="date-button" data-action="export-end" id="export-end">${icon('calendar')}${model.exportEnd}</button>
            </div>
            ${button('export',focusText("导出 CSV"),'download','soft')}
          </div>
        `,{className:'export-row'})}
        `)}
      </section>
      <section data-settings-panel="display" hidden>
        ${settingsGroup('display-appearance',focusText("界面外观"),focusText("调整主题和界面配色。"),`
          ${settingsRow(focusText("应用语言"),`
            <div class="segmented" role="group" aria-labelledby="display-language-label">
              <button type="button" data-action="language" data-value="zh-CN" lang="zh-CN"
                aria-pressed="${focusLanguage==='zh-CN'}">简体中文</button>
              <button type="button" data-action="language" data-value="en" lang="en"
                aria-pressed="${focusLanguage==='en'}">English</button>
            </div>
          `,{labelId:'display-language-label'})}
          ${settingsRow(focusText("主题模式"),appearanceOptions('theme',[['system',focusText("跟随系统")],['light',focusText("浅色")],['dark',focusText("深色")]]))}
          ${settingsRow(focusText("配色"),appearanceOptions('palette',[['soft',focusText("柔和")],['clear',focusText("清亮")]]))}
        `)}
        ${settingsGroup('display-clock',focusText("时间显示"),focusText("选择页面里的时钟和记录时间使用 12 小时制或 24 小时制。"),`
          ${settingsRow(focusText("时间格式"),appearanceOptions('hour12',[[false,focusText("24 小时制")],[true,focusText("12 小时制")]]))}
        `)}
      </section>
      <section data-settings-panel="desktop" hidden>
        ${settingsGroup('desktop-runtime',focusText("启动与窗口"),'',`
          ${settingsRow(focusText("开机自启动"), `
            <button type="button" class="switch" id="desktop-startup" role="switch" aria-checked="false"
              aria-labelledby="desktop-startup-label" disabled></button>
          `,{labelId:'desktop-startup-label'})}
          ${settingsRow(focusText("关闭主窗口时"), `
            <div class="segmented" role="group" aria-labelledby="desktop-close-label">
              <button type="button" data-close-behavior="tray" aria-pressed="false" disabled>${focusText("继续在托盘记录")}</button>
              <button type="button" data-close-behavior="exit" aria-pressed="false" disabled>${focusText("退出应用")}</button>
            </div>
          `,{labelId:'desktop-close-label',className:'desktop-close-row'})}
          ${settingsRow(focusText("Web 服务"), `
            <button type="button" class="switch" id="desktop-browser" role="switch" aria-checked="false"
              aria-labelledby="desktop-browser-label" disabled></button>
          `,{labelId:'desktop-browser-label',className:'desktop-value-row desktop-service-row',
            value:'<span class="subtle desktop-field-value" id="desktop-browser-address" role="status"></span>'})}
        `)}
        ${settingsGroup('desktop-storage',focusText("数据与备份"),focusText("备份包含专注记录、时间轴和受管图片。"),`
          ${settingsRow(focusText("数据目录"),`<button type="button" id="desktop-open-data" class="button outline">${focusText("打开目录")}</button>`,{
            className:'desktop-value-row',value:'<span class="subtle desktop-field-value" id="desktop-data-path"></span>',
          })}
          ${settingsRow(focusText("完整备份"),`<button type="button" id="desktop-backup" class="button outline"
            aria-describedby="desktop-backup-feedback">${focusText("创建备份")}</button>`,{feedbackId:'desktop-backup-feedback'})}
        `)}
      </section>
      <section data-settings-panel="about" hidden>
        ${settingsGroup('about-app',focusText("应用信息"),focusText("查看当前版本，打开使用帮助和隐私说明。"),`
        <div class="about-content">
          <div>
            <div class="about-brand"><img src="/favicon.svg" alt=""><div><strong lang="en">Focus Time</strong></div></div>
            <span class="subtle">${focusText("版本")} <span id="app-version">—</span> ${focusText("· 本机运行")}</span>
          </div>
          <div class="about-links">${button('help',focusText("使用帮助"),'file','quiet')}${button('privacy',focusText("数据与隐私"),'','quiet')}</div>
        </div>
        `)}
      </section>
      </div>
    </div>`;
}

function paintSettingsSection(main){
  const section=model.settingsSection;
  for(const link of $$('[data-settings-link]',main)){
    if(link.dataset.settingsLink===section)link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  }
  for(const panel of $$('[data-settings-panel]',main)){
    panel.hidden=panel.dataset.settingsPanel!==section;
  }
  const panel=$(`[data-settings-panel="${section}"]`,main);
  if(panel.dataset.mounted)return;
  panel.dataset.mounted='true';
  if(section==='keyboard'){
    mountHotkeySettings($('#hotkey-form',panel),{request,onUpdate:status=>screenshotTimeline?.showNative(status)});
    mountKeyIndicatorSettings(panel);
  }else if(section==='mcp'){
    mountMcpSettings(panel);
  }else if(section==='desktop'){
    mountDesktopSettings(panel);
  }
}

async function changeLanguage(language) {
  if (language===focusLanguage || !['zh-CN','en'].includes(language)) return;
  const buttons=$$('[data-action="language"]');
  buttons.forEach(button=>button.disabled=true);
  try {
    if (typeof focusDesktop!=='undefined' && focusDesktop) {
      await request('/api/desktop/language',{method:'POST',body:JSON.stringify({language})});
      const next=new URL(location.href);
      next.searchParams.set('language',language);
      location.replace(next);
    } else {
      localStorage.setItem('focus-language',language);
      location.reload();
    }
  } catch (error) {
    notify(focusText("切换语言失败") + ': ' + error.message,true);
    buttons.forEach(button=>button.disabled=false);
  }
}

function mountDesktopSettings(panel){
  const browserAddress=$('#desktop-browser-address',panel);
  const dataPath=$('#desktop-data-path',panel);
  const backupFeedback=$('#desktop-backup-feedback',panel);
  void request('/api/desktop/data').then(data=>{
    dataPath.textContent=data.path;
    dataPath.title=data.path;
  }).catch(error=>notify(error.message,true));
  $('#desktop-open-data',panel).addEventListener('click',()=>void request('/api/desktop/data/open',{
    method:'POST',body:'{}',
  }).catch(error=>notify(error.message,true)));
  const backup=$('#desktop-backup',panel);
  function showBackupFeedback(text,error=false){
    backupFeedback.textContent=backupFeedback.title=text;
    backupFeedback.classList.toggle('error', error);
  }
  backup.addEventListener('click',async ()=>{
    backup.disabled=true;
    showBackupFeedback('');
    try{
      const response=await focusFetch('/api/desktop/data/backup',{method:'POST',body:'{}'});
      const data=await response.json();
      if(!response.ok)throw new Error(data.error||focusText("备份失败"));
      if(!data.cancelled)showBackupFeedback(focusText("已备份到")+data.path);
    }catch(error){showBackupFeedback(error.message,true);}
    finally{backup.disabled=false;}
  });
  const closeButtons=$$('[data-close-behavior]',panel);
  async function updateCloseBehavior(behavior){
    for(const control of closeButtons) control.disabled=true;
    try{
      const options=behavior?{method:'POST',body:JSON.stringify({behavior})}:{};
      const current=await request('/api/desktop/close-behavior',options);
      for(const control of closeButtons){
        control.setAttribute('aria-pressed',String(control.dataset.closeBehavior===current.behavior));
        control.disabled=false;
      }
    }catch(error){
      notify(error.message,true);
      if(behavior) for(const control of closeButtons) control.disabled=false;
    }
  }
  for(const control of closeButtons){
    control.addEventListener('click',()=>{
      if(control.getAttribute('aria-pressed')!=='true') void updateCloseBehavior(control.dataset.closeBehavior);
    });
  }
  void updateCloseBehavior();
  for(const key of ['startup','browser']){
    const control=$('#desktop-'+key,panel);
    const endpoint='/api/desktop/'+key;
    async function update(enabled){
      control.disabled=true;
      try{
        const options=enabled===undefined?{}:{method:'POST',body:JSON.stringify({enabled})};
        const data=await request(endpoint,options);
        control.setAttribute('aria-checked',String(data.enabled));
        control.disabled=data.available===false;
        if(key==='browser') browserAddress.textContent=data.enabled?data.url:'';
      }catch(error){
        notify(error.message,true);
        if(enabled!==undefined)control.disabled=false;
      }
    }
    control.addEventListener('click',()=>void update(control.getAttribute('aria-checked')!=='true'));
    void update();
  }
}

function mountKeyIndicatorSettings(panel){
  const endpoint='/api/draft/key-indicator';
  const enabled=$('#key-indicator-enable',panel);
  const preview=$('#key-indicator-preview',panel);
  const feedback=$('#key-indicator-feedback',panel);
  const menus=['style','position','size'].map(key=>{
    const menu=$('#key-indicator-'+key,panel);
    return {key,menu,summary:$('summary',menu),label:$('summary span',menu),options:$$('button[data-value]',menu)};
  });
  let settings, available=false;

  function message(text='',error=false){
    feedback.textContent=feedback.title=text;
    feedback.classList.toggle('error',error);
  }
  function paint(busy=false){
    const disabled=busy||!available;
    enabled.disabled=preview.disabled=disabled;
    if(settings) enabled.setAttribute('aria-checked',String(settings.enabled));
    for(const {key,menu,summary,label,options} of menus){
      summary.tabIndex=disabled?-1:0;
      summary.setAttribute('aria-disabled',String(disabled));
      if(disabled) menu.open=false;
      for(const option of options){
        const selected=settings?.[key]===option.dataset.value;
        option.setAttribute('aria-pressed',String(selected));
        option.disabled=disabled;
        if(selected) label.textContent=option.textContent.trim();
      }
    }
  }
  async function update(body){
    paint(true);
    message();
    try{
      const data=await request(endpoint,{method:'POST',body:JSON.stringify(body)});
      if(!body.preview) ({settings,available}=data);
    }catch(error){message(error.message,true);}
    finally{paint();}
  }
  enabled.addEventListener('click',()=>void update({...settings,enabled:!settings.enabled}));
  for(const {key,menu,summary,options} of menus){
    summary.addEventListener('click',event=>{
      if(summary.getAttribute('aria-disabled')==='true'){event.preventDefault();return;}
      for(const peer of menus) if(peer.menu!==menu) peer.menu.open=false;
    });
    menu.addEventListener('keydown',event=>{
      if(!menu.open||event.key!=='Escape') return;
      event.preventDefault();
      menu.open=false;
      summary.focus();
    });
    for(const option of options) option.addEventListener('click',()=>{
      menu.open=false;
      if(settings[key]!==option.dataset.value) void update({...settings,[key]:option.dataset.value});
      summary.focus({preventScroll:true});
    });
  }
  preview.addEventListener('click',()=>void update({preview:true}));
  void request(endpoint).then(data=>{
    ({settings,available}=data);
    paint();
    if(!available) message(focusText("锁定键提示需要 Windows 桌面组件"));
  }).catch(error=>message(error.message,true));
}

function chartStyleControl(key,title){
  return `<div class="segmented" role="group" aria-label="${focusText("{0}图表类型", (title))}">${[['bar',focusText("柱形图")],['line',focusText("曲线图")]].map(([value,label])=>`<button type="button" data-action="chart-style" data-key="${key}" data-value="${value}" aria-pressed="${prefs[key]===value}">${label}</button>`).join('')}</div>`;
}
function analysisLayout(){return `${pageHeading(focusText("统计分析"),rangeControls())}
  <section class="panel analysis-summary" aria-label="${focusText("统计摘要与半年热力图")}"><div id="statistics"></div><div class="stale-note inline-feedback" id="statistics-note" role="status"></div>${heatmapSummary()}</section>
  <section class="panel analysis-chart-panel activity-panel">${panelHead(focusText("活动趋势"),chartStyleControl('trendStyle',focusText("活动趋势")))}<div id="activity-chart"></div></section>
  <section class="panel analysis-chart-panel workspace-fill">${panelHead(focusText("一天中的专注分布"),chartStyleControl('hourStyle',focusText("一天中的专注分布")))}<div class="hour-chart" id="hour-chart"></div></section>`;}
function behaviorLayout(){return `${pageHeading(focusText("输入活动"),rangeControls())}
  <section class="panel behavior-summary">${panelHead(focusText("活动汇总"))}<div id="input-counts"></div></section>
  <section class="panel behavior-summary events-panel workspace-fill">${panelHead(focusText("事件记录"),button('reload-events',focusText("刷新"),'refresh','quiet'),focusText("Windows 键鼠采集"))}${collectionToolbar('event')}<div id="events-table" class="table-scroll"></div><footer><span id="event-count" class="subtle" aria-live="polite"></span></footer></section>`;}
let screenshotNodes, screenshotTimeline;
const screenshotButton = (id,label,symbol,attrs='') =>
  arrow('screenshot-'+id,label,symbol,`id="screenshot-${id}" ${tip(label)} ${attrs}`);
function formatMcpConfig(url, token){
  return [
    '[mcp_servers.focus_time]',
    'url = ' + JSON.stringify(url),
    'http_headers = { Authorization = ' + JSON.stringify('Bearer ' + token) + ' }',
    '',
  ].join('\n');
}

function mountMcpSettings(panel){
  const toggle=$('#mcp-switch',panel), preview=$('#mcp-config',panel);
  const copy=$('#mcp-copy-config',panel), retry=$('#mcp-retry',panel);
  const toolSection=$('#mcp-tools',panel), toolList=$('#mcp-tool-list',panel);
  let settings, pending=false, failed=false;

  function paintTools(){
    const tools=settings?.enabled ? settings.tools : [];
    toolSection.hidden=!tools.length;
    markup('#mcp-tool-list',tools.map(({name,title,description},index)=>`<li class="mcp-tool">
      <div class="mcp-tool-identity">
        <div class="setting-label" id="mcp-tool-${index}">${escapeHTML(focusText(title||name))}</div>
        <code class="mcp-tool-name">${escapeHTML(name)}</code>
      </div>
      <p class="mcp-tool-description" id="mcp-description-${index}">${escapeHTML(focusText(description))}</p>
      <button class="switch" type="button" role="switch" data-mcp-tool="${escapeHTML(name)}"
        aria-labelledby="mcp-tool-${index}" aria-describedby="mcp-description-${index}"></button>
    </li>`).join(''));
    $$('[data-mcp-tool]',toolList).forEach((control,index)=>{
      control.setAttribute('aria-checked',String(tools[index].enabled));
      control.disabled=pending||failed;
    });
  }

  function paintMcp(){
    panel.setAttribute('aria-busy',String(pending));
    toggle.setAttribute('aria-checked',String(Boolean(settings?.enabled)));
    toggle.disabled=pending||failed||!settings;
    copy.disabled=pending||!settings?.enabled;
    copy.hidden=failed;
    retry.hidden=!failed;
    retry.disabled=pending;
    preview.textContent=formatMcpConfig(settings?.url??new URL('/mcp',location.origin).href,'••••••••');
    paintTools();
  }

  async function update(changes,control){
    const restoreFocus=control===document.activeElement;
    pending=true;
    const saving=changes!==undefined;
    paintMcp();
    try{
      const options=saving?{method:'POST',body:JSON.stringify(changes)}:{};
      settings=await request('/api/draft/mcp',options);
      failed=false;
    }catch(error){
      failed=true;
      notify((saving?focusText("MCP 设置保存失败。"):focusText("MCP 设置读取失败。"))+error.message,true);
    }finally{
      pending=false;
      paintMcp();
      if(restoreFocus&&control.isConnected&&!control.disabled&&document.activeElement===document.body)control.focus({preventScroll:true});
    }
  }

  toggle.addEventListener('click',()=>void update({enabled:!settings.enabled},toggle));
  toolList.addEventListener('click',event=>{
    const control=event.target.closest('[data-mcp-tool]');
    if(!control||control.disabled)return;
    void update({tool:control.dataset.mcpTool,enabled:control.getAttribute('aria-checked')!=='true'},control);
  });
  retry.addEventListener('click',()=>void update());
  copy.addEventListener('click',async ()=>{
    try{
      await navigator.clipboard.writeText(formatMcpConfig(settings.url,settings.token));
      notify(focusText("配置已复制"));
    }catch{
      notify(focusText("复制失败，请检查浏览器剪贴板权限。"),true);
    }
  });
  void update();
}

function screenshotLayout(){return `
  ${pageHeading(focusText("截图时间轴"),`<div class="date-toolbar">
    <span id="screenshot-native-status" class="subtle" hidden></span>
    <kbd id="screenshot-shortcut" hidden></kbd>
    ${toolbarDialogButton('screenshot-tags','tag',focusText("标签"),'id="screenshot-tag-manage"')}
  </div>`)}
  <div class="panel screenshot-workspace workspace-fill">
    <section class="screenshot-history" id="screenshot-history" aria-label="${focusText("截图记录")}">
      <div class="screenshot-bar">
        <div class="screenshot-actions">
          ${screenshotButton('select',focusText("批量选择"),'menu','aria-pressed="false" aria-controls="screenshot-list"')}
          <span class="subtle" id="screenshot-picked" aria-live="polite" hidden></span>
        </div>
        <div class="screenshot-actions">
          ${screenshotButton('copy-batch',focusText("复制所选"),'copy','disabled hidden')}
          ${screenshotButton('export',focusText("导出所选"),'download','disabled hidden')}
          <div id="screenshot-search-slot" class="screenshot-search-slot">
            <div class="screenshot-search-control focus-field">
              <label id="screenshot-search-field" class="search-field" hidden>
                <input id="screenshot-search" type="text" role="searchbox" inputmode="search" aria-label="${focusText("搜索备注或涂鸦文字")}" placeholder="${focusText("搜索备注或涂鸦文字")}" maxlength="2000">
              </label>
              ${screenshotButton('search-toggle',focusText("搜索备注或涂鸦文字"),'search','aria-expanded="false" aria-controls="screenshot-search-field"')}
            </div>
          </div>
          <details id="screenshot-filter-menu" class="filter-menu screenshot-list-menu">
            <summary id="screenshot-filter-toggle" class="icon-button" aria-label="${focusText("筛选")}" ${tip(focusText("筛选"))}>${icon('filter')}</summary>
            <div class="filter-options screenshot-filter-options">
              <div class="screenshot-filter-heading">
                <strong>${focusText("筛选")}</strong>
                <button type="button" id="screenshot-filter-reset" class="icon-button" aria-label="${focusText("清空全部筛选")}" disabled>
                  ${icon('reset')}
                </button>
              </div>
              <div class="screenshot-filter-date">
                <button id="screenshot-range" type="button" aria-haspopup="dialog">
                  ${icon('calendar')}<span>${focusText("日期")}</span><small id="screenshot-range-value">${focusText("全部日期")}</small>${icon('chevron')}
                </button>
                ${screenshotButton('range-clear',focusText("清除日期范围"),'close','hidden')}
              </div>
              <div class="screenshot-filter-group" role="group" aria-label="${focusText("是否有备注")}">
                <span aria-hidden="true">${focusText("备注")}</span>
                <div class="segmented">
                  <button type="button" data-has-note="" aria-pressed="true" aria-label="${focusText("不限备注")}">${focusText("全部")}</button>
                  <button type="button" data-has-note="true" aria-pressed="false">${focusText("有备注")}</button>
                  <button type="button" data-has-note="false" aria-pressed="false">${focusText("无备注")}</button>
                </div>
              </div>
              <div class="screenshot-filter-group" role="group" aria-label="${focusText("阅读状态")}">
                <span aria-hidden="true">${focusText("状态")}</span>
                <div class="segmented">
                  <button type="button" data-unread="" aria-pressed="true" aria-label="${focusText("不限状态")}">${focusText("全部")}</button>
                  <button type="button" data-unread="true" aria-pressed="false">${focusText("未读")}</button>
                  <button type="button" data-unread="false" aria-pressed="false">${focusText("已读")}</button>
                </div>
              </div>
              <div id="screenshot-tag-filter-area" class="screenshot-tag-filter">
                <div class="screenshot-tag-filter-field screenshot-search-control focus-field">
                  <label class="search-field">${icon('tag')}
                    <input id="screenshot-tag-filter" type="text" role="combobox" inputmode="search"
                      aria-label="${focusText("按标签筛选")}" aria-autocomplete="list" aria-expanded="false"
                      aria-controls="screenshot-tag-filter-options" placeholder="${focusText("搜索标签")}" autocomplete="off" maxlength="64">
                  </label>
                  ${screenshotButton('tag-filter-clear',focusText("清除标签筛选"),'close','hidden')}
                  ${screenshotButton('tag-filter-toggle',focusText("展开标签选项"),'chevron','aria-controls="screenshot-tag-filter-options" aria-expanded="false"')}
                </div>
                <div id="screenshot-tag-filter-options" class="screenshot-tag-filter-options"
                  role="listbox" aria-label="${focusText("可选标签")}" hidden></div>
              </div>
            </div>
          </details>
          ${screenshotButton('refresh',focusText("自动刷新时间轴"),'refresh','aria-pressed="false" aria-controls="screenshot-list"')}
        </div>
      </div>
      <div id="screenshot-scroll" class="screenshot-scroll">
        <div id="screenshot-list-state" class="stale-note inline-feedback" role="status"></div>
        <div id="screenshot-list" class="screenshot-list"></div>
        <div class="screenshot-history-foot">
          <div id="screenshot-pagination" class="screenshot-pagination" hidden>
            <span id="screenshot-page-status" class="subtle" role="status"></span>
            ${button('screenshot-retry',focusText("重试"),'refresh','quiet',`id="screenshot-retry" aria-label="${focusText("重试加载更早记录")}" hidden`)}
          </div>
          <a id="screenshot-legacy" class="link-button" download hidden>${focusText("下载旧草稿文字")}</a>
        </div>
      </div>
    </section>
    <section class="screenshot-detail" id="screenshot-detail" aria-label="${focusText("截图详情")}">
      <div id="screenshot-detail-empty">${emptyState(focusText("选择一条记录"),'','camera')}</div>
      <div id="screenshot-detail-content" class="screenshot-detail-content" hidden>
        <div class="screenshot-bar">
          <div class="screenshot-detail-title">
            ${screenshotButton('back',focusText("返回时间轴"),'left','hidden')}
            <h2><time id="screenshot-detail-time"></time><span id="screenshot-detail-new" hidden>${focusText("新建记录")}</span></h2>
          </div>
          <div class="screenshot-actions">
            ${screenshotButton('attach',focusText("添加图片"),'image','hidden')}
            ${screenshotButton('copy',focusText("复制图文"),'copy','disabled')}
            ${screenshotButton('delete',focusText("删除记录"),'trash')}
            ${screenshotButton('expand',focusText("放大截图"),'expand','aria-haspopup="dialog" hidden')}
            ${screenshotButton('annotate',focusText("涂鸦"),'pencil','aria-haspopup="dialog"')}
            ${screenshotButton('close',focusText("关闭详情"),'close','hidden')}
            ${screenshotButton('save',focusText("保存新建记录"),'check','disabled hidden')}
          </div>
        </div>
        <div class="screenshot-scroll screenshot-detail-scroll">
          <div class="screenshot-detail-tools">
            <div class="screenshot-tag-controls" id="screenshot-tag-controls" hidden>
              <div class="screenshot-tag-chips" id="screenshot-tag-chips" aria-label="${focusText("记录标签")}" hidden></div>
              <button type="button" class="screenshot-tag-add" id="screenshot-assign-tags"
                aria-label="${focusText("添加或移除记录标签")}" aria-haspopup="dialog" ${tip(focusText("设置记录标签"))}>
                ${icon('plus')}<span id="screenshot-tag-add-label">${focusText("添加标签")}</span>
              </button>
            </div>
            <div class="screenshot-note-toolbar">
              <div class="segmented" role="group" aria-label="${focusText("备注视图")}">
                <button type="button" id="screenshot-note-read" aria-pressed="true" aria-controls="screenshot-note-reader">${focusText("阅读")}</button>
                <button type="button" id="screenshot-note-edit" aria-pressed="false" aria-controls="screenshot-note">${focusText("编辑")}</button>
              </div>
            </div>
          </div>
          <div class="screenshot-detail-panes" id="screenshot-detail-panes">
            <div class="screenshot-detail-media" id="screenshot-detail-media" hidden>
              <button type="button" class="screenshot-preview" id="screenshot-preview-open" aria-label="${focusText("放大截图")}" aria-haspopup="dialog">
                <img id="screenshot-preview" alt="">
              </button>
              <div id="screenshot-attachment" class="screenshot-attachment" hidden>
                <img id="screenshot-pending-preview" class="screenshot-preview" alt="${focusText("待保存图片")}" hidden>
                <div class="screenshot-attachment-caption">
                  <span id="screenshot-attachment-name"></span>
                  ${screenshotButton('detach',focusText("移除待保存图片"),'close')}
                </div>
              </div>
            </div>
            <div class="screenshot-detail-divider" id="screenshot-detail-divider" role="separator" tabindex="0"
              aria-orientation="horizontal" aria-controls="screenshot-detail-media" aria-label="${focusText("调整图像和备注高度")}"
              aria-valuemin="0" aria-valuemax="100" aria-valuenow="50" hidden></div>
            <div class="screenshot-note-field">
              <label for="screenshot-note" class="sr-only">${focusText("备注")}</label>
              <textarea id="screenshot-note" rows="2" placeholder="${focusText("添加备注")}"
                aria-describedby="screenshot-note-status"></textarea>
              <div class="screenshot-note-reading" id="screenshot-note-reading" hidden>
                <article id="screenshot-note-reader" aria-label="${focusText("Markdown 备注")}" tabindex="0"></article>
                <div id="screenshot-note-outline-float" class="screenshot-note-outline-float" hidden>
                  <button type="button" id="screenshot-note-outline-toggle" aria-label="${focusText("展开备注大纲")}"
                    aria-controls="screenshot-note-outline" aria-expanded="false" ${tip(focusText("展开备注大纲"))}>
                    <span class="screenshot-note-outline-title" aria-hidden="true">${focusText("大纲")}</span>
                    ${icon('outline')}
                  </button>
                  <nav id="screenshot-note-outline" class="screenshot-note-outline" aria-label="${focusText("备注大纲")}" inert>
                    <div class="screenshot-note-outline-links" id="screenshot-note-outline-links"></div>
                  </nav>
                </div>
              </div>
              <div class="screenshot-actions screenshot-note-actions">
                <span id="screenshot-note-status" class="subtle" role="status"></span>
                ${button('screenshot-retry-attachment',focusText("重试"),'','soft',`id="screenshot-retry-attachment" aria-label="${focusText("重试保存图片")}" hidden disabled`)}
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  </div>
  <input type="file" id="screenshot-files" accept="image/png,image/jpeg,image/gif,image/bmp,.bmp" hidden>
  <dialog class="screenshot-tag-dialog" id="screenshot-tag-dialog" aria-label="${focusText("标签管理")}">
    <div class="screenshot-tag-head">
      <label class="search-field screenshot-tag-search focus-field">${icon('search')}
        <input id="screenshot-tag-search" type="search" aria-label="${focusText("搜索标签")}" placeholder="${focusText("搜索标签")}" maxlength="64">
      </label>
      <div class="screenshot-actions screenshot-tag-head-actions">
        ${screenshotButton('tag-close',focusText("关闭标签窗口"),'close')}
      </div>
    </div>
    <div class="screenshot-tag-list" id="screenshot-tag-list">
      <div class="screenshot-tag-row screenshot-tag-option screenshot-tag-new-row focus-field" id="screenshot-tag-new-row" hidden>
        <input type="checkbox" id="screenshot-tag-new-selected" class="sr-only" aria-label="${focusText("保存并关联新标签")}" disabled>
        <label class="screenshot-tag-mark" for="screenshot-tag-new-selected" aria-hidden="true">${icon('check')}</label>
        <input type="text" id="screenshot-tag-new-name" aria-label="${focusText("新标签名称")}" placeholder="${focusText("输入新标签名称")}" maxlength="64">
        ${screenshotButton('tag-add-new',focusText("添加标签"),'plus','disabled')}
      </div>
      <div id="screenshot-tag-existing"></div>
    </div>
    <p class="save-feedback inline-feedback" id="screenshot-tag-feedback" role="status"></p>
    <form id="screenshot-tag-color-form" class="screenshot-tag-color-form" aria-labelledby="screenshot-tag-color-title" novalidate hidden>
      <div class="screenshot-tag-color-head">
        <div>
          <span id="screenshot-tag-color-title">${focusText("标签颜色")}</span>
          <strong id="screenshot-tag-color-name"></strong>
        </div>
        <span class="screenshot-tag-color-preview" id="screenshot-tag-color-preview" aria-hidden="true"></span>
      </div>
      <div class="screenshot-tag-palette" id="screenshot-tag-palette" role="group" aria-label="${focusText("常用颜色")}"></div>
      <div class="screenshot-tag-color-ranges" role="group" aria-label="${focusText("自定义颜色")}">
        <label>${focusText("色相")}<input type="range" id="screenshot-tag-hue" class="screenshot-tag-hue" min="0" max="359"></label>
        <label>${focusText("饱和度")}<input type="range" id="screenshot-tag-saturation" class="screenshot-tag-saturation" min="0" max="100"></label>
        <label>${focusText("亮度")}<input type="range" id="screenshot-tag-lightness" class="screenshot-tag-lightness" min="0" max="100"></label>
      </div>
      <div class="screenshot-tag-color-footer">
        <label class="screenshot-tag-hex-field">
          <span>HEX</span><input id="screenshot-tag-hex" maxlength="7" aria-label="${focusText("HEX 颜色")}" spellcheck="false" autocomplete="off">
        </label>
        <button type="button" class="button quiet" id="screenshot-tag-color-cancel">${focusText("取消")}</button>
        <button type="submit" class="button" id="screenshot-tag-color-apply">${focusText("应用")}</button>
      </div>
    </form>
    <form id="screenshot-tag-form" class="screenshot-tag-form">
      <label for="screenshot-tag-name" class="sr-only">${focusText("标签名称")}</label>
      <input id="screenshot-tag-name" maxlength="64" placeholder="${focusText("新标签名称")}">
      <button class="button soft" id="screenshot-tag-submit" type="submit">${focusText("新建")}</button>
      ${screenshotButton('tag-cancel-edit',focusText("取消重命名"),'close','hidden')}
    </form>
  </dialog>
  <dialog class="screenshot-viewer" id="screenshot-viewer" aria-label="${focusText("查看截图")}"></dialog>`;}

const screenshotScripts = new Map();
function loadScreenshotScript(path, isAvailable) {
  if (!screenshotScripts.has(path)) {
    const script = document.createElement('script');
    script.src = path;
    const loaded = new Promise((resolve, reject) => {
      const failed = () => {
        script.remove();
        screenshotScripts.delete(path);
        reject(new Error(focusText("无法加载 {0}", (path))));
      };
      script.onerror = failed;
      script.onload = () => isAvailable() ? resolve() : failed();
    });
    screenshotScripts.set(path, loaded);
    document.head.append(script);
  }
  return screenshotScripts.get(path);
}

async function loadScreenshotView(main) {
  const showState = (title, message = '', retry = false) => {
    main.innerHTML = pageHeading(focusText("截图")) + `<section class="panel workspace-fill">${emptyState(title,message,'camera')}${retry?button('retry-screenshots',focusText("重试"),'refresh'):''}</section>`;
    if (retry) $('[data-action="retry-screenshots"]',main).onclick = () => void loadScreenshotView(main);
  };
  showState(focusText("正在加载截图时间轴"));
  try {
    await Promise.all([
      loadScreenshotScript('/screenshot_editor.js', () => typeof mountScreenshotViewer === 'function'),
      loadScreenshotScript('/vendor/markdown-it.js', () => typeof window.markdownit === 'function'),
      loadScreenshotScript('/draft.js', () => typeof mountScreenshotTimeline === 'function'),
    ]);
    if (model.view !== 'draft' || screenshotNodes) return;
    main.innerHTML = screenshotLayout();
    screenshotTimeline = mountScreenshotTimeline(main,{
      request,notify,escapeHTML,emptyState,timeText,icon,confirmAction,
      openDateRange:(selected,onApply)=>openRange({
        initial:selected??{start:model.today,end:model.today}, maxDays:Infinity,
        apply:(_range,start,end)=>onApply({start,end}),
      }),
    });
    screenshotNodes = [...main.childNodes];
  } catch (error) {
    console.error(focusText("截图时间轴加载失败"), error);
    if (model.view === 'draft') showState(focusText("截图时间轴加载失败"),error.message,true);
  }
}

function renderShell(){
  hideTip();
  const main=$('#main');
  const dateAction=document.activeElement.closest('.records-picker button')?.dataset.action;
  const rangeValue=document.activeElement.closest('[data-action=range]')?.dataset.value;
  if(model.view==='draft'){
    if(!screenshotNodes){
      if(main.dataset.view!=='draft') void loadScreenshotView(main);
    }else if(main.dataset.view!=='draft'){
      main.replaceChildren(...screenshotNodes);
      void screenshotTimeline.refresh();
    }else{
      screenshotTimeline.refreshDateLabels();
    }
  }else if(model.view==='settings'){
    if(main.dataset.view!=='settings')main.innerHTML=settingsLayout();
    paintSettingsSection(main);
  }else{
    main.innerHTML=({overview:overviewLayout,analysis:analysisLayout,behavior:behaviorLayout}[model.view])();
  }
  main.dataset.view=model.view;
  $$('.nav-link').forEach(el=>{
    const selected=el.dataset.route===model.view;
    el.classList.toggle('active',selected);
    if(selected)el.setAttribute('aria-current','page');
    else el.removeAttribute('aria-current');
  });
  paint();
  if(dateAction){
    const button=$(`.records-picker [data-action="${dateAction}"]:enabled`)||$('.records-picker .date-button');
    button?.focus({preventScroll:true});
  }
  if(rangeValue)$('[data-action="range"][aria-pressed="true"]')?.focus({preventScroll:true});
}
const collectorUnavailable=()=>!model.connected||!model.status||['offline','unknown'].includes(model.status.state);
function setFocusSettingField(form,key,value){
  $('#'+key,form).value=value;
  $(`[data-sync="${key}"]`,form).value=value;
}

function syncSettingsForm(){
  const form=$('#settings-form');
  if(!form||!model.status||form.dataset.initialized)return;
  for(const key of ['idle_minutes','daily_goal_minutes']){
    const field=$('#'+key,form);
    if(field.validity.valid&&!queuedFocusSettings.has(key)&&applyingFocusSettings?.[key]===undefined){
      setFocusSettingField(form,key,model.status.settings[key]);
    }
  }
  form.dataset.initialized='true';
}

const queuedFocusSettings=new Map();
let focusSettingsTimer, applyingFocusSettings;

function focusSettingsFeedback(){
  const form=$('#settings-form');
  if(!form)return;
  for(const field of $$('input[type=number]',form)){
    const feedback=$('#'+field.id+'-feedback',form);
    const invalid=!field.validity.valid;
    feedback.textContent=feedback.title=invalid?focusText("请输入 {0}–{1} 之间的整数。",field.min,field.max):'';
    feedback.classList.toggle('error',invalid);
  }
}

function queueFocusSetting(input,form){
  const key=input.dataset.sync||input.id;
  const field=$('#'+key,form);
  if(input.dataset.sync)field.value=input.value;
  if(field.validity.valid){
    $(`[data-sync="${key}"]`,form).value=field.value;
    queuedFocusSettings.set(key,field.valueAsNumber);
  }else{
    queuedFocusSettings.delete(key);
  }
  focusSettingsFeedback();
  clearTimeout(focusSettingsTimer);
  focusSettingsTimer=setTimeout(applyFocusSettings,250);
}

async function applyFocusSettings(){
  if(applyingFocusSettings||!queuedFocusSettings.size)return;
  const changes=Object.fromEntries(queuedFocusSettings);
  queuedFocusSettings.clear();
  applyingFocusSettings=changes;
  try{
    const settings=await request('/api/settings',{method:'POST',body:JSON.stringify(changes)});
    if(model.status){
      statusGeneration++;
      model.status.settings=settings;
    }else{
      void refreshStatus();
    }
    const form=$('#settings-form');
    if(form)for(const key of Object.keys(changes)){
      const field=$('#'+key,form);
      if(!queuedFocusSettings.has(key)&&field.validity.valid)setFocusSettingField(form,key,settings[key]);
    }
  }catch(error){
    const form=$('#settings-form');
    const previous=model.status?.settings;
    if(form&&previous)for(const [key,value] of Object.entries(changes)){
      if(!queuedFocusSettings.has(key)&&$('#'+key,form).valueAsNumber===value)setFocusSettingField(form,key,previous[key]);
    }
    notify(focusText("设置未生效。")+error.message,true);
  }finally{
    applyingFocusSettings=undefined;
    focusSettingsFeedback();
    if(queuedFocusSettings.size)void applyFocusSettings();
  }
}
let sessionSampleAt=null,sessionClockTimer;
function setStatusSnapshot(status){
  model.status=status;
  // Transfer the sample's age to the monotonic clock used for display.
  sessionSampleAt=Number.isFinite(status.last_sample)
    ? performance.now()-Math.max(0,Date.now()-status.last_sample*1000)
    : null;
}
function paintSessionClock(seconds,running){
  clearTimeout(sessionClockTimer);
  const clock=$('#session-clock');
  if(!clock||document.hidden)return;
  const ticking=seconds!=null&&running&&sessionSampleAt!=null;
  const elapsed=ticking?Math.max(0,performance.now()-sessionSampleAt):0;
  const text=clockText(seconds==null?null:seconds+elapsed/1000);
  if(clock.textContent!==text)clock.textContent=text;
  if(ticking)sessionClockTimer=setTimeout(()=>paintSessionClock(seconds,running),Math.ceil(1000-elapsed%1000));
}
function paintStatus(){
  syncSettingsForm();
  const s=model.status;
  const state=model.connected===null?'connecting':collectorUnavailable()?'disconnected':s.settings.paused?'paused':s.state;
  const title={connecting:focusText("正在连接"),disconnected:focusText("采集已断开"),paused:focusText("已暂停"),away:focusText("已离开"),locked:focusText("已锁屏"),active:s?.demo_activity?focusText("示例采集"):focusText("正在记录")}[state];
  const connecting=state==='connecting',unavailable=connecting||state==='disconnected',paused=state==='paused';
  const action=$('#global-action');
  const actionLabel=unavailable?focusText("重试连接"):paused?focusText("继续记录"):focusText("暂停记录");
  markup('#global-action',icon(unavailable?'refresh':paused?'play':'pause'));
  action.parentElement.dataset.state=state;
  const recordingState=$('#recording-state');
  if(recordingState.textContent!==title)recordingState.textContent=title;
  action.dataset.action=unavailable?'retry':'toggle';
  action.dataset.tip=connecting?title:`${title} · ${actionLabel}`;
  action.setAttribute('aria-label',connecting?focusText("正在连接采集服务"):`${title}，${actionLabel}`);
  action.disabled=actionBusy||connecting;
  const version=$('#app-version');
  if(version)version.textContent=s?.version||'—';
  const focusSession=state==='active'||paused;
  const started=unavailable?null:focusSession?s.session_started_at??(paused?null:s.state_since):s.state_since;
  paintSessionClock(focusSession&&started!=null?s.session_seconds:null,state==='active');
  if(!$('#session-label'))return;
  const sec=model.todayReport?.total_seconds,goal=s?.settings.daily_goal_minutes;
  const ratio=sec!=null&&goal?sec/(goal*60):null;
  markup('#goal-total',duration(sec));
  $('#goal-arc').setAttribute('opacity',ratio>0?'1':'0');
  $('#goal-arc').setAttribute('stroke-dasharray',`${Math.min(1,ratio??0)*540.354} 541`);
  markup('#goal-foot',`<span>${focusText("目标 {0}", (goal?fmt(goal*60):'—'))}</span><span>${focusText("完成度")} <b>${ratio===null?'—':Math.round(ratio*100)+'%'}</b></span>`);
  const timeLabel=state==='away'?focusText("离开于"):state==='locked'?focusText("锁屏于"):focusText("开始于");
  $('#session-indicator').className=`dot ${connecting?'offline':unavailable?'error':state}`;
  $('#session-label').textContent=focusSession?focusText("本次专注"):title;
  $('#session-info').textContent=started!=null?`${timeLabel} ${timeText(started)}`:'—';
}
function dayPeriods(report){
  if(!report)return null;
  return [focusText("凌晨"),focusText("上午"),focusText("下午"),focusText("晚上")].map((label,i)=>({label,range:`${String(i*6).padStart(2,'0')}:00–${String((i+1)*6).padStart(2,'0')}:00`,active_seconds:report.hours.slice(i*6,i*6+6).reduce((sum,n)=>sum+n,0)}));
}
function shortDateLabel(date){
  const [,month,day]=date.split('-');
  return `${Number(month)}/${Number(day)}`;
}
function barChart(days,mode,holder){
  if(!days)return emptyState(model.reportError?focusText("图表未能加载"):focusText("正在读取数据"),model.reportError?focusText("请重试连接或稍后刷新。"):focusText("稍后将显示统计结果"),'chart');
  const axisWidth=40,right=8,top=26,bottom=45;
  const availableWidth=Math.floor(holder.getBoundingClientRect().width)-axisWidth;
  const width=Math.max(availableWidth,days.length*38+right);
  const height=holder.clientHeight-(width>availableWidth?12:0);
  const seconds=days.map(d=>d.active_seconds),maxHours=Math.max(3,Math.ceil(Math.max(...seconds)/3600/3)*3);
  const plotH=height-top-bottom,plotW=width-right,step=plotW/days.length;
  const ticks=[0,1,2,3].map(i=>({y:top+plotH*(1-i/3),label:`${maxHours*i/3}h`}));
  const grid=ticks.map(({y})=>`<line class="chart-grid" x1="0" x2="${plotW}" y1="${y}" y2="${y}"/>`).join('');
  const axis=ticks.map(({y,label})=>`<text class="chart-label" x="${axisWidth-9}" y="${y+4}" text-anchor="end">${label}</text>`).join('');
  const bars=days.map((d,i)=>{
    const x=i*step,barHeight=d.active_seconds/(maxHours*3600)*plotH;
    const center=x+step/2,barTop=top+plotH-barHeight;
    const label=mode==='periods'?d.label:shortDateLabel(d.date);
    const title=mode==='periods'?`${d.label} · ${d.range}`:dateLabel(d.date)+' '+weekday(d.date);
    const sublabel=mode==='periods'?focusText("{0}–{1}时", (i*6), ((i+1)*6)):mode==='daily'&&days.length<=7?weekday(d.date):'';
    const value=`${(d.active_seconds/3600).toFixed(1)}h`;
    const detail=escapeHTML(fmt(d.active_seconds));
    return `<g class="chart-group" role="button" tabindex="0" ${mode==='daily'?`data-action="select-day" data-day="${d.date}"`:''} data-focus="bar-${mode}-${i}" data-chart-title="${escapeHTML(title)}" data-chart-value="${detail}" aria-label="${focusText("{0}，专注 {1}", (escapeHTML(title)), (detail))}">
      <rect class="chart-hit" x="${x}" y="0" width="${step}" height="${height}" rx="6"/>
      <rect class="chart-bar" x="${x+step*.24}" y="${barTop}" width="${step*.52}" height="${barHeight}" rx="${Math.min(5,step*.1)}"/>
      <text class="chart-value-label" x="${center}" y="${barTop-7}" text-anchor="middle" aria-hidden="true">${value}</text>
      <text class="chart-label" x="${center}" y="${height-21}" text-anchor="middle">${label}</text>
      ${sublabel?`<text class="chart-label chart-period-time" x="${center}" y="${height-4}" text-anchor="middle">${sublabel}</text>`:''}
    </g>`;
  }).join('');
  const name=mode==='periods'?focusText("当天分时段专注时长"):focusText("每日专注时长");
  return `<div class="bar-chart-layout">
    <svg class="bar-chart-axis" width="${axisWidth}" height="${height}" aria-hidden="true">${axis}</svg>
    <div class="bar-chart-scroll"><svg class="bar-chart" width="${width}" height="${height}" aria-label="${name}">${grid}${bars}</svg></div>
  </div>`;
}
function paintBarChart(holder,days,mode){
  const scroll=$('.bar-chart-scroll',holder),left=scroll?.scrollLeft??0;
  const followsEnd=!scroll||scroll.scrollWidth-scroll.clientWidth-left<=1;
  markup('#'+holder.id,barChart(days,mode,holder));
  const next=$('.bar-chart-scroll',holder);
  if(next&&next!==scroll)next.scrollLeft=mode==='daily'&&followsEnd?next.scrollWidth-next.clientWidth:left;
}
function paintCharts(){
  const daily=$('#daily-chart');
  if(daily){
    const periods=model.range==='1';
    paintBarChart(daily,periods?dayPeriods(model.dayReport):model.summary?.days,periods?'periods':'daily');
  }
  paintAnalysisCharts();
}
// Monotone cubic interpolation passes through measured values without overshooting.
function smoothActivityPath(points){
  if(!points.length)return '';
  const slopes=points.slice(1).map((p,i)=>(p.y-points[i].y)/(p.x-points[i].x));
  const tangents=points.map((p,i)=>{
    if(i===0)return slopes[0]||0;
    if(i===points.length-1)return slopes[i-1]||0;
    const a=slopes[i-1],b=slopes[i];
    return a*b<=0?0:2*a*b/(a+b);
  });
  let path=`M ${points[0].x} ${points[0].y}`;
  for(let i=1;i<points.length;i++){
    const a=points[i-1],b=points[i],dx=(b.x-a.x)/3;
    path+=` C ${a.x+dx} ${a.y+tangents[i-1]*dx} ${b.x-dx} ${b.y-tangents[i]*dx} ${b.x} ${b.y}`;
  }
  return path;
}
const durationPlots=new Map();
function durationActivity(report,now=Date.now()/1000){
  if(!report)return null;
  if(report.start!==report.end){
    return {granularity:'day',unit:'h',points:report.days.map(day=>({
      label:shortDateLabel(day.date),
      title:`${day.date} ${weekday(day.date)}${day.date===model.today? focusText("· 今日累计"):''}`,
      value:day.active_seconds/3600,seconds:day.active_seconds,
    }))};
  }
  const begin=dayDate(report.start).getTime()/1000,finish=Math.min(begin+86400,now);
  const count=Math.max(0,Math.min(24,Math.ceil((finish-begin)/3600)));
  const clock=new Intl.DateTimeFormat(focusLanguage,{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hour12:prefs.hour12});
  return {granularity:'hour',unit:focusText("分"),points:report.hours.slice(0,count).map((seconds,hour)=>{
    const start=begin+hour*3600,end=start+3600,partial=end>finish;
    const label=clock.format(start*1000),last=hour===23?'24:00':clock.format(end*1000);
    return {label,title:`${report.start} ${label}–${partial?focusText("现在 · 进行中"):last}`,value:seconds/60,seconds};
  })};
}
const hourLabel=hour=>`${String(hour).padStart(2,'0')}:00`;
function hourDistribution(report){
  return report&&{granularity:'clock',unit:'m',points:report.hour_average_seconds.map((seconds,hour)=>({
    label:hourLabel(hour),title:`${hourLabel(hour)}–${hourLabel(hour+1)}`,value:seconds/60,seconds,
  }))};
}
function dailyActivityLabelIndices(count,width,minSpacing){
  if(count<2)return count?[0]:[];
  const stride=Math.ceil((count-1)*minSpacing/width);
  const intervals=Math.max(1,Math.floor((count-1)/stride));
  return Array.from({length:intervals+1},(_,i)=>Math.round(i*(count-1)/intervals));
}
function durationPlot(data,style,w,h,key){
  const {points:series,granularity,unit}=data;
  const left=40,right=w-8,top=38,bottom=h-30;
  const peak=Math.max(...series.map(p=>p.value));
  const daily=granularity==='day',divisions=4;
  const axisStep=daily?([.25,.5,1,2,2.5,3,6].find(n=>n>=peak/divisions)||Math.ceil(peak/divisions)):15;
  const spacing=(right-left)/series.length;
  const points=series.map((p,i)=>({x:left+spacing*(i+.5),y:bottom-p.value/(axisStep*divisions)*(bottom-top)}));
  const grid=Array.from({length:divisions+1},(_,i)=>{
    const y=bottom-(bottom-top)*i/divisions;
    return `<line class="chart-grid" x1="${left}" x2="${right}" y1="${y}" y2="${y}"/><text class="chart-label" x="${left-8}" y="${y+4}" text-anchor="end">${formatCount(axisStep*i)}${unit}</text>`;
  }).join('');
  const minTimeSpacing=granularity==='hour'&&prefs.hour12?64:40;
  const tickInterval=[1,2,3,4,6,8,12].find(n=>n*spacing>=minTimeSpacing)??24;
  const indices=daily?dailyActivityLabelIndices(points.length,(points.length-1)*spacing,38)
    :series.map((_,i)=>i).filter(i=>i%tickInterval===0);
  const ticks=indices.map(i=>`<text class="chart-label" x="${points[i].x}" y="${h-9}" text-anchor="middle">${series[i].label}</text>`).join('');
  const labels=daily||granularity==='clock'&&tickInterval===1
    ?indices.map(i=>`<text class="chart-value-label" x="${points[i].x}" y="${points[i].y-9}" text-anchor="middle" aria-hidden="true">${series[i].value.toFixed(1)}</text>`).join('')
    :'';
  let marks;
  if(style==='bar'){
    const barWidth=spacing*.52;
    marks=points.map(p=>`<rect class="chart-bar" x="${p.x-barWidth/2}" y="${p.y}" width="${barWidth}" height="${bottom-p.y}" rx="${Math.min(5,spacing*.1)}"/>`).join('');
  }else{
    const path=smoothActivityPath(points),first=points[0],last=points.at(-1);
    marks=`<path class="activity-area" d="${path} L ${last.x} ${bottom} L ${first.x} ${bottom} Z"/><path class="activity-line" d="${path}"/>`+
      points.map(p=>`<circle class="activity-marker" cx="${p.x}" cy="${p.y}" r="2.5"/>`).join('');
  }
  const name=daily?focusText("每日专注时长"):granularity==='hour'?focusText("单日每小时专注时长"):focusText("一天中的专注分布");
  const html=`<svg class="duration-plot" data-duration-plot="${key}" viewBox="0 0 ${w} ${h}" role="slider" tabindex="0" data-focus="${key}-plot" aria-label="${focusText("{0}{1}，左右方向键查看读数", (name), (style==='bar'?focusText("柱形图"):focusText("曲线图")))}" aria-valuemin="0" aria-valuemax="${points.length-1}" aria-valuenow="0">
    ${grid}${marks}${ticks}${labels}
    <g class="duration-selection" visibility="hidden" aria-hidden="true"><line class="activity-crosshair" y1="${top}" y2="${bottom}"/><circle class="activity-marker" r="4"/><text class="activity-value-label" y="14"></text></g>
  </svg>`;
  return {html,points,series,w,left,spacing,peak};
}
function selectDuration(svg,index,active){
  const plot=durationPlots.get(svg.dataset.durationPlot);
  plot.index=Math.max(0,Math.min(plot.points.length-1,index));
  plot.active=active;
  const point=plot.series[plot.index],{x,y}=plot.points[plot.index],value=fmt(point.seconds);
  svg.setAttribute('aria-valuenow',plot.index);
  svg.setAttribute('aria-valuetext',`${point.title}，${value}`);
  const selection=$('.duration-selection',svg);
  selection.setAttribute('visibility',active?'visible':'hidden');
  if(!active)return;
  const line=$('line',selection),marker=$('circle',selection),label=$('text',selection);
  line.setAttribute('x1',x);line.setAttribute('x2',x);
  marker.setAttribute('cx',x);marker.setAttribute('cy',y);
  label.textContent=value;
  const halfWidth=label.getComputedTextLength()/2;
  label.setAttribute('text-anchor',x<halfWidth?'start':x+halfWidth>plot.w?'end':'middle');
  label.setAttribute('x',x);
}
function paintDurationChart(holder,data,style){
  const key=holder.id,selector='#'+key;
  if(!data?.points.length){
    durationPlots.delete(key);
    const message=data?[focusText("尚无活动记录"),focusText("记录到活动后将自动更新。")]
      :model.summaryError?[focusText("图表未能加载"),focusText("请重试连接或稍后刷新。")]:[focusText("正在读取数据"),focusText("稍后将显示统计结果。")];
    markup(selector,emptyState(...message,'chart'));
    return;
  }
  const previous=durationPlots.get(key);
  const plot=durationPlot(data,style,holder.clientWidth,holder.clientHeight,key);
  durationPlots.set(key,plot);
  markup(selector,plot.html);
  selectDuration($('.duration-plot',holder),previous?.index??plot.series.findIndex(p=>p.value===plot.peak),previous?.active??false);
}
function paintAnalysisCharts(){
  const trend=$('#activity-chart');if(!trend)return;
  paintDurationChart(trend,durationActivity(model.summary),prefs.trendStyle);
  paintDurationChart($('#hour-chart'),hourDistribution(model.summary),prefs.hourStyle);
}
function pointDuration(event){
  const svg=event.target.closest?.('[data-duration-plot]');
  if(!svg)return;
  const plot=durationPlots.get(svg.dataset.durationPlot),bounds=svg.getBoundingClientRect();
  const x=(event.clientX-bounds.left)*plot.w/bounds.width;
  selectDuration(svg,Math.floor((x-plot.left)/plot.spacing),true);
}
document.addEventListener('pointermove',pointDuration);
document.addEventListener('pointerdown',pointDuration);
document.addEventListener('focusin',event=>{
  const svg=event.target,plot=durationPlots.get(svg.dataset?.durationPlot);
  if(plot?.index!==undefined)selectDuration(svg,plot.index,true);
});
document.addEventListener('keydown',event=>{
  const svg=event.target,plot=durationPlots.get(svg.dataset?.durationPlot);
  if(!plot)return;
  const index=plot.index,last=plot.points.length-1;
  const next={ArrowLeft:index-1,ArrowRight:index+1,Home:0,End:last,PageUp:index-10,PageDown:index+10}[event.key];
  if(next!==undefined){event.preventDefault();selectDuration(svg,next,true);}
});
window.addEventListener('resize',paintCharts);
function halfYearRange(year,half){return {first:`${year}-${half===1?'01':'07'}-01`,last:`${year}-${half===1?'06-30':'12-31'}`};}
function paintHeatmap(){
  const holder=$('#heatmap');if(!holder)return;
  const exit=$('#exit-day-selection'),previous=model.analysisRangeBeforeDay;
  exit.hidden=!previous;
  if(previous){
    $('span',exit).textContent=({7:focusText("返回近七天"),30:focusText("返回近一个月"),year:focusText("返回今年")})[previous.range]||focusText("返回原范围");
    exit.title=focusText("恢复 {0} 至 {1}", (previous.start), (previous.end));
  }
  $('#heatmap-note').textContent=dataErrors.get('annual')?(model.annual?focusText("热力图更新失败，显示上次获取的数据。"):focusText("热力图加载失败，请重试连接。")):'';
  const data=new Map(model.annual?.days.map(d=>[d.date,d.active_seconds])||[]);
  const {first,last}=halfYearRange(model.year,model.half),offset=(new Date(`${first}T12:00:00Z`).getUTCDay()+6)%7;
  const all=[];let day=addDays(first,-offset);
  while(day<=last||all.length%7){
    const same=day>=first&&day<=last,future=day>model.today,seconds=data.get(day)||0;
    const level=seconds===0?0:seconds<3600?1:seconds<10800?2:seconds<21600?3:seconds<36000?4:5;
    const detail=future?focusText("未来日期"):model.annual?fmt(seconds):focusText("尚未加载");
    const selected=model.start===day&&model.end===day;
    all.push(!same?'<span class="heat-cell blank"></span>':`<button class="heat-cell level-${level}${future?' future':''}${selected?' selected':''}" ${future?'disabled':''} data-action="select-day" data-day="${day}" data-focus="heat-${day}" aria-pressed="${selected}" aria-label="${day}，${detail}" ${tip(`${day} ${weekday(day)}\n${detail}`)}>${!future&&model.annual&&seconds>0?Math.round(seconds/3600):''}</button>`);
    day=addDays(day,1);
  }
  const weeks=all.length/7;let columns='';for(let i=0;i<all.length;i+=7)columns+=`<div class="heat-week">${all.slice(i,i+7).join('')}</div>`;
  const months=Array.from({length:6},(_,i)=>{const month=(model.half-1)*6+i+1,date=`${model.year}-${String(month).padStart(2,'0')}-01`,column=Math.floor(((dayDate(date)-dayDate(first))/86400000+offset)/7)+1;return `<span data-column="${column}">${focusText("{0}月", (month))}</span>`;}).join('');
  markup('#heatmap',`<div class="heatmap-scroll"><div class="heatmap-inner"><div class="heatmap-months">${months}</div><div class="heatmap-body"><div class="weekdays">${[focusText("周一"),focusText("周二"),focusText("周三"),focusText("周四"),focusText("周五"),focusText("周六"),focusText("周日")].map(x=>`<span>${x}</span>`).join('')}</div><div class="heatmap-weeks">${columns}</div></div></div></div><div class="heatmap-legend"><span>${focusText("单位：小时")}</span>${[['',focusText("无记录")],['future',focusText("未来日期")],['l1',focusText("< 1小时")],['l2',focusText("1–3小时")],['l3',focusText("3–6小时")],['l4',focusText("6–10小时")],['l5',focusText("≥ 10小时")]].map(([c,t])=>`<span><i class="swatch ${c}"></i>${t}</span>`).join('')}</div>`);
  $('.heatmap-inner',holder).style.setProperty('--weeks',weeks);
  $$('.heatmap-months span',holder).forEach(el=>el.style.gridColumn=el.dataset.column);
  $('#heatmap-year').textContent=focusText("{0}年 · {1}半年", (model.year), (model.half===1?focusText("上"):focusText("下")));
  $('[data-action="half-next"]').disabled=last>=model.today;
  $('[data-action="half-prev"]').disabled=model.year<=2000&&model.half===1;
}
function paintTimeline(){if(!$('#timeline'))return;if(!model.day){markup('#timeline',emptyState(model.reportError?focusText("时间轴未能加载"):focusText("正在读取时间轴"),model.reportError?focusText("请使用顶部重试或稍后刷新。"):''));return;}const start=dayDate(model.selectedDay).getTime()/1000;const intervals=model.day.intervals;const w=1000;const segments=intervals.map((r,i)=>{const x=(r.start-start)/86400*w,width=(r.end-r.start)/86400*w;return `<rect class="timeline-segment fill-${r.kind}" x="${x}" y="12" width="${Math.max(.35,width)}" height="27" rx="3" tabindex="0" role="button" aria-label="${focusText("{0} {1}至{2} {3}", (labels[r.kind]), (timeText(r.start)), (intervalEndText(r.end)), (fmt(r.end-r.start)))}" data-action="segment" data-index="${i}" data-focus="segment-${i}" ${tip(`${timeText(r.start)} – ${intervalEndText(r.end)}\n${labels[r.kind]}\n${fmt(r.end-r.start)}`)}/>`;}).join('');const ticks=[0,4,8,12,16,20,24].map(h=>`<span>${prefs.hour12?(h===24?focusText("午夜"):h===0?focusText("凌晨12"):h<12?focusText("上午")+h:h===12?focusText("中午12"):focusText("下午")+(h-12)):`${String(h).padStart(2,'0')}:00`}</span>`).join('');markup('#timeline',`<svg class="timeline-svg" viewBox="0 0 1000 50" preserveAspectRatio="none" aria-label="${focusText("全天时间轴")}"><rect class="fill-offline" opacity=".35" x="0" y="12" width="1000" height="27" rx="3"/>${segments}</svg><div class="timeline-ticks">${ticks}</div>`);
  const tracked=intervals.filter(r=>r.kind!=='offline');if($('#compact-intervals')){markup('#compact-intervals',!tracked.length?emptyState(focusText("这一天还没有记录"),focusText("检测到活动后，将自动显示专注时间轴。")):intervals.slice(-6).map(r=>`<button class="interval-row" data-action="open-segment" data-index="${intervals.indexOf(r)}"><span class="dot ${r.kind}"></span><span>${labels[r.kind]}</span><span>${timeText(r.start)} – ${intervalEndText(r.end)}</span><span>${fmt(r.end-r.start)}</span></button>`).join(''));$('#timeline-title').textContent=focusText("{0}的时间轴", (dateLabel(model.selectedDay)));}
  markup('#detail-notice',`<strong>${focusText("{0}计时说明", (icon('info')))}</strong><span class="notice-detail">${focusText("连续无输入不足 {0} 分钟时仍暂计为专注，达到阈值后会扣除这段时间。手动暂停时停止计时。", (model.status?.settings.idle_minutes||5))}</span>`);
  if($('#interval-table')){paintRecordTable();}
}
function paintSegment(){if(!$('#segment-detail')||!model.day)return;const rows=model.day?.intervals||[];if(model.selectedSegment==null||!rows[model.selectedSegment])model.selectedSegment=Math.max(0,rows.findIndex(r=>r.kind==='active'));const r=rows[model.selectedSegment];markup('#segment-detail',r?`<div class="segment-detail"><div class="segment-summary">${dot(r.kind)}${labels[r.kind]}<span class="subtle">${timeText(r.start)} – ${intervalEndText(r.end)}</span></div><div class="segment-duration">${duration(r.end-r.start)}</div><div class="segment-description">${icon('computer')}<div><strong>${focusText("状态说明")}</strong>${descriptions[r.kind]}</div></div></div>`:emptyState(focusText("尚无片段"),focusText("请选择一个有记录的日期。")));$('[data-action="segment-prev"]').disabled=!r||model.selectedSegment===0;$('[data-action="segment-next"]').disabled=!r||model.selectedSegment>=rows.length-1;$$('#interval-table tr[data-index]').forEach(el=>el.classList.toggle('selected',Number(el.dataset.index)===model.selectedSegment));}
function paintDayMetrics(){if(!$('#day-metrics'))return;const r=model.dayReport?.days[0];const goal=model.status?.settings.daily_goal_minutes;const pc=r&&goal?Math.round(r.active_seconds/(goal*60)*100):null;markup('#day-metrics',[[icon('clock')+ focusText("专注总时长"),duration(r?.active_seconds),focusText("目标 {0}", (goal?fmt(goal*60):'—'))],[icon('chart')+ focusText("最长连续专注"),duration(r?.longest_seconds),focusText("当日最长连续时间段")],[icon('calendar')+ focusText("专注时段"),`<span class="duration">${r?r.sessions:'—'}<small>${focusText("个")}</small></span>`,focusText("按连续活跃区间统计")],[icon('target')+ focusText("日目标达成"),`<span class="duration">${pc==null?'—':pc}<small>${pc==null?'':'%'}</small></span>`,pc==null?'':pc>=100?focusText("当日目标已达成"):focusText("距离目标 {0}", (fmt(goal*60-r.active_seconds)))]].map(([name,value,sub])=>`<div class="stat"><div class="stat-name">${name}</div>${value}<div class="stat-bottom">${sub}</div></div>`).join(''));$('[data-action="day-next"]').disabled=model.selectedDay>=model.today;}
function paint(){paintStatus();if($('#statistics'))markup('#statistics',stats());if($('#statistics-note'))$('#statistics-note').textContent=model.reportError?focusText("部分报表未更新，当前显示上次获取的数据。"):'';paintCharts();paintHeatmap();paintTimeline();if(dialog.open)paintSegment();paintDayMetrics();if($('#input-counts'))markup('#input-counts',inputs(model.view==='behavior'?model.inputSummary:dayInputMetrics(model.day?.input_counts)));markup('#period-label',periodDates());}

// The view owns the read plan. One in-flight request per URL; results render
// independently, and an obsolete range never commits over a newer selection.
const loadedURLs=new Map(),dataRequests=new Map(),dataErrors=new Map();
function dataPlan(){
  if(model.view==='behavior')return {inputSummary:`/api/input-summary?start=${model.start}&end=${model.end}`};
  const jobs={};
  if(model.view==='overview'){
    jobs.todayReport=reportURL(model.today,model.today);
    jobs.day=`/api/day?date=${model.selectedDay}`;
    jobs.dayReport=reportURL(model.selectedDay,model.selectedDay);
  }
  if(model.view==='analysis'||model.view==='overview'&&model.range!=='1'){
    jobs.summary=reportURL(model.start,model.end);
  }
  if(model.view==='analysis'){
    const count=Math.round((dayDate(model.end)-dayDate(model.start))/86400000)+1;
    const previousEnd=addDays(model.start,-1);
    jobs.prior=reportURL(addDays(previousEnd,1-count),previousEnd);
    const {first,last}=halfYearRange(model.year,model.half);
    jobs.annual=reportURL(first,last<model.today?last:model.today);
  }
  return jobs;
}
function updateDataErrors(jobs){
  model.summaryError=!!dataErrors.get('summary');
  model.reportError=Object.keys(jobs).some(key=>dataErrors.get(key));
}
function cancelDataRequests(){
  cancelDataPaint();
  loadGeneration++;
  for(const pending of dataRequests.values())pending.controller.abort();
  dataRequests.clear();
}
let dataPaintFrame=0;
function cancelDataPaint(){
  if(dataPaintFrame) cancelAnimationFrame(dataPaintFrame);
  dataPaintFrame=0;
}
async function loadData({refresh=false,force=false,rebuild=false}={}){
  const generation=++loadGeneration,jobs=dataPlan(),urls=new Set(Object.values(jobs));
  for(const [url,pending] of dataRequests){
    if(!urls.has(url)){pending.controller.abort();dataRequests.delete(url);}
  }
  const work=Object.entries(jobs).filter(([key,url])=>{
    if(loadedURLs.get(key)!==url){model[key]=null;dataErrors.delete(key);}
    const live=url.includes(`end=${model.today}`)||url.includes(`date=${model.today}`);
    return force||!model[key]||dataErrors.get(key)||dataRequests.has(url)||refresh&&live;
  });
  updateDataErrors(jobs);
  cancelDataPaint();
  if(rebuild) renderShell();
  else paint();
  await Promise.allSettled(work.map(async([key,url])=>{
    let pending=dataRequests.get(url);
    if(!pending){
      const controller=new AbortController();
      pending={controller,promise:request(url,{},controller.signal)};
      dataRequests.set(url,pending);
      pending.promise.finally(()=>{if(dataRequests.get(url)===pending)dataRequests.delete(url);}).catch(()=>{});
    }
    try{
      const result=await pending.promise;
      if(generation!==loadGeneration)return;
      model[key]=result;loadedURLs.set(key,url);dataErrors.delete(key);
    }catch{
      if(generation!==loadGeneration||pending.controller.signal.aborted)return;
      dataErrors.set(key,true);
    }
    updateDataErrors(jobs);
    if(!dataPaintFrame) dataPaintFrame=requestAnimationFrame(()=>{
      dataPaintFrame=0;
      paint();
    });
  }));
}
async function refreshStatus(){
  const generation=++statusGeneration;
  try{
    const s=await request('/api/status');
    if(s.app!=='focus-time')throw new Error(focusText("服务标识不匹配"));
    if(generation!==statusGeneration)return;
    setStatusSnapshot(s);model.connected=true;
  }catch{
    if(generation!==statusGeneration)return;
    model.connected=false;
  }
  paintStatus();
}
async function route(){
  if(dialog.open)dialog.close();hideTip();
  if(location.hash==='#main'){$('#main').focus();return;}
  const [raw,day]=location.hash.slice(1).split('/');
  if(raw==='settings'){
    if(day==='screenshot'){location.replace('#settings/keyboard');return;}
    model.settingsSection=settingsSections.some(([id])=>id===day)?day:'focus';
    const main=$('#main');
    if(model.view==='settings'&&main.dataset.view==='settings'){
      paintSettingsSection(main);
      return;
    }
  }
  window.scrollTo(0,0);
  if(raw==='records'){location.replace(`#overview/${validDate(day||'')&&day<=model.today?day:model.today}`);return;}
  model.view=navItems.some(([id])=>id===raw)?raw:'overview';
  if(model.view!=='analysis')model.analysisRangeBeforeDay=null;
  if(model.view==='overview'){
    model.selectedDay=validDate(day||'')&&day<=model.today?day:model.today;
    model.range='1';model.start=model.selectedDay;model.end=model.selectedDay;
    model.summary=null;model.prior=null;durationPlots.clear();
  }
  if(model.view==='analysis'&&model.range==='1'){
    model.range='7';model.start=addDays(model.today,-6);model.end=model.today;
    model.summary=null;model.prior=null;durationPlots.clear();
    model.summaryError=false;
  }
  cancelEventRequest();
  model.selectedSegment=null;model.events=[];model.day=null;model.dayReport=null;
  await Promise.all([loadData({rebuild:true}),model.view==='behavior'?loadEvents(true):null]);
}
function selectDay(day){
  if(model.view==='analysis'){
    if(model.analysisRangeBeforeDay&&model.start===day&&model.end===day){exitDaySelection();return;}
    if(!model.analysisRangeBeforeDay){
      model.analysisRangeBeforeDay=model.start!==model.end
        ?{range:model.range,start:model.start,end:model.end}
        :{range:'7',start:addDays(model.today,-6),end:model.today};
    }
    applyRange('custom',day,day,{preserveDaySelection:true});
    return;
  }
  const next=day===model.today?'#overview':`#overview/${day}`;
  if(location.hash===next)void route();else location.hash=next;
}
function exitDaySelection(){
  const previous=model.analysisRangeBeforeDay;if(!previous)return;
  applyRange(previous.range,previous.start,previous.end);
}
const eventLimit=100;
function cancelEventRequest(){
  eventRequest?.abort();
  eventRequest=null;
}
async function loadEvents(reset=false){
  if(eventRequest&&!reset)return;
  cancelEventRequest();
  if(reset)model.events=[];
  const controller=new AbortController();
  eventRequest=controller;
  model.eventError=false;
  paintEvents();
  try{
    const {start,end,eventFilter}=model;
    const data=await request(`/api/events?start=${start}&end=${end}&view=activity&category=${eventFilter}`,{},controller.signal);
    if(eventRequest===controller)model.events=data.items.slice(0,eventLimit);
  }catch(exc){
    if(eventRequest===controller){model.eventError=true;notify(focusText("事件读取失败：{0}", (exc.message)),true);}
  }finally{
    if(eventRequest===controller){eventRequest=null;paintEvents();}
  }
}
const eventLabels={key_down:focusText("键盘按下"),key_up:focusText("键盘松开"),mouse_move:focusText("鼠标移动"),mouse_left_down:focusText("左键按下"),mouse_left_up:focusText("左键松开"),mouse_right_down:focusText("右键按下"),mouse_right_up:focusText("右键松开"),mouse_middle_down:focusText("中键按下"),mouse_middle_up:focusText("中键松开"),mouse_extra_down:focusText("侧键按下"),mouse_extra_up:focusText("侧键松开"),mouse_wheel:focusText("鼠标滚轮"),mouse_wheel_horizontal:focusText("横向滚轮")};
function eventDetail(row){
  if(row.kind.startsWith('key_')){
    if(row.vk_code==null)return `<span class="subtle">${focusText("历史未记录")}</span>`;
    const codes=`VK 0x${row.vk_code.toString(16).toUpperCase().padStart(2,'0')} · SC ${row.scan_code} · Flags ${row.flags}`;
    return `<span class="event-key" tabindex="0" ${tip(codes)}>${escapeHTML(row.key_name||`VK ${row.vk_code}`)}</span>`;
  }
  const buttons={left:focusText("左键"),right:focusText("右键"),middle:focusText("中键"),x1:focusText("侧键 X1"),x2:focusText("侧键 X2"),'x1+x2':focusText("侧键 X1 + X2")};
  const legacyButton={mouse_left_down:'left',mouse_left_up:'left',mouse_right_down:'right',mouse_right_up:'right',mouse_middle_down:'middle',mouse_middle_up:'middle'};
  const name=row.mouse_button||legacyButton[row.kind];
  if(name)return escapeHTML(buttons[name]||name);
  if(row.kind==='mouse_move')return focusText("移动");
  if(row.kind.startsWith('mouse_wheel')){
    if(row.wheel_delta==null)return `<span class="subtle">${focusText("历史未记录方向")}</span>`;
    const direction=row.wheel_delta===0?focusText("无位移"):row.kind==='mouse_wheel_horizontal'?(row.wheel_delta>0?focusText("向右"):focusText("向左")):(row.wheel_delta>0?focusText("向上"):focusText("向下"));
    return `${direction}（${row.wheel_delta>0?'+':''}${row.wheel_delta}）`;
  }
  return `<span class="subtle">${focusText("历史未记录")}</span>`;
}
function paintEvents(){
  if(!$('#events-table'))return;
  const query=model.eventQuery.trim().toLowerCase();
  const rows=query?model.events.filter(r=>[eventLabels[r.kind],r.key_name,r.mouse_button,timeText(r.start),new Date(r.start*1000+8*3600000).toISOString().slice(0,10)].some(v=>String(v||'').toLowerCase().includes(query))):model.events;
  const emptyTitle=model.eventError?focusText("事件未能加载"):eventRequest?focusText("正在读取事件"):query?focusText("当前记录中没有匹配事件"):focusText("所选范围暂无所选类型的事件");
  markup('#events-table',rows.length?`<table class="events-table"><thead><tr><th>${focusText("日期")}</th><th>${focusText("时间")}</th><th>${focusText("事件")}</th><th>${focusText("按键 / 操作")}</th><th>${focusText("次数")}</th><th>${focusText("来源标记")}</th></tr></thead><tbody>${rows.map(r=>`<tr><td>${new Date(r.start*1000+8*3600000).toISOString().slice(0,10)}</td><td>${timeText(r.start)}</td><td>${escapeHTML(eventLabels[r.kind]||r.kind)}</td><td>${eventDetail(r)}</td><td>${formatCount(r.count)}</td><td class="subtle">${r.injected?focusText("软件注入"):focusText("采集器记录")}</td></tr>`).join('')}</tbody></table>`:emptyState(emptyTitle,model.eventError?focusText("请点击刷新重试。"):'','mouse'));
  const count=query?focusText("匹配 {0} / {1} 条", (formatCount(rows.length)), (formatCount(model.events.length))):focusText("最近 {0} 条", (formatCount(rows.length)));
  $('#event-count').textContent=eventRequest&&!model.events.length?'':`${count}${model.eventError? focusText("· 更新失败"):''}`;
  $('[data-action="reload-events"]').disabled=!!eventRequest;
}


function collectionToolbar(kind){
  const isRecord=kind==='record',options=isRecord?[['all',focusText("全部状态")],['active',focusText("专注")],['away',focusText("离开 / 锁屏")],['paused',focusText("暂停")],['offline',focusText("未记录")],['unknown',focusText("采集异常")]]:[['all',focusText("全部事件")],['keyboard',focusText("键盘")],['mouse',focusText("鼠标")]];
  return `<div class="collection-toolbar"><label class="search-field focus-field">${icon('search')}<input id="${kind}-search" type="search" value="${escapeHTML(model[kind+'Query'])}" placeholder="${isRecord?focusText("搜索时间或状态"):focusText("搜索当前事件、按键")}" aria-label="${isRecord?focusText("搜索时间片段"):focusText("搜索当前事件")}" autocomplete="off"></label><details class="filter-menu"><summary>${icon('filter')}<span id="${kind}-filter-label">${options.find(([v])=>v===model[kind+'Filter'])[1]}</span></summary><div class="filter-options" role="group" aria-label="${isRecord?focusText("状态筛选"):focusText("事件筛选")}">${options.map(([value,label])=>`<button data-action="collection-filter" data-kind="${kind}" data-value="${value}" aria-pressed="${model[kind+'Filter']===value}">${label}${icon('check')}</button>`).join('')}</div></details></div>`;
}
function paintRecordTable(){
  const disclosure=$('.record-disclosure');
  if(!disclosure)return;
  if(!model.day){
    markup('#interval-count','');
    if(disclosure.open) markup('#interval-table',emptyState(model.reportError?focusText("记录未能加载"):focusText("正在读取记录"),''));
    return;
  }
  const query=model.recordQuery.trim().toLowerCase();
  const rows=model.day.intervals.map((r,i)=>({...r,index:i})).filter(r=>(model.recordFilter==='all'||r.kind===model.recordFilter||(model.recordFilter==='away'&&r.kind==='locked'))&&(!query||`${labels[r.kind]} ${timeText(r.start)} ${intervalEndText(r.end)} ${fmt(r.end-r.start)}`.toLowerCase().includes(query)));
  markup('#interval-count',focusText("{0} / {1} 个片段", (rows.length), (model.day.intervals.length)));
  if(!disclosure.open){
    markup('#interval-table','');
    return;
  }
  markup('#interval-table',rows.length?`<table><thead><tr><th>${focusText("状态")}</th><th>${focusText("开始")}</th><th>${focusText("结束")}</th><th>${focusText("时长")}</th><th><span class="sr-only">${focusText("操作")}</span></th></tr></thead><tbody>${rows.map(r=>`<tr class="${r.index===model.selectedSegment?'selected':''}" data-action="segment" data-index="${r.index}"><td>${dot(r.kind)}${labels[r.kind]}</td><td>${timeText(r.start)}</td><td>${intervalEndText(r.end)}</td><td>${fmt(r.end-r.start)}</td><td><button class="link-button" data-action="segment" data-index="${r.index}" data-focus="row-${r.index}" aria-label="${focusText("查看第{0}段详情", (r.index+1))}">${focusText("详情 {0}", (icon('chevron')))}</button></td></tr>`).join('')}</tbody></table>`:emptyState(focusText("没有匹配的时间片段"),focusText("试试其他时间、状态，或清空搜索条件。"),'search'));
}
function toggleTodaySegments(trigger){
  const disclosure=document.getElementById(trigger.getAttribute('aria-controls'));
  disclosure.open=!disclosure.open;
  if(disclosure.open) $('summary',disclosure).scrollIntoView({block:'nearest'});
}
document.addEventListener('toggle',event=>{
  if(!event.target.matches('.record-disclosure'))return;
  $('[data-action="today-detail"]')?.setAttribute('aria-expanded',String(event.target.open));
  paintRecordTable();
},true);
function openSegment(){
  openDialog(focusText("片段详情"),`<div id="segment-detail"></div><div class="dialog-actions">${button('segment-prev',focusText("上一片段"),'left','quiet')}${button('segment-next',focusText("下一片段"),'chevron','soft')}</div>`);paintSegment();
}
document.addEventListener('click',event=>{if(!event.target.closest('.filter-menu'))$$('.filter-menu[open]').forEach(el=>el.open=false);});
const dialog=$('#dialog');
function openDialog(title,content,actions=''){dialogReturn=document.activeElement;dialogReturnKey=dialogReturn?.dataset.focus;dialog.innerHTML=`<div class="dialog-head"><h2 id="dialog-title">${title}</h2>${arrow('close-dialog',focusText("关闭"),'close')}</div>${content}${actions}`;if(!dialog.open)dialog.showModal();}
function confirmAction(title, label, onConfirm){
  openDialog(title, '',
    `<div class="dialog-actions">${button('close-dialog',focusText("取消"),'','quiet','autofocus')}${button('confirm-action',label)}</div>`);
  $('[data-action="confirm-action"]',dialog).addEventListener('click',()=>{
    dialog.close();
    onConfirm();
  });
}
dialog.addEventListener('close',()=>{
  if(dialog.open)return;
  rangeDraft=null;
  calendarState=null;
  const target=dialogReturnKey?$$('[data-focus]').find(el=>el.dataset.focus===dialogReturnKey):dialogReturn;
  const focused=document.activeElement;
  if(focused===document.body||focused===dialogReturn||dialog.contains(focused)){
    (target?.isConnected?target:$('#main')).focus({preventScroll:true});
  }
});
dialog.addEventListener('click',event=>{if(event.target===dialog){const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();}});
function presetRange(range){
  const end=model.view==='overview'?model.selectedDay:model.today;
  const start=range==='year'?`${end.slice(0,4)}-01-01`:addDays(end,1-Number(range));
  return {range,start,end};
}
function openRange({initial=model,maxDays=366,apply=applyRange}={}){
  const {range,start,end}=initial;
  rangeDraft={range,start,end,maxDays,apply};
  const fields=[['start',focusText("开始日期")],['end',focusText("结束日期")]].map(([key,title])=>`
    <button type="button" class="date-button range-field" id="range-${key}" data-action="range-field" data-field="${key}" aria-controls="calendar">
      ${icon('calendar')}<span><span class="subtle">${title}</span><time datetime="${rangeDraft[key]}">${rangeDraft[key]}</time></span>
    </button>`).join('');
  openDialog(focusText("选择日期范围"),`<form id="range-form">
    <div class="date-fields">${fields}</div>
    <div id="calendar"></div>
    <div class="dialog-actions">
      <div id="range-error" class="dialog-error inline-feedback" role="status"></div>
      ${button('close-dialog',focusText("取消"),'','quiet')}
      <button class="button" type="submit">${focusText("应用日期范围")}</button>
    </div>
  </form>`);
  showRangeField('start');
}
function showRangeField(target){
  const value=rangeDraft[target];
  calendarState={target,value,month:value.slice(0,7)};
  paintRangeEditor();
}
function paintRangeEditor(){
  for(const control of $$('#range-form .range-field')){
    const value=rangeDraft[control.dataset.field],time=$('time',control);
    time.dateTime=value;
    time.textContent=value;
    control.setAttribute('aria-pressed',String(control.dataset.field===calendarState.target));
  }
  const error=$('#range-error');
  error.textContent=error.title='';
  paintCalendar();
}
function chooseRange(trigger){
  const range=trigger.dataset.value;
  if(range!=='custom'){
    const {start,end}=presetRange(range);
    applyRange(range,start,end);
  }else openRange();
}
function submitRange(){
  const {range,start,end,maxDays,apply}=rangeDraft;
  const days=(dayDate(end)-dayDate(start))/86400000+1;
  if(days<1||end>model.today||days>maxDays){
    const error=$('#range-error');
    const message=days<1?focusText("结束日期早于开始日期"):
      end>model.today?focusText("结束日期晚于今天"):focusText("范围超过 {0} 天",maxDays);
    error.textContent=error.title=message;
    return;
  }
  dialog.close();
  apply(range,start,end);
}
function validDate(value){return /^\d{4}-\d{2}-\d{2}$/.test(value)&&!Number.isNaN(dayDate(value).getTime())&&addDays(value,0)===value;}
function applyRange(value,start,end,{preserveDaySelection=false}={}){
  const hadSelection=!!model.analysisRangeBeforeDay;
  if(!preserveDaySelection)model.analysisRangeBeforeDay=null;
  if(model.range===value&&model.start===start&&model.end===end){if(hadSelection)paintHeatmap();return;}
  model.summaryError=false;durationPlots.clear();
  model.range=value;model.start=start;model.end=end;model.summary=null;model.prior=null;
  if(model.view==='analysis'||model.view==='behavior'){
    $$('.range-controls [data-action="range"]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.value===value)));
  }else renderShell();
  void loadData();if(model.view==='behavior')void loadEvents(true);
}
function openCalendar(target,value){
  calendarState={target,value,month:value.slice(0,7)};
  const actions=target==='day'&&value!==model.today
    ?`<div class="dialog-actions">${button('return-today',focusText("回到今天"),'','quiet')}</div>`:'';
  openDialog(focusText("选择日期"),'<div id="calendar"></div>',actions);
  paintCalendar();
}
function paintCalendar(){
  const {month,value,target}=calendarState;
  const first=`${month}-01`;
  const offset=(new Date(`${first}T12:00:00Z`).getUTCDay()+6)%7;
  const editingRange=target==='start'||target==='end';
  let day=addDays(first,-offset);
  const cells=[];
  for(let i=0;i<42;i++){
    const selected=editingRange?day===rangeDraft.start||day===rangeDraft.end:day===value;
    const insideRange=editingRange&&day>rangeDraft.start&&day<rangeDraft.end;
    const classes=['calendar-day',selected?'selected':'',insideRange?'in-range':'',day===model.today?'today':'',day.slice(0,7)!==month?'outside':''].filter(Boolean).join(' ');
    cells.push(`<button type="button" class="${classes}" data-action="calendar-day" data-day="${day}" data-focus="calendar-${day}" ${day>model.today?'disabled':''} aria-label="${day}" aria-pressed="${selected}">${Number(day.slice(8))}</button>`);
    day=addDays(day,1);
  }
  markup('#calendar',`<div class="calendar-header">
    ${arrow('month-prev',focusText("上个月"),'left','data-focus="calendar-prev"')}
    <strong>${focusText("{0}年 {1}月", (month.slice(0,4)), (Number(month.slice(5))))}</strong>
    ${arrow('month-next',focusText("下个月"),'chevron',`data-focus="calendar-next" ${month>=model.today.slice(0,7)?'disabled':''}`)}
  </div><div class="calendar-grid">${[focusText("一"),focusText("二"),focusText("三"),focusText("四"),focusText("五"),focusText("六"),focusText("日")].map(w=>`<span class="calendar-week">${w}</span>`).join('')}${cells.join('')}</div>`);
}
function chooseCalendarDay(day){
  const {target}=calendarState;
  if(target==='start'||target==='end'){
    rangeDraft[target]=day;
    rangeDraft.range='custom';
    calendarState={target:'end',value:rangeDraft.end,month:day.slice(0,7)};
    paintRangeEditor();
    return;
  }
  dialog.close();
  if(target==='day')selectDay(day);
  else{
    model[target]=day;
    $(target==='exportStart'?'#export-start':'#export-end').innerHTML=icon('calendar')+day;
  }
}
function helpDialog(kind){const content=kind==='privacy'?`<p>${focusText("数据只保存在本机。保存具体按键标识、编码、按下/松开、鼠标按钮和滚轮幅度。计时采集不将按键转换成输入文字，也不读取剪贴板、截图、窗口标题或鼠标坐标。但按键序列可能反映敏感输入，包括密码，无法自动识别并排除密码输入框。")}</p><p>${focusText("暂停期间停止保存键鼠事件，但保留暂停状态观测。关闭网页不会停止后台采集。")}</p>`:`<p>${focusText("后台程序自动记录当前 Windows 会话的活动。短暂离开仍计时，超过离开阈值后会回扣整段空闲时间。锁屏、暂停、采集中断不计为专注。")}</p><p>${focusText("分析页热力图和每日柱状图用于原地筛选当天，不跳转页面；“今天”页切换日期后，可以展开时间片段查看详情。")}</p><p>${focusText("采集断开时，按项目 README 的启动说明恢复原服务，再点「重试连接」。关闭网页后，后台仍会继续采集。")}</p>`;openDialog(kind==='privacy'?focusText("数据与隐私"):focusText("使用帮助"),`<div class="dialog-description">${content}</div>`, `<div class="dialog-actions">${button('close-dialog',focusText("知道了"),'','')}</div>`);}
async function toggle(){
  if(actionBusy||!model.connected)return;
  actionBusy=true;statusGeneration++;paintStatus();
  try{
    const paused=model.status.settings.paused;
    setStatusSnapshot(await request(paused?'/api/resume':'/api/pause',{method:'POST',body:'{}'}));
    if(model.view==='overview'&&model.selectedDay===model.today)void loadData({refresh:true});
  }catch(exc){notify(focusText("操作失败：")+exc.message,true);await refreshStatus();}
  finally{actionBusy=false;paintStatus();}
}
async function exportCSV(){const start=model.exportStart,end=model.exportEnd;if(start>end||end>model.today||(dayDate(end)-dayDate(start))/86400000>365){notify(focusText("导出范围须为 1–366 天，结束日期不能晚于今天。"),true);return;}const control=$('[data-action="export"]');control.disabled=true;try{const res=await (typeof focusFetch === 'function' ? focusFetch : fetch)(`/api/export?start=${start}&end=${end}`,{signal:AbortSignal.timeout(10000)});if(!res.ok)throw new Error(focusText("服务未能生成导出文件"));const blob=await res.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=`focus-${start}-${end}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);notify(focusText("CSV 已生成并开始下载"));}catch(exc){notify(focusText("导出失败：")+exc.message,true);}finally{control.disabled=false;}}
document.addEventListener('click',event=>{const el=event.target.closest('[data-action]');if(!el||el.disabled)return;const action=el.dataset.action;hideTip();if(action==='collection-filter'){const kind=el.dataset.kind,changed=model[kind+'Filter']!==el.dataset.value;model[kind+'Filter']=el.dataset.value;$$(`[data-action="collection-filter"][data-kind="${kind}"]`).forEach(b=>b.setAttribute('aria-pressed',String(b===el)));const trigger=$(`#${kind}-filter-label`);if(trigger)trigger.textContent=el.textContent;const menu=el.closest('details');menu.open=false;$('summary',menu).focus({preventScroll:true});if(kind==='record')paintRecordTable();else if(changed)void loadEvents(true);}else if(action==='clear-collection'){const kind=el.dataset.kind;model[kind+'Query']='';$('#'+kind+'-search').value='';if(kind==='record')paintRecordTable();else paintEvents();}else if(action==='toggle')void toggle();else if(action==='retry'){void refreshStatus().then(()=>loadData({force:true}));}else if(action==='today-detail'){toggleTodaySegments(el);}else if(action==='return-today'){selectDay(model.today);}else if(action==='select-day'){selectDay(el.dataset.day);}else if(action==='exit-day-selection'){const day=model.start;exitDaySelection();($(`[data-focus="heat-${day}"]`)||$('[data-action="range"][aria-pressed="true"]'))?.focus({preventScroll:true});}else if(action==='range'){chooseRange(el);}else if(action==='range-field'){showRangeField(el.dataset.field);}else if(action==='chart-style'){prefs[el.dataset.key]=el.dataset.value;storePrefs();$$('button',el.parentElement).forEach(b=>b.setAttribute('aria-pressed',String(b===el)));paintAnalysisCharts();}else if(action==='half-prev'||action==='half-next'){model.half+=action==='half-prev'?-1:1;if(model.half===0){model.year--;model.half=2;}if(model.half===3){model.year++;model.half=1;}model.annual=null;void loadData();}else if(action==='day-prev'||action==='day-next'){selectDay(addDays(model.selectedDay,action==='day-prev'?-1:1));}else if(action==='pick-day'){openCalendar('day',model.selectedDay);}else if(action==='segment'||action==='open-segment'){model.selectedSegment=Number(el.dataset.index);openSegment();}else if(action==='segment-prev'||action==='segment-next'){model.selectedSegment+=action==='segment-prev'?-1:1;paintSegment();}else if(action==='step'){const input=$('#'+el.dataset.field);input.value=Math.min(Number(input.max),Math.max(Number(input.min),Number(input.value)+Number(el.dataset.step)));input.dispatchEvent(new Event('input',{bubbles:true}));}else if(action==='language'){void changeLanguage(el.dataset.value);}else if(action==='preference'){prefs[el.dataset.key]=el.dataset.key==='hour12'?el.dataset.value==='true':el.dataset.value;storePrefs();$$(`[data-key="${el.dataset.key}"]`).forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.value===el.dataset.value)));paint();}else if(action==='export-start'||action==='export-end'){openCalendar(action==='export-start'?'exportStart':'exportEnd',action==='export-start'?model.exportStart:model.exportEnd);}else if(action==='calendar-day'){chooseCalendarDay(el.dataset.day);}else if(action==='month-prev'||action==='month-next'){const d=new Date(`${calendarState.month}-15T12:00:00Z`);d.setUTCMonth(d.getUTCMonth()+(action==='month-prev'?-1:1));calendarState.month=d.toISOString().slice(0,7);paintCalendar();}else if(action==='close-dialog'){dialog.close();}else if(['help','privacy'].includes(action)){helpDialog(action);}else if(action==='export'){void exportCSV();}else if(action==='reload-events'){void loadEvents();}});
document.addEventListener('input',event=>{
  const input=event.target;
  if(input.id==='record-search'||input.id==='event-search'){
    const kind=input.id.split('-')[0];
    model[kind+'Query']=input.value;
    if(kind==='record')paintRecordTable();else paintEvents();
  }else if(input.form?.id==='settings-form'){
    queueFocusSetting(input,input.form);
  }
});
document.addEventListener('submit',event=>{
  event.preventDefault();
  if(event.target.id==='range-form')submitRange();
});
let tipTarget=null;
function showTip(target){
  const text=target?.dataset.tip,title=target?.dataset.chartTitle;if(!text&&!title)return;
  const tooltip=$('#tooltip');tipTarget=target;
  tooltip.classList.toggle('chart-tooltip',!!title);
  if(title)tooltip.innerHTML=`<span class="tooltip-date">${escapeHTML(title)}</span><strong class="tooltip-value">${escapeHTML(target.dataset.chartValue)}</strong>`;
  else tooltip.textContent=text;
  tooltip.hidden=false;
  const anchor=title?target.querySelector('.chart-bar'):target;
  const r=anchor.getBoundingClientRect(),t=tooltip.getBoundingClientRect();
  tooltip.style.left=Math.max(8,Math.min(innerWidth-t.width-8,r.left+r.width/2-t.width/2))+'px';
  tooltip.style.top=(r.top-t.height-10>8?r.top-t.height-10:Math.min(innerHeight-t.height-8,r.bottom+10))+'px';
  target.classList.add('chart-hovered');
}
function hideTip(){tipTarget?.classList.remove('chart-hovered');tipTarget=null;$('#tooltip').hidden=true;}
const tipElement=target=>target?.closest?.('[data-tip],[data-chart-title]');
document.addEventListener('pointerover',e=>{const target=tipElement(e.target);if(target&&target!==tipTarget){tipTarget?.classList.remove('chart-hovered');showTip(target);}});
document.addEventListener('pointerout',e=>{const from=tipElement(e.target),to=tipElement(e.relatedTarget);if(from&&from!==to){if(to){from.classList.remove('chart-hovered');showTip(to);}else hideTip();}});
document.addEventListener('focusin',e=>{const target=tipElement(e.target);if(target)showTip(target);});
document.addEventListener('focusout',hideTip);
document.addEventListener('click',event=>{
  const heading=event.target.closest('.settings-group-heading h2[data-tip]');
  if(heading)showTip(heading);
  else if(tipTarget?.matches('.settings-group-heading h2[data-tip]'))hideTip();
});
document.addEventListener('scroll',hideTip,true);addEventListener('resize',hideTip);
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){hideTip();$$('.filter-menu[open]').forEach(el=>el.open=false);}
  const el=e.target.closest('svg [role="button"]');
  if(el&&(e.key==='Enter'||e.key===' ')){e.preventDefault();if(el.dataset.action)el.dispatchEvent(new MouseEvent('click',{bubbles:true}));else showTip(el);}
  if(el&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const bars=$$('[role="button"]',el.closest('svg')),index=bars.indexOf(el);bars[Math.max(0,Math.min(bars.length-1,index+(e.key==='ArrowRight'?1:-1)))].focus();}
});
let pollingStatus=false;
async function statusLoop(){
  clearTimeout(statusTimer);
  if(document.hidden||pollingStatus)return;
  pollingStatus=true;
  try{
    if(!actionBusy)await refreshStatus();
  }finally{
    pollingStatus=false;
    if(!document.hidden)statusTimer=setTimeout(statusLoop,30000);
  }
}
async function reportLoop(){clearTimeout(reportTimer);if(document.hidden)return;const today=isoToday();if(today!==model.today){const followingToday=model.selectedDay===model.today&&location.hash==='#overview';model.today=today;if(followingToday)model.selectedDay=today;if(model.range!=='custom'&&(model.view!=='overview'||followingToday)){model.end=today;model.start=model.range==='year'?`${today.slice(0,4)}-01-01`:addDays(today,1-Number(model.range));}renderShell();if(model.view==='behavior'&&model.range!=='custom')void loadEvents(true);}if(model.view==='draft')await screenshotTimeline?.refreshVisible();else if(!dataRequests.size)await loadData({refresh:true});reportTimer=setTimeout(reportLoop,15000);}
document.addEventListener('visibilitychange',()=>{
  clearTimeout(statusTimer);
  clearTimeout(reportTimer);
  if(document.hidden){
    clearTimeout(sessionClockTimer);
    sessionSampleAt=null;
    cancelDataRequests();
  }else{
    void statusLoop();
    void reportLoop();
  }
});
addEventListener('hashchange',()=>void route());
void route().catch(error => {
  window.focusStartupError = error.message;
  console.error(focusText("Focus Time 页面初始化失败"), error);
});
void statusLoop();
reportTimer=setTimeout(reportLoop,15000);
window.focusWindowMounted = Boolean($('#main').dataset.view);
if (window.focusWindowMounted) focusWindowReady();
