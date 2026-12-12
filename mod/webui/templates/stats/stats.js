/* ──── 统计 ──── */
(function () {
  const COUNTERS = [
    ['syncs', '同步次数'], ['sync_failures', '同步失败'], ['gameovers', '收到游戏结束消息'],
    ['gameovers_recorded', '其中写入数据库'], ['mutes', '禁言成功'], ['mute_failures', '禁言失败'],
    ['join_checks_capped', '入群即禁言'], ['commands', '玩家查询指令'], ['game_warnings', '房间提醒与中断说明'],
    ['room_interrupts', '中断不许开的房间'], ['start_interrupts', '中断额度用完的开局'], ['interrupt_failures', '中断失败'],
    ['join_warnings', '额度用完加入警告'], ['at_all_sent', '刷新 @全体'], ['rematch_notices', '同对手连战提醒'],
    ['week_notices', '本周游戏切换公告'],
  ];

  async function load() {
    const d = await getJSON('/stats');
    const t = d.totals;
    document.getElementById('st-cards').innerHTML = [
      ['排位总对局', fmtNum(t.matches), '库内全部对局 ' + fmtNum(t.all_rows)],
      ['参赛玩家', fmtNum(t.players), ''],
      ['今日对局', fmtNum(t.today), ''],
      ['本时段对局', fmtNum(t.period), ''],
      ['API 调用', fmtNum(d.api.total), '今日 ' + fmtNum(d.api.today)],
      ['禁言成功', fmtNum(d.counters.mutes || 0), '失败 ' + fmtNum(d.counters.mute_failures || 0)],
    ].map(x => `<div class="stat"><div class="label">${esc(x[0])}</div><div class="value">${esc(x[1])}</div>`
             + `<div class="hint">${esc(x[2])}</div></div>`).join('');

    const max = Math.max(1, ...d.daily.map(x => x.count));
    const last = d.daily.length - 1;
    const daily = document.getElementById('st-daily');
    /* 天数多时柱子窄:日期从今天往回每 5 天标一个,其余只隐藏不删,保持各列底部对齐 */
    daily.classList.toggle('dense', d.daily.length > 14);
    daily.innerHTML = d.daily.map((x, i) =>
      `<div class="col" title="${esc(x.date)}：${x.count} 局"><span class="n">${x.count || ''}</span>`
      + `<div class="bar" style="height:${Math.round(x.count * 100 / max)}%"></div>`
      + `<span class="d${d.daily.length > 14 && (last - i) % 5 ? ' hide' : ''}">${esc(x.date)}</span></div>`).join('');

    document.getElementById('st-groups').innerHTML = d.groups.length
      ? '<tr><th>群</th><th class="num">累计</th><th class="num">今日</th><th class="num">本时段</th></tr>'
        + d.groups.map(g => `<tr><td>${esc(g.name || '（未知群名）')}<div class="mono muted">${esc(g.a_gid)}</div></td>`
          + `<td class="num">${fmtNum(g.total)}</td><td class="num">${g.today}</td><td class="num">${g.period}</td></tr>`).join('')
      : '<tr><td class="empty">还没有配置排位群</td></tr>';

    document.getElementById('st-games').innerHTML = d.games.length
      ? '<tr><th>游戏</th><th class="num">局数</th></tr>'
        + d.games.map(g => `<tr><td>${esc(g.game)}</td><td class="num">${fmtNum(g.count)}</td></tr>`).join('')
      : '<tr><td class="empty">暂无对局</td></tr>';

    document.getElementById('st-api-sub').textContent = `累计 ${fmtNum(d.api.total)} 次，今日 ${fmtNum(d.api.today)} 次`;
    document.getElementById('st-api').innerHTML = d.api.by_path.length
      ? '<tr><th>接口</th><th class="num">次数</th></tr>'
        + d.api.by_path.map(([p, n]) => `<tr><td class="mono">${esc(p)}</td><td class="num">${fmtNum(n)}</td></tr>`).join('')
        + (d.api.by_day.length ? '<tr><th>日期</th><th class="num">次数</th></tr>'
          + d.api.by_day.slice().reverse().map(([day, n]) => `<tr><td>${esc(day)}</td><td class="num">${fmtNum(n)}</td></tr>`).join('') : '')
      : '<tr><td class="empty">还没有调用记录</td></tr>';

    document.getElementById('st-since').textContent = d.since ? '自 ' + d.since + ' 起' : '';
    document.getElementById('st-counters').innerHTML = COUNTERS.map(([k, label]) =>
      `<dt>${esc(label)}</dt><dd>${fmtNum(d.counters[k] || 0)}</dd>`).join('');

    document.getElementById('st-recent').innerHTML = d.recent.length
      ? '<tr><th>结束时间</th><th>群</th><th>游戏</th><th>玩家（名次 · 得分）</th></tr>'
        + d.recent.map(m => `<tr><td class="muted" style="white-space:nowrap">${esc(m.time)}</td><td>${esc(m.group)}</td>`
          + `<td>${esc(m.game)}</td><td>${m.players.map(p =>
              `<span class="badge ${p.rank === 1 ? 'accent' : ''}" title="${esc(p.openid)}">${p.rank}. ${esc(p.label)} · ${p.score}</span>`).join(' ')}</td></tr>`).join('')
      : '<tr><td class="empty">暂无对局</td></tr>';
  }

  TABS.stats = {load};
})();
