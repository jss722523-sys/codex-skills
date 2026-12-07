export function evidenceUrl(value) {
  try { const u = new URL(value); return u.origin + u.pathname; } catch { return ''; }
}

export function offerIdFromUrl(value) {
  try {
    const u = new URL(value);
    if (u.hostname !== 'detail.1688.com') return null;
    return /^\/offer\/(\d+)\.html$/.exec(u.pathname)?.[1] || null;
  } catch { return null; }
}

export function classifySourcePage(page, expectedSourceId = null) {
  let u;
  try { u = new URL(page.url); } catch { return { kind: 'invalid_url', ready: false }; }
  const title = page.title || '', body = page.body || '';
  const taobao = u.hostname === 'taobao.com' || u.hostname.endsWith('.taobao.com');
  if ((taobao && /bsop-punish|deny_pc\.html/.test(u.pathname)) || /访问被拒绝|access denied/i.test(body))
    return { kind: 'access_denied', ready: false };
  if (/验证码|验证拦截|安全验证/.test(title) || /\/punish(?:\/|$)|captcha/.test(u.pathname))
    return { kind: 'captcha', ready: false };
  if (/^(?:login|passport)\.(?:1688|taobao)\.com$/.test(u.hostname) || /请登录|用户登录/.test(title))
    return { kind: 'login_required', ready: false };
  if ((u.hostname === 'www.1688.com' || u.hostname === '1688.com') && u.pathname === '/')
    return { kind: 'homepage', ready: false };
  const sourceId = offerIdFromUrl(page.url);
  if (!sourceId) return { kind: 'offsite_or_unknown', ready: false };
  if (expectedSourceId && String(expectedSourceId) !== sourceId)
    return { kind: 'wrong_product', ready: false, sourceId };
  const models = page.skuModels || [];
  const ready = !page.gate && page.sku_signature_consistent === true && models.length > 0 &&
    models.every(m => Array.isArray(m.skuProps) && m.skuInfoMap && typeof m.skuInfoMap === 'object');
  return { kind: ready ? 'product_ready' : 'product_unverified', ready, sourceId };
}

export function mayResume(savedBlock, current, allowedSourceIds) {
  const state = classifySourcePage(current);
  const liveGate = ['access_denied', 'captcha', 'login_required'].includes(state.kind);
  if (liveGate) return { allowed: false, navigationAttempts: 0, reason: state.kind };
  const activeBlock = savedBlock && ['access_denied', 'captcha', 'login_required'].includes(savedBlock.kind);
  if (activeBlock && !(state.ready && allowedSourceIds.has(state.sourceId)))
    return { allowed: false, navigationAttempts: 0, reason: 'recovery_not_proven', savedKind: savedBlock.kind };
  return { allowed: true, clearSavedBlock: Boolean(activeBlock), currentState: state.kind };
}

export function gateRecord(page, state, row = {}, now = new Date().toISOString()) {
  return { kind: state.kind, sourceId: row.sourceId || state.sourceId || null,
    id: row.id || null, url: evidenceUrl(page.url), title: page.title || '',
    recorded_at: now, blocked: true, resume_requires: 'live_in_scope_product_data',
    automatic_retry_allowed: false };
}
