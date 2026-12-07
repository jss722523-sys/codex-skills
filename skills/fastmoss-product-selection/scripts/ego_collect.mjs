// ego 版候选采集：销量榜 → 新品榜 →（缺额）热推榜
// 供 collect_candidates_ego.py 调用；整轮在一个 node 进程内完成，避免每次 evaluate 都启进程。
export async function run(cfg) {
  let task;
  if (cfg.spaceId == null) {
    task = await taskSpace("workbuddy");
  } else {
    const id = Number(cfg.spaceId);
    const entry = (await listTaskSpaces()).find((s) => Number(s.id) === id);
    if (!entry || entry.ownership === "user") task = await claimTaskSpace(id);
    else if (entry.ownership === "agentDelegatedToUser") task = await takeOverTaskSpace(id);
    else task = await taskSpace(id);
  }
  const managed = (await task.pages()).map((x) => x.label);
  const pick = cfg.page && managed.indexOf(cfg.page) >= 0 ? cfg.page : managed[managed.length - 1];
  const page = task.page(pick);
  const log = [];

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const HOOK_SOURCE = `
(function(){
  window.__cap = [];
  var grab = function(u, b){
    if (u && u.indexOf('/api/goods/') >= 0) { window.__cap.push({u: u, b: String(b || '').slice(0, 600000)}); }
  };
  var of = window.fetch;
  window.fetch = function(){
    var a = arguments;
    var u = (typeof a[0] === 'string') ? a[0] : (a[0] && a[0].url) || '';
    return of.apply(this, a).then(function(r){
      try { r.clone().text().then(function(t){ grab(u, t); }).catch(function(){}); } catch(e){}
      return r;
    });
  };
  var oo = XMLHttpRequest.prototype.open, os = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m, u){ this.__u = u; return oo.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function(){
    var x = this;
    x.addEventListener('load', function(){ try { grab(x.__u || '', x.responseText); } catch(e){} });
    return os.apply(this, arguments);
  };
})();
`;

  const INJECT = () => {
    window.__cap = [];
    const grab = (u, b) => {
      if (u && u.indexOf("/api/goods/") >= 0 &&
          (u.indexOf("saleRank") >= 0 || u.indexOf("newProduct") >= 0 || u.indexOf("popRank") >= 0)) {
        window.__cap.push({ url: u, body: String(b || "").slice(0, 600000) });
      }
    };
    const of = window.fetch;
    window.fetch = function () {
      const a = arguments;
      const u = typeof a[0] === "string" ? a[0] : (a[0] && a[0].url) || "";
      return of.apply(this, a).then((r) => {
        try { r.clone().text().then((t) => grab(u, t)).catch(() => {}); } catch (e) {}
        return r;
      });
    };
    const oo = XMLHttpRequest.prototype.open, os = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.open = function (m, u) { this.__u = u; return oo.apply(this, arguments); };
    XMLHttpRequest.prototype.send = function () {
      const x = this;
      x.addEventListener("load", () => { try { grab(x.__u || "", x.responseText); } catch (e) {} });
      return os.apply(this, arguments);
    };
    return "INJECTED";
  };

  const STATE = () => {
    const t = String((document.querySelector("main") || document.body).innerText || "").replace(/\s+/g, " ");
    const rows = document.querySelectorAll("main table tbody tr").length;
    return {
      rows,
      picked: (t.split("已选条件")[1] || "").slice(0, 100),
      caps: (window.__cap || []).length
    };
  };

  // 生成无参 JS 字符串，避免 evaluate 传参歧义
  const clickJs = (g, w) => `(function(){
    var groupLabel = ${JSON.stringify(g)}, want = ${JSON.stringify(w)};
    var labels = Array.prototype.slice.call(document.querySelectorAll("*")).filter(function(e){
      return e.children.length === 0 && e.offsetParent && String(e.textContent).trim() === groupLabel;
    });
    if (!labels.length) return "NO-LABEL";
    var box = labels[0].closest("div");
    for (var up = 0; up < 5 && box; up++) {
      var hit = Array.prototype.slice.call(box.querySelectorAll(".ant-radio-button-wrapper, label, span, div")).filter(function(e){
        return String(e.textContent).trim() === want;
      });
      if (hit.length) { hit[0].click(); return "CLICKED"; }
      box = box.parentElement;
    }
    return "NO-BUTTON:" + want;
  })()`;

  async function state() {
    return page.evaluate(STATE);
  }

  async function waitState(country, category, needRows, budgetMs) {
    const end = Date.now() + budgetMs;
    let st = { rows: 0, picked: "", caps: 0 };
    while (Date.now() < end) {
      st = await state();
      const okC = !country || st.picked.indexOf(country) >= 0;
      const okG = !category || st.picked.indexOf(category) >= 0;
      if (okC && okG && st.rows >= needRows) return st;
      await sleep(700);
    }
    return st;
  }

  async function collect(list) {
    const meta = {
      name: list.name,
      requested_page_limit: list.pages,
      pages_collected: 0,
      item_count: 0,
      stop_reason: null,
      windows: []
    };
    const rows = [];
    await page.goto(list.url);
    // 钩子由 CDP addScriptToEvaluateOnNewDocument 在文档创建前装好，这里只需等行渲染
    await waitState(null, null, 2, 30000);

    let c1 = await page.evaluate(clickJs("国家/地区", cfg.country));
    let c2 = await page.evaluate(clickJs("商品分类", cfg.category));
    let st = await waitState(cfg.country, cfg.category, 2, 45000);

    if (st.rows <= 1 || st.picked.indexOf(cfg.country) < 0 || st.picked.indexOf(cfg.category) < 0) {
      await page.evaluate(clickJs("商品分类", "全部"));
      await sleep(1500);
      await page.evaluate(clickJs("国家/地区", cfg.country));
      await page.evaluate(clickJs("商品分类", cfg.category));
      st = await waitState(cfg.country, cfg.category, 2, 40000);
      c1 += "+retry";
    }
    log.push({ list: list.name, clickCountry: c1, clickCategory: c2, picked: st.picked.slice(0, 60), rows: st.rows });

    if (st.rows <= 1) {
      meta.stop_reason = "no-data-rows";
      return { rows, meta };
    }

    const seen = new Set();
    let pageNo = 1;
    let capsBefore = (await state()).caps;

    while (pageNo <= 400) {
      if (list.pages > 0 && pageNo > list.pages) { meta.stop_reason = "page-limit"; break; }

      // 等接口回来
      const tEnd = Date.now() + 15000;
      let cur = null;
      while (Date.now() < tEnd) {
        cur = await page.evaluate(`(function(){
          var c = window.__cap || [];
          var mark = ${JSON.stringify(list.marker)};
          var want = 'page=' + ${pageNo};
          for (var i = c.length - 1; i >= 0; i--) {
            var u = String(c[i].u || '');
            if (u.indexOf(mark) >= 0 && u.indexOf(want) >= 0) return c[i];
          }
          return null;
        })()`);
        if (cur) break;
        await sleep(400);
      }
      if (!cur || !cur.b) { meta.stop_reason = "no-api-response"; break; }
      if (seen.has(cur.u)) { meta.stop_reason = "page-url-unchanged"; break; }
      seen.add(cur.u);

      let lst = [];
      try {
        const d = (JSON.parse(cur.b).data) || {};
        lst = d.rank_list || d.list || [];
      } catch (e) { meta.stop_reason = "parse-failed"; break; }

      const win = windowOf(cur.u);
      if (meta.windows.indexOf(win) < 0) meta.windows.push(win);
      meta.pages_collected = pageNo;
      log.push({ list: list.name, page: pageNo, items: lst.length, window: win });
      lst.forEach((it, i) => rows.push({ it, page: pageNo, rank: i + 1, win }));

      if (list.stopBelow && lst.length) {
        const nums = lst.map((x) => x.total_sold_count).filter((v) => typeof v === "number");
        if (nums.length === lst.length && Math.max.apply(null, nums) < list.stopBelow) {
          meta.stop_reason = "page-total-sales-below-" + list.stopBelow;
          break;
        }
      }
      if (!lst.length) { meta.stop_reason = meta.stop_reason || "empty-page"; break; }

      const nx = await page.evaluate(() => {
        const btn = document.querySelector(".ant-pagination-next");
        if (!btn) return "NO-NEXT";
        if (String(btn.className).indexOf("disabled") >= 0) return "DISABLED";
        (btn.querySelector("button") || btn).click();
        return "CLICKED";
      });
      if (nx !== "CLICKED") {
        meta.stop_reason = "pagination-" + String(nx).toLowerCase();
        break;
      }
      const growEnd = Date.now() + 12000;
      while (Date.now() < growEnd) {
        const n = (await state()).caps;
        if (n > capsBefore) { capsBefore = n; break; }
        await sleep(400);
      }
      pageNo += 1;
    }
    meta.item_count = rows.length;
    if (!meta.stop_reason) meta.stop_reason = "unknown";
    return { rows, meta };
  }

  function windowOf(url) {
    let prefix = "";
    let base;
    if (url.indexOf("newProduct") >= 0) {
      base = "上架日·三日销量";
    } else {
      if (url.indexOf("date_type=1") >= 0) base = "日";
      else if (url.indexOf("date_type=2") >= 0) base = "周";
      else if (url.indexOf("date_type=3") >= 0) base = "月";
      else base = "窗口未知";
      if (url.indexOf("popRank") >= 0) prefix = "热推";
    }
    const parts = [];
    ["date_value", "start_date", "end_date"].forEach((k) => {
      url.split("&").forEach((seg) => {
        if (seg.indexOf(k + "=") === 0) parts.push(seg.split("=")[1]);
      });
    });
    return prefix + base + (parts.length ? ":" + parts.join("/") : "");
  }

  // 必须在文档创建前装钩子：分页会整页重载，加载后再注入会丢
  let scriptId = null;
  try {
    await page.cdp("Page.enable");
    const r = await page.cdp("Page.addScriptToEvaluateOnNewDocument", { source: HOOK_SOURCE });
    scriptId = r && r.identifier;
  } catch (e) {
    log.push({ hook: "cdp-failed", err: String(e).slice(0, 80) });
  }

  const base = "https://www.fastmoss.com/zh/e-commerce/";
  const sales = await collect({ name: "销量榜", marker: "saleRank", url: base + "saleslist", pages: cfg.salesPages, stopBelow: null });
  const news = await collect({ name: "新品榜", marker: "newProduct", url: base + "newProducts", pages: cfg.newPages, stopBelow: cfg.newStopBelow || null });
  let hot = { rows: [], meta: { name: "热推榜", skipped: true, reason: "not-requested", pages_collected: 0, item_count: 0, windows: [] } };
  if (cfg.includeHot) {
    hot = await collect({ name: "热推榜", marker: "popRank", url: base + "hotlist", pages: cfg.hotPages, stopBelow: null });
  }

  // 回到榜单页，保持单工作页
  await page.goto(base + "saleslist");

  if (scriptId) {
    try { await page.cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: scriptId }); } catch (e) {}
  }

  return { sales, news, hot, log };
}
