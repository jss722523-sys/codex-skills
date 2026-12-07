// ego 版详情核验：逐品取 7 天日销量、商品卡占比、评分、评论数
// 直接调接口会被风控拦（code=MSG_SAFE_0001），必须走真实页面请求并捕获。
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
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const HOOK_SOURCE = `
(function(){
  window.__cap = [];
  var grab = function(u, b){
    if (u && u.indexOf('/api/goods/') >= 0 && u.indexOf('overview') >= 0) {
      window.__cap.push({u: u, b: String(b || '')});
    }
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
  const rows = [];
  const debug = { firstChartKeys: [], perProductMs: [] };

  let scriptId = null;
  try {
    await page.cdp("Page.enable");
    const r = await page.cdp("Page.addScriptToEvaluateOnNewDocument", { source: HOOK_SOURCE });
    scriptId = r && r.identifier;
  } catch (e) {}

  for (let i = 0; i < cfg.ids.length; i++) {
    const pid = String(cfg.ids[i]);
    const t0 = Date.now();
    let rec = { product_id: pid, error: null };

    try {
      // commit 就返回，实测 radio 约 1 秒内可点；不要用 waitForSelector（对这类 input 匹配不到，会白等 8 秒）
      await page.goto("https://www.fastmoss.com/zh/e-commerce/detail/" + pid, { waitUntil: "commit", timeout: 30000 });
      await sleep(1000);

      const gate = await page.evaluate(() => {
        const text = String(document.body?.innerText || "");
        const dialogs = Array.from(document.querySelectorAll('[role="dialog"]')).map(x => x.innerText || "").join(" ");
        return {
          captcha: /Select in order|Quit verification|Try a new captcha|拖动滑块|验证码拦截|安全验证/.test(dialogs + " " + text),
          guest: /您当前是游客|游客权限不足|请先登录/.test(text),
        };
      });
      if (gate.captcha || gate.guest) {
        rec.error = gate.captcha ? "human-verification-required" : "login-required";
        rows.push(rec);
        debug.blocked = true;
        debug.blockReason = rec.error;
        await task.handOff();
        break;
      }

      // 切近 7 天，触发 overview?d_type=7
      await page.evaluate(() => {
        const rs = Array.from(document.querySelectorAll("input[type=radio]"));
        for (const r of rs) {
          if (String(r.value) === "7") {
            const l = r.closest("label") || r.parentElement;
            if (l) { l.click(); return "7"; }
          }
        }
        return "NO-7";
      });

      // 轮询等接口落袋
      let got = null;
      const end = Date.now() + 12000;
      while (Date.now() < end) {
        got = await page.evaluate(() => {
          const c = window.__cap || [];
          for (let k = c.length - 1; k >= 0; k--) {
            if (String(c[k].u).indexOf("d_type=7") >= 0) return c[k];
          }
          return null;
        });
        if (got) break;
        await sleep(300);
      }

      const dom = await page.evaluate(() => {
        const t = String((document.querySelector("main") || document.body).innerText || "").replace(/\s+/g, " ");
        const rate = (t.match(/(\d+(?:\.\d+)?)\s*\/\s*5/) || [])[1] || null;
        const rev = (t.match(/评论数：\s*([\d,]+)/) || [])[1] || null;
        const launch = (t.match(/预估上架日期：\s*([0-9-]+)/) || [])[1] || null;
        const title = String(document.title || "").replace(/\s*-\s*FastMoss.*$/, "").trim();
        return { rate, rev, launch, title };
      });

      rec.rating = dom.rate ? Number(dom.rate) : null;
      rec.reviews = dom.rev ? Number(String(dom.rev).replace(/,/g, "")) : null;
      rec.launch_dom = dom.launch;
      rec.title = dom.title;

      if (!got) {
        rec.error = "no-d_type7";
      } else {
        const d = (JSON.parse(got.b).data) || {};
        const chart = d.chart_list || [];
        if (!chart.length) rec.error = "empty-overview-unverified";
        if (chart.length && debug.firstChartKeys.length === 0) {
          debug.firstChartKeys = Object.keys(chart[0]);
        }
        rec.days = chart.map((x) => ({
          date: x.date_str || x.date || x.dt || x.day || "",
          units: Number(x.inc_sold_count != null ? x.inc_sold_count : (x.sold_count || 0))
        }));
        const list = ((d.channel_distribution || {}).units_sold || {}).list || [];
        const card = list.find((x) => String(x.source || "").indexOf("product_card") >= 0);
        let v = card ? card.propotion : null;
        if (typeof v === "string") v = parseFloat(v.replace("%", "")) / 100;
        rec.card_share = (v == null || isNaN(v)) ? null : v;
        rec.total_units = (d.overview || {}).sold_count;

        // Only items above the normal 5,000 ceiling need the 30-day exception.
        if (rec.total_units != null && Number(rec.total_units) > 5000) {
          const clicked30 = await page.evaluate(() => {
            const radios = Array.from(document.querySelectorAll("input[type=radio]"));
            const radio = radios.find((x) => ["30", "28"].includes(String(x.value)));
            if (radio) {
              const label = radio.closest("label") || radio.parentElement;
              if (label) { label.click(); return "radio:" + String(radio.value); }
            }
            const nodes = Array.from(document.querySelectorAll("button,[role=tab],label,span,div"));
            const node = nodes.find((x) => x.children.length === 0 && x.offsetParent && /近\s*30\s*天|30\s*天/.test(String(x.textContent || "").trim()));
            if (node) { node.click(); return "text"; }
            return "NONE";
          });
          if (clicked30 !== "NONE") {
            let got30 = null;
            const end30 = Date.now() + 8000;
            while (Date.now() < end30) {
              got30 = await page.evaluate(() => {
                const captured = window.__cap || [];
                for (let k = captured.length - 1; k >= 0; k--) {
                  const url = String(captured[k].u || "");
                  if (url.indexOf("d_type=30") >= 0 || url.indexOf("d_type=28") >= 0) return captured[k];
                }
                return null;
              });
              if (got30) break;
              await sleep(300);
            }
            if (got30) {
              try {
                const d30 = (JSON.parse(got30.b).data) || {};
                const units30 = (d30.overview || {}).sold_count;
                if (units30 != null && Number.isFinite(Number(units30))) {
                  rec.thirty_day_units = Number(units30);
                }
              } catch (e) {}
            }
          }
        }
      }
    } catch (e) {
      rec.error = String(e).slice(0, 120);
    }

    debug.perProductMs.push(Date.now() - t0);
    rows.push(rec);
    if (cfg.progress) console.log("[detail] %d/%d %s %sms %s", i + 1, cfg.ids.length, pid, Date.now() - t0, rec.error || "ok");
  }

  if (!debug.blocked) await page.goto("https://www.fastmoss.com/zh/e-commerce/saleslist");
  if (scriptId) {
    try { await page.cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: scriptId }); } catch (e) {}
  }
  return { rows, debug };
}
