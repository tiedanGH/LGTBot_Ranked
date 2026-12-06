/* ──── 禁言管理 ──── */
(function () {
  function countdown(endTs) {
    const left = Math.max(0, Math.round(endTs - Date.now() / 1000));
    const h = Math.floor(left / 3600), m = Math.floor((left % 3600) / 60);
    return h ? `${h} 时 ${m} 分` : `${m} 分`;
  }

  async function load() {
    const d = await getJSON('/mute');
    const s = d.settings, p = d.period;
    document.getElementById('mu-cards').innerHTML = [
      ['单时段上限', s.limit + ' 局', '刷新：' + s.hours.map(h => String(h).padStart(2, '0') + ':00').join('、')],
      ['距下次刷新', countdown(p.end_ts), p.until + '（服务器时间）'],
      ['本时段达上限', d.over_limit + ' 人', '已记录 ' + d.capped.length + ' 人'],
      ['二次开局禁言', s.mute_enabled ? '开启' : '关闭', s.interrupt ? '额度用完后开局即中断' : '未配置消息 API，开局不中断'],
    ].map(x => `<div class="stat"><div class="label">${esc(x[0])}</div><div class="value">${esc(x[1])}</div>`
             + `<div class="hint">${esc(x[2])}</div></div>`).join('');
    document.getElementById('mu-period').textContent = `${p.start} ~ ${p.end}`;

    document.getElementById('mu-capped').innerHTML = d.capped.length
      ? '<tr><th>玩家</th><th class="num">本时段</th><th>记录于</th><th>来源</th><th>开局中断</th><th>各排位群</th><th></th></tr>'
        + d.capped.map(r => {
            const groups = r.groups.map(g =>
              `<div>${statusBadge(g.status, g.status_text)} <span class="muted">${esc(g.name || g.a_gid)}</span>`
              + (g.status === 'muted' && g.until ? ` <span class="hint">至 ${esc(g.until.replace('T', ' ').slice(0, 16))}</span>` : '')
              + (g.msg ? ` <span class="hint" title="${esc(g.msg)}">${esc(g.msg.length > 40 ? g.msg.slice(0, 40) + '…' : g.msg)}</span>` : '')
              + '</div>').join('') || '<span class="muted">-</span>';
            const canUnmute = r.groups.some(g => g.status === 'muted');
            return `<tr><td>${playerCell(r)}</td><td class="num">${r.count}</td><td class="muted nowrap">${esc(r.time)}</td>`
                 + `<td class="nowrap">${esc(r.source)}${r.match_id ? '<div class="hint">对局 #' + r.match_id + '</div>' : ''}</td>`
                 + `<td class="nowrap">${r.interrupts ? r.interrupts + ' 次' : '<span class="muted">-</span>'}${r.sentenced ? ' <span class="badge err">已判禁言</span>' : ''}</td>`
                 + `<td>${groups}</td><td>${canUnmute ? `<button class="btn small danger" data-unmute="${esc(r.openid)}">解除禁言</button>` : ''}</td></tr>`;
          }).join('')
      : '<tr><td class="empty">本时段还没有玩家用完额度</td></tr>';

    document.getElementById('mu-log').innerHTML = d.log.length
      ? '<tr><th>时间</th><th>来源</th><th>玩家</th><th>群</th><th>结果</th><th>说明</th></tr>'
        + d.log.map(e => `<tr><td class="muted nowrap">${esc(e.time)}</td><td class="nowrap">${esc(e.source)}</td>`
          + `<td title="${esc(e.openid)}">${esc(e.player)}</td><td>${esc(e.group)}</td>`
          + `<td>${statusBadge(e.status, e.status_text)}</td>`
          + `<td class="hint wrap">${esc(e.status === 'muted' && e.until ? '至 ' + e.until.replace('T', ' ').slice(0, 16) : e.msg)}</td></tr>`).join('')
      : '<tr><td class="empty">暂无记录</td></tr>';
  }

  document.getElementById('mu-capped').addEventListener('click', e => {
    const btn = e.target.closest('[data-unmute]');
    if (!btn) return;
    if (!confirm('确定在全部排位群解除该玩家的禁言？')) return;
    runAction(btn, {action: 'unmute', uid: btn.dataset.unmute}, () => loadTab('mute'));
  });
  document.getElementById('mu-enforce').addEventListener('click', e => {
    if (!confirm('检查本时段所有已判禁言的玩家，并在尚未禁言的排位群补做禁言？')) return;
    runAction(e.currentTarget, {action: 'enforce'}, () => loadTab('mute'));
  });

  TABS.mute = {load};
})();
