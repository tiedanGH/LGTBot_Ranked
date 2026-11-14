/* ──── 玩家 ──── */
(function () {
  const PAGE = 200;
  let data = null;
  let shown = PAGE;

  function filtered() {
    const q = document.getElementById('pl-search').value.trim().toLowerCase();
    const mode = document.getElementById('pl-filter').value;
    const sort = document.getElementById('pl-sort').value;
    let rows = data.rows.filter(r => {
      if (mode === 'played' && !r.total) return false;
      if (mode === 'capped' && !r.capped) return false;
      if (mode === 'active' && !r.period) return false;
      if (q && !(r.name || '').toLowerCase().includes(q) && !r.openid.toLowerCase().includes(q)) return false;
      return true;
    });
    const key = {
      period: r => [-r.period, -r.total], total: r => [-r.total, -r.period], rate: r => [-r.rate, -r.total],
      last: r => [r.last ? -Date.parse(r.last.replace(' ', 'T')) : 0], name: r => [r.label],
    }[sort];
    rows = rows.slice().sort((a, b) => {
      const ka = key(a), kb = key(b);
      for (let i = 0; i < ka.length; i++) {
        if (ka[i] < kb[i]) return -1;
        if (ka[i] > kb[i]) return 1;
      }
      return 0;
    });
    return rows;
  }

  function render() {
    if (!data) return;
    const rows = filtered();
    const capped = data.rows.filter(r => r.capped).length;
    document.getElementById('pl-summary').textContent =
      `共 ${rows.length} 人 · 本时段已用完 ${capped} 人 · 上限 ${data.limit} 局 · ${data.until} 刷新`;
    const head = '<tr><th>玩家</th><th>本时段</th><th class="num">剩余</th><th class="num">今日</th>'
               + '<th class="num">排位总局</th><th class="num">一位率</th><th>最近对局</th><th>状态</th></tr>';
    const body = rows.slice(0, shown).map(r => {
      const state = [];
      if (r.capped) state.push('<span class="badge err">额度已用完</span>');
      if (r.mute) state.push(`<span class="badge">${esc(r.mute)}</span>`);
      if (!r.mapped && r.total) state.push('<span class="badge warn" title="本插件机器人还没见过此玩家的 union_openid，暂时无法禁言">未映射</span>');
      return `<tr><td>${playerCell(r)}</td><td>${meter(r.period, data.limit)}</td>`
           + `<td class="num">${r.remaining}</td><td class="num">${r.today}</td>`
           + `<td class="num" title="含非排位群共 ${r.overall} 局">${fmtNum(r.total)}</td>`
           + `<td class="num">${r.total ? r.rate.toFixed(1) + '%' : '-'}</td>`
           + `<td class="muted nowrap">${esc(r.last || '-')}</td><td>${state.join(' ') || '<span class="muted">-</span>'}</td></tr>`;
    }).join('');
    document.getElementById('pl-table').innerHTML = head + (body || '<tr><td class="empty" colspan="8">没有符合条件的玩家</td></tr>');
    document.getElementById('pl-more').style.display = rows.length > shown ? '' : 'none';
  }

  async function load() {
    data = await getJSON('/players');
    render();
  }

  ['pl-filter', 'pl-sort'].forEach(id => document.getElementById(id).addEventListener('change', () => { shown = PAGE; render(); }));
  document.getElementById('pl-search').addEventListener('input', () => { shown = PAGE; render(); });
  document.getElementById('pl-more').addEventListener('click', () => { shown += PAGE; render(); });

  TABS.players = {load};
})();
