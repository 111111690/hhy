/* PriceLens 前端：无第三方依赖，SVG 图表 + SSE 现场采集 */
(() => {
  'use strict';

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  const PLAT = {
    jd: { name: '京东', short: 'JD', color: '#E5484D' },
    taobao: { name: '淘宝', short: 'TB', color: '#F2A93B' },
    pdd: { name: '拼多多', short: 'PDD', color: '#8B5CF6' },
  };
  const PLAT_ORDER = ['jd', 'taobao', 'pdd'];
  const STAGE_ORDER = ['fetch', 'clean', 'cluster', 'score', 'render'];
  const STAGE_LABEL = { fetch: '采集', clean: '清洗', cluster: '聚类', score: '评分', render: '可视化' };
  const STAGE_GROUP = {
    init: 'fetch', fetch: 'fetch', clean: 'clean', cluster: 'cluster',
    history: 'cluster', score: 'score', render: 'render', done: 'render',
  };
  const STAGE_TEXT = {
    init: 'INIT', fetch: 'FETCH', clean: 'CLEAN', cluster: 'CLUSTER',
    history: 'STORE', score: 'SCORE', render: 'RENDER', done: 'DONE',
  };
  const TAG_CLASS = {
    '全网最低': 'hot', '性价比TOP3': 'value', '降价中': 'drop',
    '历史低价': 'low', '平台价差': 'spread', '高销量': 'volume', '口碑好': 'rate',
  };

  const state = {
    data: null,
    sort: 'price',
    filter: 'all',
    expandedId: null,
    hiddenSeries: new Set(),
    running: false,
    logQueue: [],
    logTimer: null,
    pendingResult: null,
    onDrained: null,
    fallbackMode: false,
    stageIndex: -1,
    sse: null,
  };

  const esc = (value) => String(value ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

  const money = (value) => {
    if (value == null || Number.isNaN(Number(value))) return '—';
    const n = Number(value);
    return '¥' + (Number.isInteger(n) ? n.toLocaleString('zh-CN') : n.toFixed(2));
  };
  const axisMoney = (value) => {
    if (value >= 10000) return '¥' + (value / 1000).toFixed(0) + 'k';
    if (value >= 1000) return '¥' + (value / 1000).toFixed(1) + 'k';
    return '¥' + Math.round(value);
  };
  const count = (value) => {
    const n = Number(value) || 0;
    if (n >= 100000000) return (n / 100000000).toFixed(1) + '亿';
    if (n >= 10000) return (n / 10000).toFixed(1) + '万';
    if (n >= 1000) return (n / 1000).toFixed(1) + '千';
    return String(n);
  };
  const pct = (value, digits = 1) => `${Number(value || 0).toFixed(digits)}%`;
  const ellipsis = (text, length) => {
    const str = String(text || '');
    return str.length > length ? str.slice(0, length - 1) + '…' : str;
  };
  const nowTime = () => new Date().toLocaleTimeString('zh-CN', { hour12: false });

  /* ---------------- 基础渲染 ---------------- */

  function renderStats() {
    const d = state.data;
    if (!d) return;
    const s = d.stats;
    const cards = [
      {
        feature: true,
        label: '最低到手价',
        value: money(s.min_price),
        foot: `覆盖 ${s.platform_count} 个平台 / ${s.cluster_count} 个商品簇`,
      },
      {
        label: '价格中位数',
        value: money(s.median_price),
        foot: `均价 ${money(s.avg_price)} · 最高 ${money(s.max_price)}`,
      },
      {
        label: '有效报价',
        value: String(s.valid_count),
        foot: `原始 ${s.raw_count} · 去重 ${s.removed_dup} · 异常 ${s.invalid_price}`,
      },
      {
        label: '样本累计销量',
        value: count(s.total_sales),
        foot: `销量最高：${s.best_seller || '—'}`,
      },
      {
        label: '同款最大价差',
        value: pct(s.max_spread),
        foot: `${s.cheapest_platform || '—'} 同款中位价最低`,
      },
    ];
    $('#stats').innerHTML = cards.map(c => `
      <div class="stat${c.feature ? ' feature' : ''}">
        <div class="stat-label">${esc(c.label)}</div>
        <div class="stat-value tnum">${esc(c.value)}</div>
        <div class="stat-foot">${esc(c.foot)}</div>
        ${c.feature ? '<span class="accent-line"></span>' : ''}
      </div>`).join('');
  }

  function viewRows() {
    const clusters = state.data?.clusters || [];
    const rows = clusters.map(cluster => {
      const offers = state.filter === 'all'
        ? cluster.offers
        : cluster.offers.filter(o => o.platform === state.filter);
      if (!offers.length) return null;
      const best = offers.reduce((a, b) => ((a.price ?? Infinity) <= (b.price ?? Infinity) ? a : b));
      return {
        cluster,
        offers: [...offers].sort((a, b) => (a.price ?? 0) - (b.price ?? 0)),
        best,
        price: best.price,
        sales: offers.reduce((sum, o) => sum + (o.sales || 0), 0),
        rating: Math.max(...offers.map(o => o.rating || 0)),
      };
    }).filter(Boolean);

    const sorters = {
      price: (a, b) => a.price - b.price,
      sales: (a, b) => b.sales - a.sales,
      rating: (a, b) => b.rating - a.rating,
      score: (a, b) => b.cluster.value_score - a.cluster.value_score,
    };
    rows.sort(sorters[state.sort] || sorters.price);
    return rows;
  }

  function tagHtml(tag) {
    return `<span class="tag ${TAG_CLASS[tag] || ''}">${esc(tag)}</span>`;
  }

  function sparkline(history, down) {
    if (!history || history.length < 2) return '<span style="color:var(--faint);font-size:10px">—</span>';
    const w = 64, h = 23, pad = 2;
    const prices = history.map(p => p.price).filter(v => v != null);
    if (prices.length < 2) return '—';
    const min = Math.min(...prices), max = Math.max(...prices);
    const span = max - min || 1;
    const points = prices.map((v, i) => {
      const x = pad + (i / (prices.length - 1)) * (w - pad * 2);
      const y = pad + (1 - (v - min) / span) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });
    const color = down == null ? '#8C9096' : down ? '#0B7A5B' : '#C4380D';
    const last = points[points.length - 1].split(',');
    return `<svg class="spark" viewBox="0 0 ${w} ${h}" aria-hidden="true">
      <polyline points="${points.join(' ')}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"></polyline>
      <circle cx="${last[0]}" cy="${last[1]}" r="1.9" fill="${color}"></circle>
    </svg>`;
  }

  function historyDelta(history) {
    if (!history || history.length < 2) return { pct: 0, down: null };
    const first = history[0].price;
    const last = history[history.length - 1].price;
    if (!first) return { pct: 0, down: null };
    const change = ((last - first) / first) * 100;
    return { pct: change, down: change < -0.05 ? true : change > 0.05 ? false : null };
  }

  function drawerHtml(row) {
    const cluster = row.cluster;
    return `<tr class="offer-drawer"><td colspan="10"><div class="drawer-inner">
      <div class="drawer-head">
        <span>同款 ${cluster.offers.length} 家报价 · 价差 ${pct(cluster.spread_pct)} · 按到手价排序</span>
        <span>${esc(cluster.brand)} ${esc(cluster.model)}</span>
      </div>
      <div class="offer-grid">
        ${row.offers.map(offer => {
          const p = PLAT[offer.platform] || { name: offer.platform, color: '#999' };
          const isBest = offer.price === cluster.min_price;
          return `<div class="offer-card${isBest ? ' best' : ''}">
            ${isBest ? '<span class="offer-best-tag">同款最低</span>' : ''}
            <div class="offer-card-top">
              <span class="plat ${esc(offer.platform)}"><span class="dot"></span>${esc(p.name)}</span>
              <span class="offer-price">${money(offer.price)}${offer.original_price && offer.original_price > offer.price ? `<s>${money(offer.original_price)}</s>` : ''}</span>
            </div>
            <div class="offer-shop" title="${esc(offer.shop)}">${esc(offer.shop || '平台店铺')}</div>
            <div class="offer-stats">
              <span>销量 ${count(offer.sales)}</span>
              <span>评分 ${Number(offer.rating || 0).toFixed(1)}</span>
              <span>店铺 ${Number(offer.shop_score || 0).toFixed(2)}</span>
            </div>
            ${offer.coupon ? `<div class="price-note">${esc(offer.coupon)}</div>` : ''}
            <a class="offer-link" href="${esc(offer.url)}" target="_blank" rel="noopener noreferrer">打开 →</a>
          </div>`;
        }).join('')}
      </div>
    </div></td></tr>`;
  }

  function renderTable() {
    if (!state.data) return;
    const rows = viewRows();
    const body = $('#tableBody');
    const filterName = state.filter === 'all' ? '全部平台' : PLAT[state.filter].name;
    $('#tableCount').textContent = `${String(rows.length).padStart(2, '0')} ROWS`;
    $('#tableSub').textContent = state.filter === 'all'
      ? '按到手价从低到高排序 · 点击行尾按钮展开各平台报价'
      : `当前仅看${filterName}报价 · 排序仍在所选口径下计算`;
    $('#tableFoot').textContent = `${filterName} · ${rows.length} 个商品簇 / ${rows.reduce((s, r) => s + r.offers.length, 0)} 条报价 · 到手价不含运费`;

    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="10"><div class="empty-state">当前筛选下没有报价，请切换平台或重新采集。</div></td></tr>';
      return;
    }

    body.innerHTML = rows.map((row, index) => {
      const c = row.cluster;
      const best = row.best;
      const p = PLAT[best.platform] || { name: best.platform };
      const tags = c.tags.slice(0, 3).map(tagHtml).join('');
      const delta = historyDelta(best.history);
      const deltaClass = delta.down === true ? 'down' : delta.down === false ? 'up' : 'flat';
      const deltaText = delta.down == null ? '持平' : `${delta.pct > 0 ? '+' : ''}${delta.pct.toFixed(1)}%`;
      const expanded = state.expandedId === c.id;
      return `<tr class="row-main${expanded ? ' expanded' : ''}" data-cluster="${esc(c.id)}">
        <td><span class="rank">${String(index + 1).padStart(2, '0')}</span></td>
        <td class="product-cell">
          <div class="product-title" title="${esc(c.title)}">${esc(c.title)}</div>
          <div class="product-meta">
            <span class="brand">${esc(c.brand || '—')}</span><span>·</span><span>${esc(c.category || '商品')}</span>
            <span>·</span><span>${row.offers.length} 家报价</span>
            ${tags}
          </div>
        </td>
        <td><span class="plat ${esc(best.platform)}"><span class="dot"></span>${esc(p.name)}</span></td>
        <td class="num">
          <div><span class="price-now">${money(row.price)}</span>${best.original_price && best.original_price > best.price ? `<s class="price-orig">${money(best.original_price)}</s>` : ''}</div>
          ${best.coupon ? `<div class="price-note">${esc(best.coupon)}</div>` : ''}
        </td>
        <td class="num"><span class="spread-cell${c.spread_pct >= 8 ? ' wide' : ''}">${c.spread_pct ? pct(c.spread_pct) : '—'}</span></td>
        <td class="num"><span class="sub-num">${count(row.sales)}<small>样本销量</small></span></td>
        <td class="num"><span class="sub-num">${Number(row.rating || 0).toFixed(1)}<small>5 分制</small></span></td>
        <td class="num">
          <div class="score-wrap">
            <span class="score-num">${Math.round(c.value_score)}</span>
            <span class="score-bar"><i style="width:${Math.min(100, Math.max(0, c.value_score))}%"></i></span>
          </div>
        </td>
        <td class="trend-cell">
          ${sparkline(best.history, delta.down)}
          <div class="trend-delta ${deltaClass}">${deltaText} / 30d</div>
        </td>
        <td>
          <div style="display:flex;align-items:center;gap:5px;justify-content:flex-end">
            <a class="link-btn" href="${esc(best.url)}" target="_blank" rel="noopener noreferrer">查看</a>
            <button class="expand-btn" data-expand="${esc(c.id)}" aria-label="展开各平台报价" aria-expanded="${expanded}">
              <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m6 9 6 6 6-6"/></svg>
            </button>
          </div>
        </td>
      </tr>${expanded ? drawerHtml(row) : ''}`;
    }).join('');
  }

  function renderRecommendations() {
    const d = state.data;
    if (!d) return;
    const recs = d.recommendations || [];
    $('#recList').innerHTML = recs.map(rec => {
      const p = PLAT[rec.platform] || { name: rec.platform };
      return `<button class="rec" data-kind="${esc(rec.key)}" data-rec="${esc(rec.cluster_id)}" type="button">
        <div class="rec-top">
          <span class="rec-label">${esc(rec.label)}</span>
          <span class="rec-score">${Math.round(rec.score)} 分</span>
        </div>
        <div class="rec-title">${esc(rec.title)}</div>
        <div class="rec-bottom">
          <span class="rec-price">${money(rec.price)}</span>
          <span class="rec-plat">@ ${esc(p.name)}</span>
        </div>
        <div class="rec-reason">${esc(rec.reason)}</div>
      </button>`;
    }).join('');
    $('#recFoot').innerHTML = `综合评分基于本次 <b>${d.stats.valid_count}</b> 条有效报价，仅用于辅助判断，不构成购买建议。`;
  }

  function renderClusters() {
    const d = state.data;
    if (!d) return;
    const list = [...d.clusters]
      .filter(c => c.offers.length > 1)
      .sort((a, b) => b.spread_pct - a.spread_pct)
      .slice(0, 6);
    $('#clusterSummary').textContent = list.length
      ? `${list.length} 组同款 · 最大 ${pct(Math.max(...list.map(c => c.spread_pct)))}`
      : '暂无可比同款';
    $('#clusterGrid').innerHTML = list.map(cluster => {
      const offers = [...cluster.offers].sort((a, b) => a.price - b.price);
      const best = offers[0];
      const save = offers[offers.length - 1].price - best.price;
      return `<div class="cluster-item">
        <div class="cluster-title">
          <div class="cluster-name" title="${esc(cluster.title)}">${esc(cluster.title)}</div>
          <span class="spread-badge${cluster.spread_pct < 5 ? ' low' : ''}">价差 ${pct(cluster.spread_pct)}</span>
        </div>
        <div class="offer-chips">
          ${offers.map(o => {
            const p = PLAT[o.platform] || { name: o.platform, color: '#999' };
            return `<span class="offer-chip${o.id === best.id ? ' win' : ''}">
              <span class="dot" style="background:${p.color}"></span>${esc(p.name)} ${money(o.price)}
            </span>`;
          }).join('')}
          <span class="cluster-save">最低省 ${money(save)}</span>
        </div>
      </div>`;
    }).join('');
  }

  function renderSummary() {
    const d = state.data;
    if (!d) return;
    const s = d.stats;
    const meta = d.meta || {};
    const platforms = (meta.platforms || []).map(p => PLAT[p]?.name || p).join(' / ');
    const rows = [
      ['关键词', d.keyword],
      ['数据源', meta.source_used === 'live' ? 'LIVE 实时采集' : 'DEMO 模拟数据'],
      ['请求平台', platforms || '—'],
      ['采集规模', `每平台 ${meta.per_platform || '—'} 条 · 原始 ${s.raw_count} 条`],
      ['清洗结果', `有效 ${s.valid_count} · 去重 ${s.removed_dup} · 异常 ${s.invalid_price}`],
      ['商品簇', `${s.cluster_count} 个 · 多平台同款 ${d.clusters.filter(c => c.offers.length > 1).length} 组`],
      ['历史库', `${meta.history_days || 0} 天价格快照`],
      ['排序口径', '到手价升序（最低价优先）'],
      ['执行耗时', `${meta.elapsed_ms || 0} ms`],
    ];
    $('#summaryList').innerHTML = rows.map(([k, v]) => `
      <div class="summary-row"><span class="k">${esc(k)}</span><span class="v" title="${esc(v)}">${esc(v)}</span></div>`).join('');
    $('#summarySource').textContent = (meta.source_used || 'demo').toUpperCase();
    $('#summaryTime').textContent = d.generated_at || '';
  }

  function renderMeta() {
    const d = state.data;
    if (!d) return;
    const isDemo = d.meta?.source_used !== 'live';
    const dot = $('#statusDot');
    dot.className = 'status-dot ' + (isDemo ? 'demo' : 'live');
    $('#sourceLabel').textContent = isDemo ? 'DEMO SOURCE' : 'LIVE SOURCE';
    const pill = $('#metaPill');
    pill.textContent = isDemo ? '示例结果' : '实时结果';
    pill.className = 'demo-pill' + (isDemo ? '' : ' live');
    $('#metaText').textContent = `${d.keyword} · ${d.generated_at} · ${d.stats.cluster_count} 个商品簇 / ${d.stats.valid_count} 条有效报价 · 点击「现场采集」重新运行`;
    $('#trendRange').textContent = '近 30 天';
    $('#trendNote').textContent = d.trend?.note || '';
  }

  /* ---------------- SVG 图表 ---------------- */

  function tipNode(box) {
    let tip = $('.chart-tip', box);
    if (!tip) {
      tip = document.createElement('div');
      tip.className = 'chart-tip';
      box.appendChild(tip);
    }
    return tip;
  }

  function showTip(box, html, x, y) {
    const tip = tipNode(box);
    tip.innerHTML = html;
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
    tip.style.transform = 'translate(-50%, -100%)';
    tip.classList.add('show');
  }
  function hideTip(box) {
    const tip = $('.chart-tip', box);
    if (tip) tip.classList.remove('show');
  }
  const tipRow = (color, label, value) =>
    `<div class="tip-row"><span><i class="tip-dot" style="background:${color}"></i> ${esc(label)}</span><b>${esc(value)}</b></div>`;

  function renderTrend() {
    const box = $('#trendBox');
    const d = state.data?.trend;
    if (!d || !d.labels || !d.labels.length) {
      box.innerHTML = '<div class="empty-state">暂无价格历史</div>';
      return;
    }
    const labels = d.labels, n = labels.length;
    const visible = d.series.filter(s => !state.hiddenSeries.has(s.cluster_id));
    const showAvg = !state.hiddenSeries.has('__avg__');
    const W = 840, H = 326, ml = 58, mr = 20, mt = 18, mb = 36;

    const values = [];
    visible.forEach(s => s.data.forEach(v => { if (v != null) values.push(v); }));
    if (showAvg) d.platform_avg.forEach(v => { if (v != null) values.push(v); });
    if (!values.length) {
      box.innerHTML = '<div class="empty-state">所有序列已隐藏，点击图例恢复显示</div>';
      return;
    }
    let min = Math.min(...values), max = Math.max(...values);
    const pad = Math.max((max - min) * 0.14, 6);
    min = Math.max(0, min - pad); max += pad;
    const x = i => ml + (n <= 1 ? 0 : (i / (n - 1)) * (W - ml - mr));
    const y = v => mt + (1 - (v - min) / (max - min || 1)) * (H - mt - mb);
    const yTicks = Array.from({ length: 4 }, (_, i) => min + (max - min) * i / 3);

    const pathOf = data => {
      let path = '', started = false;
      data.forEach((v, i) => {
        if (v == null) { started = false; return; }
        path += `${started ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)} `;
        started = true;
      });
      return path;
    };

    const grid = yTicks.map(v => `
      <line class="grid-line" x1="${ml}" y1="${y(v)}" x2="${W - mr}" y2="${y(v)}"></line>
      <text class="axis-label" x="${ml - 8}" y="${y(v) + 3}" text-anchor="end">${axisMoney(v)}</text>`).join('');
    const xStep = Math.max(1, Math.ceil(n / 5));
    const xLabels = labels.map((label, i) => (i % xStep === 0 || i === n - 1)
      ? `<text class="axis-label" x="${x(i)}" y="${H - mb + 16}" text-anchor="middle">${esc(label.slice(5))}</text>` : '').join('');

    const paths = visible.map(s => `
      <path d="${pathOf(s.data)}" fill="none" stroke="${s.color}" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"></path>`).join('');
    const avgPath = showAvg
      ? `<path d="${pathOf(d.platform_avg)}" fill="none" stroke="#A9A294" stroke-width="1.4" stroke-dasharray="4 4" opacity=".9"></path>` : '';

    box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="30 日价格趋势">
      ${grid}${xLabels}
      <line class="axis-line" x1="${ml}" y1="${H - mb}" x2="${W - mr}" y2="${H - mb}"></line>
      ${avgPath}${paths}
      <line id="trendGuide" x1="0" y1="${mt}" x2="0" y2="${H - mb}" stroke="#BDB6A7" stroke-width="1" stroke-dasharray="2 3" opacity="0"></line>
      <g id="trendDots"></g>
      <rect id="trendOverlay" x="${ml}" y="${mt}" width="${W - ml - mr}" height="${H - mt - mb}" fill="transparent"></rect>
    </svg>`;

    const svg = $('svg', box);
    const overlay = $('#trendOverlay', svg);
    const guide = $('#trendGuide', svg);
    const dotsGroup = $('#trendDots', svg);
    const tip = tipNode(box);

    overlay.addEventListener('mousemove', event => {
      const rect = svg.getBoundingClientRect();
      const px = ((event.clientX - rect.left) / rect.width) * W;
      const ratio = Math.max(0, Math.min(1, (px - ml) / (W - ml - mr)));
      const index = Math.round(ratio * (n - 1));
      const gx = x(index);
      guide.setAttribute('x1', gx);
      guide.setAttribute('x2', gx);
      guide.setAttribute('opacity', '1');

      const rows = [];
      let dots = '';
      visible.forEach(s => {
        const v = s.data[index];
        if (v == null) return;
        dots += `<circle cx="${gx}" cy="${y(v)}" r="3.4" fill="${s.color}" stroke="#FFFDF8" stroke-width="1.4"></circle>`;
        rows.push(tipRow(s.color, s.name, money(v)));
      });
      if (showAvg && d.platform_avg[index] != null) {
        dots += `<circle cx="${gx}" cy="${y(d.platform_avg[index])}" r="3" fill="#A9A294" stroke="#FFFDF8" stroke-width="1.3"></circle>`;
        rows.push(tipRow('#A9A294', '全平台均价', money(d.platform_avg[index])));
      }
      dotsGroup.innerHTML = dots;
      const left = svg.offsetLeft + (gx / W) * svg.clientWidth;
      const top = svg.offsetTop + 12;
      showTip(box, `<div class="tip-title">${esc(labels[index])}</div>${rows.join('')}`, left, top);
    });
    overlay.addEventListener('mouseleave', () => {
      guide.setAttribute('opacity', '0');
      dotsGroup.innerHTML = '';
      hideTip(box);
    });
  }

  function renderTrendLegend() {
    const d = state.data?.trend;
    if (!d) return;
    const items = d.series.map(s =>
      `<button data-series="${esc(s.cluster_id)}" class="${state.hiddenSeries.has(s.cluster_id) ? 'off' : ''}">
        <i class="line" style="background:${s.color}"></i>${esc(ellipsis(s.name, 18))}
      </button>`).join('');
    $('#trendLegend').innerHTML = items +
      `<button data-series="__avg__" class="${state.hiddenSeries.has('__avg__') ? 'off' : ''}">
        <i class="line" style="background:repeating-linear-gradient(90deg,#A9A294 0 3px,transparent 3px 5px)"></i>全平台均价
      </button>`;
  }

  function renderPlatformChart() {
    const box = $('#platformBox');
    const stats = state.data?.platform_stats || [];
    if (!stats.length) {
      box.innerHTML = '<div class="empty-state">暂无平台数据</div>';
      return;
    }
    const W = 430, H = 306, ml = 58, mr = 24, mt = 34, mb = 34;
    const maxPrice = Math.max(...stats.map(s => s.max)) * 1.06;
    const x = v => ml + (v / maxPrice) * (W - ml - mr);
    const rowH = (H - mt - mb) / stats.length;
    const ticks = Array.from({ length: 4 }, (_, i) => (maxPrice / 3) * i);

    const grid = ticks.map(v => `
      <line class="grid-line" x1="${x(v)}" y1="${mt - 8}" x2="${x(v)}" y2="${H - mb}"></line>
      <text class="axis-label" x="${x(v)}" y="${H - mb + 15}" text-anchor="middle">${axisMoney(v)}</text>`).join('');

    const rows = stats.map((s, i) => {
      const cy = mt + rowH * i + rowH / 2;
      const color = PLAT[s.key]?.color || '#999';
      return `<g class="platform-row" data-index="${i}">
        <text class="bar-label" x="${ml - 12}" y="${cy - 4}" text-anchor="end" style="font-size:11px;fill:#15181D">${esc(s.name)}</text>
        <text class="axis-label" x="${ml - 12}" y="${cy + 9}" text-anchor="end">${s.count} 条</text>
        <line x1="${x(s.min)}" y1="${cy}" x2="${x(s.max)}" y2="${cy}" stroke="${color}" stroke-width="8" stroke-linecap="round" opacity=".78"></line>
        <circle cx="${x(s.median)}" cy="${cy}" r="4.6" fill="#FFFDF8" stroke="${color}" stroke-width="2"></circle>
        <text class="bar-label" x="${x(s.min) - 5}" y="${cy + 3}" text-anchor="end" style="font-size:10px">${money(s.min)}</text>
        <text class="bar-label" x="${x(s.max) + 5}" y="${cy + 3}" style="font-size:10px">${money(s.max)}</text>
        <text class="bar-label" x="${W - mr}" y="${cy + 24}" text-anchor="end" style="font-size:9.5px;fill:#A9A294">最低价 ${s.win_count} 次</text>
      </g>`;
    }).join('');

    box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="平台价格带">${grid}${rows}
      <line class="axis-line" x1="${ml}" y1="${H - mb}" x2="${W - mr}" y2="${H - mb}"></line>
    </svg>`;

    const svg = $('svg', box);
    $$('.platform-row', svg).forEach(group => {
      group.style.cursor = 'pointer';
      group.addEventListener('mousemove', event => {
        const s = stats[Number(group.dataset.index)];
        const rect = svg.getBoundingClientRect();
        const left = event.clientX - rect.left;
        const top = event.clientY - rect.top - 8;
        showTip(box,
          `<div class="tip-title">${esc(s.name)}</div>` +
          tipRow(PLAT[s.key]?.color || '#999', '中位价', money(s.median)) +
          tipRow(PLAT[s.key]?.color || '#999', '均价', money(s.avg)) +
          tipRow(PLAT[s.key]?.color || '#999', '最低价命中', `${s.win_count} 次`),
          left, top);
      });
      group.addEventListener('mouseleave', () => hideTip(box));
    });
  }

  function renderScatter() {
    const box = $('#scatterBox');
    const points = state.data?.scatter || [];
    if (!points.length) {
      box.innerHTML = '<div class="empty-state">暂无象限数据</div>';
      return;
    }
    const W = 600, H = 312, ml = 50, mr = 18, mt = 18, mb = 38;
    const prices = points.map(p => p.price);
    const sales = points.map(p => Math.max(p.sales, 1));
    const minP = Math.min(...prices), maxP = Math.max(...prices);
    const padP = Math.max((maxP - minP) * 0.1, 5);
    const x = v => ml + ((v - (minP - padP)) / ((maxP + padP) - (minP - padP))) * (W - ml - mr);
    const minS = Math.log10(Math.min(...sales)), maxS = Math.log10(Math.max(...sales));
    const padS = Math.max((maxS - minS) * 0.12, 0.05);
    const y = v => mt + (1 - (Math.log10(Math.max(v, 1)) - (minS - padS)) / ((maxS + padS) - (minS - padS))) * (H - mt - mb);

    const xTicks = Array.from({ length: 4 }, (_, i) => minP - padP + ((maxP + padP) - (minP - padP)) * i / 3);
    const yTickVals = [1000, 5000, 10000, 50000, 100000, 500000]
      .filter(v => Math.log10(v) >= minS - padS && Math.log10(v) <= maxS + padS);
    const ticks = (yTickVals.length >= 2 ? yTickVals : [Math.pow(10, minS), Math.pow(10, maxS)]);

    const medPrice = [...prices].sort((a, b) => a - b)[Math.floor(prices.length / 2)];
    const medSales = [...sales].sort((a, b) => a - b)[Math.floor(sales.length / 2)];
    const grid = xTicks.map(v => `
      <line class="grid-line" x1="${x(v)}" y1="${mt}" x2="${x(v)}" y2="${H - mb}"></line>
      <text class="axis-label" x="${x(v)}" y="${H - mb + 15}" text-anchor="middle">${axisMoney(v)}</text>`).join('')
      + ticks.map(v => `
      <line class="grid-line" x1="${ml}" y1="${y(v)}" x2="${W - mr}" y2="${y(v)}"></line>
      <text class="axis-label" x="${ml - 7}" y="${y(v) + 3}" text-anchor="end">${count(v)}</text>`).join('');

    const dots = points.slice().sort((a, b) => a.sales - b.sales).map((p, i) => {
      const color = PLAT[p.platform]?.color || '#999';
      const r = 4.8 + Math.max(0, (p.rating - 4.2)) * 6;
      return `<circle class="scatter-dot" data-id="${esc(p.id)}" cx="${x(p.price)}" cy="${y(p.sales)}" r="${r.toFixed(1)}"
        fill="${color}" fill-opacity=".72" stroke="#FFFDF8" stroke-width="1.4" style="cursor:pointer"></circle>`;
    }).join('');

    const top = points.slice().sort((a, b) => b.score - a.score).slice(0, 3);
    // 标签避让：优先放右侧，逐组尝试候选位置，避免气泡标签互相覆盖
    const boxes = [
      { x: ml + 4, y: mt + 1, w: 72, h: 13 },
      { x: W - mr - 76, y: mt + 1, w: 72, h: 13 },
      { x: ml + 4, y: H - mb - 15, w: 72, h: 13 },
      { x: W - mr - 76, y: H - mb - 15, w: 72, h: 13 },
    ];
    const hits = box => boxes.some(b => box.x < b.x + b.w && box.x + box.w > b.x && box.y < b.y + b.h && box.y + box.h > b.y);
    const textWidth = text => Array.from(text)
      .reduce((width, ch) => width + (/[\u3000-\u9fff\uff00-\uffef]/.test(ch) ? 9.6 : 5.8), 0) + 2;
    const labels = top.map(p => {
      const text = ellipsis(p.name, 12);
      const textW = textWidth(text);
      const cx = x(p.price), cy = y(p.sales);
      const candidates = [
        { x: cx + 8, y: cy - 7 },
        { x: cx + 8, y: cy + 14 },
        { x: cx - textW - 8, y: cy - 7 },
        { x: cx - textW - 8, y: cy + 14 },
        { x: cx - textW / 2, y: cy - 12 },
        { x: cx - textW / 2, y: cy + 18 },
      ];
      let chosen = candidates.find(c => {
        if (c.x < ml + 2 || c.x + textW > W - mr - 2 || c.y - 9 < mt + 1 || c.y + 2 > H - mb - 2) return false;
        return !hits({ x: c.x - 2, y: c.y - 9, w: textW + 4, h: 13 });
      });
      if (!chosen) {
        chosen = candidates[0];
        if (chosen.x + textW > W - mr - 2) chosen = { x: cx - textW - 8, y: cy - 7 };
        chosen.x = Math.max(ml + 2, Math.min(W - mr - textW - 2, chosen.x));
        chosen.y = Math.max(mt + 10, Math.min(H - mb - 3, chosen.y));
      }
      boxes.push({ x: chosen.x - 2, y: chosen.y - 9, w: textW + 4, h: 13 });
      return `<text x="${chosen.x}" y="${chosen.y}" class="scatter-label">${esc(text)}</text>`;
    }).join('');

    box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="价格销量象限">
      ${grid}
      <line x1="${ml}" y1="${H - mb}" x2="${W - mr}" y2="${H - mb}" class="axis-line"></line>
      <line x1="${x(medPrice)}" y1="${mt}" x2="${x(medPrice)}" y2="${H - mb}" stroke="#D8D1C2" stroke-width="1" stroke-dasharray="3 4"></line>
      <line x1="${ml}" y1="${y(medSales)}" x2="${W - mr}" y2="${y(medSales)}" stroke="#D8D1C2" stroke-width="1" stroke-dasharray="3 4"></line>
      <text class="quadrant-label" x="${ml + 6}" y="${mt + 12}">低价 · 高销</text>
      <text class="quadrant-label" x="${W - mr - 6}" y="${mt + 12}" text-anchor="end">高价 · 高销</text>
      <text class="quadrant-label" x="${ml + 6}" y="${H - mb - 7}">低价 · 低销</text>
      <text class="quadrant-label" x="${W - mr - 6}" y="${H - mb - 7}" text-anchor="end">高价 · 低销</text>
      ${dots}${labels}
    </svg>`;

    const svg = $('svg', box);
    $$('.scatter-dot', svg).forEach(circle => {
      circle.addEventListener('mouseenter', event => {
        circle.setAttribute('fill-opacity', '1');
        const p = points.find(item => item.id === circle.dataset.id);
        if (!p) return;
        const rect = svg.getBoundingClientRect();
        const pcolor = PLAT[p.platform]?.color || '#999';
        showTip(box,
          `<div class="tip-title">${esc(ellipsis(p.title, 30))}</div>` +
          tipRow(pcolor, '到手价', money(p.price)) +
          tipRow(pcolor, '样本销量', count(p.sales)) +
          tipRow(pcolor, '商品评分', Number(p.rating).toFixed(1)) +
          tipRow(pcolor, '性价比分', String(Math.round(p.score))),
          event.clientX - rect.left, event.clientY - rect.top - 10);
      });
      circle.addEventListener('mouseleave', () => {
        circle.setAttribute('fill-opacity', '.72');
        hideTip(box);
      });
    });
  }

  function renderBands() {
    const box = $('#bandBox');
    const buckets = state.data?.price_bands?.buckets || [];
    if (!buckets.length) {
      box.innerHTML = '<div class="empty-state">暂无分布数据</div>';
      return;
    }
    const W = 470, H = 304, ml = 34, mr = 14, mt = 22, mb = 40;
    const maxTotal = Math.max(...buckets.map(b => b.total), 1);
    const innerW = W - ml - mr;
    const gap = innerW / buckets.length;
    const barW = gap * 0.56;
    const y = v => H - mb - (v / maxTotal) * (H - mt - mb);
    const ticks = Array.from({ length: 4 }, (_, i) => maxTotal * i / 3);

    const grid = ticks.map(v => `
      <line class="grid-line" x1="${ml}" y1="${y(v)}" x2="${W - mr}" y2="${y(v)}"></line>
      <text class="axis-label" x="${ml - 6}" y="${y(v) + 3}" text-anchor="end">${Math.round(v)}</text>`).join('');

    const bars = buckets.map((b, i) => {
      const cx = ml + gap * i + gap / 2;
      let acc = 0;
      const segments = PLAT_ORDER.map(key => {
        const value = b[key] || 0;
        if (!value) return '';
        const y1 = y(acc), y2 = y(acc + value);
        acc += value;
        return `<rect x="${cx - barW / 2}" y="${y2}" width="${barW}" height="${Math.max(1, y1 - y2)}"
          fill="${PLAT[key].color}" fill-opacity=".82" data-band="${i}" data-platform="${key}" style="cursor:pointer"></rect>`;
      }).join('');
      return `<g>
        ${segments}
        <text class="axis-label" x="${cx}" y="${y(b.total) - 5}" text-anchor="middle" style="fill:#6C7077">${b.total}</text>
        <text class="axis-label" x="${cx}" y="${H - mb + 16}" text-anchor="middle" style="font-size:9.5px">${esc(b.label)}</text>
      </g>`;
    }).join('');

    $('#bandLegend').innerHTML = PLAT_ORDER.map(k =>
      `<span><i class="tip-dot" style="background:${PLAT[k].color}"></i>${PLAT[k].name}</span>`).join('');

    box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="价格带分布">${grid}${bars}
      <line class="axis-line" x1="${ml}" y1="${H - mb}" x2="${W - mr}" y2="${H - mb}"></line>
    </svg>`;

    const svg = $('svg', box);
    $$('rect[data-band]', svg).forEach(rect => {
      rect.addEventListener('mousemove', event => {
        const bucket = buckets[Number(rect.dataset.band)];
        const key = rect.dataset.platform;
        const value = bucket[key] || 0;
        const total = bucket.total || 1;
        const r = svg.getBoundingClientRect();
        showTip(box,
          `<div class="tip-title">${esc(bucket.label)}</div>` +
          tipRow(PLAT[key].color, PLAT[key].name, `${value} 条`) +
          tipRow('#A9A294', '占该价格带', pct((value / total) * 100)),
          event.clientX - r.left, event.clientY - r.top - 10);
      });
      rect.addEventListener('mouseleave', () => hideTip(box));
    });
  }

  function renderCharts() {
    renderTrendLegend();
    renderTrend();
    renderPlatformChart();
    renderScatter();
    renderBands();
  }

  /* ---------------- 运行日志 ---------------- */

  function resetStages() {
    state.stageIndex = -1;
    const track = $('#stageTrack');
    track.innerHTML = STAGE_ORDER.map(key =>
      `<span class="stage-chip" data-stage="${key}"><i class="sdot"></i>${STAGE_LABEL[key]}</span>`).join('');
  }

  function setStage(stage) {
    const group = STAGE_GROUP[stage];
    if (!group) return;
    const index = STAGE_ORDER.indexOf(group);
    if (index > state.stageIndex) state.stageIndex = index;
    $$('#stageTrack .stage-chip').forEach((chip, i) => {
      chip.classList.toggle('done', i < state.stageIndex);
      chip.classList.toggle('active', i === state.stageIndex);
    });
  }

  function markAllStagesDone() {
    state.stageIndex = STAGE_ORDER.length - 1;
    $$('#stageTrack .stage-chip').forEach(chip => {
      chip.classList.remove('active');
      chip.classList.add('done');
    });
  }

  function appendLog(entry) {
    const body = $('#logBody');
    const line = document.createElement('div');
    line.className = `log-line ${entry.level || 'info'}`;
    line.innerHTML = `<span class="log-time">${esc(entry.time || nowTime())}</span>` +
      `<span class="log-stage">${esc(STAGE_TEXT[entry.stage] || (entry.stage || '').toUpperCase())}</span>` +
      `<span class="log-msg">${esc(entry.message)}</span>`;
    body.appendChild(line);
    while (body.children.length > 220) body.removeChild(body.firstChild);
    body.scrollTop = body.scrollHeight;
  }

  function renderLogs(logs) {
    $('#logBody').innerHTML = '';
    (logs || []).forEach(appendLog);
  }

  function pushLog(entry) {
    state.logQueue.push(entry);
    if (!state.logTimer) state.logTimer = setTimeout(stepLog, 45);
  }

  function stepLog() {
    state.logTimer = null;
    if (state.logQueue.length) {
      const entry = state.logQueue.shift();
      appendLog(entry);
      setStage(entry.stage);
      state.logTimer = setTimeout(stepLog, 52);
      return;
    }
    if (state.pendingResult) {
      const result = state.pendingResult;
      state.pendingResult = null;
      completeRun(result);
      return;
    }
    if (state.onDrained) {
      const callback = state.onDrained;
      state.onDrained = null;
      callback();
    }
  }

  function scheduleStep() {
    if (!state.logTimer) stepLog();
  }

  function setRunning(running) {
    state.running = running;
    const btn = $('#runBtn');
    btn.classList.toggle('loading', running);
    btn.disabled = running;
    $('.label', btn).textContent = running ? '采集中…' : '现场采集';
  }

  /* ---------------- 数据应用 ---------------- */

  function applyData(data) {
    state.data = data;
    state.filter = 'all';
    state.sort = 'price';
    state.expandedId = null;
    state.hiddenSeries = new Set();
    $$('#sortTabs button').forEach(b => b.classList.toggle('active', b.dataset.sort === 'price'));
    $$('#filterTabs button').forEach(b => b.classList.toggle('active', b.dataset.filter === 'all'));
    renderStats();
    renderTable();
    renderRecommendations();
    renderClusters();
    renderCharts();
    renderSummary();
    renderMeta();
  }

  function completeRun(result) {
    applyData(result);
    if (state.fallbackMode) renderLogs(result.logs);
    markAllStagesDone();
    setRunning(false);
    const meta = result.meta || {};
    $('#metaText').textContent = `本次现场运行 · ${result.keyword} · ${result.stats.valid_count} 条有效报价 · 耗时 ${meta.elapsed_ms || 0} ms`;
    toast(`采集完成：${result.stats.cluster_count} 个商品簇，最低 ${money(result.stats.min_price)}`);
  }

  function currentParams() {
    const keyword = $('#keyword').value.trim();
    const platforms = $$('#platformToggles .plat-toggle')
      .filter(btn => btn.getAttribute('aria-pressed') === 'true')
      .map(btn => btn.dataset.platform);
    const params = new URLSearchParams({
      keyword,
      platforms: platforms.join(','),
      limit: $('#limit').value,
      source: $('#source').value,
    });
    return { keyword, platforms, params };
  }

  async function runSearch() {
    if (state.running) return;
    const { keyword, platforms, params } = currentParams();
    if (!keyword) {
      toast('请先输入商品关键词', 'error');
      $('#keyword').focus();
      return;
    }
    if (!platforms.length) {
      toast('至少选择一个采集平台', 'error');
      return;
    }

    setRunning(true);
    state.expandedId = null;
    state.onDrained = null;
    state.fallbackMode = false;
    resetStages();
    state.stageIndex = 0;
    setStage('fetch');
    $('#logBody').innerHTML = '';
    $('#logBody').innerHTML = `<div class="log-line info"><span class="log-time">${nowTime()}</span><span class="log-stage">INIT</span><span class="log-msg">连接本地采集服务，提交任务「${esc(keyword)}」…</span></div>`;
    $('#metaPill').textContent = '运行中';
    $('#metaText').textContent = `正在采集 ${keyword} · ${platforms.map(p => PLAT[p].name).join(' / ')}`;

    if (location.protocol === 'file:') {
      setRunning(false);
      toast('请先运行 python -m phunter web，再通过 http:// 地址打开页面', 'error');
      return;
    }

    if (!('EventSource' in window)) {
      await fallbackFetch(params, new Error('浏览器不支持 EventSource'));
      return;
    }

    let settled = false;
    let gotResult = false;
    const es = new EventSource(`api/stream?${params.toString()}`);
    state.sse = es;

    es.addEventListener('log', event => {
      try { pushLog(JSON.parse(event.data)); } catch (err) { /* 忽略坏帧 */ }
    });
    es.addEventListener('result', event => {
      if (settled) return;
      settled = true;
      gotResult = true;
      es.close();
      try {
        state.pendingResult = JSON.parse(event.data);
        scheduleStep();
      } catch (err) {
        setRunning(false);
        toast('结果解析失败', 'error');
      }
    });
    es.addEventListener('failure', event => {
      if (settled) return;
      settled = true;
      es.close();
      let message = '采集失败';
      try { message = JSON.parse(event.data).message || message; } catch (err) { /* noop */ }
      setRunning(false);
      appendLog({ stage: 'done', level: 'warn', message });
      toast(message, 'error');
    });
    es.onerror = () => {
      if (settled || gotResult) return;
      settled = true;
      es.close();
      fallbackFetch(params, new Error('SSE 连接中断'));
    };
    setTimeout(() => {
      if (settled || gotResult) return;
      settled = true;
      es.close();
      fallbackFetch(params, new Error('采集超时'));
    }, 25000);
  }

  async function fallbackFetch(params, reason) {
    state.fallbackMode = true;
    appendLog({ stage: 'init', level: 'warn', message: `${reason.message}，改用 HTTP API 重试` });
    try {
      const response = await fetch(`api/search?${params.toString()}`);
      const data = await response.json();
      if (!data.ok) throw new Error(data.error || `HTTP ${response.status}`);
      state.pendingResult = data;
      scheduleStep();
    } catch (error) {
      appendLog({ stage: 'done', level: 'warn', message: `采集失败：${error.message}` });
      setRunning(false);
      markAllStagesDone();
      toast(`采集失败：${error.message}`, 'error');
    }
  }

  function replayLogs() {
    if (state.running || !state.data?.logs) return;
    resetStages();
    state.stageIndex = 0;
    $('#logBody').innerHTML = '';
    state.onDrained = () => markAllStagesDone();
    state.data.logs.forEach((entry, i) => setTimeout(() => pushLog(entry), i * 18));
  }

  /* ---------------- 交互 ---------------- */

  function bindEvents() {
    $('#runBtn').addEventListener('click', runSearch);
    $('#keyword').addEventListener('keydown', event => {
      if (event.key === 'Enter') runSearch();
    });
    $$('.sample-chip').forEach(chip => {
      chip.addEventListener('click', () => {
        if (state.running) return;
        $('#keyword').value = chip.dataset.keyword;
        runSearch();
      });
    });
    $('#platformToggles').addEventListener('click', event => {
      const btn = event.target.closest('.plat-toggle');
      if (!btn) return;
      const pressed = btn.getAttribute('aria-pressed') === 'true';
      const activeCount = $$('#platformToggles .plat-toggle').filter(b => b.getAttribute('aria-pressed') === 'true').length;
      if (pressed && activeCount === 1) {
        toast('至少保留一个采集平台');
        return;
      }
      btn.setAttribute('aria-pressed', String(!pressed));
    });
    $('#sortTabs').addEventListener('click', event => {
      const btn = event.target.closest('button');
      if (!btn) return;
      state.sort = btn.dataset.sort;
      $$('#sortTabs button').forEach(b => b.classList.toggle('active', b === btn));
      renderTable();
    });
    $('#filterTabs').addEventListener('click', event => {
      const btn = event.target.closest('button');
      if (!btn) return;
      state.filter = btn.dataset.filter;
      state.expandedId = null;
      $$('#filterTabs button').forEach(b => b.classList.toggle('active', b === btn));
      renderTable();
    });
    $('#tableBody').addEventListener('click', event => {
      const btn = event.target.closest('[data-expand]');
      if (!btn) return;
      const id = btn.dataset.expand;
      state.expandedId = state.expandedId === id ? null : id;
      renderTable();
    });
    $('#recList').addEventListener('click', event => {
      const rec = event.target.closest('[data-rec]');
      if (!rec) return;
      const id = rec.dataset.rec;
      state.filter = 'all';
      $$('#filterTabs button').forEach(b => b.classList.toggle('active', b.dataset.filter === 'all'));
      state.expandedId = id;
      renderTable();
      const row = $(`tr[data-cluster="${id}"]`);
      if (row) row.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
    $('#trendLegend').addEventListener('click', event => {
      const btn = event.target.closest('button');
      if (!btn) return;
      const key = btn.dataset.series;
      if (state.hiddenSeries.has(key)) state.hiddenSeries.delete(key);
      else state.hiddenSeries.add(key);
      renderTrendLegend();
      renderTrend();
    });
    $('#exportBtn').addEventListener('click', exportCsv);
    $('#replayBtn').addEventListener('click', replayLogs);
  }

  function exportCsv() {
    if (!state.data) return;
    const rows = viewRows();
    const headers = ['商品', '品牌', '型号', '平台', '到手价', '原价', '销量', '评分', '店铺', '店铺评分', '优惠', '同款最低', '同款最高', '价差%', '性价比分', '标签', '链接'];
    const lines = [headers];
    rows.forEach(row => {
      row.offers.forEach(offer => {
        lines.push([
          row.cluster.title, row.cluster.brand, row.cluster.model, PLAT[offer.platform]?.name || offer.platform,
          offer.price, offer.original_price ?? '', offer.sales, offer.rating, offer.shop, offer.shop_score,
          offer.coupon || '', row.cluster.min_price, row.cluster.max_price, row.cluster.spread_pct,
          row.cluster.value_score, row.cluster.tags.join(' / '), offer.url,
        ]);
      });
    });
    const csv = '\ufeff' + lines.map(line => line.map(cell => {
      const text = String(cell ?? '');
      return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
    }).join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `pricelens-${state.data.keyword}-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(`已导出 ${rows.reduce((s, r) => s + r.offers.length, 0)} 条报价`);
  }

  let toastTimer = null;
  function toast(message, type = 'info') {
    const node = $('#toast');
    node.textContent = message;
    node.className = `toast ${type} show`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => node.classList.remove('show'), 3200);
  }

  function startClock() {
    const tick = () => { $('#clock').textContent = nowTime(); };
    tick();
    setInterval(tick, 1000);
  }

  async function loadDemo() {
    try {
      const response = await fetch('data/demo.json', { cache: 'no-store' });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (error) {
      const response = await fetch('api/demo', { cache: 'no-store' });
      if (!response.ok) throw new Error('示例数据加载失败');
      return await response.json();
    }
  }

  async function boot() {
    startClock();
    bindEvents();
    resetStages();
    try {
      const data = await loadDemo();
      applyData(data);
      renderLogs(data.logs);
      markAllStagesDone();
    } catch (error) {
      $('#logBody').innerHTML = `<div class="log-line warn"><span class="log-time">${nowTime()}</span><span class="log-stage">WARN</span><span class="log-msg">${esc(error.message)}。请运行 python -m phunter web 后访问本页。</span></div>`;
      $('#metaText').textContent = '示例数据加载失败，请通过本地服务打开页面';
      toast('请通过 python -m phunter web 启动服务后访问', 'error');
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
