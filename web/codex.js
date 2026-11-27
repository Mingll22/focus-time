'use strict';

// This view only uses GET endpoints. It never sends controls to Codex.
const CodexPanel = (() => {
  const names = {user:'用户输入',commentary:'阶段进度',final_answer:'最终回复',assistant:'模型消息（phase 未知）',reasoning:'可读推理摘要',tool:'工具',context:'环境 / 协议上下文',lifecycle:'生命周期',other:'其他 / 未知',invalid:'无法解析'};
  const state = {source:'',project:'',thread:null,threads:[],threadCursor:null,threadBefore:'',types:['user','commentary','final_answer'],raw:false,events:new Map(),cursor:null,watermark:0,follow:true};
  let timer, generation=0, controller, busy=false;
  const q = value => encodeURIComponent(value);
  const date = value => value ? new Date(typeof value==='number'?value*1000:value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}) : '时间未知';
  const shortProject = value => value?.split(/[\\/]/).filter(Boolean).pop() || '项目未知';
  const originLabel = value => {if(!value)return '来源未知';if(value.startsWith('{')){try{return JSON.parse(value).subagent?'子代理':'其他来源';}catch{return '来源未知';}}return value;};
  const mb = value => `${(value/1048576).toFixed(1)} MB`;
  const get = path => request(path,{},controller.signal);
  function layout(){return `<div class="page-heading"><div><h1>Codex 会话</h1><p>只读观察 · 继续在原来的 CLI 中工作</p></div>${button('codex-refresh','刷新','refresh','soft')}</div>
    <div id="codex-feedback" class="stale-note codex-feedback" role="status" aria-live="polite"></div>
    <details class="codex-sources"><summary>数据源与采集状态 <span id="codex-summary">正在连接</span></summary><div id="codex-sources"></div></details>
    <div class="codex-workspace"><aside class="panel codex-browser" aria-label="项目和线程"><div class="panel-head"><h2>项目与线程</h2></div>
      <details class="filter-menu codex-project-menu"><summary id="codex-project-label">全部项目</summary><div class="filter-popover" id="codex-projects"></div></details>
      <div id="codex-threads" class="codex-threads"></div><div id="codex-thread-more"></div></aside>
      <section class="panel codex-reader" aria-label="会话时间线"><div class="panel-head"><div class="codex-thread-heading"><h2 id="codex-title">选择会话</h2><p id="codex-thread-meta" class="subtle"></p></div></div>
        <div class="codex-toolbar"><div class="segmented" aria-label="时间线视图"><button data-codex-mode="default" aria-pressed="true">重点消息</button><button data-codex-mode="all" aria-pressed="false">全部事件</button><button data-codex-mode="raw" aria-pressed="false">原始记录</button></div>
          <details class="filter-menu"><summary>类型筛选</summary><div class="filter-popover codex-types">${Object.entries(names).map(([key,label])=>`<button class="filter-option" data-codex-type="${key}" aria-pressed="${state.types.includes(key)}">${label}</button>`).join('')}</div></details>
          <button class="button quiet" data-action="codex-latest" id="codex-follow">跟随最新</button></div>
        <p id="codex-page-note" class="subtle codex-page-note"></p><div id="codex-history"></div>
        <div id="codex-timeline" class="codex-timeline" tabindex="0" aria-label="按时间排列的消息"></div>
      </section></div>`;}
  function feedback(text=''){const el=$('#codex-feedback');if(el)el.textContent=text;}
  async function status(){
    const data=await get('/api/codex/status');
    if(!$('#codex-sources'))return;
    const failure=data.sources.some(s=>s.error), pending=data.sources.some(s=>s.pending_bytes);
    $('#codex-summary').textContent=`每 ${data.interval_seconds} 秒采集 · ${failure?'部分来源读取失败':pending?'历史回填 / 等待完整行':'已读至当前文件末尾'}`;
    markup('#codex-sources',data.sources.length?data.sources.map(s=>`<div class="codex-source"><strong>${escapeHTML(s.label)}</strong><span>${s.success_at?'最后成功 '+date(s.success_at):'尚未完成首次采集'}</span><p class="${s.error?'codex-error':'subtle'}">${s.error?escapeHTML(s.error):`${s.files_found} 个日志 · 已读 ${mb(s.stored_bytes)} · 待读 ${mb(s.pending_bytes)}`}</p><p class="subtle">上轮读取 ${mb(s.bytes_read)} / ${s.records_read} 条 · ${Math.round(s.duration_ms||0)} ms · 采集线程 CPU ${Math.round(s.cpu_ms||0)} ms</p><code>${escapeHTML(s.path)}</code></div>`).join(''):emptyState('没有配置数据源','在本机 codex-sources.json 中配置日志目录。'));
  }
  function paintThreads(projects){
    if(projects)markup('#codex-projects',`<button class="filter-option" data-codex-project="">全部项目</button>`+projects.map(p=>`<button class="filter-option" data-codex-project="${escapeHTML(JSON.stringify([p.source_id,p.project||'']))}" ${tip(p.project||'项目未知')}>${escapeHTML(shortProject(p.project))}<small>${escapeHTML(p.source_id)} · ${p.threads}</small></button>`).join(''));
    markup('#codex-threads',state.threads.length?state.threads.map(t=>`<button class="codex-thread ${state.thread?.id===t.id?'selected':''}" data-codex-thread="${t.id}" aria-pressed="${state.thread?.id===t.id}"><strong>${escapeHTML(t.title||t.session_id)}</strong><span>${escapeHTML(shortProject(t.project))} · ${escapeHTML(originLabel(t.origin))}</span><small>${date(t.latest)}</small></button>`).join(''):emptyState('暂无会话','首次历史采集尚未完成，或这个项目没有日志。'));
    markup('#codex-thread-more',state.threadCursor?button('codex-more-threads','下一页线程','','quiet'):'');
    $('#codex-project-label').textContent=state.project?shortProject(state.project):'全部项目';
  }
  async function threads(more=false,refresh=false){
    const before=more?state.threadCursor:refresh?state.threadBefore:'';
    const data=await get(`/api/codex/threads?source=${q(state.source)}&project=${q(state.project)}&before=${q(before)}`);
    state.threadBefore=before;
    state.threads=data.items;state.threadCursor=data.next_before;paintThreads(data.projects);
    if(!state.thread&&state.threads.length)await choose(state.threads[0].id);
  }
  function paintModes(){
    $$('[data-codex-mode]').forEach(el=>el.setAttribute('aria-pressed',el.dataset.codexMode===(state.raw?'raw':state.types.length===Object.keys(names).length?'all':'default')));
    $$('[data-codex-type]').forEach(el=>{el.setAttribute('aria-pressed',state.types.includes(el.dataset.codexType));el.disabled=state.raw;});
    $('#codex-follow').textContent=state.follow?'跟随最新':'回到最新';
  }
  function entry(e){return `<article class="codex-event codex-${e.category}" data-event-id="${e.id}"><div class="codex-event-meta"><strong>${escapeHTML(names[e.category]||e.category)}</strong><time>${escapeHTML(date(e.timestamp))}</time><span ${tip(e.turn_id?`turn ${e.turn_id} · ${e.turn_basis==='explicit'?'日志显式关联':'沿用最近 turn 上下文'}`:'日志未提供 turn 关联')}>${e.turn_id?'turn '+escapeHTML(e.turn_id.slice(-8)):'turn 未知'}</span></div>
      ${state.raw?`<p class="subtle">${escapeHTML(e.event_type)} · 行 ${e.line}${e.group_id?' · 同一消息的另一种表示':''}</p>`:''}
      ${e.preview?e.category==='tool'||e.category==='context'?`<details><summary>${escapeHTML(e.preview.slice(0,110))}</summary><pre class="codex-message">${escapeHTML(e.preview)}</pre></details>`:`<pre class="codex-message">${escapeHTML(e.preview)}</pre>`:`<p class="subtle">${e.category==='reasoning'?'这条记录没有可读推理摘要':escapeHTML(e.event_type)}</p>`}
      ${e.text_length>4000?`<button class="link-button" data-codex-detail="${e.id}" data-detail-kind="text">继续读取完整消息（${e.text_length.toLocaleString()} 字符）</button>`:''}
      <details class="codex-raw" data-raw-id="${e.id}"><summary>查看原始记录与来源</summary><div class="codex-detail"></div></details></article>`;}
  function paintEvents(reset=false){
    const container=$('#codex-timeline');if(!container)return;
    const atBottom=container.scrollHeight-container.scrollTop-container.clientHeight<70;
    if(reset)container.replaceChildren();
    const ordered=[...state.events.values()].sort((a,b)=>a.sort_at-b.sort_at||a.id-b.id);
    for(const e of ordered){
      const existing=container.querySelector(`[data-event-id="${e.id}"]`);
      if(existing&&existing.dataset.revision!==String(e.revision))existing.remove();
      if(!container.querySelector(`[data-event-id="${e.id}"]`)){
        const template=document.createElement('template');template.innerHTML=entry(e);
        const node=template.content.firstElementChild;
        node.dataset.revision=String(e.revision);
        const next=ordered.find(x=>(x.sort_at>e.sort_at||x.sort_at===e.sort_at&&x.id>e.id)&&container.querySelector(`[data-event-id="${x.id}"]`));
        container.insertBefore(node,next?container.querySelector(`[data-event-id="${next.id}"]`):null);
      }
    }
    for(const el of $$('[data-event-id]',container))if(!state.events.has(Number(el.dataset.eventId)))el.remove();
    container.querySelector('.empty-state')?.remove();
    if(!ordered.length)container.innerHTML=emptyState('当前筛选没有消息','可切换“全部事件”或等待下一次采集。');
    markup('#codex-history',state.cursor?button('codex-older',state.events.size>=200?'更早一页':'加载更早消息','','quiet'):'');
    $('#codex-page-note').textContent=`已显示 ${ordered.length} 条${state.raw?'原始记录':'事件'} · ${state.follow?'自动更新':'正在阅读历史'} · 日志安静不代表任务完成`;
    if(state.follow&&(reset||atBottom))container.scrollTop=container.scrollHeight;
    paintModes();
  }
  async function events(mode='reset'){
    if(!state.thread)return;
    const url=`/api/codex/events?thread=${state.thread.id}&mode=${state.raw?'raw':'timeline'}&types=${q(state.types.length?state.types.join(','):'none')}`;
    if(!state.types.length&&!state.raw){state.events.clear();state.cursor=null;paintEvents(true);return;}
    const data=await get(url+(mode==='older'?`&cursor=${q(state.cursor)}`:mode==='new'?`&after=${state.watermark}`:''));
    if(mode==='reset'||mode==='older'&&state.events.size>=200)state.events.clear();
    for(const e of data.items)state.events.set(e.id,e);
    if(mode!=='new')state.cursor=data.next_cursor;
    if(mode!=='older')state.watermark=data.watermark;
    if(mode==='new'&&state.events.size>200){
      const sorted=[...state.events.values()].sort((a,b)=>a.sort_at-b.sort_at||a.id-b.id);
      for(const e of sorted.slice(0,sorted.length-200))state.events.delete(e.id);
      // A fresh latest page restores a valid older cursor after trimming.
      await events('reset');return;
    }
    paintEvents(mode==='reset');
  }
  async function choose(id){
    state.thread=state.threads.find(t=>t.id===id)||state.thread;
    if(!state.thread)return;
    state.follow=true;state.events.clear();state.cursor=null;state.watermark=0;
    $('#codex-title').textContent=state.thread.title||state.thread.session_id;
    $('#codex-thread-meta').textContent=`${state.thread.source_id} · ${originLabel(state.thread.origin)} · ${state.thread.project||'项目未知'}`;
    paintThreads();paintEvents(true);await events();
  }
  async function detail(id,kind,offset,target){
    const data=await get(`/api/codex/event?id=${id}&kind=${kind}&offset=${offset}`);
    if(!offset)target.replaceChildren();
    if(!offset&&kind==='raw'){
      const meta=document.createElement('p');meta.className='subtle';meta.textContent=`${data.source_id} · ${data.path} · 行 ${data.line} · 字节 ${data.byte_offset} · 采集于 ${date(data.collected_at)}`;target.append(meta);
    }
    target.querySelector('[data-detail-next]')?.remove();
    const pre=document.createElement('pre');pre.className='codex-message codex-raw-text';pre.textContent=data.content;target.append(pre);
    if(data.next_offset!==null){const next=document.createElement('button');next.className='link-button';next.dataset.detailNext='true';next.textContent='读取下一段';next.addEventListener('click',()=>run(()=>detail(id,kind,data.next_offset,target)));target.append(next);}
  }
  async function run(action){
    if(busy)return;busy=true;const epoch=generation;
    try{await action();if(epoch===generation)feedback();}catch(exc){if(epoch===generation)feedback('读取失败，已有内容可能过时：'+exc.message);}finally{if(epoch===generation)busy=false;}
  }
  async function poll(){
    clearTimeout(timer);
    if(!document.hidden)await run(async()=>{await status();await threads(false,true);if(state.thread&&state.follow)await events('new');});
    if($('#codex-timeline'))timer=setTimeout(poll,5000);
  }
  async function start(){
    controller=new AbortController();busy=false;
    await run(async()=>{await status();await threads();if(state.thread)await choose(state.thread.id);});
    timer=setTimeout(poll,5000);
  }
  function stop(){generation++;clearTimeout(timer);controller?.abort();busy=false;}
  document.addEventListener('click',event=>{
    if(!$('#codex-timeline'))return;
    const el=event.target.closest('button');if(!el)return;
    if(el.dataset.codexThread)void run(()=>choose(Number(el.dataset.codexThread)));
    if(el.dataset.codexProject!==undefined)void run(async()=>{
      [state.source,state.project]=el.dataset.codexProject?JSON.parse(el.dataset.codexProject):['',''];state.thread=null;
      el.closest('details').open=false;await threads();if(!state.thread){state.events.clear();$('#codex-title').textContent='选择会话';$('#codex-thread-meta').textContent='';paintEvents(true);}
    });
    if(el.dataset.codexMode)void run(async()=>{state.raw=el.dataset.codexMode==='raw';state.types=el.dataset.codexMode==='default'?['user','commentary','final_answer']:Object.keys(names);state.follow=true;await events();});
    if(el.dataset.codexType)void run(async()=>{const type=el.dataset.codexType;state.types=state.types.includes(type)?state.types.filter(t=>t!==type):[...state.types,type];state.follow=true;await events();});
    if(el.dataset.action==='codex-older')void run(async()=>{state.follow=false;await events('older');});
    if(el.dataset.action==='codex-latest')void run(async()=>{state.follow=true;await events();});
    if(el.dataset.action==='codex-more-threads')void run(()=>threads(true));
    if(el.dataset.action==='codex-refresh')void run(async()=>{await status();await threads();if(state.follow)await events();});
    if(el.dataset.codexDetail)void run(async()=>{const target=document.createElement('div');el.after(target);await detail(Number(el.dataset.codexDetail),'text',0,target);el.remove();});
  });
  document.addEventListener('toggle',event=>{
    const el=event.target;
    if(el.matches?.('[data-raw-id]')&&el.open&&!el.querySelector('.codex-detail').textContent){
      void run(()=>detail(Number(el.dataset.rawId),'raw',0,el.querySelector('.codex-detail')));
    }
  },true);
  return {layout,start,stop};
})();
