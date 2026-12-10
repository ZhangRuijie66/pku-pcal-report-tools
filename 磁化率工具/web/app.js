/* 磁化率的测定 —— 前端逻辑（与其它实验模块同一套模板） */
'use strict';

const $ = (id) => document.getElementById(id);
const state = { config: null, defaults: null, data: null, result: null };

function toast(msg, ms = 3000, warn = false) {
  const t = $('toast');
  t.textContent = msg;
  t.classList.toggle('warn', !!warn);
  t.classList.add('show');
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove('show'), ms);
}
function busy(on, text) {
  $('overlay').classList.toggle('show', !!on);
  if (text) $('overlayText').textContent = text;
}
function setStatus(s) { $('status').textContent = s; }

async function api(path, opts) {
  const r = await fetch(path, opts);
  const j = await r.json().catch(() => ({ ok: false, error: 'HTTP ' + r.status }));
  if (!r.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + r.status));
  return j;
}

function fmt(x, n = 3) {
  if (x === null || x === undefined || Number.isNaN(x)) return '—';
  return Number(x).toFixed(n);
}
function sup(n) {
  const map = { '-': '⁻', '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴',
                '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹' };
  return String(n).split('').map(c => map[c] || c).join('');
}
function sci(x, n = 3) {
  if (x === null || x === undefined || Number.isNaN(x)) return '—';
  if (x === 0) return '0';
  const e = Math.floor(Math.log10(Math.abs(x)));
  return (x / Math.pow(10, e)).toFixed(n) + '×10' + sup(e);
}
function esc(s) {
  return String(s === null || s === undefined ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}
function num(id) {
  const v = $(id).value.trim();
  return v === '' ? null : Number(v);
}

const CONFIG_TEXT = ['student_name', 'student_id', 'group', 'group_no', 'date'];
const CONFIG_NUM = ['room_temp', 'pressure'];
/* 下拉框类的字符串配置：report_version 决定出完整版还是简写版报告
   （绪论课第 39 页）。字符串字段不能走 Number(el.value)，单独读写。 */
const CHOICE_FIELDS = ['report_version'];
const CHOICE_DEFAULT = { report_version: 'full' };

function readConfig() {
  const cfg = {};
  CONFIG_TEXT.forEach(k => { cfg[k] = $(k).value.trim(); });
  CONFIG_NUM.forEach(k => { cfg[k] = num(k); });
  CHOICE_FIELDS.forEach(k => {
    const el = $(k);
    if (el) cfg[k] = el.value || CHOICE_DEFAULT[k];
  });
  // 数据目录：后端据此决定数据文件存哪儿 / 从哪儿载入
  const dir = $('dataDir');
  cfg.data_dir = dir ? dir.value.trim() : ((state.config && state.config.data_dir) || '');
  return cfg;
}
function fillConfig(c) {
  c = c || {};
  CONFIG_TEXT.forEach(k => { $(k).value = c[k] === null || c[k] === undefined ? '' : c[k]; });
  CONFIG_NUM.forEach(k => {
    $(k).value = c[k] === null || c[k] === undefined ? '' : c[k];
  });
  CHOICE_FIELDS.forEach(k => {
    const el = $(k);
    if (el) el.value = c[k] || CHOICE_DEFAULT[k];
  });
  const dir = $('dataDir');
  if (dir) dir.value = c.data_dir || '';
}

function renderSummary(s) {
  const samples = Object.keys(s.samples || {}).length;
  const t = s.temperature_C === null || s.temperature_C === undefined
    ? '—' : fmt(s.temperature_C, 1) + ' ℃';
  const tk = s.temperature_K === null || s.temperature_K === undefined
    ? '—' : fmt(s.temperature_K, 2) + ' K';
  $('summary').innerHTML =
    `<div class="stat"><div class="k">实验温度</div><div class="v">${t}</div><div class="hint">${tk}</div></div>
     <div class="stat"><div class="k">莫尔盐比磁化率 χ<sub>标</sub></div><div class="v">${sci(s.chi_std, 3)}</div><div class="hint">m³·kg⁻¹</div></div>
     <div class="stat"><div class="k">样品数</div><div class="v">${samples}</div><div class="hint">含标样外的待测样品</div></div>`;
}

function renderTable(s) {
  const rows = Object.entries(s.samples || {});
  if (!rows.length) {
    $('dataTable').innerHTML = '<tr><td class="muted">还没有数据</td></tr>';
    return;
  }
  const head = `<thead><tr>
    <th>样品</th><th>m<sub>0</sub> / g</th><th>m<sub>H</sub> / g</th><th>Δm / g</th>
    <th>χ /(m³·kg⁻¹)</th><th>χ<sub>m</sub> /(m³·mol⁻¹)</th>
    <th>μ / μ<sub>B</sub></th><th>n</th></tr></thead>`;
  const body = rows.map(([name, v]) => {
    const m0 = v.m_zero === undefined ? v.m_sample : v.m_zero;
    const mu = v.mu === null || v.mu === undefined ? '—' : fmt(v.mu, 3);
    let n = v.n === null || v.n === undefined ? '—' : fmt(v.n, 2);
    if ((v.n === null || v.n === undefined) && v.chi_m !== null && v.chi_m < 0) {
      n = '0（反磁性）';
    }
    return `<tr>
      <td>${esc(name)}</td>
      <td>${fmt(m0, 4)}</td>
      <td>${fmt(v.m_field, 4)}</td>
      <td>${fmt(v.delta_m, 4)}</td>
      <td>${sci(v.chi_mass, 3)}</td>
      <td>${sci(v.chi_m, 3)}</td>
      <td>${mu}</td>
      <td>${n}</td>
    </tr>`;
  }).join('');
  $('dataTable').innerHTML = head + '<tbody>' + body + '</tbody>';
}

/* ---------------------------------------------------------------- 原始数据（讲义表1）
 * 11 组 × 6 个电流：每组 6 个 m 与 6 个 B₀ 都可在页面直接输入。
 * 输入后只走 /api/calc（纯算不落盘），要存盘仍点「保存数据」。
 */
const COND_LABELS = ['0 A', '3.00 A', '4.00 A', '4.00 A↓', '3.00 A↓', '0 A↓'];
/* 讲义默认 11 组的组别（与内核 ROW_SPECS / default_rows 一致）：
 * 匹配这几组的行按静态标签显示；用户「+ 添加一行」追加的行不在这套
 * 组别里，组别/高度/平行三格可编辑。 */
const STD_SPECS = [['空管', null, 1],
                   ['莫尔盐', 5, 1], ['莫尔盐', 6, 1],
                   ['硫酸铜', 5, 1], ['硫酸铜', 6, 1],
                   ['亚铁氰化钾', 5, 1], ['亚铁氰化钾', 6, 1],
                   ['未知样', 5, 1], ['未知样', 5, 2],
                   ['未知样', 6, 1], ['未知样', 6, 2]];
let rawTimer = null;

function _cell(v) { return (v === null || v === undefined) ? '' : String(v); }

/** 这一行是不是讲义默认的 11 组之一（高度按数值比较：5.0 === 5）。 */
function isStdRow(r) {
  const h = (r.height_cm === null || r.height_cm === undefined)
    ? null : Number(r.height_cm);
  const run = Number(r.run || 1);
  return STD_SPECS.some((s) => s[0] === r.name
    && (s[1] === null ? h === null : s[1] === h) && s[2] === run);
}

/**
 * 「+ 添加一行」：往表尾追加一个空行（组别/高度/平行可编辑）。
 * 只改 state.data 再整表重建：连点两次就真的多两行。
 * 本模块没有「先收表再重绘」的 readData——state.data 就是表本身，
 * 空行不会被过滤掉（服务端 magnetic.normalize 同样不丢空行）。
 */
function addRawRow() {
  if (!state.data || typeof state.data !== 'object') {
    state.data = { temperature_C: null, rows: [] };
  }
  if (!Array.isArray(state.data.rows)) state.data.rows = [];
  state.data.rows.push({ name: '', height_cm: null, run: 1,
                         m: [null, null, null, null, null, null],
                         B: [null, null, null, null, null, null] });
  renderRaw(state.data);
  queueRecalc();
  setStatus('已添加一行 · ' + new Date().toLocaleTimeString());
}

function renderRaw(data) {
  const t = $('rawTable');
  if (!t) return;
  const rows = (data && data.rows) || [];
  const tmp = $('dataTemp');
  if (tmp) {
    tmp.value = (data && data.temperature_C !== null
                 && data.temperature_C !== undefined) ? data.temperature_C : '';
  }
  if (!rows.length) {
    t.innerHTML = '<tr><td class="muted">没有数据：点「载入示例数据」、点「+ 添加一行」，'
                + '或直接在表格里输入</td></tr>';
    return;
  }
  let head = '<thead><tr><th rowspan="2">组别</th><th colspan="6">m / g</th>'
           + '<th colspan="6">B₀ / mT</th></tr><tr>';
  head += COND_LABELS.map(x => '<th>' + x + '</th>').join('');
  head += COND_LABELS.map(x => '<th>' + x + '</th>').join('');
  head += '</tr></thead>';
  const body = rows.map((r, ri) => {
    let tds;
    if (isStdRow(r)) {
      let label = esc(r.name || '');
      if (r.height_cm !== null && r.height_cm !== undefined) {
        label += ' ' + r.height_cm + ' cm';
      }
      if (r.name === '未知样') label += '（' + (r.run || 1) + '）';
      tds = '<td>' + label + '</td>';
    } else {
      // 用户追加的行：组别 / 高度 / 平行 都可编辑
      tds = '<td><input class="raw-name" data-r="' + ri
          + '" size="7" placeholder="样品名" value="' + esc(r.name || '') + '">'
          + '<input class="raw-num" data-r="' + ri + '" data-f="height_cm" size="3" '
          + 'placeholder="高cm" value="' + esc(_cell(r.height_cm)) + '">'
          + '<input class="raw-num" data-r="' + ri + '" data-f="run" size="2" '
          + 'placeholder="平行" value="' + esc(_cell(r.run || 1)) + '"></td>';
    }
    for (let i = 0; i < 6; i++) {
      tds += '<td><input class="raw-input" data-r="' + ri + '" data-k="m" data-i="'
           + i + '" value="' + esc(_cell((r.m || [])[i])) + '"></td>';
    }
    for (let i = 0; i < 6; i++) {
      tds += '<td><input class="raw-input" data-r="' + ri + '" data-k="B" data-i="'
           + i + '" value="' + esc(_cell((r.B || [])[i])) + '"></td>';
    }
    return '<tr>' + tds + '</tr>';
  }).join('');
  t.innerHTML = head + '<tbody>' + body + '</tbody>';
  t.querySelectorAll('input.raw-input').forEach(
    inp => inp.addEventListener('input', onRawInput));
  t.querySelectorAll('input.raw-name, input.raw-num').forEach(
    inp => inp.addEventListener('input', onRawCondInput));
}

function queueRecalc() {
  clearTimeout(rawTimer);
  rawTimer = setTimeout(async () => {
    try {
      const s = await api('/api/calc', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ data: state.data, config: readConfig() }),
      });
      renderState(s, false);
      setStatus('已更新 · ' + new Date().toLocaleTimeString());
    } catch (e) {
      toast('计算失败：' + e.message, 6000);
    }
  }, 500);
}

function onRawInput(e) {
  const inp = e.target;
  const ri = Number(inp.dataset.r);
  const key = inp.dataset.k;
  const ci = Number(inp.dataset.i);
  if (!state.data) state.data = { temperature_C: null, rows: [] };
  if (!Array.isArray(state.data.rows)) state.data.rows = [];
  const row = state.data.rows[ri];
  if (!row) return;
  if (!Array.isArray(row[key])) row[key] = [null, null, null, null, null, null];
  const val = inp.value.trim();
  row[key][ci] = val === '' ? null : val;
  queueRecalc();
}

function onRawCondInput(e) {
  const inp = e.target;
  const ri = Number(inp.dataset.r);
  const field = inp.dataset.f;   // undefined = 组别名
  if (!state.data || !Array.isArray(state.data.rows)) return;
  const row = state.data.rows[ri];
  if (!row) return;
  const val = inp.value.trim();
  if (field === 'height_cm' || field === 'run') {
    row[field] = val === '' ? null : val;   // 数字换算交给服务端，字符串原样存
  } else {
    row.name = val;
  }
  queueRecalc();
}

function onTempInput() {
  if (!state.data) state.data = { temperature_C: null, rows: [] };
  const v = ($('dataTemp').value || '').trim();
  state.data.temperature_C = v === '' ? null : Number(v);
  queueRecalc();
}

const CHART_HINT = {
  chi_m: '各样品摩尔磁化率横向散点；灰色点表示 χ_m < 0（反磁）',
  mu: '反磁性样品没有永久磁矩，以空心点记作 0',
  n: '由 μ 反推的未成对电子数；反磁性样品以空心点记作 0',
};
function drawChart() {
  const kind = $('chartKind').value;
  $('chartHint').textContent = CHART_HINT[kind] || '';
  $('chart').src = '/api/preview?kind=' + encodeURIComponent(kind) + '&t=' + Date.now();
}

function renderState(s, fill = true) {
  state.config = s.config || state.config || {};
  state.defaults = s.defaults || state.defaults;
  state.data = s.data;
  state.result = s;
  if (fill) fillConfig(state.config);
  if (fill) renderRaw(state.data);
  $('dataFile').textContent = s.data_file || '—';
  renderSummary(s);
  renderTable(s);
  $('formatted').textContent = s.formatted || '—';
  drawChart();
  loadFiles(s.data_dir || state.config.data_dir || '');
}

/* ---------------------------------------------------------------- 数据文件夹
 * 磁化率没有交互取点，数据就是一份 磁化率数据.json：载入 / 导出两种操作。
 * 以前只能从浏览器上传 json；文件在学期目录里时，从文件夹里直接选更顺手。
 */
let PICKER = null;
let FILES_DIR = null;

async function loadFiles(dir) {
  const box = $('filePicker');
  if (!box) return;
  if (!dir) {
    box.innerHTML = '<div class="pcal-files-empty">还没有设置数据文件夹。</div>';
    $('filesMeta').textContent = '—';
    return;
  }
  if (!window.PcalFiles) {
    box.innerHTML = '<div class="pcal-files-empty">文件选择组件没加载（/static/files.js）。</div>';
    return;
  }
  try {
    if (!PICKER) {
      PICKER = PcalFiles.mount(box, {
        placeholder: '搜索文件名，如 磁化率',
        exts: ['.json', '.xlsx', '.xlsm', '.csv'],
        onPick: (rel) => loadFromDir(rel),
        onPickFile: (abs) => {
          toast('本工具只读取数据文件夹里的 磁化率数据.json，选中的是文件夹外的文件：' + abs, 7000);
        },
      });
    }
    if (FILES_DIR === dir && PICKER.files.length) return;
    const j = await PICKER.load(dir);
    FILES_DIR = dir;
    $('filesMeta').textContent = (j && j.ok)
      ? '共 ' + j.total + ' 个文件' + (j.target_exists ? '，数据文件已在' : '，数据文件还没有生成')
      : ((j && j.error) || '读取失败');
    if (j && j.target_rel) PICKER.setValue(j.target_rel);
  } catch (e) {
    box.innerHTML = '<div class="pcal-files-empty">读取文件列表失败：' + esc(e.message) + '</div>';
  }
}

/** 从数据文件夹里载入文件：
 *   磁化率数据.json → 直接读数据文件（/api/state 走磁盘上的那一份）；
 *   *-数据.xlsx / .csv → 按字节取回后整表回读（/api/fileb64 → /api/import_table）。
 * 两条通道语义不同：前者是「本模块的数据本体」，后者是导出表的再导入。 */
async function loadFromDir(rel) {
  const low = String(rel || '').toLowerCase();
  if (low.endsWith('.xlsx') || low.endsWith('.xlsm') || low.endsWith('.csv')) {
    busy(true, '正在回读数据表…');
    try {
      const r = await api('/api/fileb64?dir='
        + encodeURIComponent(($('dataDir') && $('dataDir').value.trim())
                             || FILES_DIR || '')
        + '&rel=' + encodeURIComponent(rel));
      if (!r.ok) throw new Error(r.error || '读取失败');
      return await importTable(b64ToFile(r.b64, r.name || rel.split('/').pop()));
    } catch (e) {
      toast('回读失败：' + e.message, 6000);
    } finally {
      busy(false);
    }
    return;
  }
  if (rel.split('/').pop() !== '磁化率数据.json') {
    toast('这份不是本工具的数据文件（当前固定读 磁化率数据.json）：' + rel, 6000);
    return;
  }
  busy(true, '正在载入…');
  try {
    const s = await api('/api/state');
    renderState(s, false);
    renderRaw(state.data);
    if (window.PcalDraft) PcalDraft.save();
    setStatus('已从 ' + rel + ' 载入');
    toast('已载入 ' + rel + '（这是磁盘上当前的数据文件）');
  } catch (e) {
    toast('载入失败：' + e.message, 6000);
  } finally { busy(false); }
}

async function pickDataDir() {
  const cur = ($('dataDir') && $('dataDir').value.trim()) || '';
  busy(true, '请在弹出的窗口里选择数据文件夹…');
  try {
    const path = window.PcalFiles ? await PcalFiles.pickFolder(cur)
                                  : (await api('/api/pickdir?initial=' +
                                      encodeURIComponent(cur))).path;
    busy(false);
    if (!path) { toast('已取消'); return; }
    $('dataDir').value = path;
    FILES_DIR = null;
    PICKER = null;
    toast('已选择：' + path, 4000);
    await saveDefault();          // 目录要记住，否则刷新后又回到默认目录
    await recalc();
  } catch (e) {
    busy(false);
    toast('打开选择窗口失败：' + e.message, 6000);
  }
}

async function postData(data) {
  const s = await api('/api/data', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ data }),
  });
  renderState(s, false);
  renderRaw(state.data);
  setStatus('数据已更新 · ' + new Date().toLocaleTimeString());
  return s;
}

async function boot() {
  setStatus('正在初始化…');
  try {
    const s = await api('/api/state');
    renderState(s);
    const q = new URLSearchParams(location.search);
    if (q.get('home')) {
      $('btnHome').href = q.get('home');
      $('btnHome').style.display = '';
    }
    setStatus((s.warnings && s.warnings.length)
      ? '待输入：' + s.warnings[0] : '就绪');
    if (window.PcalDraft) {
      await PcalDraft.init({
        key: 'pcal-draft-magnetic-v1',
        read: () => ({ config: readConfig(), data: state.data }),
        apply: async (d) => {
          fillConfig(d.config || {});
          if (d.data) await postData(d.data);
          else await recalc();
        },
      });
    }
  } catch (e) {
    setStatus('初始化失败：' + e.message);
    toast('初始化失败：' + e.message, 6000);
  }
}

async function recalc() {
  try {
    const s = await api('/api/state');
    renderState(s, false);
    renderRaw(state.data);
    setStatus('已重新计算 · ' + new Date().toLocaleTimeString());
    toast('计算完成');
  } catch (e) {
    setStatus('计算失败：' + e.message);
    toast('计算失败：' + e.message, 6000);
  }
}

async function loadSample() {
  busy(true, '正在载入示例数据…');
  try {
    const s = await api('/api/sample', { method: 'POST' });
    renderState(s, false);
    renderRaw(state.data);
    // 示例只是「看看」，不能进草稿：否则下次打开会被草稿恢复并写进数据文件，
    // 变成删不掉的示例数据（用户 2026-12-06 反馈）。
    if (window.PcalDraft) {
      PcalDraft.flush();
      PcalDraft.clear();
    }
    setStatus('已载入示例数据');
    toast('已载入示例数据（未保存；点「清空数据」可恢复空表）');
  } catch (e) {
    toast('载入失败：' + e.message, 6000);
  } finally {
    busy(false);
  }
}

async function clearData() {
  if (!confirm('清空全部称量读数与实验温度？\n会写入一份空数据，并清除本地草稿。')) {
    return;
  }
  busy(true, '正在清空…');
  try {
    const s = await api('/api/clear', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: readConfig() }),
    });
    renderState(s, false);
    renderRaw(state.data);
    // 先 flush 把待存定时器取消，再清草稿，避免清空后又被写回一份草稿
    if (window.PcalDraft) {
      PcalDraft.flush();
      PcalDraft.clear();
    }
    setStatus('数据已清空 · ' + new Date().toLocaleTimeString());
    toast('已清空：11 组读数与实验温度');
  } catch (e) {
    toast('清空失败：' + e.message, 6000);
  } finally {
    busy(false);
  }
}

async function saveData() {
  try {
    await postData(state.data);
    if (window.PcalDraft) PcalDraft.save();
    toast('数据已保存到 data/磁化率数据.json');
  } catch (e) {
    toast('保存失败：' + e.message, 6000);
  }
}

async function importData(file) {
  if (!file) return;
  busy(true, '正在导入数据…');
  try {
    const text = await file.text();
    const data = JSON.parse(text);
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      throw new Error('JSON 顶层必须是一个对象');
    }
    await postData(data);
    if (window.PcalDraft) PcalDraft.save();
    toast('已导入：' + file.name);
  } catch (e) {
    toast('导入失败：' + e.message, 7000);
  } finally {
    busy(false);
    $('fileInput').value = '';
  }
}

/* ---------------------------------------------------------------- 数据表导出 / 回读
 * exportTable：把当前读数 + 条件写成 xlsx/csv（后端只读，不回写数据文件）。
 * importTable ：把本工具导出的 .xlsx / .csv 整表读回来（原始称量 + 实验条件
 *   + 封面字段一起）。与「导入 JSON」是两条独立通道：那个恢复的是数据本体，
 *   这个恢复的是「一次导出的快照」，表里没有的项沿用当前界面值。
 * 后端 /api/import_table 只解析不落盘，保存仍由「保存数据」负责。
 */
function toB64(buf) {
  const bytes = new Uint8Array(buf);
  let binary = '';
  const CHUNK = 0x8000;              // 逐字节拼接在几 MB 文件上会很慢
  for (let i = 0; i < bytes.length; i += CHUNK) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + CHUNK));
  }
  return btoa(binary);
}

function b64ToFile(b64, name) {
  const bin = atob(b64 || '');
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new File([bytes], name || 'data.xlsx');
}

async function exportTable(fmt) {
  busy(true, '导出数据表…');
  setStatus('导出中…');
  try {
    const r = await api('/api/export_data', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fmt, config: readConfig(), data: state.data }),
    });
    busy(false);
    setStatus('已导出数据表');
    toast('已导出：' + r.path + (r.note ? '（' + r.note + '）' : ''), 7000);
  } catch (e) {
    busy(false);
    setStatus('导出失败：' + e.message);
    toast('导出失败：' + e.message, 6000);
  }
}

/* 用刚回读的数据纯算一次（POST /api/calc 不落盘；/api/data 才会写数据文件） */
async function calcNow() {
  const s = await api('/api/calc', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ config: readConfig(), data: state.data }),
  });
  renderState(s, true);
  if (window.PcalDraft) PcalDraft.save();
  return s;
}

async function importTable(file = null) {
  const f = file || ($('tableInput').files && $('tableInput').files[0]);
  if (!f) { toast('先选择一个数据表（.xlsx / .csv）'); return; }
  busy(true, '正在回读数据表…');
  setStatus('回读数据表…');
  try {
    const buf = await f.arrayBuffer();
    const r = await api('/api/import_table', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        b64: toB64(buf), name: f.name,
        config: readConfig(), data: state.data,
      }),
    });
    // 顺序要紧：先落 state.data 再重算渲染，否则用的是旧读数
    state.data = r.data;
    fillConfig(r.config || readConfig());
    await calcNow();
    const info = r.info || {};
    const cnt = (info.counts) || {};
    const bits = [];
    if (cnt.readings) bits.push('称量 ' + cnt.readings + ' 项');
    if (cnt.samples) bits.push('其中样品 ' + cnt.samples + ' 个');
    if (info.temperature_C !== null && info.temperature_C !== undefined) {
      bits.push('T = ' + info.temperature_C + ' ℃');
    }
    setStatus('已回读数据表');
    toast('已回读 ' + f.name + '：' + (bits.join('、') || '无数据'), 5000);
    const warns = r.warnings || [];
    if (warns.length) {
      $('tableHint').textContent = warns.join('；');
      $('tableHint').style.color = 'var(--err)';
    } else {
      $('tableHint').textContent = '数据表已完整回读（原始称量、实验温度与封面'
        + '条件全部恢复），换算值由内核重算，可以直接继续改。';
      $('tableHint').style.color = '';
    }
  } catch (e) {
    setStatus('回读失败：' + e.message);
    toast('回读失败：' + e.message, 6000);
    $('tableHint').textContent = '回读失败：' + e.message;
    $('tableHint').style.color = 'var(--err)';
  } finally {
    busy(false);
    if ($('tableInput')) $('tableInput').value = '';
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
  try {
    const s = await api('/api/config', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(readConfig()),
    });
    state.config = s.config || readConfig();
    if (window.PcalDraft) PcalDraft.save();
    toast('已存为默认，下次打开自动填回');
  } catch (e) {
    toast('保存失败：' + e.message, 6000);
  }
}

async function exportReport() {
  busy(true, '正在排版 Word 文档…');
  try {
    const r = await api('/api/export', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: readConfig(), data: state.data }),
    });
    busy(false);
    if (window.PcalDraft) PcalDraft.clear();
    persistConfigOnExport(readConfig());
    // 空壳数据不再拦截导出，但回包带 warnings：警示色 toast + 写进状态栏，
    // 让用户知道这次导出的将是示例/空报告。
    const warns = r.warnings || [];
    const logs = (r.logs || []).slice(-3).join('；');
    setStatus('报告已生成：' + r.path);
    if (warns.length) {
      toast('⚠ ' + warns.join(' '), 9000, true);
    } else {
      toast('已生成：' + r.path, 7000);
    }
    alert('报告已生成：\n' + r.path
      + (warns.length ? '\n\n⚠ ' + warns.join('\n⚠ ') : '')
      + (logs ? '\n\n' + logs : ''));
  } catch (e) {
    busy(false);
    toast('生成失败：' + e.message, 7000);
  }
}

function bindUI() {
  $('btnSample').addEventListener('click', loadSample);
  $('btnClear').addEventListener('click', clearData);
  if ($('btnAddRow')) $('btnAddRow').addEventListener('click', addRawRow);
  $('btnSaveData').addEventListener('click', saveData);
  $('fileInput').addEventListener('change', (e) => importData(e.target.files[0]));
  $('btnBrowse').addEventListener('click', pickDataDir);
  $('btnSaveDefault').addEventListener('click', saveDefault);
  $('btnRecalc').addEventListener('click', recalc);
  $('btnExport').addEventListener('click', exportReport);
  $('btnXlsx').addEventListener('click', () => exportTable('xlsx'));
  $('btnCsv').addEventListener('click', () => exportTable('csv'));
  $('btnImportTable').addEventListener('click', () => $('tableInput').click());
  $('tableInput').addEventListener('change', () => importTable());
  $('chartKind').addEventListener('change', drawChart);
  if ($('dataTemp')) $('dataTemp').addEventListener('input', onTempInput);
}

window.addEventListener('DOMContentLoaded', () => {
  bindUI();
  boot();
});
