/* 双液体系沸点-成分图实验报告生成器 —— 前端逻辑（无第三方依赖） */
'use strict';

const $ = (id) => document.getElementById(id);
const COVER_FIELDS = ['student_name', 'student_id', 'group', 'group_no',
  'date', 'room_temp', 'pressure'];
const OPT_FIELDS = ['sigma_n', 'lit_T_K', 'lit_w'];
const REP_FIELDS = ['curve_rep', 'boil_rep'];
const DATA_FIELDS = ['n_cyclohexane', 'n_ethanol'];
/* 折射率平行读数次数：标准曲线默认 3 次、沸点测定默认 1 次（处理选项卡片可调）。
   REP 是界面状态（表格列数），只随下拉框和数据加载变化，输入读数时不重绘表格。 */
const REP_DEFAULT = { curve_rep: 3, boil_rep: 1 };
let REP = { curve_rep: 3, boil_rep: 1 };

function repOf(kind) {
  return Math.min(6, Math.max(1, Number(REP[kind]) || REP_DEFAULT[kind]));
}

let STATE = null;
let DATA = null;
let DATA_DIR = '';
let FILE_PICKER = null;

/* ---------------------------------------------------------------- 小工具 */
function toast(msg, ms = 2800) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove('show'), ms);
}
function busy(on, text) {
  $('overlay').classList.toggle('show', !!on);
  if (text) $('overlayText').textContent = text;
}
function setStatus(s, cls) {
  const el = $('status');
  el.textContent = s;
  el.className = 'sub' + (cls ? ' ' + cls : '');
}
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"]/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
}
function num(v, d = 4) {
  if (v == null || v === '' || isNaN(v)) return '—';
  return Number(v).toFixed(d);
}
function pm(x, u, d = 4) {
  if (x == null || x === '' || isNaN(x)) return '—';
  if (u == null || u === '' || isNaN(u) || Number(u) === 0) return num(x, d);
  return num(x, d) + ' ± ' + num(u, d);
}
async function api(path, opts) {
  const res = await fetch(path, Object.assign({ cache: 'no-store' }, opts || {}));
  const data = await res.json();
  if (!data.ok) throw new Error(data.error || '请求失败');
  return data;
}

/* ---------------------------------------------------------------- 表单 */
function fillConfig(c) {
  COVER_FIELDS.forEach((k) => {
    const el = $(k);
    if (!el) return;
    el.value = (c[k] === null || c[k] === undefined) ? '' : c[k];
  });
  OPT_FIELDS.forEach((k) => {
    const el = $(k);
    if (el) el.value = (c[k] === null || c[k] === undefined) ? '' : c[k];
  });
  $('composition_mode').value = c.composition_mode || 'frac';
  REP_FIELDS.forEach((k) => {
    setRep(k, c[k]);
  });
}
function readConfig() {
  const cfg = {};
  COVER_FIELDS.forEach((k) => {
    const el = $(k);
    if (!el) return;
    cfg[k] = el.type === 'number'
      ? (el.value === '' ? null : Number(el.value)) : el.value;
  });
  OPT_FIELDS.forEach((k) => {
    const el = $(k);
    if (el) cfg[k] = el.value === '' ? null : Number(el.value);
  });
  REP_FIELDS.forEach((k) => {
    const el = $(k);
    if (el) cfg[k] = Number(el.value) || REP_DEFAULT[k];
  });
  cfg.composition_mode = $('composition_mode').value;
  cfg.data_dir = DATA_DIR || null;
  return cfg;
}

function fillData(d) {
  DATA = d || { curve: [], boiling: [] };
  DATA.curve = DATA.curve || [];
  DATA.boiling = DATA.boiling || [];
  DATA.curve_exclude = DATA.curve_exclude || [];
  DATA_FIELDS.forEach((k) => {
    const el = $(k);
    if (el) el.value = (DATA[k] === null || DATA[k] === undefined) ? '' : DATA[k];
  });
  syncRepFromData();
  renderCurve();
  renderBoil();
}

/* 表格载入/导入后定列数：**有读数就跟着数据走**（只读过一次的历史数据
   不该被排成 3 列空格），一行读数都没有时才用「处理选项」里的设定
   （标准曲线默认 3 次、沸点测定默认 1 次）。 */
function syncRepFromData() {
  const curveLens = (DATA.curve || [])
    .map((p) => readNList(p && p.n).length).filter((v) => v > 0);
  const boilLens = (DATA.boiling || [])
    .flatMap((b) => [readNList(b && b.n_g).length, readNList(b && b.n_l).length])
    .filter((v) => v > 0);
  if (curveLens.length) setRep('curve_rep', Math.max(...curveLens));
  if (boilLens.length) setRep('boil_rep', Math.max(...boilLens));
}
function setRep(key, value) {
  REP[key] = Math.min(6, Math.max(1, Math.round(Number(value) || REP_DEFAULT[key])));
  const el = $(key);
  if (el) el.value = String(REP[key]);
}
/* 改读数次数：先收好当前表格（含空行），再按新列数重绘，已填的读数不丢。 */
function applyRepChange(key, value) {
  DATA = readData();
  setRep(key, value);
  renderCurve();
  renderBoil();
  if (window.PcalDraft) PcalDraft.save();
}
function readNList(v) {
  if (v == null) return [];
  const arr = Array.isArray(v) ? v : [v];
  return arr.filter((x) => x !== null && x !== undefined && x !== '' && !isNaN(x))
    .map(Number);
}

function readBottles() {
  const points = [];
  const exclude = [];
  document.querySelectorAll('#curveTable tbody tr[data-bottle]').forEach((tr) => {
    const m1 = tr.querySelector('input[data-f="m1"]');
    const m2 = tr.querySelector('input[data-f="m2"]');
    const m1v = m1 && m1.value !== '' ? Number(m1.value) : null;
    const m2v = m2 && m2.value !== '' ? Number(m2.value) : null;
    const ns = Array.from(tr.querySelectorAll('input[data-f="n"]'))
      .map((el) => (el.value === '' ? null : Number(el.value)))
      .filter((v) => v != null && !isNaN(v));
    // 空行也保留：默认表格按示例的行数铺空行等着填，
    // 一重算就丢掉等于没铺（合并序号也要与勾「剔除」时的序号对得上）。
    points.push({ m1: m1v, m2: m2v, n: ns });
    const ex = tr.querySelector('input[data-f="exclude"]');
    if (ex && ex.checked) exclude.push(points.length);   // 合并序号：0 = 纯环己烷
  });
  return { points, exclude };
}

function readBoils() {
  const out = [];
  document.querySelectorAll('#boilTable tbody tr[data-boil]').forEach((tr) => {
    const g = (f) => {
      const el = tr.querySelector('input[data-f="' + f + '"]');
      return el && el.value !== '' ? Number(el.value) : null;
    };
    const list = (f) => Array.from(tr.querySelectorAll('input[data-f="' + f + '"]'))
      .map((el) => (el.value === '' ? null : Number(el.value)))
      .filter((v) => v != null && !isNaN(v));
    out.push({
      v_ethanol: g('v_ethanol'), v_cyclohexane: g('v_cyclohexane'),
      n_g: list('n_g'), n_l: list('n_l'),
      T_c: g('T_c'), p_kpa: g('p_kpa'),
    });
  });
  return out;
}

function readData() {
  const cur = readBottles();
  return {
    n_cyclohexane: $('n_cyclohexane').value === '' ? null : Number($('n_cyclohexane').value),
    n_ethanol: $('n_ethanol').value === '' ? null : Number($('n_ethanol').value),
    curve: cur.points,
    curve_exclude: cur.exclude,
    boiling: readBoils(),
  };
}

/* ---------------------------------------------------------------- 渲染 */
function nCells(values, count, attrs) {
  const list = values || [];
  let html = '';
  for (let j = 0; j < count; j += 1) {
    const v = list[j];
    html += '<td><input type="number" step="0.0001" ' + attrs + ' value="' +
      (v == null ? '' : esc(v)) + '"></td>';
  }
  return html;
}
function meanCell(values) {
  const list = readNList(values);
  const mean = list.length
    ? (list.reduce((a, b) => a + b, 0) / list.length).toFixed(4) : '';
  return '<td class="hint" style="margin:0">' + (mean || '—') + '</td>';
}

function renderCurve() {
  const rows = DATA.curve || [];
  const r = repOf('curve_rep');
  let html = '<thead><tr><th>#</th><th>m₁ 乙醇 /g</th><th>m₂ 环己烷 /g</th>';
  for (let j = 1; j <= r; j += 1) html += '<th>n' + (r > 1 ? ' ' + j : '') + '</th>';
  if (r > 1) html += '<th>平均 n</th>';
  html += '<th>剔除</th><th></th></tr></thead><tbody>';
  html += bottleRow(-1, null);
  rows.forEach((p, i) => { html += bottleRow(i, p); });
  html += bottleRow(rows.length, null);   // 纯乙醇锚点（x=1），原来漏了这一行
  html += '</tbody>';
  $('curveTable').innerHTML = html;

  function bottleRow(i, p) {
    // 合并序号：0 = 纯环己烷锚点，1..N = 滴瓶，N+1 = 纯乙醇锚点
    const idx = i + 1;
    const excl = i >= 0 && (DATA.curve_exclude || []).indexOf(i) >= 0;
    if (i < 0 || i === rows.length) {
      const label = i < 0 ? '纯环己烷（x=0）' : '纯乙醇（x=1）';
      const nVal = i < 0 ? DATA.n_cyclohexane : DATA.n_ethanol;
      const pure = i < 0 ? 'cyc' : 'eth';
      const blank = '<td></td>'.repeat(Math.max(0, r - 1)) + (r > 1 ? '<td></td>' : '');
      let cells = '';
      for (let j = 0; j < r; j += 1) {
        const v = j === 0 ? nVal : null;
        cells += '<td><input type="number" step="0.0001" data-f="pure_n" data-pure="' +
          pure + '" value="' + (v == null ? '' : esc(v)) + '"></td>';
      }
      return '<tr style="color:#5b6472"><td>' + idx + '</td>' +
        '<td colspan="2">' + label + '</td>' + cells +
        blank + '<td></td><td></td></tr>';
    }
    return '<tr data-bottle="' + i + '"><td>' + idx + '</td>' +
      '<td><input type="number" step="any" data-f="m1" value="' +
      (p.m1 == null ? '' : esc(p.m1)) + '"></td>' +
      '<td><input type="number" step="any" data-f="m2" value="' +
      (p.m2 == null ? '' : esc(p.m2)) + '"></td>' +
      nCells(p.n, r, 'data-f="n"') +
      (r > 1 ? meanCell(p.n) : '') +
      '<td><input type="checkbox" data-f="exclude"' + (excl ? ' checked' : '') + '></td>' +
      '<td><button class="btn mini" data-del-bottle="' + i + '">删</button></td></tr>';
  }
  // 纯组分的折射率在左侧「纯组分折射率」卡片里修改；表首/表尾那一列同样可改，
  // 若把读数次数调到 1 以上，多次读数的平均值会写回卡片（与首列联动）。
}

function renderBoil() {
  const rows = DATA.boiling || [];
  const r = repOf('boil_rep');
  let html = '<thead><tr><th>#</th><th>V 乙醇 /mL</th><th>V 环己烷 /mL</th>';
  for (let j = 1; j <= r; j += 1) html += '<th>n_g' + (r > 1 ? ' ' + j : '') + '</th>';
  for (let j = 1; j <= r; j += 1) html += '<th>n_l' + (r > 1 ? ' ' + j : '') + '</th>';
  if (r > 1) html += '<th>平均 n_g</th><th>平均 n_l</th>';
  html += '<th>T /℃</th><th>p /kPa</th><th></th></tr></thead><tbody>';
  rows.forEach((b, i) => {
    const ng = b.n_g || [], nl = b.n_l || [];
    html += '<tr data-boil="' + i + '"><td>' + (i + 1) + '</td>' +
      '<td><input type="number" step="any" data-f="v_ethanol" value="' +
      (b.v_ethanol == null ? '' : esc(b.v_ethanol)) + '"></td>' +
      '<td><input type="number" step="any" data-f="v_cyclohexane" value="' +
      (b.v_cyclohexane == null ? '' : esc(b.v_cyclohexane)) + '"></td>' +
      nCells(ng, r, 'data-f="n_g"') +
      nCells(nl, r, 'data-f="n_l"') +
      (r > 1 ? meanCell(ng) + meanCell(nl) : '') +
      '<td><input type="number" step="0.01" data-f="T_c" value="' +
      (b.T_c == null ? '' : esc(b.T_c)) + '"></td>' +
      '<td><input type="number" step="0.1" data-f="p_kpa" value="' +
      (b.p_kpa == null ? '' : esc(b.p_kpa)) + '"></td>' +
      '<td><button class="btn mini" data-del-boil="' + i + '">删</button></td></tr>';
  });
  $('boilTable').innerHTML = html + '</tbody>';
}

function renderResults(s) {
  const curve = s.curve || {};
  const fit = curve.fit || {};
  const fitAll = curve.fit_all || {};
  const rows = (curve.points || []).map((p) => (
    '<tr><td>' + p.index + '</td><td>' + esc(p.label) + '</td>' +
    '<td>' + num(p.x, 4) + '</td><td>' + num(p.n, 4) + '</td>' +
    '<td>' + (p.resid_all == null ? '—' : num(p.resid_all, 2)) + '</td>' +
    '<td>' + (p.in_fit ? '是' : '否') + '</td></tr>'
  )).join('');
  const curveRows = rows
    ? ('<thead><tr><th>i</th><th>样品</th><th>x</th><th>n</th><th>r（全部点拟合）</th><th>参与拟合</th></tr></thead><tbody>' +
       rows + '</tbody>')
    : ('<thead><tr><th>i</th><th>样品</th><th>x</th><th>n</th><th>r（全部点拟合）</th><th>参与拟合</th></tr></thead>' +
       '<tbody><tr><td class="hint" colspan="6">还没有数据（待输入）</td></tr></tbody>');
  $('curveTableResult').innerHTML = curveRows;
  let note = '';
  if (fit.A != null) {
    if (fit.degree >= 3) {
      const head = fit.inversion === 'pchip'
        ? '三次拟合（仅用于离群点判断）：' : '采用曲线：';
      note += head + 'n = (' + num(fit.D, 5) + '±' + num(fit.se_D, 5) +
        ')x³ + (' + num(fit.A, 5) + '±' + num(fit.se_A, 5) + ')x² + (' +
        num(fit.B, 5) + '±' + num(fit.se_B, 5) + ')x + (' +
        num(fit.C, 5) + '±' + num(fit.se_C, 5) + ')，R² = ' + num(fit.r2, 5) +
        '；全部点拟合 R² = ' + num(fitAll.r2, 5) + '。';
    } else {
      note += '采用曲线：n = (' + num(fit.A, 5) + '±' + num(fit.se_A, 5) + ')x² + (' +
        num(fit.B, 5) + '±' + num(fit.se_B, 5) + ')x + (' + num(fit.C, 5) + '±' +
        num(fit.se_C, 5) + ')，R² = ' + num(fit.r2, 5) +
        '；全部点拟合 R² = ' + num(fitAll.r2, 5) + '。';
    }
    if (fit.inversion === 'pchip') {
      note += ' 三次曲线在 [0,1] 内非单调（纯乙醇端有小幅回升），反解已改用保形插值。';
    }
  }
  if ((curve.outliers || []).length) {
    note += ' 学生化残差 |r|>2：' + curve.outliers.map((o) =>
      o.label + '（r=' + num(o.r, 2) + '）').join('、') +
      '；>3 基本可认定为离群点。';
  }
  $('curveNote').textContent = note;

  const a = s.azeotrope || {};
  let arows = '';
  if (a.ok) {
    arows += '<tr><td>恒沸温度 T</td><td>' + num(a.T_K, 2) + ' K</td></tr>';
    arows += '<tr><td>恒沸组成 x</td><td>' + pm(a.w, a.sigma_w) + '</td></tr>';
    if (a.vapor_min) arows += '<tr><td>气相线最低点</td><td>' +
      num(a.vapor_min.w, 4) + ' / ' + num(a.vapor_min.T_K, 2) + ' K</td></tr>';
    if (a.liquid_min) arows += '<tr><td>液相线最低点</td><td>' +
      num(a.liquid_min.w, 4) + ' / ' + num(a.liquid_min.T_K, 2) + ' K</td></tr>';
    if (s.lit_x != null) arows += '<tr><td>文献组成</td><td>' +
      num(s.lit_x, 4) + '，偏差 ' + (s.deviation == null ? '—' : num(s.deviation * 100, 1) + '%') + '</td></tr>';
  } else {
    arows = '<tr><td class="hint">' + esc(a.reason || '数据不足') + '</td></tr>';
  }
  $('azeoTable').innerHTML = '<tbody>' + arows + '</tbody>';
  $('azeoNote').textContent = a.ok
    ? ('恒沸点定位：气相线与液相线（弧长参数化 B 样条）相差最小的位置；'
       + '两线差约 ' + num(a.gap, 3) + ' K。组成不确定度由拟合系数与 σ_n 传播得到。')
    : '';

  const brow = (s.rows || []).map((r) => (
    '<tr><td>' + (r.index + 1) + '</td><td>' + num(r.n_g, 4) + '</td>' +
    '<td>' + num(r.n_l, 4) + '</td><td>' + num(r.wg, 4) + '</td>' +
    '<td>' + num(r.wl, 4) + '</td><td>' + num(r.T_K, 2) + '</td></tr>'
  )).join('');
  $('boilResult').innerHTML =
    '<thead><tr><th>#</th><th>n_g</th><th>n_l</th><th>x_g</th><th>x_l</th><th>T /K</th></tr></thead><tbody>' +
    (brow || '<tr><td class="hint">还没有数据</td></tr>') + '</tbody>';
  $('boilNote').textContent = s.rows && s.rows.length
    ? '平行读数分别反推后取平均；表中的行序与左侧「沸点测定」一致。'
    : '';
}

function renderWarnings(s) {
  const list = (s.warnings || []).slice();
  if (s.config && !s.config.student_name) list.push('封面「姓名」为空');
  if (s.config && !s.config.student_id) list.push('封面「学号」为空');
  if (!list.length) { $('warnCard').style.display = 'none'; return; }
  $('warnCard').style.display = '';
  $('warns').innerHTML = list.map((w) => '<div class="msg">' + esc(w) + '</div>').join('');
}

function renderState(s) {
  STATE = s;
  fillConfig(s.config);
  fillData(s.data);
  $('dataFile').textContent = s.data_file || '';
  DATA_DIR = s.data_dir || DATA_DIR || '';
  paintDataDir();
  setStatus('数据文件：' + (s.data_file || '—'));
  renderResults(s);
  renderWarnings(s);
  drawChart();
}

/* ---------------------------------------------------------------- 图表 */
function drawChart() {
  const kind = $('chartKind').value;
  $('chart').src = '/api/preview?kind=' + encodeURIComponent(kind) +
    '&t=' + Date.now();
  const hints = {
    curve: '实心点参与拟合，空心点被剔除；虚线注释为拟合方程与 R²',
    curve_refit: '剔除离群点后重新拟合的工作曲线',
    phase: '圆点 = 液相，三角 = 气相；星号为最低恒沸点',
  };
  $('chartHint').textContent = hints[kind] || '';
}

/* ---------------------------------------------------------------- 数据目录
 * 本模块没有文件导入解析（数据靠表格手录），所以这里只做一件事：
 * 从数据目录挑一份以前的 <实验>数据.json 快照载入现成的管道。
 * 载入**不写盘**，要落盘仍走上面的「保存数据」(/api/data)。
 */
function paintDataDir() {
  const el = $('dataDir');
  if (el) el.textContent = DATA_DIR || '—';
}

async function pickDataDir() {
  if (!window.PcalFiles) { toast('文件选择组件未加载'); return; }
  const dir = await PcalFiles.pickFolder(DATA_DIR);
  if (!dir) return;
  DATA_DIR = dir;
  paintDataDir();
  await saveDefault();                    // 记住这个目录（与「存为默认」同一条路）
  if (FILE_PICKER) await FILE_PICKER.load(DATA_DIR);
  toast('数据目录已切换到 ' + dir, 4000);
}

async function loadSnapshot(rel) {
  if (!confirm('载入「' + rel + '」会替换当前表格里的内容（尚未保存的编辑会丢）。\n继续？')) {
    return;
  }
  busy(true, '载入数据快照…');
  try {
    const r = await api('/api/load', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dir: DATA_DIR, rel }),
    });
    fillData(r.data || {});
    await recalc();
    toast('已载入 ' + (r.name || rel) + '（还没写盘，确认后请点「保存数据」）', 6000);
  } catch (e) { toast('载入失败：' + e.message, 5000); }
  finally { busy(false); }
}

async function initFiles() {
  if (!window.PcalFiles) return;
  try {
    FILE_PICKER = PcalFiles.mount($('filePick'), {
      placeholder: '搜索数据文件，如 双液系数据',
      exts: ['.json'],
      onPick: (rel) => loadSnapshot(rel),
    });
    await FILE_PICKER.load(DATA_DIR);
  } catch (e) {
    toast('文件选择器初始化失败：' + e.message, 5000);
  }
}

/* ---------------------------------------------------------------- 动作 */
async function boot() {
  setStatus('正在初始化…');
  try {
    const s = await api('/api/state');
    renderState(s);
    await initFiles();
    const q = new URLSearchParams(location.search);
    const home = q.get('home');
    if (home) {
      $('btnHome').href = home;
      $('btnHome').style.display = '';
    }
    setStatus('就绪');
    if (window.PcalDraft) {
      await PcalDraft.init({
        key: 'pcal-draft-phase-v1',
        read: () => ({config: readConfig(), data: readData()}),
        apply: async (d) => {
          fillConfig(d.config || {});
          fillData(d.data || {});
          await recalc();
        },
      });
    }
  } catch (e) {
    setStatus('初始化失败：' + e.message, 'err');
    toast('初始化失败：' + e.message, 5000);
  }
}

async function recalc() {
  busy(true, '重新计算中…');
  setStatus('计算中…');
  try {
    const s = await api('/api/calc', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: readConfig(), data: readData() }),
    });
    renderState(s);
    setStatus('已重新计算');
    toast('计算完成');
    if (window.PcalDraft) PcalDraft.save();
  } catch (e) {
    setStatus('计算失败：' + e.message, 'err');
    toast('计算失败：' + e.message, 5000);
  } finally { busy(false); }
}

async function doExport() {
  busy(true, '生成 Word 报告中…');
  try {
    const r = await api('/api/export', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: readConfig(), data: readData() }),
    });
    busy(false);
    setStatus('已生成报告');
    persistConfigOnExport(readConfig());
    const logs = (r.logs || []).slice(-3).join('；');
    toast('已生成：' + r.path, 7000);
    if (window.PcalDraft) PcalDraft.clear();
    alert('报告已生成：\n' + r.path + (r.note ? '\n\n' + r.note : '') +
      (logs ? '\n\n' + logs : ''));
  } catch (e) {
    busy(false);
    setStatus('生成失败：' + e.message, 'err');
    toast('生成失败：' + e.message, 5000);
  }
}

/* 导出成功后顺手把当前配置落盘为默认（settings.json），下次打开自动填回，
   封面七项不必重填；失败静默，不影响已生成的报告。 */
async function persistConfigOnExport(cfg) {
  try {
    await api('/api/settings', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: cfg }),
    });
  } catch (e) { /* 落盘失败不影响已生成的报告 */ }
}

async function saveDefault() {
  busy(true, '保存中…');
  try {
    await api('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: readConfig() }),
    });
    toast('已存为默认（settings.json 在工具目录里）');
  } catch (e) { toast('保存失败：' + e.message); }
  finally { busy(false); }
}

async function saveData() {
  busy(true, '保存数据…');
  try {
    await api('/api/data', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ data: readData() }),
    });
    toast('数据已保存到 ' + ($('dataFile').textContent || 'data/'));
  } catch (e) { toast('保存失败：' + e.message); }
  finally { busy(false); }
}

async function loadSample() {
  busy(true, '载入示例数据…');
  try {
    const r = await api('/api/sample');
    DATA = r.data;
    fillData(DATA);
    await recalc();
    toast('已载入示例数据（2025 年参照数据）');
  } catch (e) { toast('载入失败：' + e.message); }
  finally { busy(false); }
}

/* ---------------------------------------------------------------- 表格导入
 * 选一个 .xlsx/.csv，后端按列名模糊匹配解析（环己烷/乙醇的质量或体积、
 * 折射率、气相/液相折射率、沸点、压强），只读不写盘。
 * 工作曲线文件若没有折射率列，按位置保留原表格里已填的 n。
 */
async function importTable(target) {
  if (!window.PcalFiles) { toast('文件选择组件未加载'); return; }
  const path = await PcalFiles.pickFile(DATA_DIR,
    ['.xlsx', '.xlsm', '.csv', '.txt', '.tsv']);
  if (!path) return;
  busy(true, '读取表格…');
  try {
    const r = await api('/api/import_table', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    if (!r.ok) throw new Error(r.error || '读取失败');
    const curve = r.curve || [];
    const boils = r.boiling || [];
    const pure = r.pure || {};
    const hasPure = pure.n_cyclohexane != null || pure.n_ethanol != null;
    if (target === 'curve') {
      if (!curve.length && !hasPure) {
        throw new Error('文件里没有识别到工作曲线（需要环己烷/乙醇质量列）');
      }
      const old = DATA.curve || [];
      if (curve.length && old.length && !confirm('将用文件里的 ' + curve.length +
          ' 行替换当前工作曲线 ' + old.length + ' 行（未保存的编辑会丢）。继续？')) {
        return;
      }
      const kept = [];
      if (curve.length && old.length && curve.length === old.length &&
          curve.every((p) => readNList(p.n).length === 0) &&
          old.some((p) => p && readNList(p.n).length)) {
        curve.forEach((p, i) => {
          if (readNList(p.n).length === 0 && old[i] && readNList(old[i].n).length) {
            p.n = readNList(old[i].n); kept.push(i + 1);
          }
        });
      }
      if (curve.length) {
        DATA.curve = curve;
        DATA.curve_exclude = [];
      }
      if (pure.n_cyclohexane != null) DATA.n_cyclohexane = pure.n_cyclohexane;
      if (pure.n_ethanol != null) DATA.n_ethanol = pure.n_ethanol;
      fillData(DATA);
      await recalc();
      toast('已导入 ' + curve.length + ' 行工作曲线' +
        (hasPure ? '与纯组分 n' : '') +
        (REP.curve_rep > 1 ? '（每行 ' + REP.curve_rep + ' 个折射率读数）' : '') +
        (kept.length ? '，保留了原表格对应位置的折射率' : '') +
        (boils.length ? '；文件里另有 ' + boils.length + ' 行沸点数据' : ''), 6000);
    } else {
      if (!boils.length) {
        throw new Error('文件里没有识别到沸点数据（需要体积 + 气相/液相折射率列）');
      }
      const old = DATA.boiling || [];
      if (old.length && !confirm('将用文件里的 ' + boils.length +
          ' 行替换当前沸点数据 ' + old.length + ' 行（未保存的编辑会丢）。继续？')) {
        return;
      }
      DATA.boiling = boils;
      fillData(DATA);
      await recalc();
      toast('已导入 ' + boils.length + ' 行沸点数据' +
        (curve.length ? '；文件里另有 ' + curve.length + ' 行工作曲线' : ''), 6000);
    }
    const warn = (r.warnings || []).join('；');
    if (warn) { console.warn('[表格导入]', r.warnings); toast(warn, 8000); }
  } catch (e) {
    toast('导入失败：' + e.message, 8000);
  } finally { busy(false); }
}

function addBottle() {
  const d = readData();
  d.curve.push({ m1: null, m2: null, n: null });
  DATA = d;
  renderCurve();
}

function deleteBottle(i) {
  const d = readData();
  d.curve.splice(i, 1);
  d.curve_exclude = (d.curve_exclude || [])
    .map((x) => (x > i ? x - 1 : x)).filter((x) => x !== i);
  DATA = d;
  renderCurve();
}

function addBoil() {
  const d = readData();
  d.boiling.push({ v_ethanol: null, v_cyclohexane: null,
    n_g: [], n_l: [], T_c: null, p_kpa: null });
  DATA = d;
  renderBoil();
}

function deleteBoil(i) {
  const d = readData();
  d.boiling.splice(i, 1);
  DATA = d;
  renderBoil();
}

/* ---------------------------------------------------------------- 绑定 */
function bindUI() {
  $('btnCalc').onclick = recalc;
  $('btnExport').onclick = doExport;
  $('btnSaveDefault').onclick = saveDefault;
  $('btnSaveData').onclick = saveData;
  $('btnSample').onclick = loadSample;
  $('btnPickDir').onclick = pickDataDir;
  $('btnAddBottle').onclick = addBottle;
  $('btnAddBoil').onclick = addBoil;
  $('btnImportCurve').onclick = () => importTable('curve');
  $('btnImportBoil').onclick = () => importTable('boil');
  $('curveTable').addEventListener('click', (e) => {
    const del = e.target.closest('button[data-del-bottle]');
    if (del) deleteBottle(Number(del.dataset.delBottle));
  });
  // 纯组分 n 在「工作曲线滴瓶」表首/表尾与「纯组分折射率」卡片里都能改，双向同步；
  // 表格里改了多次读数时，卡片跟随平均值。
  $('curveTable').addEventListener('input', (e) => {
    const el = e.target.closest('input[data-pure]');
    if (!el) return;
    const card = $(el.dataset.pure === 'cyc' ? 'n_cyclohexane' : 'n_ethanol');
    if (!card) return;
    const vals = Array.from(
      document.querySelectorAll('#curveTable input[data-pure="' + el.dataset.pure + '"]'),
    ).map((x) => (x.value === '' ? null : Number(x.value)))
      .filter((v) => v != null && !isNaN(v));
    card.value = vals.length
      ? (vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(4) : '';
  });
  ['n_cyclohexane', 'n_ethanol'].forEach((id) => {
    $(id).addEventListener('input', () => {
      const pure = id === 'n_cyclohexane' ? 'cyc' : 'eth';
      document.querySelectorAll('#curveTable input[data-pure="' + pure + '"]')
        .forEach((el, j) => { el.value = j === 0 ? $(id).value : ''; });
    });
  });
  $('boilTable').addEventListener('click', (e) => {
    const del = e.target.closest('button[data-del-boil]');
    if (del) deleteBoil(Number(del.dataset.delBoil));
  });
  $('chartKind').onchange = drawChart;
  $('composition_mode').onchange = recalc;
  REP_FIELDS.forEach((k) => {
    const el = $(k);
    if (el) el.onchange = () => applyRepChange(k, el.value);
  });
  document.querySelectorAll('.field input, .field select').forEach((el) => {
    el.addEventListener('keydown', (e) => { if (e.key === 'Enter') recalc(); });
  });
}

bindUI();
boot();
