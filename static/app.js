'use strict';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

const state = {
  meta: null,
  tab: 'overview',
  hexOff: 0,
  hexLen: 512,
  selStart: null,
  selEnd: null,
  dragging: false,
  diffRanges: [],
  demoPath: '',
};

/* ------------------------------- 基础工具 ------------------------------- */
const hex = (n, w = 0) => '0x' + Number(n).toString(16).toUpperCase().padStart(w, '0');
const h2 = (n) => Number(n).toString(16).toUpperCase().padStart(2, '0');
const fmtSize = (n) => n < 1024 ? n + ' B'
  : n < 1048576 ? (n / 1024).toFixed(1) + ' KB'
  : (n / 1048576).toFixed(2) + ' MB';

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function toast(msg, type = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translateX(16px)'; el.style.transition = '.25s'; }, 2600);
  setTimeout(() => el.remove(), 3000);
}

function confirmBox(title, html, okText = '确认') {
  return new Promise(resolve => {
    $('#modalTitle').textContent = title;
    $('#modalText').innerHTML = html;
    $('#modalOk').textContent = okText;
    $('#modalMask').classList.add('show');
    const done = (v) => {
      $('#modalMask').classList.remove('show');
      $('#modalOk').onclick = null;
      $('#modalCancel').onclick = null;
      resolve(v);
    };
    $('#modalOk').onclick = () => done(true);
    $('#modalCancel').onclick = () => done(false);
  });
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('json') ? await res.json() : await res.text();
  if (!res.ok) throw new Error((data && data.error) || ('HTTP ' + res.status));
  return data;
}

/* ------------------------------- 载入与刷新 ------------------------------- */
function onLoaded(meta) {
  state.meta = meta;
  state.hexOff = 0;
  state.selStart = state.selEnd = null;
  renderMeta();
  renderSections();
  refreshDiff();
  renderLib();
  $('#hexWrite').value = '';
  toast('已载入 ' + meta.name + '（' + meta.sections.length + ' 段）', 'ok');
  switchTab('structure');
}

function renderMeta() {
  const m = state.meta;
  const chip = $('#fileChip');
  const btnUndo = $('#btnUndo');
  const btnReload = $('#btnReload');
  if (!m || !m.loaded) {
    chip.className = 'file-chip';
    $('#fileName').textContent = '未载入镜像';
    $('#fileMd5').textContent = '';
    $('#stSize').textContent = '--';
    $('#stSecs').textContent = '--';
    $('#stChanged').textContent = '--';
    $('#stLayout').textContent = '--';
    btnUndo.disabled = btnReload.disabled = true;
    return;
  }
  chip.className = 'file-chip ' + (m.changed ? 'dirty' : 'live');
  $('#fileName').textContent = m.name;
  $('#fileName').title = m.name;
  $('#fileMd5').textContent = 'md5 ' + m.md5.slice(0, 12);
  $('#fileMd5').title = '当前 md5: ' + m.md5 + '\n原始 md5: ' + m.orig_md5;
  $('#stSize').textContent = fmtSize(m.size);
  $('#stSecs').textContent = m.sections.length;
  const ch = $('#stChanged');
  ch.textContent = m.changed.toLocaleString() + ' B';
  ch.className = 'v ' + (m.changed ? 'warn' : 'ok');
  $('#stLayout').textContent = m.layout.is_elf
    ? 'ELF 模式'
    : '头 ' + hex(m.layout.header_size) + ' · ' + (m.layout.size_mode === 'payload' ? 'size=载荷' : 'size=含头')
      + ' · 对齐 ' + (m.layout.align > 1 ? m.layout.align : '无');
  $('#infoSub').textContent = m.name + ' · ' + m.md5;
  $('#badgeSecs').textContent = m.sections.length;
  btnUndo.disabled = !m.undo;
  btnReload.disabled = false;
  $('#stLayoutBar').textContent = (m.layout.is_elf ? 'ELF' : 'MTK 0x58881688')
    + ' · 段 ' + m.sections.length + ' · ' + fmtSize(m.size) + ' · 修改 ' + m.changed + ' B';
  $('#stCapstone').textContent = 'capstone: ' + (m.have_capstone ? '可用' : '未安装');
  $('#stStatus').textContent = m.changed ? '已修改 ' + m.changed + ' 字节（未导出）' : '镜像与原始一致';
}

function renderSections() {
  const m = state.meta;
  const tb = $('#secTable');
  if (!m || !m.loaded) {
    tb.innerHTML = '<tr><td colspan="7" class="muted">尚未载入镜像</td></tr>';
    return;
  }
  tb.innerHTML = m.sections.map(s => `
    <tr data-i="${s.index}">
      <td class="muted">${s.index}</td>
      <td class="name">${esc(s.name)}</td>
      <td>${hex(s.offset, 8)}</td>
      <td>${hex(s.size, 8)}</td>
      <td class="muted">${hex(s.span, 8)}</td>
      <td class="muted" title="${esc(s.md5 || '')}">${s.size ? esc((s.md5 || '').slice(0, 10)) : '空'}</td>
      <td class="act">
        <a class="btn sm ghost" href="/api/section?i=${s.index}&kind=payload">下载</a>
        <button class="btn sm ghost" data-act="jump">跳转</button>
        <button class="btn sm ghost" data-act="replace">替换</button>
      </td>
    </tr>`).join('');

  $$('#secTable tr').forEach(tr => {
    const i = Number(tr.dataset.i);
    const s = m.sections[i];
    tr.onclick = (e) => {
      if (e.target.closest('a')) return;
      const act = e.target.closest('button') && e.target.closest('button').dataset.act;
      if (act === 'jump') {
        state.hexOff = s.payload_off - (s.payload_off % 16);
        switchTab('hex'); renderHex();
        return;
      }
      if (act === 'replace') {
        pickReplace(i, s);
        return;
      }
      $$('#secTable tr').forEach(x => x.classList.remove('sel'));
      tr.classList.add('sel');
      showSectionDetail(i, s);
    };
  });
}

async function pickReplace(i, s) {
  const input = document.createElement('input');
  input.type = 'file';
  input.onchange = async () => {
    const f = input.files[0];
    if (!f) return;
    const ok = await confirmBox('替换段载荷',
      `将段 <b>${esc(s.name)}</b>（${hex(s.size)} 字节）替换为 <b>${esc(f.name)}</b>（${fmtSize(f.size)}）。<br><br>
       容器会按新尺寸重排，原镜像仍可「还原」。`, '替换');
    if (!ok) return;
    try {
      const meta = await api('/api/replace-section?i=' + i, { method: 'POST', body: await f.arrayBuffer() });
      state.meta = meta;
      renderMeta(); renderSections(); refreshDiff(); renderLib();
      toast('段已替换并重排容器', 'ok');
    } catch (e) { toast('替换失败: ' + e.message, 'err'); }
  };
  input.click();
}

async function showSectionDetail(i, s) {
  $('#secDetailSub').textContent = '#' + i + ' ' + s.name + ' @ ' + hex(s.offset, 8);
  try {
    const res = await fetch(`/api/section?i=${i}&kind=header`);
    const buf = new Uint8Array(await res.arrayBuffer());
    if (!buf.length) { $('#secDetail').innerHTML = '<div class="empty">ELF 段无 MTK 段头</div>'; return; }
    const dv = new DataView(buf.buffer);
    const u32 = (o) => dv.getUint32(o, true);
    const nm = Array.from(buf.slice(8, 20)).filter(b => b).map(b => String.fromCharCode(b)).join('');
    const fields = [
      ['magic', hex(u32(0), 8)],
      ['size', hex(u32(4), 8)],
      ['name', nm],
      ['0x28', hex(u32(0x28), 8)],
      ['0x2C', hex(u32(0x2c), 8)],
      ['sub_magic', hex(u32(0x30), 8)],
      ['sub_size', hex(u32(0x34), 8)],
      ['version', hex(u32(0x38), 8)],
      ['flags', hex(u32(0x3c), 8)],
      ['0x40', hex(u32(0x40), 8)],
      ['0x44', hex(u32(0x44), 8)],
      ['0x48', hex(u32(0x48), 8)],
      ['0x4C', hex(u32(0x4c), 8)],
    ];
    $('#secDetail').innerHTML =
      '<div class="field-grid">' + fields.map(([k, v]) =>
        `<div class="fld"><span class="k">${k}</span><span class="v">${esc(v)}</span></div>`).join('') + '</div>' +
      `<div class="note info" style="margin-top:12px"><div>i</div><div>载荷区间 ${hex(s.payload_off, 8)} – ${hex(s.payload_off + s.size, 8)}，
        对齐跨度 ${hex(s.span, 8)}，载荷 MD5 <span class="mono">${esc(s.md5 || '—')}</span></div></div>`;
  } catch (e) {
    $('#secDetail').innerHTML = '<div class="empty">读取段头失败: ' + esc(e.message) + '</div>';
  }
}

/* ------------------------------- 十六进制 ------------------------------- */
async function renderHex(flashOff = null) {
  const m = state.meta;
  const box = $('#hexBox');
  if (!m || !m.loaded) { box.innerHTML = '<div class="empty">尚未载入镜像</div>'; return; }
  state.hexOff = Math.max(0, Math.min(state.hexOff, Math.max(0, m.size - 1)));
  const len = state.hexLen;
  const d = await api(`/api/hex?off=${state.hexOff.toString(16)}&len=${len.toString(16)}`);
  const bytes = d.bytes.match(/../g) || [];
  const changed = new Set();
  for (const r of state.diffRanges) {
    const a = Math.max(r.offset, state.hexOff);
    const b = Math.min(r.offset + r.len, state.hexOff + bytes.length);
    for (let i = a; i < b; i++) changed.add(i);
  }
  const sel = (o) => state.selStart !== null && o >= Math.min(state.selStart, state.selEnd) && o <= Math.max(state.selStart, state.selEnd);

  let html = '';
  for (let row = 0; row < bytes.length; row += 16) {
    const off = state.hexOff + row;
    let line = `<div class="hexline"><span class="ho">${off.toString(16).toUpperCase().padStart(8, '0')}</span>`;
    let ascii = '';
    for (let c = 0; c < 16; c++) {
      const idx = row + c;
      if (idx >= bytes.length) { line += '<span class="hb zero">  </span>'; ascii += ' '; continue; }
      const o = off + c;
      const cls = ['hb'];
      if (changed.has(o)) cls.push('chg');
      if (sel(o)) cls.push('sel');
      if (bytes[idx] === '00') cls.push('zero');
      line += `<span class="${cls.join(' ')}" data-off="${o}">${bytes[idx].toUpperCase()}</span>`;
      const v = parseInt(bytes[idx], 16);
      ascii += v >= 32 && v < 127 ? String.fromCharCode(v) : '.';
    }
    line += `<span class="ha">${esc(ascii)}</span></div>`;
    html += line;
  }
  box.innerHTML = html;
  $('#hexRange').textContent = `${hex(state.hexOff, 8)} – ${hex(Math.min(state.hexOff + len, m.size), 8)} / ${hex(m.size, 8)}`;
  bindHexEvents();
  if (flashOff !== null) {
    const el = box.querySelector(`.hb[data-off="${flashOff}"]`);
    if (el) el.scrollIntoView({ block: 'center' });
  }
}

function bindHexEvents() {
  const box = $('#hexBox');
  box.onmousedown = (e) => {
    const b = e.target.closest('.hb');
    if (!b || b.dataset.off === undefined) return;
    const off = Number(b.dataset.off);
    if (e.shiftKey && state.selStart !== null) {
      state.selEnd = off;
    } else {
      state.selStart = state.selEnd = off;
      state.dragging = true;
    }
    updateSelUI();
  };
  box.onmousemove = (e) => {
    if (!state.dragging) return;
    const b = e.target.closest('.hb');
    if (!b || b.dataset.off === undefined) return;
    state.selEnd = Number(b.dataset.off);
    updateSelUI();
  };
  box.onmouseup = () => { state.dragging = false; };
  document.onmouseup = () => { state.dragging = false; };
}

function updateSelUI() {
  const box = $('#hexBox');
  const a = Math.min(state.selStart ?? 0, state.selEnd ?? 0);
  const b = Math.max(state.selStart ?? 0, state.selEnd ?? 0);
  $$('.hb', box).forEach(el => {
    const o = Number(el.dataset.off);
    el.classList.toggle('sel', state.selStart !== null && o >= a && o <= b);
  });
  $('#hexSel').textContent = state.selStart === null
    ? '未选中字节'
    : `选中 ${hex(a, 8)} – ${hex(b, 8)}（${b - a + 1} 字节）`;
}

async function applyBytes(offset, hexStr, label) {
  try {
    const clean = hexStr.replace(/0x/gi, '').replace(/[^0-9a-fA-F]/g, '');
    if (!clean.length || clean.length % 2) throw new Error('字节串必须是偶数长度的十六进制');
    const r = await api('/api/patch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ops: [{ offset, hex: clean }], label }),
    });
    state.meta = r.meta;
    renderMeta(); renderSections(); refreshDiff();
    await renderHex(offset);
    toast(`已写入 ${clean.length / 2} 字节 @ ${hex(offset, 8)}`, 'ok');
    return r;
  } catch (e) {
    toast('写入失败: ' + e.message, 'err');
    throw e;
  }
}

/* ------------------------------- 搜索 / 引用 ------------------------------- */
async function doSearch() {
  const pattern = $('#searchInput').value;
  const mode = $('#searchMode').value;
  if (!pattern) return;
  const box = $('#searchResults');
  box.innerHTML = '<div class="empty">搜索中…</div>';
  try {
    const r = await api('/api/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode, pattern, limit: 500 }),
    });
    if (!r.count) { box.innerHTML = '<div class="empty">没有命中</div>'; return; }
    box.innerHTML = r.hits.map(o => `
      <div class="hit" data-off="${o}">
        <span class="tag">${o.toString(16).toUpperCase().padStart(8, '0')}</span>
        <span>${hex(o, 8)}</span>
        <span class="txt">${sectOf(o)}</span>
        <span style="margin-left:auto" class="tag">跳转</span>
      </div>`).join('');
    $$('#searchResults .hit').forEach(el => el.onclick = () => {
      const off = Number(el.dataset.off);
      state.hexOff = off - (off % 16);
      switchTab('hex'); renderHex(off);
      const x = $('#xrefInput'); if (x) x.value = hex(off);
    });
    toast(`命中 ${r.count} 处`);
  } catch (e) {
    box.innerHTML = '<div class="empty">搜索失败: ' + esc(e.message) + '</div>';
  }
}

function sectOf(off) {
  const m = state.meta;
  if (!m || !m.loaded) return '';
  const s = m.sections.find(s => off >= s.offset && off < s.offset + s.span);
  return s ? s.name + ' +' + hex(off - s.payload_off, 4) : '容器外';
}

async function doXref() {
  const raw = $('#xrefInput').value.trim();
  if (!raw) return;
  let off;
  try { off = parseInt(raw.replace(/^0x/i, ''), 16); } catch (e) { toast('偏移格式错误', 'err'); return; }
  const box = $('#xrefResults');
  box.innerHTML = '<div class="empty">解析中…</div>';
  try {
    const r = await api('/api/xref', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ offset: off }),
    });
    if (!r.refs.length) {
      box.innerHTML = '<div class="empty">未找到 ldr/add pc 引用（该地址可能由指针表或其它方式引用）</div>';
      return;
    }
    box.innerHTML = r.refs.map((ref, i) => `
      <div class="hit" data-off="${ref.insn}" data-i="${i}">
        <span class="tag">引用</span>
        <span>${hex(ref.insn, 8)}</span>
        <span class="txt">字面量池 ${hex(ref.literal, 8)} → VA ${hex(ref.va, 8)} · ${ref.in_section || ''}</span>
        <span style="margin-left:auto;display:flex;gap:6px">
          <button class="btn sm ghost" data-act="dis">反汇编</button>
          <button class="btn sm ghost" data-act="jump">跳转</button>
        </span>
      </div>`).join('');
    $$('#xrefResults .hit').forEach(el => {
      const insn = Number(el.dataset.off);
      const ref = r.refs[Number(el.dataset.i)];
      el.onclick = (e) => {
        const act = e.target.closest('button') && e.target.closest('button').dataset.act;
        if (act === 'dis') {
          $('#disOff').value = hex(insn);
          switchTab('disasm'); doDisasm();
        } else {
          state.hexOff = insn - (insn % 16);
          switchTab('hex'); renderHex(insn);
        }
      };
      el.title = ref.funcs && ref.funcs.length
        ? '可能的函数入口: ' + ref.funcs.map(f => hex(f.offset)).join(', ')
        : '未回溯到 push 序言';
    });
    toast(`找到 ${r.refs.length} 处引用`);
  } catch (e) {
    box.innerHTML = '<div class="empty">解析失败: ' + esc(e.message) + '</div>';
  }
}

/* ------------------------------- 反汇编 ------------------------------- */
async function doDisasm() {
  const tb = $('#disTable');
  if (!state.meta || !state.meta.loaded) { toast('请先载入镜像', 'err'); return; }
  const raw = ($('#disOff').value || '').trim();
  const off = parseInt(raw.replace(/^0x/i, ''), 16) || 0;
  const count = Math.max(1, Math.min(600, parseInt($('#disCount').value, 10) || 120));
  const mode = $('#disMode').value;
  tb.innerHTML = '<tr><td colspan="4" class="muted">反汇编中…</td></tr>';
  try {
    const r = await api('/api/disasm', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ offset: off, count, mode }),
    });
    tb.innerHTML = r.lines.map(l => `
      <tr data-off="${l.offset}">
        <td>${hex(l.offset, 8)}</td>
        <td class="muted">${hex(l.va, 8)}</td>
        <td class="muted">${esc(l.bytes)}</td>
        <td style="color:#d7e3ff">${esc(l.text)}</td>
      </tr>`).join('') || '<tr><td colspan="4" class="muted">无输出</td></tr>';
    $$('#disTable tr[data-off]').forEach(tr => tr.onclick = () => {
      const o = Number(tr.dataset.off);
      state.hexOff = o - (o % 16);
      switchTab('hex'); renderHex(o);
    });
    $('#disHint').textContent = r.lines.length + ' 条指令';
  } catch (e) {
    tb.innerHTML = '<tr><td colspan="4" class="muted">' + esc(e.message) + '（如未安装 capstone 请先 pip install capstone）</td></tr>';
  }
}

/* ------------------------------- 补丁库 ------------------------------- */
async function renderLib() {
  const grid = $('#libGrid');
  if (!state.meta || !state.meta.loaded) { grid.innerHTML = '<div class="empty">尚未载入镜像</div>'; return; }
  try {
    const r = await api('/api/patchlib');
    grid.innerHTML = r.items.map(it => `
      <div class="lib-card" data-id="${esc(it.id)}">
        <div class="top">
          <span class="name">${esc(it.name)}</span>
          ${it.risk === 'risky' ? '<span class="pill risky">进阶</span>' : ''}
          <span class="pill ${it.count ? 'hit' : 'miss'}">${it.count ? '命中 ' + it.count : '未匹配'}</span>
        </div>
        <div class="desc">${esc(it.desc)}</div>
        <div class="sig">${esc(it.sig)}</div>
        <div class="foot">
          <button class="btn sm primary" data-act="apply" ${it.count ? '' : 'disabled'}>应用补丁</button>
          <button class="btn sm ghost" data-act="show" ${it.count ? '' : 'disabled'}>查看命中</button>
          <span class="muted" style="margin-left:auto">${it.hits_total > it.hits.length ? '前 ' + it.hits.length + ' 处' : ''}</span>
        </div>
      </div>`).join('');
    $$('#libGrid .lib-card').forEach(card => {
      const item = r.items.find(x => x.id === card.dataset.id);
      card.querySelector('[data-act="show"]').onclick = () => showHits(item);
      card.querySelector('[data-act="apply"]').onclick = () => applyLib(item);
    });
  } catch (e) {
    grid.innerHTML = '<div class="empty">检测失败: ' + esc(e.message) + '</div>';
  }
}

function showHits(item) {
  const rows = item.hits.map((h, i) => `
    <div class="hit" data-off="${h}">
      <span class="tag">#${i + 1}</span><span>${hex(h, 8)}</span>
      <span class="txt">${sectOf(h)}</span>
      <span style="margin-left:auto" class="tag">跳转</span>
    </div>`).join('');
  confirmBox(item.name, `<div class="hit-list">${rows}</div>`, '关闭').then(() => {});
  $$('#modalText .hit').forEach(el => el.onclick = () => {
    $('#modalMask').classList.remove('show');
    const off = Number(el.dataset.off);
    state.hexOff = off - (off % 16);
    switchTab('hex'); renderHex(off);
  });
}

async function applyLib(item) {
  const ok = await confirmBox('应用补丁',
    `确定应用「<b>${esc(item.name)}</b>」？<br><br>将改写 ${item.count} 处字节，可在「差异对比」查看，也可撤销。`, '应用');
  if (!ok) return;
  try {
    const r = await api('/api/patchlib/apply', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: item.id }),
    });
    state.meta = r.meta;
    renderMeta(); renderSections(); refreshDiff(); renderLib();
    await renderHex();
    toast(`已应用 ${r.result.applied} 处补丁`, 'ok');
  } catch (e) { toast('应用失败: ' + e.message, 'err'); }
}

/* ------------------------------- 差异 ------------------------------- */
async function refreshDiff() {
  if (!state.meta || !state.meta.loaded) { $('#diffTable').innerHTML = '<tr><td colspan="5" class="muted">暂无修改</td></tr>'; return; }
  try {
    const r = await api('/api/diff', { method: 'POST' });
    state.diffRanges = r.ranges;
    $('#badgeDiff').textContent = r.count;
    $('#diffTable').innerHTML = r.ranges.length
      ? r.ranges.map(x => `
        <tr data-off="${x.offset}">
          <td>${hex(x.offset, 8)}</td>
          <td>${x.len}</td>
          <td class="muted" style="white-space:normal;word-break:break-all;max-width:280px">${esc(x.old)}</td>
          <td style="color:var(--warn);white-space:normal;word-break:break-all;max-width:280px">${esc(x.new)}</td>
          <td><button class="btn sm ghost">定位</button></td>
        </tr>`).join('')
      : '<tr><td colspan="5" class="muted">暂无修改</td></tr>';
    $$('#diffTable tr[data-off]').forEach(tr => tr.onclick = () => {
      const o = Number(tr.dataset.off);
      state.hexOff = o - (o % 16);
      switchTab('hex'); renderHex(o);
    });
  } catch (e) { /* ignore */ }
}

/* ------------------------------- 脚本 ------------------------------- */
async function runScript() {
  const text = $('#scriptArea').value;
  const ops = [];
  const bad = [];
  text.split('\n').forEach((line, i) => {
    const l = line.trim();
    if (!l || l.startsWith('#')) return;
    const m = l.match(/^(?:0x)?([0-9a-fA-F]+)\s*[=:]\s*((?:[0-9a-fA-F]{2}[\s,]*)+)$/);
    if (!m) { bad.push(i + 1); return; }
    ops.push({ offset: parseInt(m[1], 16), hex: m[2].replace(/[^0-9a-fA-F]/g, '') });
  });
  if (bad.length) { toast('第 ' + bad.join(',') + ' 行格式错误', 'err'); return; }
  if (!ops.length) { toast('脚本中没有任何补丁', 'err'); return; }
  try {
    const r = await api('/api/patch', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ops, label: 'script' }),
    });
    state.meta = r.meta;
    renderMeta(); renderSections(); refreshDiff(); await renderHex();
    toast(`脚本已应用 ${ops.length} 条，实际改动 ${r.changed.length} 处`, 'ok');
  } catch (e) { toast('脚本执行失败: ' + e.message, 'err'); }
}

/* ------------------------------- 事件绑定 ------------------------------- */
function switchTab(name) {
  state.tab = name;
  $$('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  $$('.panel').forEach(p => p.classList.toggle('active', p.id === 'tab-' + name));
  if (name === 'hex') renderHex();
  if (name === 'diff') refreshDiff();
  if (name === 'lib') renderLib();
  if (name === 'structure') renderSections();
}

function bindUI() {
  $$('.nav-btn').forEach(b => b.onclick = () => switchTab(b.dataset.tab));

  $('#fileInput').onchange = async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try {
      const meta = await api('/api/open', {
        method: 'POST', body: await f.arrayBuffer(),
        headers: { 'X-Filename': encodeURIComponent(f.name) },
      });
      onLoaded(meta);
    } catch (err) { toast('载入失败: ' + err.message, 'err'); }
  };

  $('#btnPick').onclick = () => $('#fileInput').click();
  $('#btnDemo').onclick = async () => {
    try {
      const r = await api('/api/demo');
      if (!r.path) { toast('未找到示例镜像，请手动选择文件', 'err'); return; }
      const meta = await api('/api/openpath', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: r.path }),
      });
      onLoaded(meta);
    } catch (e) { toast('载入失败: ' + e.message, 'err'); }
  };
  $('#btnPath').onclick = async () => {
    const p = $('#pathInput').value.trim();
    if (!p) return;
    try {
      const meta = await api('/api/openpath', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: p }),
      });
      onLoaded(meta);
    } catch (e) { toast('载入失败: ' + e.message, 'err'); }
  };

  $('#btnUndo').onclick = async () => {
    try {
      const r = await api('/api/undo', { method: 'POST' });
      if (!r.undo.undone) { toast('没有可撤销的操作'); return; }
      state.meta = r.meta;
      renderMeta(); renderSections(); refreshDiff(); renderLib(); renderHex();
      toast('已撤销一步');
    } catch (e) { toast('撤销失败: ' + e.message, 'err'); }
  };

  $('#btnReload').onclick = async () => {
    const ok = await confirmBox('还原镜像', '将丢弃所有修改并恢复为载入时的原始字节。', '还原');
    if (!ok) return;
    try {
      state.meta = await api('/api/reload', { method: 'POST' });
      renderMeta(); renderSections(); refreshDiff(); renderLib(); renderHex(); renderLib();
      toast('已恢复到原始镜像', 'ok');
    } catch (e) { toast('还原失败: ' + e.message, 'err'); }
  };

  $('#btnReparse').onclick = async () => {
    if (!state.meta || !state.meta.loaded) { toast('请先载入镜像', 'err'); return; }
    const auto = $('#selHeader').value === 'auto';
    try {
      const body = auto ? { auto: true } : {
        header_size: parseInt($('#selHeader').value, 16),
        size_mode: $('#selMode').value,
        align: parseInt($('#selAlign').value, 16),
      };
      state.meta = await api('/api/reparse', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      renderMeta(); renderSections(); renderHex(); refreshDiff();
      toast('已重新解析：' + state.meta.sections.length + ' 段', 'ok');
    } catch (e) { toast('解析失败: ' + e.message, 'err'); }
  };

  $('#btnZip').onclick = () => { if (state.meta && state.meta.loaded) location.href = '/api/download/unpack.zip'; };
  $('#btnRepack').onclick = async () => {
    try {
      state.meta = await api('/api/repack', { method: 'POST' });
      renderMeta(); renderSections(); renderHex(); refreshDiff();
      toast('容器已按段尺寸重排，当前大小 ' + fmtSize(state.meta.size), 'ok');
    } catch (e) { toast('重排失败: ' + e.message, 'err'); }
  };

  // 十六进制工具条
  $('#btnHexGo').onclick = () => {
    const v = parseInt(($('#hexOff').value || '').replace(/^0x/i, ''), 16);
    if (isNaN(v)) { toast('偏移格式错误', 'err'); return; }
    state.hexOff = Math.max(0, v - (v % 16));
    renderHex(v);
  };
  $('#btnHexPrev').onclick = () => { state.hexOff = Math.max(0, state.hexOff - state.hexLen); renderHex(); };
  $('#btnHexNext').onclick = () => {
    if (!state.meta) return;
    state.hexOff = Math.min(Math.max(0, state.meta.size - 1), state.hexOff + state.hexLen);
    renderHex();
  };
  $('#btnHexApplySize').onclick = () => {
    const v = parseInt(($('#hexPageSize').value || '').replace(/^0x/i, ''), 16);
    if (!v || v < 16 || v > 16384) { toast('每页字节数需在 0x10 – 0x4000 之间', 'err'); return; }
    state.hexLen = v; renderHex();
  };
  $('#btnHexWrite').onclick = () => {
    if (state.selStart === null) { toast('请先在十六进制视图中选择起始字节', 'err'); return; }
    const start = Math.min(state.selStart, state.selEnd);
    const len = Math.abs(state.selEnd - state.selStart) + 1;
    const val = $('#hexWrite').value.replace(/\s/g, '');
    if (val.length / 2 !== len) {
      confirmBox('长度不一致', `选中 ${len} 字节，但输入了 ${val.length / 2} 字节。将按输入长度从 ${hex(start, 8)} 开始覆盖。`, '继续').then(ok => {
        if (ok) applyBytes(start, val, 'manual').then(() => { state.selStart = state.selEnd = null; updateSelUI(); });
      });
      return;
    }
    applyBytes(start, val, 'manual').then(() => { state.selStart = state.selEnd = null; updateSelUI(); });
  };

  $('#btnScriptRun').onclick = runScript;
  $('#btnScriptClear').onclick = () => { $('#scriptArea').value = ''; };

  $('#btnSearch').onclick = doSearch;
  $('#searchInput').onkeydown = (e) => { if (e.key === 'Enter') doSearch(); };
  $('#btnXref').onclick = doXref;
  $('#xrefInput').onkeydown = (e) => { if (e.key === 'Enter') doXref(); };
  $('#btnZero').onclick = async () => {
    const raw = ($('#xrefInput').value || '').trim();
    if (!raw) { toast('请先填写字符串偏移', 'err'); return; }
    const off = parseInt(raw.replace(/^0x/i, ''), 16);
    const len = parseInt(($('#zeroLen').value || '32').replace(/^0x/i, ''), 16) || 0x20;
    const ok = await confirmBox('清零文本', `将从 ${hex(off, 8)} 起清零 ${len} 字节。`, '清零');
    if (!ok) return;
    await applyBytes(off, '00'.repeat(len), 'zero-string');
  };

  $('#btnDisasm').onclick = doDisasm;

  $('#btnLibRefresh').onclick = renderLib;
  $('#btnDiffRefresh').onclick = refreshDiff;

  $('#btnQuit').onclick = async () => {
    const ok = await confirmBox('退出 LKTools', '后台服务将关闭，未导出的修改会丢失。', '退出');
    if (!ok) return;
    try { await api('/api/shutdown', { method: 'POST' }); } catch (e) { /* 服务已关闭 */ }
    document.body.innerHTML = '<div style="display:grid;place-items:center;height:100vh;'
      + 'font-family:system-ui;color:#8d99b0;font-size:14px">服务已关闭，可以关闭此页面了。</div>';
    setTimeout(() => window.close(), 400);
  };

  // 拖拽
  const overlay = $('#dropOverlay');
  let dragDepth = 0;
  window.addEventListener('dragenter', (e) => {
    if (!e.dataTransfer || !Array.from(e.dataTransfer.types).includes('Files')) return;
    dragDepth++; overlay.classList.add('show');
  });
  window.addEventListener('dragover', (e) => e.preventDefault());
  window.addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; overlay.classList.remove('show'); } });
  window.addEventListener('drop', async (e) => {
    e.preventDefault(); dragDepth = 0; overlay.classList.remove('show');
    const f = e.dataTransfer.files[0];
    if (!f) return;
    try {
      const meta = await api('/api/open', {
        method: 'POST', body: await f.arrayBuffer(),
        headers: { 'X-Filename': encodeURIComponent(f.name) },
      });
      onLoaded(meta);
    } catch (err) { toast('载入失败: ' + err.message, 'err'); }
  });

  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      if (state.meta && state.meta.loaded) location.href = '/api/download/img';
    }
  });
}

(async function init() {
  bindUI();
  try {
    const meta = await api('/api/meta');
    if (meta.loaded) { state.meta = meta; renderMeta(); renderSections(); refreshDiff(); renderLib(); }
  } catch (e) { /* 后端未启动 */ }
})();
