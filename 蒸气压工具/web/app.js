/* 液体饱和蒸气压实验报告生成器 —— 前端逻辑（无第三方依赖） */
'use strict';

const $ = (id) => document.getElementById(id);
const COVER_FIELDS = ['student_name', 'student_id', 'group', 'group_no',
  'date', 'room_temp', 'pressure'];
const COND_FIELDS = ['p1', 'trouton', 'lit_tb_water', 'lit_dh_water',
  'lit_tb_cyclo', 'lit_dh_cyclo', 'shift_check'];
const LIQUIDS = ['water', 'cyclo'];
const NAME_CN = { water: '水', cyclo: '环己烷' };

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
function num(v, d = 3) {
  if (v == null || v === '' || isNaN(v)) return '—';
  return Number(v).toFixed(d);
}
function pm(x, u, d = 3) {
  if (x == null || isNaN(x)) return '—';
  if (u == null || isNaN(u) || Number(u) === 0) return num(x, d);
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
  COVER_FIELDS.concat(COND_FIELDS).forEach((k) => {
    const el = $(k);
    if (!el) return;
    el.value = (c[k] === null || c[k] === undefined) ? '' : c[k];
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
  COND_FIELDS.forEach((k) => {
    const el = $(k);
    if (!el) return;
    cfg[k] = el.value === '' ? null : Number(el.value);
  });
  cfg.data_dir = DATA_DIR || null;
  return cfg;
}

function fillData(d) {
  DATA = d || {};
  LIQUIDS.forEach((key) => {
    renderAtm(key);
    renderSeries(key);
  });
}

/* 默认当前数据是**空壳**（服务器按示例数据的行列规模铺空行、读数全空，
 * 不再自动载入示例读数），所以「表格有行但一格读数都没有」是首屏的正常状态。
 * 空壳也要能渲染：空位显示为空白格可填、结果表写「待输入」、不许出现
 * undefined / NaN。计数一律数**填过数的行**（hasReading），
 * 「这行还没填」和「没有这行」是两回事，不能混。 */
function hasReading(r) {
  return !!r && ((r[0] !== null && r[0] !== undefined)
    || (r[1] !== null && r[1] !== undefined));
}
function branchCount(d, key) {
  const b = (d || {})[key] || {};
  return ((b.atm || []).filter(hasReading).length)
    + ((b.series || []).filter(hasReading).length);
}
function dataIsEmpty(d) {
  return LIQUIDS.every((key) => branchCount(d, key) === 0);
}

/* 逐行原样收集，**空行也保留**：以前在这里把空行过滤掉，于是
 * 「添加一行」刚 push 的 [null, null] 在下次 readData 时消失，
 * 表现成「只剩一行空白时点加行没反应」。现在 readData 不做任何过滤，
 * addRow / addAtmRow 因此可以连续点，每次都真的多出一行。 */
function readBranch(key) {
  const atm = [];
  document.querySelectorAll('#' + key + 'AtmTable input[data-r]').forEach((inp) => {
    const i = Number(inp.dataset.r);
    while (atm.length <= i) atm.push([null, null]);
    const v = inp.value === '' ? null : Number(inp.value);
    atm[i][Number(inp.dataset.c)] = Number.isFinite(v) ? v : null;
  });
  const series = [];
  document.querySelectorAll('#' + key + 'SeriesTable tbody tr[data-row]').forEach((tr) => {
    const cells = [null, null];
    tr.querySelectorAll('input[data-f]').forEach((inp) => {
      const v = inp.value === '' ? null : Number(inp.value);
      cells[Number(inp.dataset.f)] = Number.isFinite(v) ? v : null;
    });
    series.push([cells[0], cells[1]]);
  });
  return { atm, series };
}

function readData() {
  const d = {};
  LIQUIDS.forEach((key) => { d[key] = readBranch(key); });
  return d;
}

/* ---------------------------------------------------------------- 表格渲染 */
function renderAtm(key) {
  const el = $(key + 'AtmTable');
  const rows = (DATA && DATA[key] && DATA[key].atm) || [];
  // ⚠ 行数必须跟着数据走。原来写死 `for (let i = 0; i < 3; i += 1)`：
  // 环己烷那份日志记了 **12** 个大气压附近的读数，界面只渲染前 3 个，
  // 于是只要点一次「重新计算」，readData() 回传的就成了前 3 个读数的平均
  // （80.87 ℃ 而不是 81.85 ℃），ΔvapH 静默地从 32.29 变成 32.81 kJ·mol⁻¹
  // （+1.6%）。不会报错，报告里也看不出异常 —— 只有把 atm 行数打出来才发现。
  const n = Math.max(rows.length, 1);
  let html = '<thead><tr><th>组别</th><th>p₀ /kPa</th><th>t /℃</th><th></th></tr></thead><tbody>';
  for (let i = 0; i < n; i += 1) {
    const r = rows[i] || [];
    html += '<tr data-atmrow="' + i + '"><td>' + (i + 1) + '</td>' +
      '<td><input type="number" step="any" data-r="' + i + '" data-c="0" value="' +
      (r[0] == null ? '' : esc(r[0])) + '"></td>' +
      '<td><input type="number" step="any" data-r="' + i + '" data-c="1" value="' +
      (r[1] == null ? '' : esc(r[1])) + '"></td>' +
      '<td><button class="btn mini" data-delatm="' + key + '" data-i="' + i +
      '">删</button></td></tr>';
  }
  el.innerHTML = html + '</tbody>';
}

function renderSeries(key) {
  const tbl = $(key + 'SeriesTable');
  const rows = (DATA && DATA[key] && DATA[key].series) || [];
  let html = '<thead><tr><th>#</th><th>p /kPa</th><th>t /℃</th><th></th></tr></thead><tbody>';
  rows.forEach((r, i) => {
    html += '<tr data-row="' + i + '"><td>' + (i + 1) + '</td>' +
      '<td><input type="number" step="any" data-f="0" value="' +
      (r[0] == null ? '' : esc(r[0])) + '"></td>' +
      '<td><input type="number" step="any" data-f="1" value="' +
      (r[1] == null ? '' : esc(r[1])) + '"></td>' +
      '<td><button class="btn mini" data-del="' + key + '" data-i="' + i + '">删</button></td></tr>';
  });
  tbl.innerHTML = html + '</tbody>';
}

/* ---------------------------------------------------------------- 结果 */
function renderResults(s) {
  const rows = LIQUIDS.map((key) => {
    const m = s[key];
    const f = m && m.fit;
    if (!f) {
      const hint = branchCount(s, key) === 0
        ? '待输入：尚无读数（导入文件 / 载入示例数据 / 手工填写）'
        : '数据不足（变压系列 + 大气压沸点合计至少 3 个点）';
      return '<tr><td>' + esc(NAME_CN[key]) + '</td><td colspan="7" class="hint">' +
        hint + '</td></tr>';
    }
    return '<tr><td>' + esc(NAME_CN[key]) + '</td>' +
      '<td>' + num(f.A / 1e3, 3) + ' ± ' + num(f.sigma_A / 1e3, 3) + '×10³</td>' +
      '<td>' + num(f.B, 3) + ' ± ' + num(f.sigma_B, 3) + '</td>' +
      '<td>' + num(f.r2, 5) + '</td>' +
      '<td>' + pm(f.tb, f.sigma_tb, 2) + '</td>' +
      '<td>' + pm(f.dh_kJ, f.sigma_dh_kJ, 3) + '</td>' +
      '<td>' + pm(f.ds, f.sigma_ds, 2) + '</td></tr>';
  }).join('');
  $('resultTable').innerHTML =
    '<thead><tr><th>液体</th><th>A /(10³ K)</th><th>B</th><th>R²</th>' +
    '<th>T_b /K</th><th>ΔH /(kJ·mol⁻¹)</th><th>ΔS /(J·mol⁻¹·K⁻¹)</th></tr></thead>' +
    '<tbody>' + rows + '</tbody>';
  let note = '';
  LIQUIDS.forEach((key) => {
    const m = s[key];
    if (m && m.fit) {
      note += NAME_CN[key] + '：T_b 相对偏差 ' + num(m.rel_tb, 2) + '%，' +
        'ΔH 相对偏差 ' + num(m.rel_dh, 2) + '%。';
      if (m.shift) {
        note += ' 温度整体偏高 ' + num(m.shift.shift, 1) +
          '℃ 复算 ΔH = ' + num(m.shift.dh_kJ, 3) + ' kJ·mol⁻¹。';
      }
    }
  });
  $('resultNote').textContent = note;
}

function renderWarnings(s) {
  const list = (s.warnings || []).slice();
  if (s.config && !s.config.student_name) list.push('封面「姓名」为空');
  if (s.config && !s.config.student_id) list.push('封面「学号」为空');
  if (!list.length) { $('warnCard').style.display = 'none'; return; }
  $('warnCard').style.display = '';
  $('warns').innerHTML = list.map((w) => '<div class="msg">' + esc(w) + '</div>').join('');
}

/* ---------------------------------------------------------------- 导入诊断
 * 「csv 有 15 行，报告里怎么只有 11 个点」必须能一眼答上来。
 * 后端 classify_rows 给出逐行原因（偏离平衡线多少）与每支曲线的判据。
 */
function renderRejected(s) {
  const card = $('rejectCard');
  if (!card) return;
  const rows = s.rejected || [];
  const notes = s.import_notes || [];
  const lines = s.lines || [];
  if (!rows.length && !notes.length) { card.style.display = 'none'; return; }
  card.style.display = '';

  let html = '';
  if (lines.length) {
    html += '<p class="hint" style="margin:0 0 6px">识别到的平衡线：' +
      lines.map((l) => esc(NAME_CN[l.key] || l.key) + ' ' + l.n + ' 点' +
        (l.tb != null ? '，外推常压沸点 ' + num(l.tb, 2) + ' K' : '') +
        (l.r2 != null ? '，R² ' + num(l.r2, 5) : '')).join('；') + '</p>';
  }
  if (rows.length) {
    html += '<div class="scroll"><table><thead><tr>' +
      '<th>#</th><th>p /kPa</th><th>t /℃</th><th>被判归</th><th>原因</th>' +
      '</tr></thead><tbody>' +
      rows.map((r, i) => '<tr><td>' + (i + 1) + '</td>' +
        '<td>' + num(r.p, 2) + '</td><td>' + num(r.t, 2) + '</td>' +
        '<td>' + esc(r.key ? NAME_CN[r.key] : '—') + '</td>' +
        '<td style="text-align:left">' + esc(r.why || '') + '</td></tr>').join('') +
      '</tbody></table></div>';
    html += '<p class="hint" style="margin:6px 0 0">这些读数没有进入拟合。' +
      '气液平衡点必然落在同一条 ln(p/p⊖)–1/T 直线上；偏离过大的多半是' +
      '抽真空检漏时、液体还没沸腾时，或者结束通大气前后记录的，不构成平衡数据。</p>';
  }
  if (notes.length) {
    html += notes.map((w) => '<div class="msg">' + esc(w) + '</div>').join('');
  }
  $('rejectBody').innerHTML = html;
}

function renderState(s) {
  STATE = s;
  fillConfig(s.config);
  fillData(s.data);
  $('dataFile').textContent = s.data_file || '';
  DATA_DIR = s.data_dir || DATA_DIR || '';
  paintDataDir();
  // 默认是空壳（表格按示例行数铺好空行，但没有任何读数），状态栏直接把
  // 「待输入」写出来。注意判「有没有数据」看的是填过数的行，不是行数。
  setStatus(s.has_data === false || dataIsEmpty(s.data)
    ? '待输入：表格已按示例行数铺好空行，请填入读数、导入 xlsx/csv、粘贴，或点「载入示例数据」'
    : '数据文件：' + (s.data_file || '—'));
  renderResults(s);
  renderWarnings(s);
  renderRejected(s);
  drawChart();
}

/* ---------------------------------------------------------------- 图表 */
function drawChart() {
  const kind = $('chartKind').value;
  $('chart').src = '/api/preview?kind=' + encodeURIComponent(kind) + '&t=' + Date.now();
  const hints = {
    water_curve: '全部数据点 + B 样条光滑曲线（含大气压沸点）',
    water_fit: 'ln(p/p⊖)–1/T 线性拟合；注记为拟合式与 R²',
    cyclo_curve: '环己烷全部数据点 + B 样条光滑曲线',
    cyclo_fit: '环己烷的 ln(p/p⊖)–1/T 线性拟合',
  };
  $('chartHint').textContent = hints[kind] || '';
}

/* ---------------------------------------------------------------- 数据目录
 * 数据本体在 data/蒸气压数据.json；「数据目录」只用来翻/挑要**导入**的文件
 * （xlsx/csv/txt）。默认由后端 dataloc.find_data_dir 在运行时推导，换机器
 * 解压后一定指到一个存在的目录，不会开天窗。
 * 选定文件后一律走下面现成的 importFile()，不另写一套解析。
 */
function paintDataDir() {
  const el = $('dataDir');
  if (el) el.textContent = DATA_DIR || '—';
}

async function fileFromDir(rel) {
  const r = await api('/api/fileb64?dir=' + encodeURIComponent(DATA_DIR)
    + '&rel=' + encodeURIComponent(rel));
  const bin = atob(r.b64 || '');
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new File([bytes], r.name || String(rel).split('/').pop());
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

async function initFiles() {
  if (!window.PcalFiles) return;
  try {
    FILE_PICKER = PcalFiles.mount($('filePick'), {
      placeholder: '搜索文件名，如 蒸发热 / 2026-10',
      exts: ['.xlsx', '.xlsm', '.csv', '.txt', '.tsv'],
      onPick: async (rel) => {
        busy(true, '从数据目录读取文件…');
        try { await importFile(await fileFromDir(rel)); }
        catch (e) { toast('导入失败：' + e.message, 5000); }
        finally { busy(false); }
      },
    });
    await FILE_PICKER.load(DATA_DIR);
  } catch (e) {
    // 选择器坏掉不该拖垮整个页面：原有 <input type=file> 仍然可用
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
        key: 'pcal-draft-vapor-v1',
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
    STATE = s;
    fillConfig(s.config);
    fillData(s.data);
    renderResults(s);
    renderWarnings(s);
    renderRejected(s);
    drawChart();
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
    toast('已载入示例数据（蒸发热数据处理.xlsx 口径）');
  } catch (e) { toast('载入失败：' + e.message); }
  finally { busy(false); }
}

async function importFile(f = $('fileInput').files[0]) {
  if (!f) { toast('先选择一个 xlsx/csv 文件'); return; }
  busy(true, '读取文件…');
  try {
    const buf = await f.arrayBuffer();
    let binary = '';
    const bytes = new Uint8Array(buf);
    for (let i = 0; i < bytes.length; i += 1) binary += String.fromCharCode(bytes[i]);
    const r = await api('/api/import?kind=file', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ b64: btoa(binary), name: f.name }),
    });
    // 服务端会把这次导入**合并**到已有数据上（水、环己烷通常来自两个文件），
    // 所以一律用返回的 water/cyclo 整体渲染，不要只替换自己猜的那一支。
    DATA = { water: r.water, cyclo: r.cyclo };
    fillData(DATA);
    await recalc();
    const got = [];
    if (r.water && (r.water.atm.length || r.water.series.length)) {
      got.push('水 ' + (r.water.atm.length + r.water.series.length) + ' 点');
    }
    if (r.cyclo && (r.cyclo.atm.length || r.cyclo.series.length)) {
      got.push('环己烷 ' + (r.cyclo.atm.length + r.cyclo.series.length) + ' 点');
    }
    const rej = (r.rejected || []).length;
    toast('已从 ' + f.name + ' 读到 ' + r.count + ' 行 → ' +
      (got.join('、') || '没有可用点') +
      (rej ? '（' + rej + ' 行未进入拟合，见「被排除的读数」）' : ''), 6500);
  } catch (e) { toast('导入失败：' + e.message, 5000); }
  finally { busy(false); $('fileInput').value = ''; }
}

async function importPaste() {
  const kind = $('importKind').value;
  const text = $('pasteText').value;
  busy(true, '导入中…');
  try {
    const r = await api('/api/import?kind=' + encodeURIComponent(kind), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    });
    if (!r.count) throw new Error('没有读到数字');
    DATA = DATA || { water: { atm: [], series: [] }, cyclo: { atm: [], series: [] } };
    DATA[kind] = { atm: (DATA[kind] && DATA[kind].atm) || [], series: r.rows };
    fillData(DATA);
    await recalc();
    toast('已导入 ' + r.count + ' 行到「' + NAME_CN[kind] + '」变压系列');
  } catch (e) { toast('导入失败：' + e.message, 5000); }
  finally { busy(false); }
}

function addRow(key) {
  const d = readData();
  d[key].series.push([null, null]);
  DATA = d;
  renderSeries(key);
}

function deleteRow(key, i) {
  const d = readData();
  d[key].series.splice(i, 1);
  DATA = d;
  renderSeries(key);
}

function addAtmRow(key) {
  const d = readData();
  d[key].atm.push([null, null]);
  DATA = d;
  renderAtm(key);
}

function deleteAtmRow(key, i) {
  const d = readData();
  d[key].atm.splice(i, 1);
  DATA = d;
  renderAtm(key);
}

/* ---------------------------------------------------------------- 绑定 */
function bindUI() {
  $('btnCalc').onclick = recalc;
  $('btnExport').onclick = doExport;
  $('btnSaveDefault').onclick = saveDefault;
  $('btnSaveData').onclick = saveData;
  $('btnSample').onclick = loadSample;
  $('fileInput').onchange = () => importFile();
  $('btnPickDir').onclick = pickDataDir;
  $('btnPaste').onclick = importPaste;
  $('btnAddWater').onclick = () => addRow('water');
  $('btnAddCyclo').onclick = () => addRow('cyclo');
  $('btnAddAtmWater').onclick = () => addAtmRow('water');
  $('btnAddAtmCyclo').onclick = () => addAtmRow('cyclo');
  $('chartKind').onchange = drawChart;
  document.querySelectorAll('table').forEach((tbl) => {
    tbl.addEventListener('click', (e) => {
      const delAtm = e.target.closest('button[data-delatm]');
      if (delAtm) { deleteAtmRow(delAtm.dataset.delatm, Number(delAtm.dataset.i)); return; }
      const btn = e.target.closest('button[data-del]');
      if (btn) deleteRow(btn.dataset.del, Number(btn.dataset.i));
    });
  });
  document.querySelectorAll('.field input, .field select').forEach((el) => {
    el.addEventListener('keydown', (e) => { if (e.key === 'Enter') recalc(); });
  });
}

bindUI();
boot();
