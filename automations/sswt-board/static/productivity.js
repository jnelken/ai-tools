'use strict';
const el = id => document.getElementById(id);
const format = n => n == null ? '—' : n.toLocaleString('en-US', {maximumFractionDigits: 2});
const short = day => new Date(day+'T12:00Z').toLocaleDateString('en-US', {month:'short',day:'numeric',timeZone:'UTC'});
const changes = [
  ['2026-11-07','Roadmap worker defaults changed'],
  ['2026-11-13','Peer reviews switched to Sol and Opus high'],
  ['2026-12-04','Session audit and PR completion checks'],
  ['2026-12-10','Separate work queues and leases'],
  ['2026-12-11','Stacked PR posting changed'],
];
const hints = [
  'Candidate turns exclude detected bots and duplicates.',
  'Distinct sessions with candidate turns. A session can appear in multiple periods.',
  'Possible corrections are replies starting with cues such as “actually”, “wrong” or “wait”. These can include ordinary conversation.',
  'Status checks count standalone questions such as “done?” or “merged?”.',
  'Median elapsed minutes to the next reply after a Decisions block. Includes idle time, excludes unanswered prompts.',
  'Candidate turns divided by distinct sessions in the period.',
  'Reviewed tasks that required a correction. Weekly samples only, across both hosts.',
  'Verified tasks completed without intervention as a share of reviewed tasks. Weekly samples only, across both hosts.',
];
let historyData, rows, selected, unit = 'week';
const host = () => el('host').value;
const metric = () => Number(el('signal').value);
const left = () => el('delivery').selectedIndex;
const ratio = a => a ? a[0]/a[1] : null;
function values(r, rolling) {
  const ix = Number(rolling);
  const s = r[host()][ix];
  const d = r.delivery[ix];
  const m = metric();
  if (m >= 6) {
    const outcome = r.review[m === 6 ? 'corrected' : 'unassisted'];
    return [rolling && [0,2].includes(left()) && d[left()] != null ? d[left()]/4 : d[left()],
            !rolling && outcome ? 100*outcome[0]/outcome[1] : null];
  }
  const right = m === 5 ? ratio(s) : s?.[m];
  const factor = unit === 'week' ? 4 : 28;
  return [d[left()], right].map((v,i) => {
    if (v == null) return null;
    if (!rolling) return v;
    if (i === 0 && left() >= 2 && Date.parse(r.end)-Date.parse('2026-12-10') < 28*86400000) return null;
    if (i === 1 && unit === 'week') {
      const n = rows.indexOf(r);
      if (n < 3 || rows.slice(n-3,n+1).some(x=>!x[host()][0])) return null;
    }
    // Unique sessions aren't additive. Use the mean of the last four full weekly counts.
    if (i === 1 && m === 1) {
      const n = rows.indexOf(r);
      const recent = rows.slice(Math.max(0,n-factor+1),n+1);
      if (recent.length < factor || recent.some(x => x.partial || !x[host()][0])) return null;
      return recent.reduce((a,x) => a+x[host()][0][1],0)/factor;
    }
    return (i === 0 ? [0,2].includes(left()) : [0,2,3].includes(m)) ? v/factor : v;
  });
}
function focusAt(index) {
  selected = Math.max(0,Math.min(rows.length-1,index));
  const r = rows[selected], [a,b] = values(r,false);
  const label = short(r.start)+(r.partial ? ' *' : '');
  el('focus').innerHTML = '<span>'+label+'</span><strong class="blue">'+format(a)+'</strong> / <strong class="gold">'+format(b)+'</strong>';
  const chart = el('chart');
  chart.setAttribute('aria-valuenow',selected+1);
  chart.setAttribute('aria-valuetext',label+', '+format(a)+' '+el('delivery').selectedOptions[0].text+', '+format(b)+' '+el('signal').selectedOptions[0].text);
  el('cursor').setAttribute('x', 38 + selected*(chart.clientWidth-76)/rows.length);
  document.querySelector('#periods .marked')?.classList.remove('marked');
  el('periods').children[rows.length-1-selected]?.classList.add('marked');
}
function draw() {
  if (!rows) return;
  const chart = el('chart'), w = chart.clientWidth, h = 250, dx = (w-76)/rows.length;
  const x = i => 38+(i+.5)*dx;
  const vals = rows.map(r=>values(r,false));
  const avg = el('rolling').checked && unit !== 'month' ? rows.map(r=>values(r,true)) : [];
  const tops = [0,1].map(j => {
    const max = Math.max(.01,...vals.concat(avg).map(v=>v[j] || 0));
    const step = Math.pow(10,Math.floor(Math.log10(max/4)));
    return 4*step*Math.ceil(max/4/step);
  });
  const y = (v,j) => 24+(1-v/tops[j])*190;
  const colors = ['var(--accent)','var(--amber)'];
  let svg = '<rect id="cursor" y="20" height="195" width="'+dx+'" fill="var(--chip)"/>';
  for (let k=0;k<=4;k++) {
    const yy = 214-k*47.5;
    svg += `<path d="M38 ${yy}H${w-38}" stroke="var(--line)"/>`;
    colors.forEach((c,j)=>{
      if (vals.some(v=>v[j]!=null)) svg += `<text x="${j?w-32:32}" y="${yy+4}" text-anchor="${j?'start':'end'}" style="fill:${c}">${format(tops[j]*k/4)}</text>`;
    });
  }
  function line(points,j,dashed) {
    let path='', connected=false;
    points.forEach((v,i)=>{
      if(v[j]==null) { connected=false; return; }
      path+=(connected?'L':'M')+x(i)+' '+y(v[j],j);
      connected=true;
    });
    return `<path d="${path}" fill="none" stroke="${colors[j]}" stroke-width="${dashed?1.6:2.2}" stroke-linejoin="round" ${dashed?'stroke-dasharray="5 4"':''}/>`;
  }
  vals.forEach(([a,b],i)=>{
    const width = Math.min(dx*.62,40);
    if(a!=null) svg += `<rect x="${x(i)-width/2}" y="${y(a,0)}" width="${width}" height="${Math.max(1,214-y(a,0))}" rx="2" fill="var(--accent)" opacity="${rows[i].partial ? .28 : .6}"/>`;
    if(i%Math.ceil(rows.length*63/(w-76))===0) svg += `<text x="${x(i)}" y="236" text-anchor="middle">${short(rows[i].start)}</text>`;
  });
  svg += line(vals,1,false)+line(avg,0,true)+line(avg,1,true);
  vals.forEach((v,i)=>{ if(v[1]!=null) svg+=`<circle cx="${x(i)}" cy="${y(v[1],1)}" r="${rows.length>30?2:3.6}" fill="var(--amber)" stroke="var(--panel)"/>`; });
  el('annotations').replaceChildren();
  if(el('events').checked) changes.forEach(([day,text])=>{
    const i = rows.findIndex(r=>r.start<=day && day<r.end);
    if(i<0) return;
    const xx = x(i);
    svg+=`<path d="M${xx} 16V214" stroke="var(--purple)" opacity=".5" stroke-dasharray="2 5"/>`;
    const button=document.createElement('button');
    button.innerHTML='<b>'+short(day)+'</b> '+text;
    button.onclick=()=>focusAt(i);
    el('annotations').append(button);
  });
  chart.innerHTML=`<svg height="${h}" width="${w}" aria-hidden="true">${svg}</svg>`;
  chart.setAttribute('aria-valuemax',rows.length);
  focusAt(selected);
}
function render(reset=false) {
  el('host').hidden=metric()>=6;
  for(const b of document.querySelectorAll('[data-unit]')) {
    b.disabled=metric()>=6 && b.dataset.unit!=='week';
    b.setAttribute('aria-pressed',b.dataset.unit===unit);
  }
  rows = historyData.rows.filter(r=>r.kind===unit);
  if(reset) selected = Math.max(0,rows.length-1-Number(rows.at(-1).partial && unit==='week'));
  el('rolling').parentElement.hidden=unit==='month';
  el('average').textContent=unit==='week'?'4-week trend':'28-day trend';
  el('method').textContent=hints[metric()]+' '+(metric()<6 && host()==='jake2'?'Delegation can inflate jake2 counts. ':'')+
    (left()>=2?'ActivityWatch started Dec 10. ':'')+'* Partial period. — No observations.';
  el('periods').innerHTML = rows.slice().reverse().map((r,i)=>{
    const d=r.delivery[0], s=r[host()][0];
    const data=[d[0],d[1],d[2],d[3],s?.[1],ratio(s),s?.[2],s?.[3],s?.[4]];
    return '<tr><td><button data-i="'+(rows.length-1-i)+'">'+short(r.start)+(r.partial?' *':'')+'</button></td>'+
      data.map((v,j)=>'<td>'+format(v)+(v!=null && j===1?' h':v!=null && j===8?' min':'')+'</td>').join('')+'</tr>';
  }).join('');
  draw();
}
async function start() {
  const res=await fetch('api/productivity');
  historyData=await res.json();
  if(!res.ok) throw Error(historyData.error);
  const d=historyData;
  el('coverage').textContent=short(d.rows[0].start)+' – '+short(new Date(Date.parse(d.until)-86400000).toISOString().slice(0,10))+' · New York';
  const issues=[];
  if(d.errors[1]==null) issues.push('jake2 unavailable');
  if(d.errors.some(n=>n>0)) issues.push('Incomplete transcript scan');
  if(d.gaps) issues.push('Missing GitHub periods');
  if(!d.activity) issues.push('ActivityWatch unavailable');
  if(Date.now()-Date.parse(d.until)>48*3600000) issues.push('Collection overdue');
  el('warning').hidden=!issues.length;
  el('warning').textContent=issues.join(' · ');
  el('audits').innerHTML=Object.entries(d.audits||{}).sort().reverse().map(([day,counts])=>
    '<tr><td>'+short(day)+'</td>'+counts.map(n=>'<td>'+format(n)+'</td>').join('')+'</tr>').join('') || '<tr><td colspan="4">No audit counts yet.</td></tr>';
  el('reviews').innerHTML=d.rows.filter(r=>Object.keys(r.review).length).reverse().map(r=>
    '<tr><td>'+short(r.start)+'</td>'+['corrected','unassisted','nudged','recurrence','jake_first','verified_fix'].map(k=>'<td>'+(r.review[k]?.join('/')||'—')+'</td>').join('')+'</tr>').join('') || '<tr><td colspan="7">No reviewed weeks yet.</td></tr>';
  el('report').hidden=false;
  render(true);
  new ResizeObserver(draw).observe(el('chart'));
}
document.querySelectorAll('[data-unit]').forEach(b=>b.onclick=()=>{
  unit=b.dataset.unit;
  document.querySelectorAll('[data-unit]').forEach(t=>t.setAttribute('aria-pressed',t===b));
  render(true);
});
for(const id of ['delivery','signal','host','events','rolling']) el(id).onchange=()=>{
  if(metric()>=6 && unit!=='week') { unit='week'; render(true); }
  else render();
};
el('periods').onclick=e=>{if(e.target.dataset.i) focusAt(+e.target.dataset.i);};
el('chart').onpointermove=el('chart').onpointerdown=e=>{
  const box=el('chart').getBoundingClientRect();
  focusAt(Math.floor((e.clientX-box.left-38)*rows.length/(box.width-76)));
};
el('chart').onkeydown=e=>{
  const next={ArrowLeft:selected-1,ArrowRight:selected+1,Home:0,End:rows.length-1}[e.key];
  if(next!=null){e.preventDefault(); focusAt(next);}
};
start().catch(e=>{ el('coverage').textContent=e.message; });
