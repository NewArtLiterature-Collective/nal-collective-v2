// animApi.js —— 绘本转动画服务的接口（后端 /api/v1/anim/*，见 nal-api/routes/animation.py）
import { supabase } from './supabaseClient';
import { API_BASE } from './config';

async function auth(extra = {}) {
  const { data: { session } } = await supabase.auth.getSession();
  if (!session?.access_token) throw new Error('登录已失效，请重新登录。');
  return { ...extra, Authorization: `Bearer ${session.access_token}` };
}

async function req(path, opts = {}) {
  const resp = await fetch(`${API_BASE}/api/v1/anim${path}`, opts);
  if (!resp.ok) {
    let msg = `请求失败（${resp.status}）`;
    try { const j = await resp.json(); if (typeof j?.detail === 'string') msg = j.detail; } catch { /* 用默认提示 */ }
    throw new Error(msg);
  }
  return resp.json();
}

const json = async (body) => ({ method: 'POST', headers: await auth({ 'Content-Type': 'application/json' }), body: JSON.stringify(body) });

export const animSettings = () => req('/settings');
export const animQuote = (body) => req('/quote', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
export const myOrders = async () => req('/orders', { headers: await auth() });
export const orderDetail = async (id) => req(`/orders/${id}`, { headers: await auth() });
export const payOrder = async (id) => req(`/orders/${id}/pay`, await json({}));
export const payBalance = async (id) => req(`/orders/${id}/balance`, await json({}));
export const confirmOrder = async (id, notes, revert = false) => req(`/orders/${id}/confirm`, await json(revert ? { revert: true } : notes ? { notes } : {}));

export async function createOrder({ title, author = '', illustrator = '', mode, engine, langs, files, agree, narration = 'book', texts = [], hd = false, autoConfirm = false }) {
  const fd = new FormData();
  fd.append('title', title); fd.append('author', author); fd.append('illustrator', illustrator); fd.append('mode', String(mode)); fd.append('engine', engine);
  fd.append('langs', langs.join(',')); fd.append('agree', agree ? 'true' : 'false');
  fd.append('hd', hd ? 'true' : 'false'); fd.append('auto_confirm', autoConfirm ? 'true' : 'false');
  fd.append('narration', narration); fd.append('texts', JSON.stringify(narration === 'user' ? texts : []));
  files.forEach(f => fd.append('files', f, f.name));          // 顺序即页序（已按文件名排好），逐页旁白稿按这个顺序对应
  return req('/orders', { method: 'POST', headers: await auth(), body: fd });
}

// 管理员
export const adminOrders = async (status) => req(`/admin/orders${status ? `?status=${status}` : ''}`, { headers: await auth() });
export const adminSettings = async (body) => req('/admin/settings', await json(body));
export const adminRequeue = async (id, kind) => req(`/admin/orders/${id}/requeue`, await json({ kind }));
export const adminActual = async (id, cny) => req(`/admin/orders/${id}/actual`, await json({ cny }));
