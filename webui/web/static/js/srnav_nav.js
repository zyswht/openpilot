(function () {
  'use strict';
  var STYLE_ID = 'srnav-nav-css';
  var ROOT_ID = 'srnav-nav';
  var live = false;

  function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      '#srnav-nav{display:none;position:absolute;left:24px;right:24px;bottom:184px;height:152px;',
      'box-sizing:border-box;padding:12px 28px;z-index:70;color:#F4F9FF;overflow:hidden;',
      'font-family:Inter,ui-sans-serif,system-ui,sans-serif;background:rgba(10,22,37,.95);',
      'border:2px solid rgba(69,144,170,.72);border-radius:22px;',
      'box-shadow:0 8px 24px rgba(0,0,0,.45);align-items:center;gap:24px;}',
      '#srnav-nav.srn-on{display:flex;}',
      '#srnav-nav .srn-glyph{flex:0 0 78px;width:78px;height:78px;border-radius:18px;',
      'display:flex;align-items:center;justify-content:center;font-size:56px;line-height:1;',
      'font-weight:800;color:#45E6FF;background:rgba(69,230,255,.11);',
      'border:2px solid rgba(69,230,255,.28);}',
      '#srnav-nav .srn-main{flex:0 1 auto;min-width:260px;max-width:520px;}',
      '#srnav-nav .srn-kicker{font-size:17px;line-height:1.1;color:#8BEDFF;font-weight:500;letter-spacing:.5px;}',
      '#srnav-nav .srn-instruction{font-size:39px;line-height:1.15;font-weight:800;white-space:nowrap;}',
      '#srnav-nav .srn-road{font-size:23px;line-height:1.2;font-weight:500;color:#D5E9F6;',
      'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
      '#srnav-nav .srn-dist{flex:0 0 auto;font-size:49px;font-weight:800;white-space:nowrap;',
      'font-variant-numeric:tabular-nums;letter-spacing:-1px;}',
      '#srnav-nav .srn-lanes{display:none;flex-direction:column;align-items:center;gap:3px;flex:0 0 auto;}',
      '#srnav-nav .srn-lanes.srn-show{display:flex;}',
      '#srnav-nav .srn-lane-row{display:flex;align-items:center;gap:8px;}',
      '#srnav-nav .srn-lane{display:inline-flex;align-items:center;justify-content:center;',
      'font-size:33px;line-height:1;font-weight:800;color:#F4F9FF;min-width:34px;}',
      '#srnav-nav .srn-lane.srn-rec{color:#59F0B1;}',
      '#srnav-nav .srn-service{display:none;flex:0 1 auto;min-width:190px;max-width:500px;}',
      '#srnav-nav .srn-service.srn-show{display:block;}',
      '#srnav-nav .srn-svc-line{font-size:27px;line-height:1.2;font-weight:700;white-space:nowrap;}',
      '#srnav-nav .srn-svc-line small{font-size:25px;color:#8BEDFF;font-weight:700;margin-left:12px;}',
      '#srnav-nav .srn-svc-tags{font-size:22px;color:#D5E9F6;line-height:1.2;',
      'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}',
      '#srnav-nav .srn-right{margin-left:auto;display:flex;align-items:center;gap:20px;flex:0 0 auto;}',
      '#srnav-nav .srn-meta{text-align:right;white-space:nowrap;font-size:23px;line-height:1.25;color:#D5E9F6;}',
      '#srnav-nav .srn-meta b{display:block;color:#fff;font-size:27px;}',
      '#srnav-nav .srn-meta span{display:block;font-weight:400;}',
      '#srnav-nav .srn-limit{display:none;flex:0 0 76px;width:76px;height:76px;box-sizing:border-box;',
      'border:6px solid #FF7272;border-radius:50%;background:#0B1625;align-items:center;',
      'justify-content:center;flex-direction:column;line-height:1;}',
      '#srnav-nav .srn-limit.srn-show{display:flex;}',
      '#srnav-nav .srn-limit b{font-size:37px;font-weight:800;}',
      '#srnav-nav .srn-limit small{font-size:13px;font-weight:600;color:#8BEDFF;margin-top:1px;}',
      'html.srnav-nav-live .opui[data-screen="home"] .opui-screen--home{padding-bottom:336px !important;}',
      'html.srnav-nav-live .opui[data-screen="onroad"] .opui-screen--onroad{bottom:336px !important;}'
    ].join('');
    (document.head || document.documentElement).appendChild(st);
  }

  function ensureEl() {
    var app = document.getElementById('app');
    if (!app) return null;
    var el = document.getElementById(ROOT_ID);
    if (!el) {
      el = document.createElement('div');
      el.id = ROOT_ID;
      el.innerHTML = [
        '<div class="srn-glyph">↑</div>',
        '<div class="srn-main"><div class="srn-kicker">下一步</div>',
        '<div class="srn-instruction">--</div><div class="srn-road"></div></div>',
        '<div class="srn-dist">--</div>',
        '<div class="srn-lanes"><div class="srn-kicker">车道</div><div class="srn-lane-row"></div></div>',
        '<div class="srn-service"><div class="srn-kicker">下一服务区</div>',
        '<div class="srn-svc-line"><b></b><small></small></div><div class="srn-svc-tags"></div></div>',
        '<div class="srn-right"><div class="srn-meta"><b></b><span></span></div>',
        '<div class="srn-limit"><b></b><small>限速</small></div></div>'
      ].join('');
      app.appendChild(el);
    } else if (el.parentNode !== app) {
      app.appendChild(el);
    }
    return el;
  }

  function q(el, sel) { return el.querySelector(sel); }
  function setText(el, sel, text) {
    var n = q(el, sel);
    if (n && n.textContent !== text) n.textContent = text;
  }

  function arrowFor(text) {
    var s = text || '';
    if (s.indexOf('掉头') >= 0) return '↶';
    if (s.indexOf('左前') >= 0) return '↖';
    if (s.indexOf('右前') >= 0) return '↗';
    if (s.indexOf('左后') >= 0) return '↙';
    if (s.indexOf('右后') >= 0) return '↘';
    if (s.indexOf('左') >= 0) return '←';
    if (s.indexOf('右') >= 0) return '→';
    if (s.indexOf('环岛') >= 0) return '↻';
    if (s.indexOf('到达') >= 0 || s.indexOf('终点') >= 0) return '⚑';
    return '↑';
  }

  function fmtDist(v) {
    if (v < 0 || v === null || v === undefined || isNaN(Number(v))) return '--';
    v = Number(v);
    return v >= 1000 ? (v / 1000).toFixed(1) + ' km' : Math.round(v) + ' m';
  }

  function fmtTime(sec) {
    if (sec < 0 || sec === null || sec === undefined || isNaN(Number(sec))) return '';
    sec = Math.floor(Number(sec));
    var m = Math.floor(sec / 60);
    if (m < 1) return '不到 1 分钟';
    if (m < 60) return m + ' 分钟';
    return Math.floor(m / 60) + ' 小时 ' + (m % 60) + ' 分';
  }

  function hide() {
    var el = document.getElementById(ROOT_ID);
    if (el) el.classList.remove('srn-on');
    document.documentElement.classList.remove('srnav-nav-live');
    live = false;
  }

  function render(nav, screen) {
    if (!nav || nav.nav_active !== true || Number(nav.age_ms || 999999) >= 6000 ||
        (screen !== 'onroad' && screen !== 'home')) {
      hide();
      return;
    }
    ensureStyle();
    var el = ensureEl();
    if (!el) { hide(); return; }
    var ins = nav.instruction || '';
    setText(el, '.srn-glyph', arrowFor(ins));
    setText(el, '.srn-instruction', ins || '--');
    setText(el, '.srn-road', nav.road || nav.current_road || '');
    setText(el, '.srn-dist', fmtDist(nav.distance_m));
    var lanes = Array.isArray(nav.lane_arrows) ? nav.lane_arrows.slice(0, 8) : [];
    var laneEl = q(el, '.srn-lanes');
    var laneRow = q(el, '.srn-lane-row');
    if (laneEl && laneRow) {
      var laneKey = lanes.join(',') + '|' + (Array.isArray(nav.lane_advised) ? nav.lane_advised.join(',') : '');
      if (laneEl.dataset.key !== laneKey) {
        laneEl.dataset.key = laneKey;
        laneRow.textContent = '';
        for (var i = 0; i < lanes.length; i++) {
          var la = document.createElement('span');
          la.className = 'srn-lane' + (nav.lane_advised && nav.lane_advised[i] ? ' srn-rec' : '');
          la.textContent = lanes[i];
          laneRow.appendChild(la);
        }
      }
      laneEl.classList.toggle('srn-show', lanes.length > 0);
    }
    var svc = q(el, '.srn-service');
    var hasSvc = !!nav.service_area_name && Number(nav.service_area_distance_m) >= 0;
    if (svc) {
      if (hasSvc) {
        setText(svc, 'b', nav.service_area_name);
        setText(svc, 'small', fmtDist(nav.service_area_distance_m));
        setText(svc, '.srn-svc-tags', nav.service_area_facilities || '');
      }
      svc.classList.toggle('srn-show', hasSvc);
    }
    var limit = Number(nav.speed_limit_kph || -1);
    var limEl = q(el, '.srn-limit');
    if (limEl) {
      limEl.classList.toggle('srn-show', limit > 0);
      if (limit > 0) setText(limEl, 'b', String(Math.round(limit)));
    }
    var eta = nav.eta_text || fmtTime(nav.route_remaining_s);
    var rem = nav.remaining_text || fmtDist(nav.route_remaining_m);
    var meta = q(el, '.srn-meta');
    if (meta) {
      setText(meta, 'b', nav.destination ? '终点 ' + nav.destination : '');
      setText(meta, 'span', eta || rem ? ('剩余 ' + (eta || '--') + (rem ? ' · ' + rem : '')) : '');
    }
    el.classList.add('srn-on');
    document.documentElement.classList.add('srnav-nav-live');
    live = true;
  }

  var busy = false;
  function tick() {
    if (busy) return;
    busy = true;
    fetch('/api/opui/state', {cache: 'no-store'})
      .then(function (r) { return r.json(); })
      .then(function (st) {
        var app = document.getElementById('app');
        var screen = app ? (app.getAttribute('data-screen') || '') : '';
        render(st && st.amap_nav ? st.amap_nav : null, screen);
      })
      .catch(function () { if (live) hide(); })
      .then(function () { busy = false; });
  }

  window.addEventListener('srnav:screen', tick);
  setInterval(tick, 1000);
  tick();
})();
