/* ──── 配置 ──── */
(function () {
  let data = null;

  /* 大屏按行分组排列，窄屏由 CSS 拆回一项一行；这里没列出的字段各占一行 */
  const LAYOUT = [
    ['ranked_enabled', 'site_url'],
    ['lgtbot_appid', 'listen_bot_openid'],
    ['lgtbot_db_path'],
    ['lgtbot_api_url', 'lgtbot_api_token'],
    ['ranking_games', 'weekly_games', 'next_weekly_games'],
    ['ranking_groups', 'event_admins'],
    ['ranked_start', 'period_limit', 'refresh_hours'],
    ['mute_enabled', 'at_all_enabled'],
    ['api_enabled', 'api_host', 'api_port'],
  ];

  function fieldInput(f, value) {
    const id = 'cf-' + f.key;
    switch (f.kind) {
      case 'bool':
        return `<label class="switch"><input type="checkbox" id="${id}" ${value ? 'checked' : ''}><span class="slider"></span></label>`;
      case 'int':
        return `<input type="number" id="${id}" value="${esc(value)}" min="${f.min}" max="${f.max}">`;
      case 'lines':
      case 'users': {
        /* 每行后面带上群名 / 昵称备注(保存时 # 之后会被忽略),方便核对填的是哪个群、哪位玩家 */
        const labels = (f.kind === 'lines' ? data.group_labels : data.user_labels) || {};
        const what = f.kind === 'lines' ? '群' : '玩家';
        const text = (value || []).map(g => labels[g] ? `${g}  # ${labels[g]}` : g).join('\n');
        return `<textarea id="${id}" spellcheck="false" placeholder="每行一个${what} openid，# 之后可写备注">${esc(text)}</textarea>`;
      }
      case 'games':
        return `<textarea id="${id}" spellcheck="false" placeholder="每行一个游戏名称">${esc((value || []).join('\n'))}</textarea>`;
      case 'datetime':
        return `<input type="text" id="${id}" value="${esc(value)}" placeholder="如 2026-12-01 20:00" autocomplete="off">`;
      case 'hours':
        return `<input type="text" id="${id}" value="${esc((value || []).join(', '))}">`;
      case 'appid': {
        const opts = (data.bots || []).map(b => `<option value="${esc(b.appid)}">${esc(b.name)}</option>`).join('');
        return `<input type="text" id="${id}" value="${esc(value)}" list="${id}-list" autocomplete="off">`
             + `<datalist id="${id}-list">${opts}</datalist>`;
      }
      case 'secret':
        return `<input type="password" id="${id}" value="${esc(value)}" autocomplete="new-password" spellcheck="false">`;
      default: {
        const ph = f.key === 'lgtbot_api_url' ? ` placeholder="${esc(data.lgtapi_default || '')}"` : '';
        return `<input type="text" id="${id}" value="${esc(value)}"${ph} spellcheck="false">`;
      }
    }
  }

  function extraHelp(f) {
    if (f.key === 'lgtbot_db_path') {
      const db = data.db;
      return `<div class="help">实际路径：<span class="mono">${esc(db.resolved)}</span> `
           + (db.exists ? '<span class="badge ok">存在</span>' : '<span class="badge err">不存在</span>') + '</div>';
    }
    if (f.key === 'next_weekly_games' && data.next_switch) {
      return `<div class="help">${esc(data.next_switch)}</div>`;
    }
    return '';
  }

  function fieldCell(f, value) {
    return `<div class="field"><label class="label" for="cf-${esc(f.key)}">${esc(f.label)}</label>${fieldInput(f, value)}`
         + (f.help ? `<div class="help">${esc(f.help)}</div>` : '')
         + `${extraHelp(f)}<div class="err-msg" id="cf-err-${esc(f.key)}"></div></div>`;
  }

  function renderForm() {
    const v = data.values;
    const byKey = Object.fromEntries(data.schema.map(f => [f.key, f]));
    const rows = LAYOUT.map(r => r.filter(k => byKey[k])).filter(r => r.length);
    const placed = new Set(rows.flat());
    data.schema.forEach(f => { if (!placed.has(f.key)) rows.push([f.key]); });
    document.getElementById('cf-form').innerHTML = rows.map(r =>
      `<div class="form-row cols-${r.length}">${r.map(k => fieldCell(byKey[k], v[k])).join('')}</div>`).join('');
    document.getElementById('cf-warnings').innerHTML = (data.warnings || []).map(w =>
      `<div class="notice warn">${esc(w)}</div>`).join('');
  }

  function renderHelpers() {
    const appBots = data.bots || [];
    const current = String(data.values.lgtbot_appid || '');
    document.getElementById('cf-appbots').innerHTML = appBots.length
      ? '<tr><th>机器人</th><th>appid</th><th></th></tr>'
        + appBots.map(b => `<tr><td>${esc(b.name)}</td><td class="mono">${esc(b.appid)}</td><td class="nowrap">${String(b.appid) === current
            ? '<span class="badge ok">当前</span>'
            : `<button type="button" class="btn small" data-fill="lgtbot_appid" data-value="${esc(b.appid)}">填入</button>`}</td></tr>`).join('')
      : '<tr><td class="empty">主框架里还没有配置机器人</td></tr>';

    const bots = data.seen_bots || [];
    document.getElementById('cf-bots').innerHTML = bots.length
      ? '<tr><th>机器人</th><th>openid（本插件机器人视角）</th><th>最近</th><th></th></tr>'
        + bots.map(b => `<tr><td>${esc(b.name || '（无名）')}</td><td class="mono">${esc(b.openid)}</td>`
          + `<td class="muted nowrap">${esc(b.last)}</td><td><button type="button" class="btn small" data-fill="listen_bot_openid" `
          + `data-value="${esc(b.openid)}">填入</button></td></tr>`).join('')
      : '<tr><td class="empty">还没收到过其他机器人的群消息（需要在群里开启接收全部消息）</td></tr>';

    const groups = data.seen_groups || [];
    document.getElementById('cf-groups').innerHTML = groups.length
      ? '<tr><th>群名</th><th>LGTBot 视角 openid</th><th>最近</th><th></th></tr>'
        + groups.map(g => `<tr><td>${esc(g.name || '（未知群名）')}<div class="mono muted" title="本插件机器人视角">${esc(g.b_gid)}</div></td>`
          + `<td class="mono">${g.union ? esc(g.union) : '<span class="badge warn">未收到 union_group_openid</span>'}</td>`
          + `<td class="muted nowrap">${esc(g.last)}</td><td class="nowrap">${g.union
              ? (g.configured ? '<span class="badge ok">已是排位群</span>'
                 : `<button type="button" class="btn small" data-addgroup="${esc(g.union)}" data-name="${esc(g.name)}">加入排位群</button>`)
              : ''}</td></tr>`).join('')
      : '<tr><td class="empty">还没有记录到群</td></tr>';

    const games = data.seen_games || [];
    document.getElementById('cf-games').innerHTML = games.length
      ? '<tr><th>游戏</th><th class="num">排位群对局</th><th></th></tr>'
        + games.map(g => `<tr><td>${esc(g.game)}</td><td class="num">${fmtNum(g.count)}</td><td class="nowrap">${g.configured
            ? '<span class="badge ok">已是比赛游戏</span>'
            : `<button type="button" class="btn small" data-addgame="${esc(g.game)}">加入比赛游戏</button>`} ${g.weekly
            ? '<span class="badge accent">本周游戏</span>'
            : `<button type="button" class="btn small" data-addgame="${esc(g.game)}" data-weekly="1">加入本周游戏</button>`}</td></tr>`).join('')
      : '<tr><td class="empty">排位群里还没有对局记录</td></tr>';
  }

  function collect() {
    const out = {};
    for (const f of data.schema) {
      const el = document.getElementById('cf-' + f.key);
      if (!el) continue;
      out[f.key] = f.kind === 'bool' ? el.checked : el.value;
    }
    return out;
  }

  async function load() {
    data = await getJSON('/config');
    renderForm();
    renderHelpers();
    document.getElementById('cf-state').textContent = '';
  }

  async function save() {
    const btn = document.getElementById('cf-save');
    btn.disabled = true;
    document.querySelectorAll('#cf-form .err-msg').forEach(el => { el.textContent = ''; });
    try {
      const res = await postJSON('/config', {values: collect()});
      if (!res.ok) {
        const errs = res.errors || {};
        Object.entries(errs).forEach(([k, msg]) => {
          const el = document.getElementById('cf-err-' + k);
          if (el) el.textContent = msg;
        });
        toast('保存失败：' + (errs._ || '有字段不合法，请检查标红的项'), true);
        return;
      }
      toast('配置已保存并生效');
      await load();
    } catch (e) {
      toast('保存失败：' + e.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  document.getElementById('cf-save').addEventListener('click', save);
  document.getElementById('cf-reset').addEventListener('click', () => loadTab('config'));
  document.getElementById('tab-config').addEventListener('click', e => {
    const fill = e.target.closest('[data-fill]');
    if (fill) {
      const el = document.getElementById('cf-' + fill.dataset.fill);
      if (el) { el.value = fill.dataset.value; el.focus(); }
      document.getElementById('cf-state').textContent = '已填入，记得保存';
      return;
    }
    const add = e.target.closest('[data-addgroup]');
    if (add) {
      const ta = document.getElementById('cf-ranking_groups');
      const lines = ta.value.split('\n').map(s => s.trim()).filter(Boolean);
      if (!lines.some(l => l.split('#')[0].trim() === add.dataset.addgroup)) {
        lines.push(add.dataset.addgroup + (add.dataset.name ? '  # ' + add.dataset.name : ''));
        ta.value = lines.join('\n');
      }
      document.getElementById('cf-state').textContent = '已加入排位群列表，记得保存';
      return;
    }
    const addGame = e.target.closest('[data-addgame]');
    if (addGame) {
      const name = addGame.dataset.addgame;
      const key = s => s.split('#')[0].trim().toLowerCase();
      const append = id => {
        const ta = document.getElementById(id);
        const lines = ta.value.split('\n').map(s => s.trim()).filter(Boolean);
        if (lines.some(l => key(l) === key(name))) return false;
        ta.value = lines.concat(name).join('\n');
        return true;
      };
      if (addGame.dataset.weekly) {
        append('cf-weekly_games');
        // 本周游戏也得是比赛游戏才计入排位赛,顺手补进比赛游戏
        const alsoRanked = append('cf-ranking_games');
        document.getElementById('cf-state').textContent = alsoRanked ? '已加入本周游戏（同时加入比赛游戏），记得保存' : '已加入本周游戏，记得保存';
      } else {
        append('cf-ranking_games');
        document.getElementById('cf-state').textContent = '已加入比赛游戏，记得保存';
      }
    }
  });

  TABS.config = {load};
})();
