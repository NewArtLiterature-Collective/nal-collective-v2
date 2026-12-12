// labApi.js —— AI 实验室：课程状态、受保护的程序与教材、本浏览器训练数据的清理
// 训练数据只存在用户自己的浏览器里（IndexedDB，库名 nal-lab-<用户ID>），从不上传服务器。
// 课程到期、退款收回，或用户点"结束课程"时，由这里删除。
import { supabase } from '../supabaseClient';
import { API_BASE } from '../config';

export const LABS = {
  transformer: { name: '微型 Transformer 实验室', course: 'text', short: '文字' },
  picturebook: { name: '绘本插画模型实验室', course: 'picturebook', short: '绘本插画' },
  tuning: { name: '小模型调教实验室', course: 'tuning', short: '调教', full: true },   // 只含在三门课套餐里
};
// 两档（2026-12-10）：basic = 前两门 ¥50；full = 三门 ¥100；有效期内 basic 可补差价 ¥50 升级，到期时间不变
export const canUseLab = (st, key) => !!st?.active && (!LABS[key]?.full || st.tier === 'full');
export const COURSES = {
  text: { title: '《微型 Transformer 实验室》配套教材', lab: 'transformer' },
  picturebook: { title: '《绘本插画模型实验室》配套教材', lab: 'picturebook' },
  tuning: { title: '《小模型调教实验室》配套教材', lab: 'tuning' },
};

async function token() {
  const { data: { session } } = await supabase.auth.getSession();
  return session?.access_token || null;
}

async function authed(path) {
  const t = await token();
  const resp = await fetch(`${API_BASE}${path}`, { headers: t ? { Authorization: `Bearer ${t}` } : {} });
  if (!resp.ok) {
    let msg = `请求失败（${resp.status}）`;
    try { const j = await resp.json(); if (typeof j.detail === 'string') msg = j.detail; } catch { /* 非 JSON */ }
    const err = new Error(msg); err.status = resp.status; throw err;
  }
  return resp;
}

export async function getLabStatus() {
  const r = await authed('/api/v1/lab/status');
  return r.json();
}
export async function fetchLabPage(name) {
  const r = await authed(`/api/v1/lab/page/${encodeURIComponent(name)}`);
  return r.text();
}
export async function fetchCourse(name) {
  const r = await authed(`/api/v1/lab/course/${encodeURIComponent(name)}`);
  return r.text();
}

// 识别资源地址：后端按 IP 国家判断；拿不到国家时按浏览器时区补判（中国大陆时区用阿里云）
const CN_TZ = ['Asia/Shanghai', 'Asia/Chongqing', 'Asia/Harbin', 'Asia/Urumqi', 'Asia/Kashgar', 'PRC'];
export function pickAssetBase(st) {
  if (!st) return '';
  if (st.region === 'cn') return st.asset_base_cn || st.asset_base;
  if (st.region === 'global') return st.asset_base_global || st.asset_base;
  let tz = '';
  try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch { /* 忽略 */ }
  return CN_TZ.includes(tz) ? (st.asset_base_cn || st.asset_base) : (st.asset_base_global || st.asset_base);
}

// ---------------- 本浏览器训练数据 ----------------
const PREFIX = 'nal-lab-';

function readMeta(dbName) {
  return new Promise((resolve) => {
    const req = indexedDB.open(dbName);
    req.onupgradeneeded = () => { req.transaction.abort(); resolve(null); };   // 不存在的库不创建
    req.onerror = () => resolve(null);
    req.onsuccess = () => {
      const db = req.result;
      try {
        if (!db.objectStoreNames.contains('kv')) { db.close(); resolve(null); return; }
        const q = db.transaction('kv').objectStore('kv').get('meta');
        q.onsuccess = () => { db.close(); resolve(q.result || null); };
        q.onerror = () => { db.close(); resolve(null); };
      } catch { db.close(); resolve(null); }
    };
  });
}

export function deleteLabData(uid) {
  return new Promise((resolve) => {
    if (!uid || !window.indexedDB) { resolve(false); return; }
    const req = indexedDB.deleteDatabase(PREFIX + uid);
    req.onsuccess = () => resolve(true);
    req.onerror = () => resolve(false);
    req.onblocked = () => resolve(false);
  });
}

async function listLabDbs() {
  if (!window.indexedDB || !indexedDB.databases) return [];
  try { return (await indexedDB.databases()).map(d => d.name).filter(n => n && n.startsWith(PREFIX)); } catch { return []; }
}

// 清理：① 本浏览器里任何账号的课程数据，过了保存时记录的到期时间即删除；
//       ② 当前账号课程已不在有效期（到期 / 退款收回）时，删除它的数据。
export async function cleanupLabData(currentUid, currentExpires) {
  const names = await listLabDbs();
  const now = Date.now();
  for (const n of names) {
    const uid = n.slice(PREFIX.length);
    if (currentUid && uid === currentUid) {
      const exp = currentExpires ? Date.parse(currentExpires) : 0;
      if (!exp || exp <= now) await deleteLabData(uid);
      continue;
    }
    const meta = await readMeta(n);
    const exp = meta && meta.expires ? Date.parse(meta.expires) : 0;
    if (!exp || exp <= now) await deleteLabData(uid);
  }
}

export function fmtDate(iso) {
  if (!iso) return '';
  try { return new Date(iso).toLocaleString('zh-CN', { hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }); } catch { return iso; }
}

export function isSmallScreen() {
  return typeof window !== 'undefined' && window.innerWidth < 900;
}

// ---------------- 大客户批量购买 / 消费码（2026-12-11） ----------------
async function authedJson(path, method = 'GET', body) {
  const t = await token();
  const resp = await fetch(`${API_BASE}${path}`, {
    method,
    headers: { ...(t ? { Authorization: `Bearer ${t}` } : {}), ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  let j = {};
  try { j = await resp.json(); } catch { /* 非 JSON */ }
  if (!resp.ok) { const err = new Error(typeof j.detail === 'string' ? j.detail : `请求失败（${resp.status}）`); err.status = resp.status; throw err; }
  return j;
}
export const bulkCheckout = (tier, quantity) => authedJson('/api/v1/lab/bulk/checkout', 'POST', { tier, quantity });
export const getBulkOrders = () => authedJson('/api/v1/lab/bulk/orders');
export const checkCode = (code) => authedJson(`/api/v1/lab/code/check?code=${encodeURIComponent(code || '')}`);
export const redeemCode = (code) => authedJson('/api/v1/lab/redeem', 'POST', { code });

// 新用户"消费码 + 邮箱"注册后需先激活邮箱：把码暂存在本浏览器，登录后打开 AI 实验室时自动兑换
const PENDING = 'nal_lab_pending_code';
export function savePendingCode(code, email) {
  try { localStorage.setItem(PENDING, JSON.stringify({ code, email: (email || '').trim().toLowerCase(), at: Date.now() })); } catch { /* 忽略 */ }
}
export function takePendingCode(email) {
  try {
    const p = JSON.parse(localStorage.getItem(PENDING) || 'null');
    if (!p || !p.code) return null;
    if (Date.now() - (p.at || 0) > 30 * 86400e3) { localStorage.removeItem(PENDING); return null; }
    if (p.email && email && p.email !== email.trim().toLowerCase()) return null;   // 只给注册时填的那个邮箱用
    return p.code;
  } catch { return null; }
}
export function clearPendingCode() { try { localStorage.removeItem(PENDING); } catch { /* 忽略 */ } }
export const TIER_NAME = { basic: '前两门', full: '三门' };
