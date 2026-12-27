'use strict';
// Stock monitor dashboard. All JSON strings are untrusted: only textContent / setAttribute, never innerHTML.

const FACTORS = ['Chart', 'Macro', 'Politics', 'Fundamentals', 'Income'];
const HINTS = ['Trend, momentum, RSI, MACD', 'Sector tilt from rates and growth', 'News events scored by Claude', 'Quality, growth and valuation', 'Dividend yield and its cover'];
const COLORS = ['var(--f1)', 'var(--f2)', 'var(--f3)', 'var(--f4)', 'var(--f5)'];
const PRESETS = [['Balanced', [20, 20, 20, 20, 20]], ['Trend follower', [60, 15, 10, 10, 5]], ['Macro first', [20, 40, 25, 10, 5]], ['Income', [15, 15, 10, 25, 35]]];
const VERDICTS = [[72, 'Buy candidate', '#1F6FB5', '#FFFFFF'], [64, 'Candidate', '#D3E8FA', '#1A5A94'], [52, 'Watch', '#EEF0F2', '#4A5159'], [0, 'Avoid', '#FBDADA', '#9B2C2C']];
const GATED = [0, 'Gated out', '#F5A9A9', '#7A1C1C'];
const READING_BG = { Bullish: '#D3E8FA', Neutral: '#EEF0F2', Bearish: '#FBDADA' };
const REGION = { US: 'US', EU: 'Europe' };
const BT_FACTORS = [0, 1, 3, 4]; // politics has no history

// ---------- pure helpers ----------
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const clamp = (v) => Math.max(-2, Math.min(2, Math.round(isNum(v) ? v : 0)));
const signed = (v) => (v > 0 ? '+' + v : v < 0 ? '\u2212' + Math.abs(v) : '0');
const fix = (v, d) => (isNum(v) ? (v < 0 ? '\u2212' : '') + Math.abs(v).toFixed(d) : '\u2013');
const sfix = (v, d, unit = '') => (isNum(v) ? (v >= 0 ? '+' : '\u2212') + Math.abs(v).toFixed(d) + unit : '\u2013');
const pct = (v) => Math.round(v * 100) + '%';
const shares = (w) => { const sum = w.reduce((a, b) => a + b, 0) || 1; return w.map((v) => v / sum); };
const tiltOf = (tilts, kind, region, sector) => clamp(tilts?.[kind]?.[region]?.[sector]?.tilt);
const safeUrl = (u) => { try { const url = new URL(u); return url.protocol === 'http:' || url.protocol === 'https:' ? url : null; } catch { return null; } };

function scoreStock(s, book, share, tilts) {
  const mt = tiltOf(tilts, 'macro', s.region, s.sector), pt = tiltOf(tilts, 'politics', s.region, s.sector);
  const vals = [s.chart?.[book], 50 + 20 * mt, 50 + 20 * pt, s.fund, s.inc].map((v) => (isNum(v) ? v : 50));
  const score = Math.round(vals.reduce((a, v, i) => a + v * share[i], 0));
  const gated = mt === -2;
  return { s, mt, pt, vals, score, gated, verdict: gated ? GATED : VERDICTS.find((x) => score >= x[0]) };
}

const conviction = (x, agree) => (x.gated ? 'none' : x.score >= 72 && agree >= 4 ? 'high' : x.score >= 64 && agree >= 3 ? 'medium' : 'low');

const SORT_KEYS = { score: (x) => x.score, yld: (x) => x.s.yld, mom: (x) => x.s.mom, rsi: (x) => x.s.rsi };
function sortRanked(list, sort) {
  const key = SORT_KEYS[sort] || SORT_KEYS.score;
  const val = (x) => (isNum(key(x)) ? key(x) : -Infinity);
  return list.sort((a, b) => (sort === 'score' ? a.gated - b.gated : 0) || (val(b) > val(a) ? 1 : val(b) < val(a) ? -1 : 0));
}

function matches(x, f, q) {
  const s = x.s;
  return (f.region === 'All' || s.region === f.region) && (f.sector === 'All' || s.sector === f.sector)
    && (f.style === 'All' || s.category === f.style) && (f.cap === 'All' || s.size === f.cap)
    && (s.yld || 0) >= f.minYield && (!f.above200 || s.v200 > 0)
    && (!f.safeDiv || (s.yld > 0 && isNum(s.payout) && s.payout < 75)) && (!f.hideGated || !x.gated)
    && (!q || String(s.name).toLowerCase().includes(q) || String(s.ticker).toLowerCase().includes(q));
}

// Monthly top 10 by the current weights (politics left out, gated sectors excluded) against the index.
// Returns are fractions (0.012 = 1.2 %). Months without picks or without an index value are skipped.
function backtestCurve(bt, book, weights) {
  const w = BT_FACTORS.map((i) => weights[i]);
  const sum = w.reduce((a, b) => a + b, 0);
  if (!sum) return null;
  const months = bt.months || [], stocks = bt.stocks || [];
  const benches = bt.benchmark?.all ? [bt.benchmark.all] : Object.values(bt.benchmark || {});
  const or50 = (v) => (isNum(v) ? v : 50);
  const strat = [100], bench = [100], used = [];
  for (let m = 0; m < months.length; m++) {
    const b = benches.map((a) => a[m]).filter(isNum);
    if (!b.length) continue;
    const top = []; // ascending by score, at most 10
    for (const s of stocks) {
      const c = s.chart?.[book]?.[m], r = s.fwd?.[m], macro = s.macro?.[m];
      if (!isNum(c) || !isNum(r) || (isNum(macro) && macro <= 10)) continue;
      const score = (c * w[0] + or50(macro) * w[1] + or50(s.fund?.[m]) * w[2] + or50(s.inc?.[m]) * w[3]) / sum;
      if (top.length === 10 && score <= top[0].score) continue;
      let i = 0;
      while (i < top.length && top[i].score < score) i++;
      top.splice(i, 0, { score, r });
      if (top.length > 10) top.shift();
    }
    if (!top.length) continue;
    strat.push(strat[strat.length - 1] * (1 + top.reduce((a, t) => a + t.r, 0) / top.length));
    bench.push(bench[bench.length - 1] * (1 + b.reduce((a, v) => a + v, 0) / b.length));
    used.push(months[m]);
  }
  return used.length ? { strat, bench, months: used } : null;
}

function curveStats(a) {
  const n = a.length - 1;
  let peak = a[0], dd = 0;
  for (const v of a) { peak = Math.max(peak, v); dd = Math.min(dd, v / peak - 1); }
  return { cagr: (Math.pow(a[n] / a[0], 12 / n) - 1) * 100, mdd: dd * 100 };
}

// ---------- DOM helpers ----------
function fill(el, attrs, kids) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat().filter((c) => c != null && c !== false));
  return el;
}
const h = (tag, attrs, ...kids) => fill(document.createElement(tag), attrs, kids);
const svg = (tag, attrs, ...kids) => fill(document.createElementNS('http://www.w3.org/2000/svg', tag), attrs, kids);
const $ = (id) => document.getElementById(id);
const chip = (text, bg, fg) => h('span', { class: 'chip', style: `background:${bg};color:${fg}` }, text);
const eye = (text, color) => h('p', { class: 'eye', style: color && `color:${color}` }, text);
const tile = (k, v, note, noteColor) => h('div', { class: 'tile' }, h('span', { class: 'small' }, k),
  h('span', { class: 'num', style: 'font-size:18px;color:var(--ink)' }, v),
  note && h('span', { style: `font-size:12px;color:${noteColor}` }, note));

// ---------- state ----------
const STORE = 'stockmonitor';
const DEFAULTS = () => ({ book: 'core', sel: null, tab: 'T', pins: [],
  w: { core: [25, 25, 15, 25, 10], sat: [50, 20, 15, 10, 5] },
  f: { q: '', region: 'All', sector: 'All', style: 'All', cap: 'All', sort: 'score', minYield: 0, above200: false, safeDiv: false, hideGated: false } });

function loadState() {
  const st = DEFAULTS();
  try {
    const saved = JSON.parse(localStorage.getItem(STORE)) || {};
    if (saved.book === 'sat') st.book = 'sat';
    if (['T', 'O', 'D'].includes(saved.tab)) st.tab = saved.tab;
    if (typeof saved.sel === 'string') st.sel = saved.sel;
    if (Array.isArray(saved.pins)) st.pins = saved.pins.filter((p) => typeof p === 'string').slice(-5);
    for (const b of ['core', 'sat']) {
      const w = saved.w?.[b];
      if (Array.isArray(w) && w.length === 5 && w.every((v) => isNum(v) && v >= 0 && v <= 100)) st.w[b] = w;
    }
    for (const k of Object.keys(st.f)) if (typeof saved.f?.[k] === typeof st.f[k]) st.f[k] = saved.f[k];
  } catch { /* no storage or bad JSON: defaults */ }
  return st;
}
function save() {
  try { localStorage.setItem(STORE, JSON.stringify(state)); } catch { /* storage blocked or full */ }
}

let state, data, backtest, stocks;
let showAll = false, dragging = false, restTimer = 0;
let all = [], cur = null;

// ---------- static panels ----------
function dateline() {
  const day = new Date(data.as_of + 'T12:00:00');
  const gen = new Date(data.generated_at);
  const date = Number.isNaN(day.getTime()) ? String(data.as_of ?? 'unknown date')
    : new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }).format(day).replace(',', '');
  const time = data.generated_at && !Number.isNaN(gen.getTime())
    ? ' \u00b7 refreshed ' + gen.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : '';
  return `Data as of ${date}${time} \u00b7 end-of-day prices \u00b7 US and Europe`;
}

function renderStatic() {
  $('dateline').textContent = dateline();
  if (data.stale?.length) {
    $('stale').hidden = false;
    $('stale').textContent = 'Stale data: these sources failed and show their last good value: ' + data.stale.join(', ') + '.';
  }
  if (data.sample?.length) {
    $('sample').hidden = false;
    $('sample').textContent = 'Sample data. These panels are still placeholders, not real data: ' + data.sample.join(', ') + '.';
  }

  const regime = data.regime || {};
  $('regime-name').textContent = regime.name || 'No regime data';
  $('regime-desc').textContent = regime.description || '';
  $('tiles').replaceChildren(...(regime.tiles || []).map((t) => tile(t.label, t.value, t.note,
    /contract/i.test(t.note) ? 'var(--red-ink)' : /eas|steepen/i.test(t.note) ? 'var(--blue-ink)' : 'var(--text)')));

  const events = data.events || [];
  $('events').replaceChildren(...(events.length ? events.map(eventRow) : [h('p', { class: 'sub' }, 'No scored events in this run.')]));

  const below = stocks.filter((s) => s.v200 < 0).length;
  const changes = (data.changes || []).map((text) => [text, /gated|headwind|fell|below/i.test(text) ? 'var(--f5)' : 'var(--f1)']);
  if (!changes.length) changes.push(['No changes recorded since the previous run.', 'var(--faint)']);
  changes.push([`${below} of ${stocks.length} stocks now trade below their 200-day average.`, 'var(--faint)']);
  $('changes').replaceChildren(...changes.map(([text, c]) => h('li', { style: 'display:flex;gap:10px' },
    h('span', { 'aria-hidden': 'true', style: `flex:none;margin-top:7px;width:7px;height:7px;border-radius:50%;background:${c}` }),
    h('span', null, text))));

  renderHeat();

  const sectors = data.sectors?.length ? data.sectors : [...new Set(stocks.map((s) => s.sector))].sort();
  $('f-sector').append(...sectors.map((s) => h('option', { value: s }, s)));

  $('presets').append(...PRESETS.map(([label, v]) => h('button', { type: 'button', class: 'pill', onclick: () => { state.w[state.book] = [...v]; syncWeights(); update(); } }, label)));

  $('weights').replaceChildren(...FACTORS.map((label, i) => h('div', { class: 'col', style: 'flex:1 1 170px;gap:2px' },
    h('label', { for: 'weight-' + i, style: 'display:flex;gap:8px;align-items:center;font-size:14px;font-weight:500;color:var(--ink)' },
      h('span', { 'aria-hidden': 'true', style: `width:10px;height:10px;border-radius:3px;background:${COLORS[i]}` }),
      h('span', { style: 'flex:1' }, label),
      h('span', { id: 'share-' + i, class: 'num', style: 'font-weight:400' })),
    h('input', { id: 'weight-' + i, type: 'range', min: 0, max: 100, step: 5, style: `width:100%;height:30px;accent-color:${COLORS[i]}`,
      oninput: (ev) => {
        state.w[state.book][i] = Number(ev.target.value);
        dragging = true;
        clearTimeout(restTimer);
        restTimer = setTimeout(() => { dragging = false; render(); }, 250);
        syncShares();
        update();
      } }),
    h('span', { class: 'small' }, HINTS[i]))));
}

function eventRow(e) {
  const d = clamp(e.direction);
  const sources = e.sources || [];
  const hits = (e.keys || []).map((k) => { const [r, s = ''] = String(k).split('|'); return (REGION[r] || r) + ' ' + s.toLowerCase(); }).join(', ');
  const links = sources.map(safeUrl).filter(Boolean);
  return h('div', { style: 'display:flex;gap:12px;justify-content:space-between;align-items:flex-start;padding:9px 0;border-bottom:1px solid var(--track)' },
    h('div', { class: 'col', style: 'min-width:0' },
      h('span', { style: 'font-size:14px;font-weight:500;color:var(--ink)' }, e.title),
      h('span', { class: 'small' }, `${hits} \u00b7 ${e.confidence} confidence \u00b7 ${sources.length} article${sources.length === 1 ? '' : 's'}`),
      links.length ? h('details', { class: 'small' }, h('summary', null, 'Sources'),
        links.map((u) => h('div', { style: 'overflow-wrap:anywhere' }, h('a', { href: u.href, target: '_blank', rel: 'noopener noreferrer' }, u.hostname + u.pathname)))) : null),
    h('span', { class: 'num', style: `flex:none;font-size:12px;padding:2px 8px;border-radius:999px;background:var(--t${d});color:var(--ink)` },
      (d > 0 ? 'Tailwind ' : d < 0 ? 'Headwind ' : 'Neutral ') + signed(d)));
}

function renderHeat() {
  const sectors = data.sectors?.length ? data.sectors : [...new Set(stocks.map((s) => s.sector))].sort();
  const table = $('heat');
  table.style.minWidth = 120 + sectors.length * 92 + 'px';
  const rows = [];
  for (const r of ['US', 'EU']) {
    for (const kind of ['macro', 'politics']) {
      rows.push(h('tr', null, h('th', { scope: 'row' }, `${REGION[r]} ${kind}`), sectors.map((s) => {
        const v = tiltOf(data.tilts, kind, r, s);
        return h('td', { class: 'num', style: `background:var(--t${v})`, title: data.tilts?.[kind]?.[r]?.[s]?.reason || null },
          signed(v) + (v === -2 && kind === 'macro' ? ' gated' : ''));
      })));
    }
  }
  table.replaceChildren(
    h('colgroup', null, h('col', { style: 'width:120px' }), sectors.map(() => h('col'))),
    h('thead', null, h('tr', null, h('td'), sectors.map((s) => h('th', { scope: 'col' }, s)))),
    h('tbody', null, rows));
}

// ---------- weights ----------
function syncShares() {
  shares(state.w[state.book]).forEach((v, i) => { $('share-' + i).textContent = pct(v); });
}
function syncWeights() {
  state.w[state.book].forEach((v, i) => { $('weight-' + i).value = v; });
  syncShares();
}
function syncBook() {
  for (const b of $('books').children) b.setAttribute('aria-pressed', b.dataset.book === state.book);
  $('weights-title').textContent = 'Factor weights, ' + (state.book === 'core' ? 'long-term core' : 'short-term satellite');
  $('book-note').textContent = state.book === 'core'
    ? 'Weekly view, holding months to years. The chart factor uses trend and 12-month momentum.'
    : 'Daily view, holding days to weeks. The chart factor uses RSI, MACD and short averages.';
  syncWeights();
}

// ---------- ranked table ----------
const rowCache = new Map(); // ticker -> row nodes, so slider drags only touch the changing cells

function spark(values) {
  const v = (values || []).filter(isNum);
  if (v.length < 2) return h('span', { class: 'small' }, '\u2013');
  const mn = Math.min(...v), span = (Math.max(...v) - mn) || 1;
  const x = (i) => (3 + (i / (v.length - 1)) * 76).toFixed(1), y = (n) => (21 - ((n - mn) / span) * 18).toFixed(1);
  return svg('svg', { viewBox: '0 0 84 24', 'aria-hidden': 'true', style: 'width:84px;height:24px' },
    svg('polyline', { points: v.map((n, i) => x(i) + ',' + y(n)).join(' '), fill: 'none', stroke: '#6B737C', 'stroke-width': 1.5, 'stroke-linejoin': 'round' }),
    svg('circle', { cx: x(v.length - 1), cy: y(v[v.length - 1]), r: 2.5, fill: '#FA8D3E' }));
}

function buildRow(s) {
  const pin = h('input', { type: 'checkbox', 'aria-label': `Pin ${s.ticker} to compare`, onchange: () => {
    state.pins = pin.checked ? state.pins.concat(s.ticker).slice(-5) : state.pins.filter((p) => p !== s.ticker);
    update();
  } });
  const rank = h('td', { class: 'num', style: 'color:var(--muted)' });
  const pick = h('button', { type: 'button', class: 'pick', onclick: () => { state.sel = s.ticker; update(); } },
    h('span', { class: 'name', style: 'font-size:14px;font-weight:500;color:var(--link)' }, s.name),
    h('span', { class: 'small' }, h('span', { class: 'num' }, s.ticker), ` \u00b7 ${REGION[s.region] || s.region} \u00b7 ${s.sector}`));
  const score = h('span', { class: 'num', style: 'flex:none;width:24px;font-weight:600;color:var(--ink)' });
  const segs = COLORS.map((c) => h('span', { style: `background:${c};border-radius:2px` }));
  const bar = h('span', { role: 'img', style: 'flex:1;display:flex;gap:2px;height:8px' }, segs);
  const verdict = h('span', { class: 'chip' });
  const tr = h('tr', null, h('td', null, pin), rank, h('th', { scope: 'row' }, pick),
    h('td', { class: 'num' }, s.yld ? fix(s.yld, 1) + ' %' : '\u2013'),
    h('td', { class: 'num' }, fix(s.rsi, 0)),
    h('td', { class: 'num' }, sfix(s.mom, 0, ' %')),
    h('td', null, spark(s.spark)),
    h('td', null, h('div', { style: 'display:flex;gap:8px;align-items:center' }, score, bar)),
    h('td', null, verdict));
  return { tr, pin, rank, pick, score, segs, bar, verdict };
}

function renderRows(match, share) {
  // with all ~1100 rows open, a layout costs about a second: while a weight slider moves draw only the top 50
  const shown = match.slice(0, showAll ? (dragging ? 50 : match.length) : 12);
  const trs = shown.map((x, i) => {
    let row = rowCache.get(x.s.ticker);
    if (!row) rowCache.set(x.s.ticker, row = buildRow(x.s));
    const on = x === cur;
    row.tr.className = on ? 'on' : '';
    row.pick.setAttribute('aria-pressed', on);
    row.pin.checked = state.pins.includes(x.s.ticker);
    row.rank.textContent = i + 1;
    row.score.textContent = x.score;
    x.vals.forEach((v, j) => {
      const w = v * share[j];
      row.segs[j].style.width = w.toFixed(1) + '%';
      row.segs[j].hidden = w < 0.5;
    });
    const label = x.vals.map((v, j) => `${FACTORS[j]} ${v}`).join(', ');
    row.bar.setAttribute('aria-label', label);
    row.bar.title = label;
    row.verdict.textContent = x.verdict[1];
    row.verdict.style.background = x.verdict[2];
    row.verdict.style.color = x.verdict[3];
    return row.tr;
  });
  const focused = document.activeElement;
  const body = $('rows');
  if (trs.length !== body.children.length || trs.some((tr, i) => tr !== body.children[i])) {
    body.replaceChildren(...trs);
    if (focused && focused.isConnected) focused.focus({ preventScroll: true });
  }
  $('count').textContent = `Showing ${shown.length} of ${match.length} matches, ${all.length} stocks in total`;
  $('more').hidden = match.length <= 12;
  $('more').textContent = showAll ? 'Show top 12 only' : 'Show all ' + match.length;
}

// ---------- detail panel ----------
function renderHead(x) {
  const s = x.s;
  const agree = x.vals.filter((v) => v >= 55).length;
  $('sel-head').replaceChildren(
    h('div', { class: 'col', style: 'gap:4px;min-width:0' },
      h('h2', { style: 'font-size:22px;font-weight:600;color:var(--ink)' }, s.name),
      h('p', { class: 'sub' }, h('span', { class: 'num' }, s.ticker), ` \u00b7 ${REGION[s.region] || s.region} \u00b7 ${s.sector} \u00b7 ${s.category}`),
      h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px;margin-top:4px' },
        chip(x.verdict[1], x.verdict[2], x.verdict[3]), chip(agree + ' of 5 factors agree', '#F3F4F5', '#4A5159'))),
    h('div', { style: 'flex:none;text-align:right' },
      h('div', { class: 'num', style: 'font-size:44px;font-weight:500;line-height:1;color:var(--ink)' }, x.score),
      h('div', { class: 'small' }, 'of 100')));
}

const seriesCache = new Map(); // ticker -> series | null (failed)
function loadSeries(ticker) {
  if (seriesCache.has(ticker)) return;
  seriesCache.set(ticker, undefined);
  getJSON(`data/series/${encodeURIComponent(ticker)}.json`).then((s) => {
    seriesCache.set(ticker, s);
    if (state.tab === 'T' && cur?.s.ticker === ticker) renderTab();
  });
}

function charts(series) {
  const M = series?.close?.length || 0;
  if (M < 2) return h('p', { class: 'sub' }, 'No price history file for this stock.');
  const X = (i) => 8 + (i / (M - 1)) * 504;
  const price = [series.close, series.sma50, series.sma200, series.bbUp, series.bbLo].flatMap((a) => (a || []).filter(isNum));
  if (!price.length) return h('p', { class: 'sub' }, 'The price history for this stock is empty.');
  const mn = Math.min(...price), span = (Math.max(...price) - mn) || 1;
  const Y = (v) => 160 - ((v - mn) / span) * 150;
  const point = (i, y) => X(i).toFixed(1) + ' ' + y.toFixed(1);
  // line with gaps at nulls
  const path = (a, fy, color, dash) => {
    let d = '', pen = 'M';
    (a || []).forEach((v, i) => { if (isNum(v)) { d += pen + point(i, fy(v)); pen = 'L'; } else pen = 'M'; });
    return svg('path', { d, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-dasharray': dash });
  };
  const inBand = (series.bbUp || []).map((v, i) => i).filter((i) => isNum(series.bbUp[i]) && isNum(series.bbLo?.[i]));
  const band = inBand.map((i) => point(i, Y(series.bbUp[i]))).concat([...inBand].reverse().map((i) => point(i, Y(series.bbLo[i])))).join(' ');
  const hist = series.macdHist || [];
  const hm = Math.max(0, ...hist.filter(isNum).map(Math.abs)) || 1;
  let mUp = '', mDn = '';
  hist.forEach((v, i) => {
    if (!isNum(v)) return;
    const seg = 'M' + X(i).toFixed(1) + ' 32V' + (32 - (v / hm) * 28).toFixed(1);
    if (v >= 0) mUp += seg; else mDn += seg;
  });
  let last = M - 1;
  while (last > 0 && !isNum(series.close[last])) last--;
  const hline = (y, stroke, x2 = 520) => svg('line', { x1: 0, y1: y, x2, y2: y, stroke });
  const chartSvg = (height, label, ...kids) => svg('svg', { viewBox: `0 0 520 ${height}`, role: 'img', 'aria-label': label, style: 'width:100%;height:auto' }, kids);
  const caption = (a, b) => h('div', { class: 'small', style: 'display:flex;justify-content:space-between;gap:8px' }, h('span', null, a), h('span', null, b));

  const readout = h('p', { class: 'num', 'aria-live': 'polite', style: 'font-size:12px;min-height:18px' });
  const cross = h('span', { 'aria-hidden': 'true', hidden: true, style: 'position:absolute;top:0;bottom:0;width:1px;background:var(--muted);pointer-events:none' });
  let hover = null;
  const show = (i) => {
    hover = i;
    const k = i ?? M - 1;
    cross.hidden = i == null;
    cross.style.left = ((X(k) / 520) * 100).toFixed(2) + '%';
    readout.textContent = [i == null ? 'Latest' : `${M - 1 - k} sessions ago`, series.dates?.[k], 'close ' + fix(series.close[k], 2),
      'RSI ' + fix(series.rsi?.[k], 0), 'MACD hist ' + sfix(hist[k], 2)].filter(Boolean).join(' \u00b7 ');
  };
  const at = (j) => Math.max(0, Math.min(M - 1, j));
  const box = h('div', { tabindex: 0, role: 'group', 'aria-label': 'Charts. Use left and right arrow keys to read values.', style: 'position:relative;display:flex;flex-direction:column;gap:8px',
    onmousemove: (ev) => {
      const r = ev.currentTarget.getBoundingClientRect();
      const x = ((ev.clientX - r.left) / r.width) * 520;
      show(at(Math.round(((x - 8) / 504) * (M - 1))));
    },
    onmouseleave: () => show(null),
    onkeydown: (ev) => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
      if (step) { ev.preventDefault(); show(at((hover ?? M - 1) + step)); } else if (ev.key === 'Escape') show(null);
    } },
    chartSvg(170, `Price over ${M} sessions with 50-day and 200-day averages and Bollinger band`,
      hline(20, '#F0F1F3'), hline(85, '#F0F1F3'), hline(150, '#F0F1F3'),
      svg('polygon', { points: band, fill: '#E3F0FB' }),
      path(series.sma200, Y, '#FA8D3E', '6 3'), path(series.sma50, Y, '#399EE6'), path(series.close, Y, '#2E3338'),
      isNum(series.close[last]) ? svg('circle', { cx: X(last).toFixed(1), cy: Y(series.close[last]).toFixed(1), r: 4.5, fill: '#2E3338', stroke: '#FFFFFF', 'stroke-width': 2 }) : null),
    caption('RSI, 14 days', 'overbought above 70, oversold below 30'),
    chartSvg(64, `RSI over ${M} sessions`, svg('rect', { x: 0, y: 19, width: 520, height: 24, fill: '#F7F8F9' }), hline(19, '#E4E6E9'), hline(43, '#E4E6E9'),
      path(series.rsi, (v) => 60 - (v / 100) * 56, '#A37ACC')),
    caption('MACD histogram, 12/26/9', 'above zero means momentum is building'),
    chartSvg(64, `MACD histogram over ${M} sessions`, svg('path', { d: mUp, stroke: '#399EE6', 'stroke-width': 2, fill: 'none' }),
      svg('path', { d: mDn, stroke: '#F07171', 'stroke-width': 2, fill: 'none' }), hline(32, '#B8BDC3')),
    cross);
  show(null);
  return [readout, box];
}

const counts = (s) => {
  const list = s.indicators || [];
  return { list, n: list.length, bull: list.filter((c) => c.reading === 'Bullish').length, bear: list.filter((c) => c.reading === 'Bearish').length };
};

function technicals(x) {
  const s = x.s;
  const { list, n, bull, bear } = counts(s);
  loadSeries(s.ticker);
  const series = seriesCache.get(s.ticker);
  const legend = (style, text) => h('span', { class: 'legend' }, h('span', { style }), text);
  const line = (color, kind = 'solid') => `width:14px;border-top:2px ${kind} ${color}`;
  const neutral = n - bull - bear;
  const bar = (count, color) => h('span', { style: `width:${(count / (n || 1)) * 100}%;background:${color};border-radius:2px` });
  return [
    h('div', { style: 'display:flex;flex-wrap:wrap;gap:14px;font-size:12px' },
      legend(line('#2E3338'), 'Close'), legend(line('#399EE6'), '50-day average'), legend(line('#FA8D3E', 'dashed'), '200-day average'),
      legend('width:14px;height:8px;background:#E3F0FB;border-radius:2px', 'Bollinger band')),
    series === undefined ? h('p', { class: 'sub' }, 'Loading price history\u2026') : charts(series),
    h('div', { class: 'col', style: 'gap:6px' },
      h('div', { style: 'display:flex;justify-content:space-between;align-items:baseline' }, eye(n + ' indicators'),
        h('span', { style: 'font-size:13px;color:var(--ink)' }, `${bull} bullish \u00b7 ${neutral} neutral \u00b7 ${bear} bearish`)),
      h('div', { 'aria-hidden': 'true', style: 'display:flex;gap:2px;height:8px' }, bar(bull, '#399EE6'), bar(neutral, '#D5D9DD'), bar(bear, '#F07171')),
      h('div', { class: 'col' }, list.map((c) => h('div', { class: 'line' }, h('span', null, c.name),
        h('span', { style: 'display:flex;gap:8px;align-items:center;flex:none' }, h('span', { class: 'num', style: 'color:var(--ink)' }, c.value),
          h('span', { class: 'tag', style: `background:${READING_BG[c.reading] || '#EEF0F2'}` }, c.reading)))))),
  ];
}

// days from the data date to an ISO date; null if unknown or already past
function daysTo(iso) {
  const d = Math.round((Date.parse(iso) - Date.parse(data.as_of)) / 864e5);
  return isNum(d) && d >= 0 ? d : null;
}
const when = (iso) => { const d = daysTo(iso); return d == null ? '\u2013' : `in ${d} days`; };

function overview(x) {
  const s = x.s, share = shares(state.w[state.book]);
  const flags = [...(s.flags || [])];
  // the pipeline sends the price flags; these three depend on tilts, fundamentals and dates
  const add = (re, on, text) => { if (on && !flags.some((t) => re.test(t))) flags.push(text); };
  add(/gated/i, x.gated, 'Sector gated out');
  add(/cover/i, s.payout > 80, 'Dividend cover thin');
  const earn = daysTo(s.next_earnings);
  add(/earnings/i, earn != null && earn < 14, `Earnings in ${earn} days`);
  const flagChip = (t) => chip(t, /earnings/i.test(t) ? 'var(--warn-bg)' : '#FBDADA', /earnings/i.test(t) ? 'var(--warn-ink)' : 'var(--red-ink)');
  const facts = [['Dividend yield', s.yld ? fix(s.yld, 1) + ' %' : '\u2013'], ['Payout ratio', s.yld && isNum(s.payout) ? fix(s.payout, 0) + ' %' : '\u2013'],
    ['P/E', isNum(s.pe) ? fix(s.pe, 1) : '\u2013'], ['Size', s.size ? s.size + ' cap' : '\u2013'], ['Quality score', fix(s.fund, 0)], ['Ex-dividend', s.yld ? when(s.ex_dividend) : '\u2013']];
  return [
    h('div', { class: 'col', style: 'gap:8px' }, eye('Why this score'), x.vals.map((v, i) =>
      h('div', { style: 'display:grid;grid-template-columns:96px minmax(0,1fr) 150px;gap:10px;align-items:center;font-size:13px' },
        h('span', { style: 'color:var(--ink)' }, FACTORS[i]),
        h('span', { style: 'height:8px;background:var(--track);border-radius:0 4px 4px 0' },
          h('span', { style: `display:block;height:8px;width:${v}%;background:${COLORS[i]};border-radius:0 4px 4px 0` })),
        h('span', { class: 'num', style: 'text-align:right' }, `${v} \u00d7 ${pct(share[i])} = ${(v * share[i]).toFixed(1)}`)))),
    h('div', { class: 'tiles', style: 'grid-template-columns:repeat(auto-fit,minmax(120px,1fr))' }, facts.map(([k, v]) => tile(k, v))),
    h('div', { class: 'col', style: 'gap:6px' }, eye('Risk flags'), h('div', { style: 'display:flex;flex-wrap:wrap;gap:6px' },
      flags.length ? flags.map(flagChip) : chip('None raised', '#F3F4F5', '#4A5159'))),
    h('div', { class: 'col', style: 'gap:6px' }, eye('Thesis, written by Claude'),
      s.thesis ? String(s.thesis).split(/\n+/).filter(Boolean).map((p) => h('p', { style: 'font-size:14px' }, p))
        : h('p', { class: 'sub' }, 'No thesis was written for this stock. Claude writes one for the top 30 per book.')),
  ];
}

function decisionText(x) {
  const s = x.s;
  const { n, bull, bear } = counts(s);
  const region = REGION[s.region] || s.region;
  const where = region + ' ' + String(s.sector).toLowerCase();
  const chart = x.vals[0];
  const placeholder = (data.sample || []).includes('fundamentals');
  const reason = (kind) => data.tilts?.[kind]?.[s.region]?.[s.sector]?.reason;
  const hits = (data.events || []).filter((e) => (e.keys || []).includes(s.region + '|' + s.sector)).map((e) => String(e.title).toLowerCase());
  const pros = [], cons = [];
  const side = (up, down) => (up ? pros : down ? cons : null);
  side(chart >= 60, chart < 45)?.push(`Chart: ${bull} of ${n} indicators bullish, ${bear} bearish.`);
  side(x.mt > 0, x.mt < 0)?.push(`Macro: ${String(reason('macro') || 'sector tilt ' + signed(x.mt)).replace(/\.$/, '')}.`);
  side(x.pt > 0, x.pt < 0)?.push(`Politics: ${hits.join('; ') || reason('politics') || 'sector tilt ' + signed(x.pt)}.`);
  if (!placeholder) {
    side(s.fund >= 75, s.fund < 55)?.push(`Fundamentals: quality score ${s.fund}${isNum(s.pe) ? ' at a P/E of ' + fix(s.pe, 1) : ''}.`);
    if (s.yld >= 3 && isNum(s.payout) && s.payout <= 75) pros.push(`Income: ${fix(s.yld, 1)} % yield, covered at a ${fix(s.payout, 0)} % payout.`);
    if (s.payout > 80) cons.push(`Income: a ${fix(s.payout, 0)} % payout ratio leaves the dividend thinly covered.`);
  }
  if (s.rsi > 72) cons.push(`Timing: RSI at ${s.rsi} is overbought, a pullback is likely.`);
  if (x.gated) cons.push(`Regime gate: ${where} is blocked at \u22122 on macro.`);
  if (!pros.length) pros.push('No factor scores clearly in its favour right now.');
  if (!cons.length) cons.push('No factor scores clearly against it right now.');

  const agree = x.vals.filter((v) => v >= 55).length;
  const horizon = state.book === 'core' ? 'months-to-years' : 'days-to-weeks';
  const call = `${x.verdict[1]} with ${conviction(x, agree)} conviction. A score of ${x.score} on the ${horizon} book, with ${agree} of 5 factors above 55.`;

  // v50/v200 are last close vs average; the level as seen from the close is the mirrored sign
  const levels = s.levels?.length ? s.levels.map((l) => [l.k, l.v]) : [
    ['50-day average', sfix(isNum(s.v50) ? -s.v50 : null, 1, ' % from last close')],
    ['200-day average', sfix(isNum(s.v200) ? -s.v200 : null, 1, ' % from last close')],
    ['Stop idea, 2 \u00d7 ATR', isNum(s.atr) ? '\u2212' + (s.atr * 2).toFixed(1) + ' %' : '\u2013'],
    ['52-week high', sfix(s.hi52gap, 1, ' % from last close')],
  ];
  if (!levels.some(([k]) => /earnings/i.test(k))) levels.push(['Next earnings', when(s.next_earnings)]);
  const triggers = [
    !isNum(s.v200) ? null : s.v200 > 0 ? 'A weekly close below the 200-day average.' : 'A weekly close back above the 200-day average.',
    `The macro tilt for ${where} moving ${x.mt > 0 ? 'down to 0 or lower.' : 'up by one step or more.'}`,
    `A new political event scored ${x.pt >= 0 ? 'against' : 'in favour of'} this sector with medium or high confidence.`,
  ].filter(Boolean);
  return { call, pros, cons, levels, triggers };
}

function decision(x) {
  const d = decisionText(x);
  const box = (title, items, bg, ink) => h('div', { class: 'col', style: `flex:1 1 180px;padding:14px;background:${bg};border-radius:10px;gap:6px` },
    eye(title, ink), items.map((t) => h('p', { style: 'font-size:13px' }, t)));
  return [
    h('p', { style: 'font-size:15px;color:var(--ink)' }, d.call),
    h('div', { style: 'display:flex;flex-wrap:wrap;gap:12px' }, box('Speaks for it', d.pros, '#F2F8FE', 'var(--blue-ink)'), box('Speaks against it', d.cons, '#FEF4F4', 'var(--red-ink)')),
    h('div', { class: 'col', style: 'gap:6px' }, eye('Levels to watch'), d.levels.map(([k, v]) =>
      h('div', { class: 'line' }, h('span', null, k), h('span', { class: 'num', style: 'color:var(--ink)' }, v)))),
    h('div', { class: 'col', style: 'gap:6px' }, eye('What would change the call'),
      h('ul', { class: 'col', style: 'margin:0;padding-left:18px;font-size:14px;gap:2px' }, d.triggers.map((t) => h('li', null, t)))),
  ];
}

let tabKey = '';
function renderTab() {
  for (const b of $('tabs').children) b.setAttribute('aria-pressed', b.dataset.tab === state.tab);
  if (!cur) return;
  // the technicals tab does not depend on weights: keep it (and the hover) while sliders move
  const key = state.tab === 'T' ? `T|${cur.s.ticker}|${seriesCache.get(cur.s.ticker) !== undefined}` : '';
  if (key && key === tabKey) return;
  const view = { T: technicals, O: overview, D: decision }[state.tab];
  $('tab-body').replaceChildren(...view(cur).flat());
  tabKey = key;
}

// ---------- compare and backtest ----------
function renderPinned() {
  const pinned = all.filter((x) => state.pins.includes(x.s.ticker));
  $('pinned').replaceChildren(...pinned.map((x) => h('tr', null,
    h('th', { scope: 'row' }, h('span', { style: 'font-weight:500;color:var(--ink)' }, x.s.name)),
    h('td', { class: 'num', style: 'font-weight:600;color:var(--ink)' }, x.score),
    x.vals.map((v) => h('td', { class: 'num' }, v)),
    h('td', { class: 'num' }, x.s.yld ? fix(x.s.yld, 1) + ' %' : '\u2013'),
    h('td', { class: 'num' }, isNum(x.s.pe) ? fix(x.s.pe, 1) : '\u2013'),
    h('td', { class: 'num' }, sfix(x.s.v200, 1, ' %')),
    h('td', null, chip(x.verdict[1], x.verdict[2], x.verdict[3])))));
  $('pin-note').textContent = pinned.length ? 'Tick Pin in the list to add or remove a stock. Up to five.'
    : 'Nothing pinned. Tick Pin in the list to compare stocks side by side.';
}

function renderBacktest() {
  const box = $('bt'), sub = $('bt-sub');
  if (!backtest) {
    sub.textContent = 'No backtest file yet (data/backtest.json).';
    box.replaceChildren();
    return;
  }
  const notes = [...(backtest.notes || [])];
  const has = (re) => notes.some((n) => re.test(n));
  if (!has(/politic/i)) notes.push('Politics has no history, so it is left out of the backtest.');
  if (!has(/surviv/i)) notes.push('Survivorship bias: the universe is today\u2019s index members, which flatters past results.');
  if (!has(/look.?ahead|point.in.time/i)) notes.push('Look-ahead: fundamentals and income use today\u2019s values, so they look better than they should.');
  const noteList = h('ul', { class: 'small', style: 'margin:0;padding-left:18px' }, notes.map((n) => h('li', null, n)));

  const r = backtestCurve(backtest, state.book, state.w[state.book]);
  if (!r) {
    sub.textContent = 'Nothing to draw: put some weight on chart, macro, fundamentals or income, or wait for more history.';
    box.replaceChildren(noteList);
    return;
  }
  const n = r.months.length;
  sub.textContent = `Top 10 by current weights (without politics), rebalanced monthly, ${n} months from ${r.months[0]} to ${r.months[n - 1]}. Moves when you change the sliders.`;
  const s = curveStats(r.strat), b = curveStats(r.bench);
  let wins = 0;
  for (let i = 1; i <= n; i++) if (r.strat[i] / r.strat[i - 1] > r.bench[i] / r.bench[i - 1]) wins++;
  const stats = [['Return per year', sfix(s.cagr, 1, ' %'), 'index ' + sfix(b.cagr, 1, ' %')], ['Worst drawdown', fix(s.mdd, 0) + ' %', 'index ' + fix(b.mdd, 0) + ' %'],
    ['Months ahead of index', `${wins} of ${n}`, pct(wins / n)]];

  const mn = Math.min(...r.strat, ...r.bench), span = (Math.max(...r.strat, ...r.bench) - mn) || 1;
  const X = (i) => 8 + (i / n) * 432, Y = (v) => 130 - ((v - mn) / span) * 112;
  const line = (a, color) => svg('polyline', { points: a.map((v, i) => X(i).toFixed(1) + ',' + Y(v).toFixed(1)).join(' '), fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'round' });
  const sY = Y(r.strat[n]), bY = Y(r.bench[n]);
  const gap = Math.abs(sY - bY) < 14 ? (sY < bY ? [-6, 14] : [14, -6]) : [4, 4];
  const label = (y, color, text) => svg('text', { x: 450, y: y.toFixed(1), 'font-size': 12, fill: color, 'font-family': 'DM Sans, sans-serif' }, text);
  box.replaceChildren(
    h('div', { style: 'display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px' }, stats.map(([k, v, note]) =>
      h('div', { class: 'col' }, h('span', { class: 'small' }, k), h('span', { class: 'num', style: 'font-size:20px;color:var(--ink)' }, v), h('span', { class: 'num small' }, note)))),
    svg('svg', { viewBox: '0 0 520 150', role: 'img', 'aria-label': `Growth of 100 over ${n} months: strategy ends at ${Math.round(r.strat[n])}, index at ${Math.round(r.bench[n])}`, style: 'width:100%;height:auto' },
      [20, 75, 130].map((y) => svg('line', { x1: 0, y1: y, x2: 520, y2: y, stroke: y === 130 ? '#E4E6E9' : '#F0F1F3' })),
      line(r.bench, '#B8BDC3'), line(r.strat, '#399EE6'),
      svg('circle', { cx: X(n), cy: sY.toFixed(1), r: 4.5, fill: '#399EE6', stroke: '#FFFFFF', 'stroke-width': 2 }),
      label(sY + gap[0], '#2E3338', 'Strategy'), label(bY + gap[1], '#6B737C', 'Index')),
    noteList);
}

// ---------- update loop ----------
function render() {
  const share = shares(state.w[state.book]);
  all = sortRanked(stocks.map((s) => scoreStock(s, state.book, share, data.tilts)), state.f.sort);
  const q = state.f.q.trim().toLowerCase();
  const match = all.filter((x) => matches(x, state.f, q));
  cur = match.find((x) => x.s.ticker === state.sel) || match[0] || all[0] || null;
  $('yield-label').textContent = state.f.minYield.toFixed(1) + ' %';
  renderRows(match, share);
  if (cur) renderHead(cur);
  else $('sel-head').replaceChildren(h('p', { class: 'sub' }, 'No stocks in the data.'));
  renderTab();
  renderPinned();
}

// one render per frame however fast a slider moves; the backtest waits until the slider rests
let frame = 0, btTimer = 0;
function update() {
  save();
  if (!frame) frame = requestAnimationFrame(() => { frame = 0; render(); });
  const key = state.book + state.w[state.book];
  if (key !== update.btKey) {
    update.btKey = key;
    clearTimeout(btTimer);
    btTimer = setTimeout(renderBacktest, 120);
  }
}

function bindControls() {
  for (const b of $('books').children) b.addEventListener('click', () => { state.book = b.dataset.book; syncBook(); update(); });
  for (const b of $('tabs').children) b.addEventListener('click', () => { state.tab = b.dataset.tab; update(); });
  $('more').addEventListener('click', () => { showAll = !showAll; render(); });
  for (const el of document.querySelectorAll('[data-f]')) {
    const k = el.dataset.f;
    if (el.type === 'checkbox') el.checked = state.f[k];
    else el.value = state.f[k];
    // a saved value that is no longer an option falls back to "All"
    if (el.tagName === 'SELECT' && el.selectedIndex < 0) { el.selectedIndex = 0; state.f[k] = el.value; }
    el.addEventListener(el.type === 'checkbox' || el.tagName === 'SELECT' ? 'change' : 'input', () => {
      state.f[k] = el.type === 'checkbox' ? el.checked : k === 'minYield' ? Number(el.value) : el.value;
      showAll = false;
      update();
    });
  }
}

// ---------- start ----------
async function getJSON(url) {
  try {
    const res = await fetch(url, { cache: 'no-cache' });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

async function start() {
  data = await getJSON('data/latest.json');
  if (!data || !Array.isArray(data.stocks)) {
    $('dateline').textContent = 'No data loaded.';
    $('nodata').hidden = false;
    $('nodata').textContent = 'data/latest.json is missing or unreadable. Run "uv run python -m monitor.run", then serve the web folder with "python -m http.server" and reload.';
    return;
  }
  stocks = data.stocks;
  state = loadState();
  const known = new Set(stocks.map((s) => s.ticker));
  state.pins = state.pins.filter((p) => known.has(p));
  $('main').hidden = false;
  $('books').hidden = false;
  renderStatic();
  bindControls();
  syncBook();
  update.btKey = state.book + state.w[state.book];
  render();
  renderBacktest();
  getJSON('data/backtest.json').then((bt) => { backtest = bt; renderBacktest(); });
}

if (typeof document !== 'undefined') start();
if (typeof module !== 'undefined') module.exports = { scoreStock, conviction, sortRanked, matches, backtestCurve, curveStats, shares, safeUrl };
