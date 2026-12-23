/* 稀溶液法偶极矩实验报告生成器 —— 前端逻辑（无第三方依赖） */
'use strict';

const $ = (id) => document.getElementById(id);
const COVER_FIELDS = ['student_name', 'student_id', 'group', 'group_no',
  'date', 'room_temp', 'pressure'];
const COND_FIELDS = ['M_cyclohexane', 'M_butanol', 'lit_mu', 'sigma_n', 'sigma_rho2',
  'sigma_c_check', 'sigma_T_check', 'rho_temp_C', 'pykno_temp_C'];
/* 下拉框类的字符串配置：mass_mode 决定溶液第二项称量是什么，
   report_version 决定出完整版还是简写版报告（绪论课第 39 页）。 */
const CHOICE_FIELDS = ['mass_mode', 'report_version'];
const CHOICE_DEFAULT = { mass_mode: 'total', report_version: 'full' };

let STATE = null;
let DATA = null;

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

/* ------------------------------------------------------- 空数据（待输入）
 * 服务器默认**不再**自动载入示例读数：首屏按示例数据的行列规模铺**空行**
 * （溶液 5 行、C′空/平行读数各 2 格），一格数值都没有（null → 输入框留空、
 * 数值显示「—」）。空表是正常状态，不是异常：判据与后端 pcal/dipole.py 的
 * is_empty_data 一致——任何一格能解析成数字的读数都没有，才算待输入；
 * 状态栏直接把「待输入」写出来。仅在**连一行都没有**（旧数据文件）时，
 * 表格才补一行不带 data-row 的占位提示，readData() 不会把它当成一组提交。
 */
const _num = (v) => (v === null || v === undefined || v === '' || isNaN(v)
  ? null : Number(v));
const _anyNum = (vals) => (Array.isArray(vals) ? vals : [vals])
  .some((v) => _num(v) !== null);
/* 密度自 v1.9.x 起与电容一样是平行读数数组；课程原始表 / 旧草稿里
 * ρ 是单个值，进来一律包成列表，格子按 [ρ₁, ρ₂] 渲染，绝不把值丢掉。 */
const _rhoList = (v) => (Array.isArray(v) ? v
  : (v === null || v === undefined || v === '' ? [null, null] : [v]));

function dataIsEmpty(d) {
  if (!d) return true;
  if (_num(d.T) !== null || _anyNum(d.c_empty)) return false;   // d.c_empty 兼容旧数据
  const cy = d.cyclo || {};
  if (_anyNum(cy.c_empty) || _anyNum(cy.c_sample) || _anyNum(cy.rho)) return false;
  for (const s of (d.solutions || [])) {
    const r = s || {};
    if (_num(r.m_butanol) !== null || _num(r.m_solvent) !== null
      || _anyNum(r.rho) || _anyNum(r.c_empty)
      || _anyNum(r.c_sample)) return false;
  }
  const bu = d.butanol || {};
  if (_anyNum(bu.rho_de45) || _num(bu.n) !== null) return false;
  const py = d.pycno || {};
  if (_num(py.m0) !== null || _num(py.mB) !== null || _anyNum(py.mw)) return false;
  return true;
}

const EMPTY_HINT = '还没有数据（待输入）：点「载入示例数据」，或导入课程原始表'
  + '／手工填写／回读数据表。';
const EMPTY_STATUS = '待输入：数据表为空，请点「载入示例数据」，或导入课程原始表、'
  + '手工填写、回读数据表';

/** 状态栏文案：空表时始终写「待输入」，别让人以为页面默认就带着数据。 */
function statusFor(s, fallback) {
  return dataIsEmpty((s || {}).data) ? EMPTY_STATUS
                                    : (fallback || '就绪');
}

/* ---------------------------------------------------------------- 表单 */
function fillConfig(c) {
  COVER_FIELDS.concat(COND_FIELDS).forEach((k) => {
    const el = $(k);
    if (!el) return;
    el.value = (c[k] === null || c[k] === undefined) ? '' : c[k];
  });
  CHOICE_FIELDS.forEach((k) => {
    const el = $(k);
    if (!el) return;
    // 服务进程还是旧代码时，回传的 config 里根本没有这个键；
    // 这时别把用户刚选的值重置回去（表现为下拉框「闪一下又跳回默认」），
    // 保留当前选择即可。
    const v = c[k];
    if (v === null || v === undefined || v === '') return;
    el.value = v;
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
  CHOICE_FIELDS.forEach((k) => {
    const el = $(k);
    if (el) cfg[k] = el.value || CHOICE_DEFAULT[k];
  });
  // 数据目录：后端据此找数据处理表、决定数据文件存哪儿（PERSIST_KEYS 里有它）
  const dir = $('dataDir');
  if (dir) cfg.data_dir = dir.value.trim();
  return cfg;
}

function fillData(d) {
  DATA = d || {};
  const g = (v) => (v == null ? '' : v);
  $('T').value = g(DATA.T);
  const legacyCe = DATA.c_empty || [];       // 旧数据顶层 C′空：分发到各行
  const cy = DATA.cyclo || {};
  const cyCe = cy.c_empty || legacyCe;
  $('c_cyc_empty_0').value = g(cyCe[0]);
  $('c_cyc_empty_1').value = g(cyCe[1]);
  const cyRho = _rhoList(cy.rho);
  $('rho_cyc_0').value = g(cyRho[0]);
  $('rho_cyc_1').value = g(cyRho[1]);
  const cc = cy.c_sample || [];
  $('c_cyc_0').value = g(cc[0]);
  $('c_cyc_1').value = g(cc[1]);
  const bu = DATA.butanol || {};
  const buRho = _rhoList(bu.rho_de45);
  $('rho_but_0').value = g(buRho[0]);
  $('rho_but_1').value = g(buRho[1]);
  $('n_but').value = g(bu.n);
  const py = DATA.pycno || {};
  $('m0').value = g(py.m0);
  const mw = py.mw || [];
  $('mw_0').value = g(mw[0]);
  $('mw_1').value = g(mw[1]);
  $('mB').value = g(py.mB);
  renderSolutions();
}

function readData() {
  const solutions = [];
  document.querySelectorAll('#solTable tbody tr[data-row]').forEach((tr) => {
    const get = (f) => {
      const el = tr.querySelector('input[data-f="' + f + '"]');
      return el && el.value !== '' ? Number(el.value) : null;
    };
    // **空白行也原样收集**（旧版把整行皆空的行滤掉，「+ 添加一行」刚点的
    // 空行在下次读取时被吞掉，看起来就像加不了第二行）。三个读数数组
    // **按位收**：没填的留 null，前端/后端都据此知道这一格是「待填」。
    // C′空 与 C′样 成对（每次测完 C′样 吹干电容池测 C′空），ρ 同口径；
    // 每行依次是：质量 0/1、C′空 2/3、C′样 4/5、ρ 6/7。
    solutions.push({ m_butanol: get(0), m_solvent: get(1),
                     c_empty: [get(2), get(3)],
                     c_sample: [get(4), get(5)],
                     rho: [get(6), get(7)] });
  });
  const gnum = (id) => {
    const el = $(id);
    return !el || el.value === '' ? null : Number(el.value);
  };
  const d = {
    T: gnum('T'),
    cyclo: { c_empty: [gnum('c_cyc_empty_0'), gnum('c_cyc_empty_1')],
             rho: [gnum('rho_cyc_0'), gnum('rho_cyc_1')],
             c_sample: [gnum('c_cyc_0'), gnum('c_cyc_1')] },
    butanol: { rho_de45: [gnum('rho_but_0'), gnum('rho_but_1')],
               n: gnum('n_but') },
    pycno: { m0: gnum('m0'), mw: [gnum('mw_0'), gnum('mw_1')],
             mB: gnum('mB') },
    solutions,
  };
  return d;
}

/* ---------------------------------------------------------------- 表格渲染 */
/* 同一量填 n 个平行读数：data-f 从 f 起逐格 +1（readData 按位收格子），
 * 没填的留 null（不预先平均）。 */
function nCells(vals, f, n) {
  const list = vals || [];
  let html = '';
  for (let j = 0; j < n; j += 1) {
    html += '<td><input type="number" step="any" data-f="' + (f + j) +
      '" value="' + (list[j] == null ? '' : esc(list[j])) + '"></td>';
  }
  return html;
}

/* 第二项称量是什么，由「处理与文献值」里的 mass_mode 决定：
   'total' 溶液总质量（环己烷质量 = 总重 − 正丁醇，默认）；
   'cyclohexane' 直接称的环己烷质量。 */
function solventColLabel() {
  const el = $('mass_mode');
  return (el && el.value === 'cyclohexane') ? '环己烷质量 /g' : '溶液总质量 /g';
}

function renderSolutions() {
  const tbl = $('solTable');
  const rows = (DATA && DATA.solutions) || [];
  const legacyCe = (DATA && DATA.c_empty) || [];
  let html = '<thead><tr><th>#</th><th>正丁醇质量 /g</th>' +
    '<th>' + solventColLabel() + '</th>' +
    '<th>C′空₁</th><th>C′空₂</th>' +
    '<th>C′样₁</th><th>C′样₂</th>' +
    '<th>ρ₁ /(g·cm⁻³)</th><th>ρ₂ /(g·cm⁻³)</th><th></th></tr></thead><tbody>';
  if (!rows.length) {
    // 空表 = 首屏正常状态。占位行**不带 data-row**，readData() 只收
    // tr[data-row]，所以它不会被当成一组溶液提交上去。
    html += '<tr><td class="hint" colspan="10">' + esc(EMPTY_HINT) + '</td></tr>';
  }
  rows.forEach((r, i) => {
    const ce = r.c_empty || legacyCe;
    const cs = r.c_sample || [];
    html += '<tr data-row="' + i + '"><td>' + (i + 1) + '</td>' +
      '<td><input type="number" step="any" data-f="0" value="' +
      (r.m_butanol == null ? '' : esc(r.m_butanol)) + '"></td>' +
      '<td><input type="number" step="any" data-f="1" value="' +
      (r.m_solvent == null ? '' : esc(r.m_solvent)) + '"></td>' +
      '<td><input type="number" step="any" data-f="2" value="' +
      (ce[0] == null ? '' : esc(ce[0])) + '"></td>' +
      '<td><input type="number" step="any" data-f="3" value="' +
      (ce[1] == null ? '' : esc(ce[1])) + '"></td>' +
      '<td><input type="number" step="any" data-f="4" value="' +
      (cs[0] == null ? '' : esc(cs[0])) + '"></td>' +
      '<td><input type="number" step="any" data-f="5" value="' +
      (cs[1] == null ? '' : esc(cs[1])) + '"></td>' +
      nCells(_rhoList(r.rho), 6, 2) +
      '<td><button class="btn mini" data-del="' + i + '">删</button></td></tr>';
  });
  tbl.innerHTML = html + '</tbody>';
}

/* ---------------------------------------------------------------- 结果 */
function renderResults(s) {
  const r = s.result || {};
  const empty = dataIsEmpty(s.data);
  const rows = [];
  if (r.eps_fit && !empty) {
    rows.push(['ε–x 拟合', pm(r.a, r.s_a, 4), pm(r.eps1, r.s_eps1, 4),
               num(r.eps_fit.r2, 4)]);
    rows.push(['ρ–x 拟合', pm(r.b, r.s_b, 5), pm(r.rho1, r.s_rho1, 5),
               num(r.rho_fit.r2, 4)]);
  }
  const body = rows.length
    ? rows.map((x) => '<tr><td>' + x.join('</td><td>') + '</td></tr>').join('')
    : '<tr><td class="hint" colspan="4">' + esc(EMPTY_HINT) + '</td></tr>';
  $('resultTable').innerHTML =
    '<thead><tr><th>拟合</th><th>斜率</th><th>截距</th><th>R²</th></tr></thead>' +
    '<tbody>' + body + '</tbody>';
  let note = '';
  if (empty) {
    // 空数据时内核把算不出的量给成 NaN（JSON 里是 null），下面这些判空
    // 都会跳过；这里直接把「待输入」写在提示里，免得界面看着像坏了。
    note = EMPTY_HINT;
  }
  if (r.P_inf != null) {
    note += 'P̄₂^∞ = ' + pm(r.P_inf, r.s_P, 2) + ' cm³·mol⁻¹；' +
      'R = ' + pm(r.R_molar, r.s_R, 2) + ' cm³·mol⁻¹。';
  }
  if (r.mu != null) {
    note += ' μ = ' + pm(r.mu, r.s_mu, 3) + ' D（文献 ' + num(r.lit_mu, 2) +
      ' D），比重瓶对比相对偏差 ' + num(r.E_r_pyc, 4) + '%。';
    if (r.c_check) {
      note += ' 若每个电容读数有 ' + num(r.c_check.sigma_c, 2) +
        ' pF 误差，σ_μ 会变成 ' + num(r.c_check.s_mu, 4) + ' D。';
    }
  }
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

function renderState(s) {
  STATE = s;
  fillConfig(s.config);
  fillData(s.data);
  $('dataFile').textContent = s.data_file || '';
  const dir = $('dataDir');
  if (dir) dir.value = (s.config && s.config.data_dir) || '';
  // 默认是空表（服务器不再自动载入示例），状态栏直接把「待输入」写出来。
  setStatus(statusFor(s, '数据文件：' + (s.data_file || '—')));
  renderResults(s);
  renderWarnings(s);
  drawChart();
  loadFiles((s.config && s.config.data_dir) || '');
}

/* ---------------------------------------------------------------- 数据文件夹
 * 课程给的是「数据处理2.xlsx」（偶极矩表格布局）。以前只能靠浏览器上传；
 * 文件在学期目录里攒了几百个时，从文件夹里直接选要顺手得多——
 * 解析走得还是 _parse_bytes 那一份，跟上传完全同一套逻辑。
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
        placeholder: '搜索文件名，如 数据处理 / 偶极矩',
        exts: ['.xlsx', '.xlsm', '.xls', '.csv', '.txt', '.tsv'],
        // 点一行：按课程处理表布局解析并填表
        onPick: (rel) => importFromDir(rel),
        onPickFile: (abs) => importFromPath(abs),
      });
    }
    if (FILES_DIR === dir && PICKER.files.length) return;   // 目录没变，别重复拉
    // PICKER.load 内部就是 GET /api/files（见 _core/web_files.js），
    // 拉回 {dir, files, total}；文件总数显示在标题栏。
    const j = await PICKER.load(dir);
    FILES_DIR = dir;
    $('filesMeta').textContent = (j && j.ok)
      ? '共 ' + j.total + ' 个文件'
      : ((j && j.error) || '读取失败');
  } catch (e) {
    box.innerHTML = '<div class="pcal-files-empty">读取文件列表失败：' + esc(e.message) + '</div>';
  }
}

/** 把服务端解析出来的 rows 合并进当前数据（与浏览器上传同一套字段）。 */
function applyImportedRows(rows, source) {
  DATA = DATA || {};
  const oldSols = DATA.solutions || [];
  const legacyCe = DATA.c_empty || [];
  if (rows.solutions && rows.solutions.length) {
    DATA.solutions = rows.solutions.map((x, i) => ({
      m_butanol: x.m_butanol !== undefined ? x.m_butanol : x.m1,
      m_solvent: x.m_solvent !== undefined ? x.m_solvent : x.m2,
      c_empty: (oldSols[i] && oldSols[i].c_empty) || legacyCe,
      rho: x.rho, c_sample: x.c_sample || [],
    }));
  }
  if (rows.cyclo) {
    DATA.cyclo = Object.assign(DATA.cyclo || {}, rows.cyclo);
    if (rows.cyclo.rho != null) DATA.cyclo.rho = rows.cyclo.rho;
  }
  if (rows.butanol) {
    DATA.butanol = Object.assign(DATA.butanol || {}, rows.butanol);
  }
  fillData(DATA);
  toast('已从 ' + source + ' 导入（温度、C′空、比重瓶数据保持原值）', 5000);
}

async function importFromDir(rel) {
  // 本工具导出的数据表（<学号-姓名>-偶极矩-数据.xlsx/.csv）走「整表回读」通道；
  // 其余文件仍是课程「数据处理表」布局，走 /api/import/read，两条通道互不影响。
  if (/-数据\.(xlsx|xlsm|csv)$/i.test(String(rel || ''))) {
    try {
      await importTable(await fileFromDir(rel));
    } catch (e) {
      toast('回读失败：' + e.message, 6000);
    }
    return;
  }
  busy(true, '读取文件…');
  try {
    const r = await api('/api/import/read?path=' + encodeURIComponent(rel));
    await recalc();
    applyImportedRows(r.rows, r.name || rel);
  } catch (e) {
    toast('导入失败：' + e.message, 6000);
  } finally { busy(false); }
}

async function importFromPath(abs) {
  // 绝对路径没有对应的字节读取端点（/api/fileb64 只限浏览目录内），
  // 而课程解析器遇到本工具导出的「-数据.xlsx」会把换算列当原始列静默读错，
  // 所以这里明确拒绝并指路，不猜。
  if (/-数据\.(xlsx|xlsm|csv)$/i.test(String(abs || ''))) {
    toast('这是本工具导出的数据表，请用「回读数据表」按钮整表回读', 6000);
    return;
  }
  busy(true, '读取文件…');
  try {
    const r = await api('/api/import/read?path=' + encodeURIComponent(abs));
    await recalc();
    applyImportedRows(r.rows, r.name || abs);
  } catch (e) {
    toast('导入失败：' + e.message, 6000);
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
    await recalc();
  } catch (e) {
    busy(false);
    toast('打开选择窗口失败：' + e.message, 6000);
  }
}

/* ---------------------------------------------------------------- 图表 */
function drawChart() {
  const kind = $('chartKind').value;
  $('chart').src = '/api/preview?kind=' + encodeURIComponent(kind) + '&t=' + Date.now();
  $('chartHint').textContent = kind === 'eps_fit'
    ? 'ε 对 x 的线性拟合（Hedestrand：斜率 a、截距 ε₁）'
    : 'ρ 对 x 的线性拟合（斜率 b、截距 ρ₁）';
}

/* ---------------------------------------------------------------- 动作 */
async function boot() {
  setStatus('正在初始化…');
  try {
    const s = await api('/api/state');
    renderState(s);
    const q = new URLSearchParams(location.search);
    const home = q.get('home');
    if (home) {
      $('btnHome').href = home;
      $('btnHome').style.display = '';
    }
    setStatus(statusFor(s, '就绪'));
    if (window.PcalDraft) {
      await PcalDraft.init({
        key: 'pcal-draft-dipole-v1',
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

/* 把计算结果导出成数据表（xlsx 多工作表 / csv 长表） */
async function exportTable(fmt) {
  busy(true, '导出数据表…');
  setStatus('导出中…');
  try {
    const r = await api('/api/export_data?fmt=' + encodeURIComponent(fmt), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config: readConfig(), data: readData() }),
    });
    busy(false);
    setStatus('已导出数据表');
    toast('已导出：' + r.path + (r.note ? '（' + r.note + '）' : ''), 7000);
  } catch (e) {
    busy(false);
    setStatus('导出失败：' + e.message, 'err');
    toast('导出失败：' + e.message, 5000);
  }
}

/* ---------------------------------------------------------------- 回读数据表
 * 把本工具导出的 .xlsx / .csv 整表读回来（原始读数 + 实验条件 + 处理参数一起）。
 * 与「导入数据文件」（课程「数据处理2.xlsx」分列解析，/api/import）是两条
 * 独立通道：那个读课程原始表；这个读我们自己导出的带表头数据表，
 * 一次恢复整份实验。后端 /api/import_table 只解析不落盘，保存仍由
 * 「保存数据」负责。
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

/* 数据目录里的数据表要按字节取（文本端点读 xlsx 会解出乱码） */
async function fileFromDir(rel) {
  const r = await api('/api/fileb64?rel=' + encodeURIComponent(rel));
  const bin = atob(r.b64 || '');
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new File([bytes], r.name || String(rel).split('/').pop());
}

async function importTable(file = null) {
  const f = file || ($('tableInput').files && $('tableInput').files[0]);
  if (!f) { toast('先选择一个数据表（.xlsx / .csv）'); return; }
  busy(true, '回读数据表…');
  setStatus('回读数据表…');
  try {
    const buf = await f.arrayBuffer();
    const r = await api('/api/import_table', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        b64: toB64(buf), name: f.name,
        config: readConfig(), data: readData(),
      }),
    });
    // 顺序要紧：先落 DATA 再 fillConfig/fillData，否则渲染用的是旧读数
    DATA = r.data;
    fillConfig(r.config || readConfig());
    fillData(DATA);
    await recalc();
    const info = r.info || {};
    const cnt = info.counts || {};
    const rep = info.repeat || {};
    const bits = [];
    if (cnt.solutions) bits.push('溶液 ' + cnt.solutions + ' 组');
    if (rep.solutions) bits.push('平行 ' + rep.solutions + ' 次');
    setStatus('已回读数据表');
    toast('已回读 ' + f.name + '：' + (bits.join('、') || '无数据'), 5000);
    const warns = r.warnings || [];
    const hint = $('tableHint');
    if (warns.length) {
      hint.textContent = warns.join('；');
      hint.style.color = 'var(--err)';
    } else {
      hint.textContent = '数据表已完整回读（读数、实验条件与处理参数全部恢复，'
        + 'ε/P̄/μ 等换算值由内核重算），可以直接继续改。';
      hint.style.color = '';
    }
  } catch (e) {
    setStatus('回读失败：' + e.message, 'err');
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
    toast('已载入示例数据（数据处理2.xlsx 口径）');
  } catch (e) { toast('载入失败：' + e.message); }
  finally { busy(false); }
}

async function importFile() {
  const f = $('fileInput').files[0];
  if (!f) { toast('先选择一个 xlsx/csv 文件'); return; }
  if (/-数据\.(xlsx|xlsm|csv)$/i.test(String(f.name || ''))) {
    // 文件名带「-数据」后缀 = 本工具导出的数据表 → 走整表回读通道，
    // 千万别用课程处理表解析器去猜（会把 x/ε 换算列静默读成原始列）。
    await importTable(f);
    $('fileInput').value = '';
    return;
  }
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
    const rows = r.rows;
    DATA = DATA || {};
    const oldSols = DATA.solutions || [];
    const legacyCe = DATA.c_empty || [];
    if (rows.solutions && rows.solutions.length) {
      DATA.solutions = rows.solutions.map((x, i) => ({
        m_butanol: x.m_butanol !== undefined ? x.m_butanol : x.m1,
        m_solvent: x.m_solvent !== undefined ? x.m_solvent : x.m2,
        c_empty: (oldSols[i] && oldSols[i].c_empty) || legacyCe,
        rho: x.rho, c_sample: x.c_sample || [],
      }));
    }
    if (rows.cyclo) {
      DATA.cyclo = Object.assign(DATA.cyclo || {}, rows.cyclo);
      if (rows.cyclo.rho != null) DATA.cyclo.rho = rows.cyclo.rho;
    }
    if (rows.butanol) {
      DATA.butanol = Object.assign(DATA.butanol || {}, rows.butanol);
    }
    fillData(DATA);
    await recalc();
    toast('已从 ' + f.name + ' 导入（温度、C′空、比重瓶数据保持原值）');
  } catch (e) { toast('导入失败：' + e.message, 5000); }
  finally { busy(false); $('fileInput').value = ''; }
}

function addRow() {
  // readData() 现在**不丢空行**，所以表里已有空行时也能一直加下去
  // （旧版空行会被 readData 滤掉，表现为「只剩一行空白时点加行没反应」）。
  const d = readData();
  d.solutions.push({ m_butanol: null, m_solvent: null,
    c_empty: [null, null], c_sample: [null, null], rho: [null, null] });
  DATA = d;
  renderSolutions();
}

function deleteRow(i) {
  const d = readData();
  d.solutions.splice(i, 1);
  DATA = d;
  renderSolutions();
}

/* ---------------------------------------------------------------- 绑定 */
function bindUI() {
  $('btnCalc').onclick = recalc;
  $('btnExport').onclick = doExport;
  $('btnXlsx').onclick = () => exportTable('xlsx');
  $('btnCsv').onclick = () => exportTable('csv');
  $('btnImportTable').onclick = () => $('tableInput').click();
  $('tableInput').onchange = () => importTable();
  $('btnSaveDefault').onclick = saveDefault;
  $('btnSaveData').onclick = saveData;
  $('btnSample').onclick = loadSample;
  $('fileInput').onchange = importFile;
  $('btnBrowse').onclick = pickDataDir;
  $('btnAddSol').onclick = addRow;
  $('chartKind').onchange = drawChart;
  // 切换「溶液总质量 / 环己烷质量」：重算，表头列名跟着变
  $('mass_mode').onchange = recalc;
  document.querySelectorAll('table').forEach((tbl) => {
    tbl.addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-del]');
      if (btn) deleteRow(Number(btn.dataset.del));
    });
  });
  document.querySelectorAll('.field input, .field select').forEach((el) => {
    el.addEventListener('keydown', (e) => { if (e.key === 'Enter') recalc(); });
  });
}

bindUI();
boot();
