/* ──── 概览 ──── */
(function () {
  const REASON = {startup: '插件启动', gameover: '游戏结束', retry: '重试配对', config: '配置变更', manual: '手动'};

  function kv(rows) {
    return rows.filter(r => r[1] !== undefined && r[1] !== null && r[1] !== '')
      .map(r => `<dt>${esc(r[0])}</dt><dd>${r[2] ? r[1] : esc(r[1])}</dd>`).join('')
      || '<dt>暂无</dt><dd></dd>';
  }

  async function load() {
    const d = await getJSON('/overview');
    document.getElementById('ov-state').textContent =
      (d.syncing ? '同步中… ' : '') + (d.pending ? `有 ${d.pending} 条游戏结束消息等待配对 · ` : '') + '更新于 ' + d.now;

    const c = d.cache, p = d.period;
    document.getElementById('ov-cards').innerHTML = [
      ['排位对局', fmtNum(c.ranked), `排位群全部 ${fmtNum(c.matches)} · 库内 ${fmtNum(c.total_rows)}`],
      ['参赛玩家', fmtNum(c.players), ''],
      ['单时段上限', p.limit + ' 局', p.until + ' 刷新'],
      ['额度处理进度', d.last_processed == null ? '未开始' : '#' + d.last_processed, '最大对局 #' + c.max_id],
    ].map(x => `<div class="stat"><div class="label">${esc(x[0])}</div><div class="value">${esc(x[1])}</div>`
             + `<div class="hint">${esc(x[2])}</div></div>`).join('');

    document.getElementById('ov-checks').innerHTML = d.checks.map(ch =>
      `<li><span class="dot ${esc(ch.level)}"></span><span class="title">${esc(ch.title)}</span>`
      + `<span class="detail">${esc(ch.detail)}</span></li>`).join('');

    const groups = d.groups;
    document.getElementById('ov-groups').innerHTML = groups.length
      ? '<tr><th>群名</th><th>LGTBot 群 openid</th><th>本插件机器人群 openid</th><th class="num">排位对局</th></tr>'
        + groups.map(g => {
            const mapped = Object.entries(g.mapped || {});
            const local = mapped.length
              ? mapped.map(([a, b]) => `<span class="mono">${esc(b)}</span>`).join('<br>')
              : '<span class="badge warn">未映射：该群还没出现过带 union_group_openid 的消息</span>';
            return `<tr><td>${esc(g.name || '（未知群名）')}</td><td class="mono">${esc(g.a_gid)}</td>`
                 + `<td>${local}</td><td class="num">${fmtNum(g.matches)}</td></tr>`;
          }).join('')
      : '<tr><td class="empty">还没有配置排位群</td></tr>';
    document.getElementById('ov-fill-bar').style.display =
      groups.some(g => !Object.keys(g.mapped || {}).length) ? '' : 'none';

    const s = d.last_sync || {};
    const snap = d.snapshot || {};
    document.getElementById('ov-sync-info').innerHTML = kv([
      ['时间', s.time], ['触发', REASON[s.reason] || s.reason],
      ['方式', s.ts ? (s.full ? '全量重建' : '增量') : ''],
      ['新增对局', s.ts ? String(s.new || 0) : ''], ['达上限', s.capped ? String(s.capped) : ''],
      ['用时', s.elapsed != null ? s.elapsed + ' 秒' : ''],
      ['副本', snap.time ? `${snap.time}（${Math.round((snap.size || 0) / 1024)} KB，复制 ${snap.elapsed} 秒）` : ''],
      ['错误', s.error ? `<span class="badge err">${esc(s.error)}</span>` : '', true],
    ]);
    const g = d.last_gameover || {};
    document.getElementById('ov-go-info').innerHTML = kv([
      ['时间', g.time], ['群', g.group_name || g.a_gid || g.b_gid],
      ['玩家数', g.players ? String(g.players) : ''],
      ['写入数据库', g.ts ? (g.recorded ? '<span class="badge ok">是</span>' : '<span class="badge">否（未计入）</span>') : '', true],
    ]);
  }

  const reload = () => loadTab('overview');
  document.getElementById('ov-sync').addEventListener('click', e => runAction(e.currentTarget, {action: 'sync'}, reload));
  document.getElementById('ov-rebuild').addEventListener('click', e => runAction(e.currentTarget, {action: 'rebuild'}, reload));
  document.getElementById('ov-names').addEventListener('click', e => runAction(e.currentTarget, {action: 'names'}, reload));
  document.getElementById('ov-fill').addEventListener('click', e => runAction(e.currentTarget, {action: 'fill_groups'}, reload));

  TABS.overview = {load};
})();
