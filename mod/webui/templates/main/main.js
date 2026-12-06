/* ──── 公共:鉴权 token、请求、转义、提示、标签切换、主题 ──── */

/* iframe 的 src 带 ?token=...(框架面板鉴权),内部 fetch 要原样带上 */
const TOKEN_QS = (function () {
  const m = location.search.match(/[?&]token=([^&]+)/);
  return m ? ('?token=' + m[1]) : '';
})();
const apiUrl = (path) => ROUTE + path + TOKEN_QS;

async function getJSON(path) {
  const r = await fetch(apiUrl(path), {cache: 'no-store'});
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (!r.ok || data.error) throw new Error(data.error || ('HTTP ' + r.status));
  return data;
}

async function postJSON(path, body) {
  const r = await fetch(apiUrl(path), {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {}),
  });
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (!r.ok && !('ok' in data)) throw new Error(data.msg || ('HTTP ' + r.status));
  return data;
}

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c =>
    ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}

function fmtNum(n) { return (n == null ? 0 : n).toLocaleString('zh-CN'); }

let _toastTimer = null;
function toast(msg, isErr) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.className = 'toast show' + (isErr ? ' err' : '');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => { el.className = 'toast'; }, 3200);
}

function avatarImg(url, cls) {
  if (!url) return `<span class="avatar ${cls || ''}"></span>`;
  return `<img class="avatar ${cls || ''}" loading="lazy" referrerpolicy="no-referrer" src="${esc(url)}" alt="" onerror="this.removeAttribute('src')">`;
}

function playerCell(p) {
  return `<div class="player">${avatarImg(p.avatar)}<div><div class="name">${esc(p.label || p.name || p.openid)}</div>`
       + `<div class="id">${esc(p.openid)}</div></div></div>`;
}

function meter(used, limit) {
  const pct = limit ? Math.min(100, Math.round(used * 100 / limit)) : 0;
  return `<div class="meter ${used >= limit ? 'full' : ''}"><div class="bar"><span style="width:${pct}%"></span></div>`
       + `<span class="txt">${used} / ${limit}</span></div>`;
}

function statusBadge(status, text) {
  const cls = status === 'muted' ? 'err' : (status === 'unmuted' ? 'ok' : (status === 'interrupted' ? 'accent'
            : (['failed', 'unmapped_user', 'unmapped_group', 'interrupt_failed'].includes(status) ? 'warn' : '')));
  return `<span class="badge ${cls}">${esc(text || status)}</span>`;
}

/* 一组需要防重复点击的动作按钮 */
async function runAction(btn, body, after) {
  if (btn) btn.disabled = true;
  try {
    const res = await postJSON('/action', body);
    toast(res.msg || (res.ok ? '完成' : '失败'), !res.ok);
    if (after) await after();
  } catch (e) {
    toast('操作失败：' + e.message, true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* ──── 标签 ──── */
const TABS = {};          /* name → {load: async fn} ,各标签脚本自行登记 */
let currentTab = 'overview';
const STORAGE_TAB = 'lgtbot-ranked-tab';

async function loadTab(name) {
  const tab = TABS[name];
  if (!tab) return;
  try {
    await tab.load();
  } catch (e) {
    toast('加载失败：' + e.message, true);
  }
}

// 标签栏在窄屏上横向滚动：只滚标签栏本身，避免 scrollIntoView 连带滚动外层 iframe 所在页面
function revealTab(btn) {
  const bar = btn.parentElement;
  const pad = parseFloat(getComputedStyle(bar).paddingLeft) || 0;
  const b = btn.getBoundingClientRect(), r = bar.getBoundingClientRect();
  if (b.left < r.left + pad) bar.scrollLeft -= r.left + pad - b.left;
  else if (b.right > r.right - pad) bar.scrollLeft += b.right - (r.right - pad);
}

function activate(name) {
  if (!TABS[name]) name = 'overview';
  currentTab = name;
  document.querySelectorAll('.tab').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === name);
    if (b.dataset.tab === name) revealTab(b);
  });
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'tab-' + name));
  try { localStorage.setItem(STORAGE_TAB, name); } catch (e) {}
  loadTab(name);
}

document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => activate(b.dataset.tab)));
document.getElementById('btn-refresh').addEventListener('click', () => loadTab(currentTab));
document.getElementById('btn-full').addEventListener('click', () => window.open(location.href, '_blank'));

/* 概览与禁言管理是看状态的页面,前台可见时每 15 秒自动刷新 */
setInterval(() => {
  if (!document.hidden && (currentTab === 'overview' || currentTab === 'mute')) loadTab(currentTab);
}, 15000);

/* 「更新」标签的小红点:打开面板时按插件后台检查的缓存结果点亮(不联网),更新标签自己也会刷新它 */
function setUpdateBadge(on) {
  const el = document.getElementById('update-badge');
  if (el) el.classList.toggle('on', !!on);
}
async function refreshUpdateBadge() {
  try {
    const d = await getJSON('/update');
    setUpdateBadge(d.check && d.check.ok && d.check.behind > 0);
  } catch (e) {}
}

/* ──── 主题:自动(跟随主框架夜间模式)→ 浅色 → 深色 ──── */
const THEME_KEY = 'lgtbot-ranked-theme';
const THEME_TITLE = {auto: '主题：自动（跟随主面板）', light: '主题：浅色', dark: '主题：深色'};
const THEME_ICON = {auto: '#i-theme-auto', light: '#i-theme-light', dark: '#i-theme-dark'};
let themeMode = 'auto';

function applyTheme(mode) {
  themeMode = THEME_TITLE[mode] ? mode : 'auto';
  let dark = themeMode === 'dark';
  if (themeMode === 'auto') {
    try { dark = localStorage.getItem('elaina_dark') === '1'; } catch (e) { dark = false; }
  }
  document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
  const btn = document.getElementById('btn-theme');
  btn.title = THEME_TITLE[themeMode];
  /* 图标跟着模式换:半圆 = 自动,太阳 = 浅色,月亮 = 深色 */
  const use = btn.querySelector('use');
  if (use) use.setAttribute('href', THEME_ICON[themeMode]);
  try { localStorage.setItem(THEME_KEY, themeMode); } catch (e) {}
}
document.getElementById('btn-theme').addEventListener('click', () => {
  const order = ['auto', 'light', 'dark'];
  applyTheme(order[(order.indexOf(themeMode) + 1) % order.length]);
});
window.addEventListener('storage', e => { if (e.key === 'elaina_dark' && themeMode === 'auto') applyTheme('auto'); });
document.addEventListener('visibilitychange', () => { if (!document.hidden && themeMode === 'auto') applyTheme('auto'); });

window.addEventListener('DOMContentLoaded', () => {
  let saved = 'auto';
  try { saved = localStorage.getItem(THEME_KEY) || 'auto'; } catch (e) {}
  applyTheme(saved);
  let tab = 'overview';
  try { tab = localStorage.getItem(STORAGE_TAB) || 'overview'; } catch (e) {}
  activate(tab);
  if (tab !== 'update') refreshUpdateBadge();
});
