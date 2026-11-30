// Run with: node tests/test_web_charts.js
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('web/app.js', 'utf8');
const context = vm.createContext({});
vm.runInContext(source.slice(source.indexOf('function dayPeriods('), source.indexOf('// Monotone cubic')), context);

const hours = Array.from({length: 24}, (_, hour) => hour * 60);
const groups = context.dayPeriods({hours});
assert.deepEqual(Array.from(groups, group => group.active_seconds), [900, 3060, 5220, 7380]);
assert.equal(groups.reduce((sum, group) => sum + group.active_seconds, 0), hours.reduce((sum, value) => sum + value, 0));
assert.equal(groups[3].range, '18:00–24:00');
assert.equal(context.dayPeriods(null), null);
assert(context.dayPeriods({hours: Array(24).fill(0)}).every(group => group.active_seconds === 0));

const midnight = Date.parse('2026-10-12T00:00:00+08:00') / 1000;
for (const width of [244, 314, 646, 1024]) {
  for (const duration of [93 * 60, 7 * 3600 + 33 * 60, 23 * 3600 + 59 * 60, 7 * 86400, 30 * 86400, 365 * 86400]) {
    const ticks = Array.from(context.activityTicks(midnight, midnight + duration, width));
    assert(ticks.length > 0);
    assert(ticks.length <= (width < 500 ? 3 : 6));
    assert(ticks.every(at => at >= midnight && at <= midnight + duration && (at + 28800) % 3600 === 0));
    assert(ticks.every((at, i) => i === 0 || at > ticks[i - 1]));
  }
}
console.log('Chart checks passed: four-period totals and whole-hour axes across short/long ranges and viewport sizes.');

Object.assign(context,{dateLabel:value=>value,weekday:()=>'',escapeHTML:value=>value,fmt:seconds=>`${seconds}秒`});
const recentDays=[0,0,60,3600,5340,21600,86400].map((active_seconds,i)=>({
  date:`2026-11-1${i}`,active_seconds,observed_seconds:i===0?0:86400,
}));
const barLabels=html=>Array.from(html.matchAll(/class="chart-value-label"[^>]*>([^<]+)/g),match=>match[1]);
const wideChart={clientWidth:1024,clientHeight:205};
const dailyLabels=['0.0h','0.0h','0.0h','1.0h','1.5h','6.0h','24.0h'];
const recentChart=context.barChart(recentDays,'daily',wideChart);
assert.deepEqual(barLabels(recentChart),dailyLabels);
assert.match(recentChart,/data-chart-value="5340秒"/);
const narrowChart=context.barChart(recentDays,'daily',{clientWidth:254,clientHeight:190});
assert.deepEqual(barLabels(narrowChart),dailyLabels);
assert.match(narrowChart,/class="bar-chart" width="274"/);
assert.deepEqual(barLabels(context.barChart(groups,'periods',wideChart)),['0.3h','0.8h','1.4h','2.0h']);
const hourlyBars=Array.from({length:24},(_,i)=>({active_seconds:i*3600}));
assert.deepEqual(barLabels(context.barChart(hourlyBars,'hourly',wideChart)),hourlyBars.map((_,i)=>`${i}.0h`));
const narrowHourly=context.barChart(hourlyBars,'hourly',{clientWidth:254,clientHeight:205});
assert.match(narrowHourly,/class="bar-chart" width="214" height="205"/);
assert.equal([...narrowHourly.matchAll(/class="chart-bar"/g)].length,24);
assert.match(narrowHourly,/data-chart-title="23:00–24:00" data-chart-value="82800秒"/);
assert.deepEqual(barLabels(narrowHourly),[]);
console.log('Bar checks passed: hour bars fit the narrow plot with all 24 precise readings.');

vm.runInContext(`const dayDate=value=>new Date(value+'T00:00:00+08:00');\n`+
  source.slice(source.indexOf('function dailyActivity('),source.indexOf('function activitySeries('))+
  source.slice(source.indexOf('function dailyActivityLabelIndices('),source.indexOf('function paintActivity('))+
  source.slice(source.indexOf('function halfYearRange('),source.indexOf('function paintHeatmap(')),context);
assert.deepEqual(Array.from(context.dailyActivityLabelIndices(7,266,38)),[0,1,2,3,4,5,6]);
for(const [count,width] of [[7,180],[30,275],[31,1107],[366,1107]]){
  const indices=Array.from(context.dailyActivityLabelIndices(count,width,38));
  assert.equal(indices[0],0);
  assert.equal(indices.at(-1),count-1);
  assert(indices.slice(1).every((index,i)=>(index-indices[i])*width/(count-1)>=38));
}
assert.equal(context.dailyActivity(null),null);
const daily=context.dailyActivity({total_seconds:7200,days:[
  {date:'2026-10-21',active_seconds:0},
  {date:'2026-10-22',active_seconds:1800},
  {date:'2026-10-23',active_seconds:5400},
]});
assert.deepEqual(Array.from(daily.points,p=>p.value),[0,.5,1.5]);
assert.equal(daily.total,7200);
assert.equal(daily.points[2].seconds,5400);
assert.equal(daily.points[1].start-daily.points[0].start,86400);
assert.equal(daily.points[0].start,Date.parse('2026-10-21T00:00:00+08:00')/1000);
for(const [year,half,days] of [[2024,1,182],[2025,1,181],[2026,2,184]]){
  const {first,last}=context.halfYearRange(year,half);
  assert.equal((Date.parse(last)-Date.parse(first))/86400000+1,days);
}
console.log('Analysis checks passed: daily duration units, zero days, Beijing dates and leap-year half-year boundaries.');

const hourlyReport={start:'2026-10-22',end:'2026-10-22',total_seconds:7200,
  hours:[1800,3600,1800,...Array(21).fill(0)]};
const hourly=context.durationActivity(hourlyReport,Date.parse('2026-10-23T12:00:00+08:00')/1000);
assert.equal(hourly.granularity,'hour');
assert.equal(hourly.points.length,24);
assert.deepEqual(Array.from(hourly.points.slice(0,3),p=>p.value),[30,60,30]);
assert.equal(hourly.points.reduce((s,p)=>s+p.seconds,0),hourly.total);
assert(hourly.points.every(p=>p.end-p.start===3600&&!p.partial));
const currentMidnight=Date.parse('2026-10-22T00:00:00+08:00')/1000;
const partial=context.durationActivity(hourlyReport,currentMidnight+2.5*3600);
assert.equal(partial.points.length,3);
assert.equal(partial.points[2].partial,true);
assert.equal(partial.points[2].end,currentMidnight+2.5*3600);
assert.equal(context.durationActivity(hourlyReport,currentMidnight).points.length,0);
assert.equal(context.durationActivity(hourlyReport,currentMidnight+3600).points.length,1);
assert.equal(context.durationActivity(null),null);
console.log('Hourly duration checks passed: minutes, 24 historical hours, partial hour, future exclusion and midnight.');

const selectionModel={view:'analysis',today:'2026-10-23',range:'7',start:'2026-10-17',end:'2026-10-23',analysisRangeBeforeDay:null};
const selectionLocation={hash:'#analysis'};
const selectionContext=vm.createContext({model:selectionModel,location:selectionLocation,
  $$:()=>[],paint:()=>{},paintHeatmap:()=>{},loadData:()=>{},activityIndex:null,
  route:()=>{throw new Error('Unexpected navigation');}});
vm.runInContext(source.split('\n').filter(line=>/^const (dayDate|addDays) =/.test(line)).join('\n'),selectionContext);
vm.runInContext(source.slice(source.indexOf('function selectDay('),source.indexOf('async function loadEvents(')),selectionContext);
vm.runInContext(source.slice(source.indexOf('function applyRange('),source.indexOf('function openCalendar(')),selectionContext);
const selectedRange=()=>[selectionModel.range,selectionModel.start,selectionModel.end];
selectionContext.selectDay('2026-10-17');
assert.deepEqual(selectedRange(),['custom','2026-10-17','2026-10-17']);
selectionContext.selectDay('2026-10-18');
assert.deepEqual(selectedRange(),['custom','2026-10-18','2026-10-18']);
selectionContext.selectDay('2026-10-18');
assert.deepEqual(selectedRange(),['7','2026-10-17','2026-10-23']);
assert.equal(selectionModel.analysisRangeBeforeDay,null);
selectionContext.applyRange('custom','2026-09-03','2026-10-20');
selectionContext.selectDay('2026-10-17');
selectionContext.selectDay('2026-10-18');
selectionContext.exitDaySelection();
assert.deepEqual(selectedRange(),['custom','2026-09-03','2026-10-20']);
selectionContext.selectDay('2026-10-17');
selectionContext.applyRange('30','2026-09-24','2026-10-23');
assert.equal(selectionModel.analysisRangeBeforeDay,null);
selectionContext.selectDay('2026-10-18');
selectionContext.exitDaySelection();
assert.deepEqual(selectedRange(),['30','2026-09-24','2026-10-23']);
selectionContext.selectDay('2026-10-17');
selectionContext.applyRange('custom','2026-10-17','2026-10-17');
assert.equal(selectionModel.analysisRangeBeforeDay,null,'Applying even the same custom date clears temporary selection');
selectionContext.selectDay('2026-10-17');
selectionContext.exitDaySelection();
assert.deepEqual(selectedRange(),['7','2026-10-17','2026-10-23'],'Single-day entry returns to a useful multi-day range');
assert.equal(selectionLocation.hash,'#analysis');
selectionModel.view='overview';
selectionContext.selectDay('2026-10-17');
assert.equal(selectionLocation.hash,'#overview/2026-10-17');
console.log('Date selection checks passed: repeat-click exit, original/custom range restore, preset reset, single-day entry and no analysis navigation.');

