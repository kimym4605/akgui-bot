// 🏁 레이싱 뽑기 경기 계산 검사 — node scripts/test_race_sim.js
// 화면 파일(config/race/index.html)에서 SIM 부분만 꺼내서 돌려요. 브라우저·디스코드·DB 없이 돼요.
'use strict';
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

// 인자 없이 부르면 조각을 나눠 동시에 돌려요(판 수는 그대로). 하나만: node scripts/test_race_sim.js 3:5
const PARTS = ['1', '2', '3:8', '3:5', '3:3', '3:2', '4:long', '4:normal', '4:short', '5', '6'];
const part = process.argv[2];
if (!part) {
  const results = {}, queue = [...PARTS];
  const worker = async () => {
    for (let p; (p = queue.shift());) {
      results[p] = await new Promise(done => {
        const c = spawn(process.execPath, [__filename, p]); let out = '';
        c.stdout.on('data', d => { out += d; }); c.stderr.on('data', d => { out += d; });
        c.on('close', code => done({ code, out }));
      });
    }
  };
  // 컴퓨터가 버벅이지 않게 코어 절반까지만 써요
  const width = Math.max(1, Math.min(6, Math.floor(os.cpus().length / 2)));
  Promise.all(Array.from({ length: width }, worker)).then(() => {
    for (const p of [...PARTS].sort()) process.stdout.write(results[p].out);
    const bad = PARTS.filter(p => results[p].code !== 0);
    console.log(bad.length ? `\n❌ 실패한 조각: ${bad.join(', ')}` : '\n✅ 전부 통과');
    process.exitCode = bad.length ? 1 : 0;
  });
  return;
}
if (!PARTS.includes(part)) { console.log('❌ 모르는 조각: ' + part); process.exit(1); }
const [sec, sub] = part.split(':');

const html = fs.readFileSync(path.join(__dirname, '..', 'config', 'race', 'index.html'), 'utf8');
const m = html.match(/\/\*SIM-BEGIN\*\/([\s\S]*?)\/\*SIM-END\*\//);
if (!m) { console.log('❌ SIM 부분을 못 찾았어요'); process.exit(1); }
const SIM = new Function(m[1] + '\nreturn SIM;')();

const failed = [];
function check(name, ok, detail = '') {
  console.log(`  ${ok ? '✅' : '❌'} ${name}${ok || !detail ? '' : ' — ' + detail}`);
  if (!ok) failed.push(name);
}
function run(opts, step = SIM.STEP) {
  const r = SIM.create(opts);
  let guard = 0;
  while (!r.done && guard++ < 200 / step) SIM.step(r, step);
  return r;
}
const pct = (a, q) => [...a].sort((x, y) => x - y)[Math.floor(q * (a.length - 1))];

if (sec === '1') {
console.log('\n[1] 끝까지 달려요');
let bad = 0, badRank = 0, badOrder = 0;
for (let seed = 1; seed <= 600; seed++) {
  const n = 2 + seed % 7, r = run({ n, len: ['short', 'normal', 'long'][seed % 3], seed });
  if (!r.done) bad++;
  const ranks = r.cars.map(c => c.rank).sort((a, b) => a - b).join();
  if (ranks !== Array.from({ length: n }, (_, i) => i + 1).join()) badRank++;
  const by = [...r.cars].sort((a, b) => a.rank - b.rank);
  for (let k = 1; k < n; k++) if (by[k].finish < by[k - 1].finish - 1e-9) badOrder++;
}
check('600판 전부 끝나요', bad === 0, `${bad}판이 안 끝남`);
check('순위가 1등부터 빠짐없이·겹침 없이', badRank === 0, `${badRank}판`);
check('순위가 들어온 시각 순서와 같아요', badOrder === 0, `${badOrder}곳`);
}

if (sec === '2') {
console.log('\n[2] 같은 번호면 같은 경기');
const a = run({ n: 6, seed: 777 }), b = run({ n: 6, seed: 777 }), c = run({ n: 6, seed: 778 });
const sig = r => r.cars.map(x => `${x.rank}:${x.finish.toFixed(6)}`).join();
check('경기 번호가 같으면 결과가 같아요', sig(a) === sig(b));
check('번호가 다르면 달라요', sig(a) !== sig(c));
}

if (sec === '3') {
console.log('\n[3] 공정함 — 몇 번 차든 1등·꼴찌 확률이 같아요 (' + sub + '대)');
for (const n of [Number(sub)]) {
  const N = 6000, first = Array(n).fill(0), last = Array(n).fill(0);
  // 화면에서 쓰는 것처럼 무작위 번호로 (연속된 번호만 쓰면 못 잡는 치우침이 있어요)
  for (let k = 0; k < N; k++) {
    const r = run({ n, len: 'short', seed: (Math.random() * 4294967296) >>> 0 }, 1 / 60);
    for (const x of r.cars) { if (x.rank === 1) first[x.i]++; if (x.rank === n) last[x.i]++; }
  }
  const e = N / n, chi = arr => arr.reduce((s, o) => s + (o - e) ** 2 / e, 0);
  // 카이제곱 99.9% 한계값 (자유도 n-1) — 공정해도 1000번에 한 번은 넘어요
  const LIMIT = { 1: 10.83, 2: 13.82, 4: 18.47, 7: 24.32 }[n - 1];
  const show = arr => arr.map(v => (v / N * 100).toFixed(1) + '%').join(' ');
  check(`${n}대: 1등 ${show(first)}`, chi(first) < LIMIT, `카이제곱 ${chi(first).toFixed(1)} > ${LIMIT}`);
  check(`${n}대: 꼴찌 ${show(last)}`, chi(last) < LIMIT, `카이제곱 ${chi(last).toFixed(1)} > ${LIMIT}`);
}
}

if (sec === '4') {
console.log('\n[4] 재미 — 길이·접전·역전 (' + sub + ')');
for (const len of [sub]) {
  const T = [], total = [], gap = [], spread = [], leads = [], comeback = [];
  for (let seed = 1; seed <= 500; seed++) {
    const r = SIM.create({ n: 5, len, seed: seed * 7919 });
    let half = null;
    while (!r.done && r.t < 200) {
      SIM.step(r, 1 / 60);
      if (!half && r.cars.some(x => x.x >= r.L / 2)) half = [...r.cars].sort((p, q) => q.x - p.x).map(x => x.i);
    }
    const by = [...r.cars].sort((p, q) => p.rank - q.rank);
    T.push(by[0].finish); total.push(by[4].finish); gap.push(by[1].finish - by[0].finish);
    spread.push(by[4].finish - by[0].finish); leads.push(r.leadChanges); comeback.push(half[0] !== by[0].i ? 1 : 0);
  }
  const avg = x => x.reduce((s, v) => s + v, 0) / x.length;
  console.log(`  ${len}: 1등 ${avg(T).toFixed(1)}초 · 꼴찌 ${avg(total).toFixed(1)}초(최대 ${Math.max(...total).toFixed(1)}) · ` +
    `1·2등 차이 중간값 ${pct(gap, 0.5).toFixed(2)}초 · 1등~꼴찌 ${avg(spread).toFixed(1)}초(90% ${pct(spread, 0.9).toFixed(1)}) · ` +
    `선두 바뀜 ${avg(leads).toFixed(1)}번 · 절반 지점 선두가 진 판 ${(avg(comeback) * 100).toFixed(0)}%`);
  check(`${len}: 선두가 평균 2번 넘게 바뀌어요`, avg(leads) >= 2, avg(leads).toFixed(2));
  check(`${len}: 절반 지점 선두도 자주 져요(35%↑)`, avg(comeback) >= 0.35, (avg(comeback) * 100).toFixed(0) + '%');
  check(`${len}: 꼴찌를 오래 안 기다려요(평균 8초 안)`, avg(spread) <= 8, avg(spread).toFixed(1) + '초');
}
}

if (sec === '5') {
console.log('\n[5] 함정');
const weights = [...m[1].match(/const TRAPS = (\[\[.*?\]\]);/)[1].matchAll(/, (\d+)\]/g)].reduce((t, w) => t + Number(w[1]), 0);
check('함정 비율의 합이 100이에요', weights === 100, String(weights));
const seen = {};
for (let seed = 1; seed <= 200; seed++) for (const e of run({ n: 5, seed }).events) seen[e.type] = (seen[e.type] || 0) + 1;
const want = ['oil', 'puddle', 'tacks', 'cone', 'boost', 'turbo', 'shield', 'ice', 'bolt', 'warn', 'gift', 'block', 'bump', 'wall', 'ghost', 'portal', 'portalback', 'missile', 'hit', 'bomb', 'boom', 'lead', 'finish'];
check('모든 함정·사건이 나와요', want.every(k => seen[k] > 0), want.filter(k => !seen[k]).join());
console.log('  한 판(5대·보통)에 평균: ' + want.map(k => `${k} ${((seen[k] || 0) / 200).toFixed(1)}`).join(' · '));
}

if (sec === '6') {
console.log('\n[6] 자연스러운 주행');
let moves = 0, cars = 0, deep = 0, pairs = 0, out = 0, bumps = 0, slant = 0, frames = 0, inLane = 0, speed = 0, shown = 0, looks = 0; const N = 150, ang = [];
for (let seed = 1; seed <= N; seed++) {
  const r = SIM.create({ n: 8, seed: seed * 104729 }), lane = r.cars.map(c => c.lane);
  let k = 0;
  while (!r.done && r.t < 200) {
    SIM.step(r, SIM.STEP);
    if (++k % 12) continue;
    const on = r.cars.filter(c => c.finish === null);
    for (const c of on) {
      if (c.y < SIM.CAR_W / 2 || c.y > SIM.ROAD - SIM.CAR_W / 2) out++;
      if (c.lane !== lane[c.i]) { lane[c.i] = c.lane; moves++; }
      if (r.t < 2.5) continue;
      frames++; speed += c.v; if (Math.abs(c.vy) < 12) inLane++;
      const deg = Math.abs(Math.atan2(c.vy, Math.max(c.v, 60))) * 180 / Math.PI; ang.push(deg); if (deg > 16) slant++;
    }
    if (r.t > 2.5 && !r.finished) { looks++; const xs = on.map(c => c.x), top = Math.max(...xs); shown += xs.filter(x => top - x < 850).length / on.length; }
    if (r.t > 2) for (let a = 0; a < on.length; a++) for (let b = a + 1; b < on.length; b++) {
      pairs++; if (Math.abs(on[a].x - on[b].x) < SIM.CAR_LEN * 0.6 && Math.abs(on[a].y - on[b].y) < SIM.CAR_W * 0.6) deep++;
    }
  }
  cars += r.n; bumps += r.events.filter(e => e.type === 'bump').length;
}
const pc = (a, b) => (a / b * 100).toFixed(2) + '%';
console.log(`  8대·보통: 1초에 차 길이의 ${(speed / frames / SIM.CAR_LEN).toFixed(1)}배 · 차선 변경 한 대당 ${(moves / cars).toFixed(1)}번 · 똑바로 달리는 시간 ${pc(inLane, frames)} · ` +
  `기울기 99% ${pct(ang, 0.99).toFixed(1)}도(최대 ${pct(ang, 1).toFixed(1)}) · 부딪힘 ${(bumps / N).toFixed(1)}번 · 깊게 겹침 ${pc(deep, pairs)} · 선두와 한 화면에 ${pc(shown, looks)}`);
check('빠르게 달려요(차 길이의 6배↑)', speed / frames / SIM.CAR_LEN >= 6);
check('대부분 똑바로 달려요(65%↑)', inLane / frames >= 0.65, pc(inLane, frames));
check('비스듬하게 안 가요(99%가 13도 아래)', pct(ang, 0.99) < 13, pct(ang, 0.99).toFixed(1));
check('그래도 차선은 바꿔요(한 대당 2~9번)', moves / cars >= 2 && moves / cars <= 9, (moves / cars).toFixed(1));
check('도로 밖으로 안 나가요', out === 0, String(out));
check('차끼리 깊게 안 겹쳐요(0.5% 아래)', deep / pairs < 0.005, pc(deep, pairs));
check('다 같이 몰려 달려요(70%↑가 선두와 한 화면)', shown / looks >= 0.7, pc(shown, looks));
}

process.exit(failed.length ? 1 : 0);
