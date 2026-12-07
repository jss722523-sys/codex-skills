import test from 'node:test';
import assert from 'node:assert/strict';
import { classifySourcePage, mayResume, evidenceUrl } from './source-access-guard.mjs';
const allowed = new Set(['100000000001']);
const product = { url:'https://detail.1688.com/offer/100000000001.html', title:'商品',
  skuModels:[{skuProps:[],skuInfoMap:{}}], sku_signature_consistent:true };
const denied = { url:'https://market.m.taobao.com/app/bsop-static/bsop-punish-test-webapp/deny_pc.html',
  title:'淘宝网 - 淘！我喜欢', body:'亲，访问被拒绝', httpStatus:200 };
test('HTTP 200 denial is blocked, not a successful product or captcha', () => {
  assert.equal(classifySourcePage(denied).kind,'access_denied');
  assert.equal(mayResume(null,denied,allowed).navigationAttempts,0);
});
test('homepage plus user done cannot clear a previous access denial', () => {
  const d=mayResume({kind:'access_denied'},{url:'https://www.1688.com/',title:'阿里1688首页'},allowed);
  assert.equal(d.allowed,false);assert.equal(d.navigationAttempts,0);
});
test('a normal Taobao page is offsite, not automatically a denial', () => {
  assert.equal(classifySourcePage({url:'https://www.taobao.com/',title:'淘宝网'}).kind,'offsite_or_unknown');
});
test('captcha and login remain distinct', () => {
  assert.equal(classifySourcePage({url:product.url,title:'验证码拦截'}).kind,'captcha');
  assert.equal(classifySourcePage({url:'https://login.1688.com/member/signin.htm'}).kind,'login_required');
});
test('correct URL without product data cannot clear the block', () => {
  assert.equal(mayResume({kind:'captcha'},{url:product.url,title:'商品'},allowed).allowed,false);
});
test('only a real in-scope restored product clears the block', () => {
  assert.equal(mayResume({kind:'access_denied'},product,allowed).allowed,true);
  assert.equal(mayResume({kind:'access_denied'},product,new Set(['123'])).allowed,false);
  assert.equal(classifySourcePage(product,'123').kind,'wrong_product');
});
test('inconsistent SKU copies are not recovery evidence', () => {
  assert.equal(mayResume({kind:'access_denied'},{...product,sku_signature_consistent:false},allowed).allowed,false);
});
test('diagnostic URLs do not retain verification query or fragment', () => {
  assert.equal(evidenceUrl(product.url+'?x5secdata=secret#private'),product.url);
});
