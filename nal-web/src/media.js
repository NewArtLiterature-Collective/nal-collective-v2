// media.js —— 文件上传与图片地址（Cloudflare R2，2026-11 起取代 Supabase Storage；后端可切到阿里云 OSS 香港为唯一存储）
// 浏览器不持有 R2 密钥：上传、删除、私有图片签名都经后端 /api/v1/media/*；
// 公开的展厅图片直接从 R2 公开桶的自定义域名加载。
import { supabase } from './supabaseClient';
import { API_BASE, MEDIA_BASE_URL } from './config';

async function authHeaders(extra = {}) {
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;
  if (!token) throw new Error('登录已失效，请重新登录。');
  return { ...extra, Authorization: `Bearer ${token}` };
}

async function errorText(resp) {
  try {
    const j = await resp.json();
    return (typeof j?.detail === 'string' ? j.detail : j?.detail?.message) || `请求失败（${resp.status}）`;
  } catch {
    return `请求失败（${resp.status}）`;
  }
}

// 展厅图片公开地址：数据库 pages 里存的是 "<作品ID>/<页>.jpg"
// 后端 STORAGE_PRIMARY=oss 时（2027-01 起的目标）：国内外都从阿里云 OSS 香港读取，加载失败换回 R2（旧文件还没复制过来时）；
// 否则国内访客从 OSS 读取（R2 在中国大陆常打不开），海外访客从 R2 读取。
// 展厅页面加载作品前先 await initMediaRegion()，图片加载失败时 imgFallback 自动换用备用地址。
let _imgBase = MEDIA_BASE_URL;
let _imgFallback = '';
export async function initMediaRegion() {
  const b = await videoBases();
  if (b.primary === 'oss') { _imgBase = b.cn; _imgFallback = b.fallback || ''; }
  else if (b.region === 'cn' && b.cn && b.cn !== b.global) { _imgBase = b.cn; _imgFallback = b.global; }
  return b;
}
export const showcaseUrl = (path) => (path && _imgBase ? `${_imgBase}/showcase/${path}` : '');
export function imgFallback(e) {
  const el = e.currentTarget;
  if (_imgFallback && !el.dataset.fb && el.src.startsWith(_imgBase)) {
    el.dataset.fb = '1';
    el.src = _imgFallback + el.src.slice(_imgBase.length);
  }
}

// ---- 管理后台空闲退出：最近一次操作时间存在 localStorage，多个后台标签页共用 ----
export const ADMIN_ACTIVITY_KEY = 'nal-admin-last-activity';
export function keepAlive() {
  try { localStorage.setItem(ADMIN_ACTIVITY_KEY, String(Date.now())); } catch { /* 隐私模式等情况忽略 */ }
}

// 管理员：检查 R2 与阿里云 OSS 公开桶、私有桶 → { checks: [{group, name, ok, detail, ms}], checked_at }
export async function adminStorageStatus() {
  const resp = await fetch(`${API_BASE}/api/v1/media/admin/storage-status`, { headers: await authHeaders() });
  if (!resp.ok) throw new Error(await errorText(resp));
  return await resp.json();
}

// 管理员：把 R2 里的展厅图片补齐到国内 OSS（后端每次复制一批）→ { total, copied, remaining, failed }
export async function showcaseSyncCn() {
  keepAlive();
  const resp = await fetch(`${API_BASE}/api/v1/media/showcase/sync-cn`, { method: 'POST', headers: await authHeaders() });
  if (!resp.ok) throw new Error(await errorText(resp));
  return await resp.json();
}

// 管理员：把 R2 两个桶的文件复制到阿里云 OSS（后端在后台执行）。start=true 开始（已在进行则不重复），否则只查进度
// → { running, copied, copied_mb, remaining, groups: [{name, total, remaining}], current, failed, error }
export async function adminMigrateToOss(start = false) {
  keepAlive();
  const resp = await fetch(`${API_BASE}/api/v1/media/admin/migrate-to-oss`, { method: start ? 'POST' : 'GET', headers: await authHeaders() });
  if (!resp.ok) throw new Error(await errorText(resp));
  return await resp.json();
}

// 日常评审：上传一张图片到私有桶，返回限时链接（交给评审接口读取）
export async function uploadEvalImage(file) {
  const form = new FormData();
  form.append('file', file);
  const resp = await fetch(`${API_BASE}/api/v1/media/eval-upload`, { method: 'POST', headers: await authHeaders(), body: form });
  if (!resp.ok) throw new Error(`图片“${file.name}”上传失败：${await errorText(resp)}`);
  return (await resp.json()).url;
}

// 管理员：为参赛配图签发限时链接 → { 对象名或旧网址: 签名链接 }
// 国内管理员拿到的是阿里云 OSS 国内副本的链接，R2 链接放在 withFallback 返回的 fallback 里
export async function adminSignContest(names, withFallback = false) {
  if (!names.length) return withFallback ? { data: {}, fallback: {} } : {};
  const { region } = await videoBases();
  const resp = await fetch(`${API_BASE}/api/v1/media/admin/sign-contest`, {
    method: 'POST', headers: await authHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify({ names, region }),
  });
  if (!resp.ok) throw new Error(await errorText(resp));
  const j = await resp.json();
  return withFallback ? { data: j.data || {}, fallback: j.fallback || {} } : (j.data || {});
}

// 图片加载失败时换用备用链接（每张图只换一次）
export const swapImg = (backup) => (e) => {
  const el = e.currentTarget;
  if (backup && !el.dataset.fb) { el.dataset.fb = '1'; el.src = backup; }
};

// 管理员：展厅图片上传 / 删除 / 取回原图
export async function showcaseUpload(path, blob) {
  const form = new FormData();
  form.append('path', path);
  form.append('file', blob, path.split('/').pop());
  const resp = await fetch(`${API_BASE}/api/v1/media/showcase/upload`, { method: 'POST', headers: await authHeaders(), body: form });
  if (!resp.ok) throw new Error(await errorText(resp));
}

export async function showcaseDelete(paths) {
  if (!paths || !paths.length) return;
  const resp = await fetch(`${API_BASE}/api/v1/media/showcase/delete`, {
    method: 'POST', headers: await authHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify({ paths }),
  });
  if (!resp.ok) throw new Error(await errorText(resp));
}

export async function showcaseRaw(path) {
  const resp = await fetch(`${API_BASE}/api/v1/media/showcase/raw?path=${encodeURIComponent(path)}`, { headers: await authHeaders() });
  if (!resp.ok) throw new Error(await errorText(resp));
  return await resp.blob();
}

// ---------------- 绘本动画（模式二，1080p）：R2 + 阿里云 OSS 香港 ----------------
// 播放地址：后端按访客 IP 判断国内 / 海外；拿不到国家时按浏览器时区补判（中国大陆时区走 OSS）
const CN_TZ = ['Asia/Shanghai', 'Asia/Chongqing', 'Asia/Harbin', 'Asia/Urumqi', 'Asia/Kashgar', 'PRC'];
let _videoBase = null;
export async function videoBases() {
  if (_videoBase) return _videoBase;
  let st = { region: 'unknown', base_cn: MEDIA_BASE_URL, base_global: MEDIA_BASE_URL };
  try {
    const resp = await fetch(`${API_BASE}/api/v1/media/showcase/video-base`);
    if (resp.ok) st = await resp.json();
  } catch { /* 拿不到时都用 R2 */ }
  let region = st.region;
  if (region === 'unknown') {
    let tz = '';
    try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch { /* 忽略 */ }
    region = CN_TZ.includes(tz) ? 'cn' : 'global';
  }
  _videoBase = {
    region, primary: st.primary || 'r2',
    cn: (st.base_cn || st.base_global || MEDIA_BASE_URL).replace(/\/+$/, ''),
    global: (st.base_global || MEDIA_BASE_URL).replace(/\/+$/, ''),
    fallback: (st.base_fallback || '').replace(/\/+$/, ''),
  };
  return _videoBase;
}

// 一个语言版本的播放地址：国内访客且国内副本已上传 → OSS，否则 R2；fallback 留给播放失败时切换。
// 后端以 OSS 为主时一律从 OSS 播放，fallback 为 R2。
export function videoUrls(bases, v) {
  if (!v || !v.src) return null;
  if (bases.primary === 'oss') {
    const f = (k) => (k && bases.fallback ? `${bases.fallback}/${k}` : '');
    return { src: `${bases.cn}/${v.src}`, poster: v.poster ? `${bases.cn}/${v.poster}` : '', fallback: f(v.src) };
  }
  const g = (k) => `${bases.global}/${k}`;
  const c = (k) => `${bases.cn}/${k}`;
  const useCn = bases.region === 'cn' && v.cn && bases.cn !== bases.global;
  return {
    src: useCn ? c(v.src) : g(v.src),
    poster: v.poster ? (useCn ? c(v.poster) : g(v.poster)) : '',
    fallback: useCn ? g(v.src) : '',
  };
}

// 管理员：签发直传地址 → { video: {key, r2, cn}, poster: {key, r2, cn} }
export async function showcaseVideoPresign(workId, lang, videoSize, posterSize) {
  const resp = await fetch(`${API_BASE}/api/v1/media/showcase/video/presign`, {
    method: 'POST', headers: await authHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ work_id: workId, lang, video: { size: videoSize }, poster: { size: posterSize } }),
  });
  if (!resp.ok) throw new Error(await errorText(resp));
  return await resp.json();
}

export async function showcaseVideoDelete(keys) {
  keys = (keys || []).filter(Boolean);
  if (!keys.length) return;
  const resp = await fetch(`${API_BASE}/api/v1/media/showcase/video/delete`, {
    method: 'POST', headers: await authHeaders({ 'Content-Type': 'application/json' }), body: JSON.stringify({ keys }),
  });
  if (!resp.ok) throw new Error(await errorText(resp));
}

// 直传到桶（PUT），带进度回调；类型必须与签名时一致。上传进行中视为"有操作"，后台不会因空闲而自动退出
export function putToBucket(url, blob, contentType, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', url);
    xhr.setRequestHeader('Content-Type', contentType);
    xhr.upload.onprogress = (e) => { keepAlive(); if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300 ? resolve() : reject(new Error(`上传失败（${xhr.status}）${xhr.responseText ? '：' + xhr.responseText.slice(0, 200) : ''}`)));
    xhr.onerror = () => reject(new Error('上传失败：网络错误，或存储桶未允许本站跨域上传（CORS）。'));
    xhr.send(blob);
  });
}
