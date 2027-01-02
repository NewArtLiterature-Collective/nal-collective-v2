// ShowcaseAdmin.jsx —— 管理后台：陈伯吹新儿童文学绘本插画大赛厅布展
// 录入陈伯吹新儿童文学绘本插画大赛历届绘本 / 插画的 AI 评审佳作：作品名称、届次、署名（选填）、简短判词、页面图片。
// 图片在浏览器内压缩（长边 ≤ 2400px，JPEG）并【烧入水印】后，经后端上传到 Cloudflare R2 公开桶 showcase/，按顺序存为 <作品ID>/001.jpg …
// 桶里只存带水印的版本，原图不上传——即使有人拿到图片直链，下载到的也是带水印的图。
// 只有管理员（JWT app_metadata.role = 'admin'）可写，见 showcase_hall.sql。
// 绘本动画（模式二，1080p）：每件绘本可挂中文、英文两个配音版（见 nal-api/sql/showcase_video.sql）。
//   视频不经后端中转：后端签发直传地址，浏览器同时 PUT 到 R2（海外播放）和阿里云 OSS 香港（国内播放）；
//   封面在浏览器里从视频第 1 秒截取。动画单独发布（video_published），与作品本身的发布开关分开。
import React, { useState, useEffect } from 'react';
import { supabase } from './supabaseClient';
import { showcaseUrl, cleanTitle } from './Showcase';
import { showcaseUpload, showcaseDelete, showcaseRaw, showcaseVideoPresign, showcaseVideoDelete, putToBucket, videoBases, videoUrls, showcaseSyncCn, initMediaRegion, imgFallback, swapImg } from './media';

// ---- 绘本动画 ----
const VIDEO_LANGS = [['zh', '中文配音版'], ['en', '英文配音版']];
const fmtDur = (s) => (s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : '—');

// 读取本地视频的时长、尺寸，并在第 1 秒截一张封面（长边 1280，JPEG）
function probeVideo(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const v = document.createElement('video');
    v.preload = 'auto'; v.muted = true; v.playsInline = true; v.src = url;
    const fail = () => { URL.revokeObjectURL(url); reject(new Error('无法读取这个视频文件（请用 H.264 编码的 MP4）。')); };
    v.onerror = fail;
    v.onloadedmetadata = () => { v.currentTime = Math.min(1, (v.duration || 2) / 10); };
    v.onseeked = () => {
      const scale = Math.min(1, 1280 / Math.max(v.videoWidth, v.videoHeight));
      const c = document.createElement('canvas');
      c.width = Math.round(v.videoWidth * scale); c.height = Math.round(v.videoHeight * scale);
      c.getContext('2d').drawImage(v, 0, 0, c.width, c.height);
      c.toBlob(b => {
        URL.revokeObjectURL(url);
        if (!b) return fail();
        resolve({ duration: Math.round(v.duration * 10) / 10, width: v.videoWidth, height: v.videoHeight, poster: b });
      }, 'image/jpeg', 0.85);
    };
  });
}

function VideoPanel({ work, onChanged, addLog }) {
  const [busy, setBusy] = useState('');
  const [bases, setBases] = useState(null);
  useEffect(() => { videoBases().then(setBases); }, []);
  const vids = work.videos || {};

  const upload = async (lang, file) => {
    if (!file) return;
    if (!/\.mp4$/i.test(file.name) && file.type !== 'video/mp4') return alert('请选择 MP4 视频。');
    try {
      setBusy(`${lang}：读取视频…`);
      const meta = await probeVideo(file);
      if (Math.min(meta.width, meta.height) > 1080 &&
        !window.confirm(`这个视频是 ${meta.width}×${meta.height}，超过 1080p，文件和播放流量都会偏大。仍要上传吗？`)) { setBusy(''); return; }
      setBusy(`${lang}：申请上传地址…`);
      const sig = await showcaseVideoPresign(work.id, lang, file.size, meta.poster.size);
      const step = (label) => (p) => setBusy(`${lang}：${label} ${Math.round(p * 100)}%`);
      const tagged = (label, p) => p.catch(e => { throw new Error(`${label}：${e.message}`); });
      let cn = false;
      if (sig.video.r2) {          // 后端以 R2 为主：先传 R2，再传国内 OSS 副本
        await tagged('视频上传到海外 R2', putToBucket(sig.video.r2, file, 'video/mp4', step('上传视频（海外 R2）')));
        await tagged('封面上传到海外 R2', putToBucket(sig.poster.r2, meta.poster, 'image/jpeg', step('上传封面（海外 R2）')));
        if (sig.video.cn) {
          try {
            await tagged('视频上传到国内 OSS', putToBucket(sig.video.cn, file, 'video/mp4', step('上传视频（国内 OSS）')));
            await tagged('封面上传到国内 OSS', putToBucket(sig.poster.cn, meta.poster, 'image/jpeg', step('上传封面（国内 OSS）')));
            cn = true;
          } catch (e) {
            addLog(`⚠️ 《${cleanTitle(work.title)}》${lang} 国内副本上传失败，国内访客将从 R2 播放：${e.message}`);
          }
        }
      } else {                     // 后端以阿里云 OSS 为唯一存储：只传 OSS
        await tagged('视频上传到阿里云 OSS', putToBucket(sig.video.cn, file, 'video/mp4', step('上传视频（阿里云 OSS）')));
        await tagged('封面上传到阿里云 OSS', putToBucket(sig.poster.cn, meta.poster, 'image/jpeg', step('上传封面（阿里云 OSS）')));
        cn = true;
      }
      const old = vids[lang];
      const next = { ...vids, [lang]: { src: sig.video.key, poster: sig.poster.key, duration: meta.duration, width: meta.width, height: meta.height, cn } };
      const { error } = await supabase.from('showcase_works').update({ videos: next }).eq('id', work.id);
      if (error) { await showcaseVideoDelete([sig.video.key, sig.poster.key]).catch(() => {}); throw new Error(error.message); }
      if (old) await showcaseVideoDelete([old.src, old.poster]).catch(e => addLog(`⚠️ 旧视频删除失败：${e.message}`));
      addLog(`🎬 《${cleanTitle(work.title)}》${lang === 'zh' ? '中文' : '英文'}版动画已上传（${fmtDur(meta.duration)}，${meta.width}×${meta.height}${cn ? '，国内副本已同步' : ''}）`);
      onChanged();
    } catch (e) {
      alert('动画上传失败：' + e.message);
    } finally { setBusy(''); }
  };

  const removeLang = async (lang) => {
    if (!window.confirm(`删除《${cleanTitle(work.title)}》的${lang === 'zh' ? '中文' : '英文'}版动画？`)) return;
    const old = vids[lang];
    const next = { ...vids }; delete next[lang];
    const patch = { videos: next };
    if (!next.zh && !next.en) patch.video_published = false;
    const { error } = await supabase.from('showcase_works').update(patch).eq('id', work.id);
    if (error) return alert('操作失败：' + error.message);
    if (old) await showcaseVideoDelete([old.src, old.poster]).catch(e => addLog(`⚠️ 视频文件删除失败（记录已删）：${e.message}`));
    addLog(`🗑️ 已删除《${cleanTitle(work.title)}》${lang === 'zh' ? '中文' : '英文'}版动画`);
    onChanged();
  };

  const togglePublish = async () => {
    if (!work.video_published && !vids.zh && !vids.en) return alert('请先上传动画。');
    const { error } = await supabase.from('showcase_works').update({ video_published: !work.video_published }).eq('id', work.id);
    if (error) return alert('操作失败：' + error.message);
    addLog(`🎛️ 《${cleanTitle(work.title)}》动画已${work.video_published ? '撤下' : '发布'}`);
    onChanged();
  };

  return (
    <div style={{ background: '#0b0f14', border: '1px solid #2e3440', borderRadius: '6px', padding: '12px 14px', margin: '4px 0 10px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '8px', marginBottom: '10px' }}>
        <span style={{ color: '#88c0d0', fontWeight: 'bold' }}>🎬 绘本动画（模式二，1080p）</span>
        <span style={{ fontSize: '12px', color: '#888' }}>
          动画状态：<strong style={{ color: work.video_published ? '#a3be8c' : '#bf616a' }}>{work.video_published ? '已发布' : '未发布'}</strong>
          <button onClick={togglePublish} disabled={!!busy} style={{ ...actBtn, marginLeft: '10px' }}>{work.video_published ? '撤下动画' : '发布动画'}</button>
        </span>
      </div>
      {VIDEO_LANGS.map(([lang, label]) => {
        const v = vids[lang];
        const u = bases && v ? videoUrls(bases, v) : null;
        return (
          <div key={lang} style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap', padding: '6px 0', borderTop: '1px dashed #222' }}>
            <span style={{ width: '90px', color: '#d8dee9' }}>{label}</span>
            {v ? (
              <>
                {u?.poster && <img src={u.poster} onError={swapImg(u.fallback ? u.fallback.replace(/\.mp4$/, '-poster.jpg') : '')} alt="" style={{ width: '96px', height: '54px', objectFit: 'cover', border: '1px solid #333' }} />}
                <span style={{ color: '#aaa', fontSize: '12px' }}>{fmtDur(v.duration)} · {v.width}×{v.height} · {bases?.primary === 'oss' ? '阿里云 OSS' : (v.cn ? '国内副本 ✓' : '国内副本 ✗（国内从 R2 播放）')}</span>
                {u?.src && <a href={u.src} target="_blank" rel="noreferrer" style={{ color: '#ebcb8b', fontSize: '12px' }}>试看</a>}
                <label style={{ ...actBtn, display: 'inline-block' }}>替换<input type="file" accept="video/mp4,.mp4" hidden disabled={!!busy} onChange={e => { upload(lang, e.target.files[0]); e.target.value = ''; }} /></label>
                <button onClick={() => removeLang(lang)} disabled={!!busy} style={{ ...actBtn, color: '#bf616a', borderColor: '#bf616a' }}>删除</button>
              </>
            ) : (
              <label style={{ ...actBtn, display: 'inline-block' }}>上传 MP4<input type="file" accept="video/mp4,.mp4" hidden disabled={!!busy} onChange={e => { upload(lang, e.target.files[0]); e.target.value = ''; }} /></label>
            )}
          </div>
        );
      })}
      {busy && <div style={{ color: '#ebcb8b', fontSize: '12px', marginTop: '8px' }}>⏳ {busy}（请不要关闭页面）</div>}
    </div>
  );
}

const MAX_EDGE = 2400;
const JPEG_QUALITY = 0.88;

// ---- 水印（如需调整文字或浓淡，改这里）----
export const WATERMARK_TEXT = '陈伯吹新儿童文学绘本插画大赛 · 新艺文社';
export const WATERMARK_SUB = 'www.nal-ai.org';
const WM_TILE_ALPHA = 0.10;    // 斜向平铺的淡水印（覆盖全图，防裁切）
const WM_CORNER_ALPHA = 0.80;  // 右下角署名水印

// 在画布上烧入水印：全图斜向淡色平铺 + 右下角署名。白字配深色描边，深浅底色上都看得见。
// text：水印文字（各展厅不同，缺省为绘本插画大赛厅）
export function drawWatermark(ctx, w, h, text = WATERMARK_TEXT) {
  const base = Math.max(14, Math.round(Math.min(w, h) * 0.026));
  const family = '"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC","Noto Sans SC",sans-serif';

  ctx.save();
  ctx.translate(w / 2, h / 2);
  ctx.rotate(-Math.PI / 6);
  ctx.font = `${base}px ${family}`;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';
  ctx.lineWidth = Math.max(1, base / 10);
  ctx.fillStyle = `rgba(255,255,255,${WM_TILE_ALPHA})`;
  ctx.strokeStyle = `rgba(0,0,0,${WM_TILE_ALPHA * 0.6})`;
  const stepX = ctx.measureText(text).width + base * 5;
  const stepY = base * 7;
  const R = Math.sqrt(w * w + h * h) / 2 + stepX;
  let row = 0;
  for (let y = -R; y <= R; y += stepY, row++) {
    for (let x = -R + (row % 2) * (stepX / 2); x <= R; x += stepX) {
      ctx.strokeText(text, x, y);
      ctx.fillText(text, x, y);
    }
  }
  ctx.restore();

  ctx.save();
  const pad = Math.round(base * 0.9);
  ctx.textAlign = 'right';
  ctx.textBaseline = 'alphabetic';
  ctx.shadowColor = 'rgba(0,0,0,0.55)';
  ctx.shadowBlur = Math.max(2, base / 4);
  ctx.fillStyle = `rgba(255,255,255,${WM_CORNER_ALPHA})`;
  ctx.font = `${Math.round(base * 0.75)}px ${family}`;
  ctx.fillText(WATERMARK_SUB, w - pad, h - pad);
  ctx.font = `bold ${base}px ${family}`;
  ctx.fillText(`© ${text}`, w - pad, h - pad - Math.round(base * 1.05));
  ctx.restore();
}

// 文件名自然排序：p2 排在 p10 前面
const naturalCompare = (a, b) => a.name.localeCompare(b.name, 'zh-CN', { numeric: true, sensitivity: 'base' });

// 浏览器内压缩为 JPEG（并烧入水印；wmText 为水印文字，创作大赛厅也复用此函数）
export async function compressImage(file, wmText = WATERMARK_TEXT) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
  const w = Math.round(bitmap.width * scale), h = Math.round(bitmap.height * scale);
  const canvas = document.createElement('canvas');
  canvas.width = w; canvas.height = h;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, w, h);      // PNG 透明底填白
  ctx.drawImage(bitmap, 0, 0, w, h);
  bitmap.close && bitmap.close();
  drawWatermark(ctx, w, h, wmText);                       // 烧入水印
  return await new Promise((resolve, reject) =>
    canvas.toBlob(b => (b ? resolve(b) : reject(new Error('图片压缩失败'))), 'image/jpeg', JPEG_QUALITY));
}

const emptyForm = { id: null, category: 'picturebook', edition: '', title: '', byline: '', verdict: '', page_format: 'single', sort_order: 0, publish: true };

export default function ShowcaseAdmin({ addLog = () => {} }) {
  const [works, setWorks] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [files, setFiles] = useState([]);
  const [busy, setBusy] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [hallOpen, setHallOpen] = useState(true);     // site_settings.is_showcase_active
  const [mediaPrimary, setMediaPrimary] = useState('r2');   // 后端主存储：r2（有"国内副本"）或 oss（唯一存储，不再需要同步）

  const loadSetting = async () => {
    const { data, error } = await supabase.from('site_settings').select('is_showcase_active').eq('id', 1).maybeSingle();
    if (error) { addLog(`⚠️ 读取本厅开关失败（请确认已运行 showcase_lock.sql）: ${error.message}`); return; }
    setHallOpen(data?.is_showcase_active !== false);
  };
  const toggleHall = async () => {
    const next = !hallOpen;
    if (!next && !window.confirm('锁定后，访客将看不到本厅任何展品（管理员仍可预览）。确定锁定？')) return;
    const { data, error } = await supabase.from('site_settings').update({ is_showcase_active: next }).eq('id', 1).select();
    if (error) return alert('操作失败：' + error.message);
    if (!data || data.length === 0) return alert('操作未生效：请检查管理员权限。');
    setHallOpen(data[0].is_showcase_active !== false);
    addLog(`🎛️ 陈伯吹新儿童文学绘本插画大赛厅已${next ? '开放' : '锁定'}`);
  };

  const [videoOpen, setVideoOpen] = useState(null);   // 展开动画面板的作品 ID
  const [videoReady, setVideoReady] = useState(true); // 数据库是否已有动画字段（showcase_video.sql）
  const load = async () => {
    const mb = await initMediaRegion();              // 国内管理员的缩略图从阿里云 OSS 读取
    setMediaPrimary(mb.primary || 'r2');
    const { data, error } = await supabase.from('showcase_works').select('*')
      .order('category').order('sort_order', { ascending: false }).order('created_at', { ascending: false });
    if (error) { addLog(`❌ 陈伯吹新儿童文学绘本插画大赛厅读取失败: ${error.message}`); return; }
    setVideoReady((data || []).length === 0 || 'videos' in data[0]);
    setWorks(data || []);
  };
  useEffect(() => { load(); loadSetting(); }, []);

  const pickFiles = (e) => {
    const picked = Array.from(e.target.files || []).filter(f => /^image\/(jpeg|png)$/.test(f.type)).sort(naturalCompare);
    if (picked.length < (e.target.files || []).length) alert('只接受 JPG / PNG，其他文件已忽略。');
    setFiles(picked);
    e.target.value = '';
  };
  const move = (i, d) => setFiles(prev => {
    const a = [...prev]; const j = i + d;
    if (j < 0 || j >= a.length) return a;
    [a[i], a[j]] = [a[j], a[i]]; return a;
  });

  const startNew = () => { setForm(emptyForm); setFiles([]); setShowForm(true); };
  const startEdit = (w) => {
    setForm({ id: w.id, category: w.category, edition: w.edition || '', title: cleanTitle(w.title), byline: w.byline || '',
      verdict: w.verdict || '', page_format: w.page_format || 'single', sort_order: w.sort_order || 0, publish: w.is_published });
    setFiles([]); setShowForm(true);
  };

  const save = async (e) => {
    e.preventDefault();
    if (!form.title.trim()) return alert('请填写作品名称。');
    if (!form.verdict.trim()) return alert('请填写判词。');
    if (!form.id && files.length === 0) return alert('请选择作品图片。');
    const row = {
      category: form.category, edition: form.edition.trim() || null, title: cleanTitle(form.title),
      byline: form.byline.trim() || null, verdict: form.verdict.trim(),
      page_format: form.category === 'picturebook' ? form.page_format : 'single',
      sort_order: parseInt(form.sort_order, 10) || 0, is_published: !!form.publish,
    };
    try {
      if (form.id) {
        // 编辑：只改文字信息；如重新选了图片，则整体替换页面
        if (files.length > 0) {
          const old = works.find(w => w.id === form.id);
          const paths = await uploadPages(form.id, files);
          row.pages = paths; row.cover_index = 0; row.watermarked = true;
          const stale = (old?.pages || []).filter(p => !paths.includes(p));
          if (stale.length) await showcaseDelete(stale);
        }
        const { error } = await supabase.from('showcase_works').update(row).eq('id', form.id);
        if (error) throw error;
        addLog(`✅ 陈伯吹新儿童文学绘本插画大赛厅：已更新《${row.title}》`);
      } else {
        const id = crypto.randomUUID();
        const paths = await uploadPages(id, files);
        const { error } = await supabase.from('showcase_works').insert({ id, ...row, pages: paths, cover_index: 0, watermarked: true });
        if (error) {
          await showcaseDelete(paths).catch(() => {});
          throw error;
        }
        addLog(`✅ 陈伯吹新儿童文学绘本插画大赛厅：已录入《${row.title}》（${paths.length} 张图）`);
      }
      setShowForm(false); setForm(emptyForm); setFiles([]);
      load();
    } catch (err) {
      alert('保存失败：' + err.message);
      addLog(`❌ 陈伯吹新儿童文学绘本插画大赛厅保存失败: ${err.message}`);
    } finally {
      setBusy('');
    }
  };

  const uploadPages = async (id, list) => {
    const paths = [];
    for (let i = 0; i < list.length; i++) {
      setBusy(`正在压缩上传 ${i + 1} / ${list.length} …`);
      const blob = await compressImage(list[i]);
      const path = `${id}/${String(i + 1).padStart(3, '0')}_${Date.now()}.jpg`;
      try {
        await showcaseUpload(path, blob);
      } catch (error) {
        if (paths.length) await showcaseDelete(paths).catch(() => {});
        throw new Error(`第 ${i + 1} 张上传失败：${error.message}`);
      }
      paths.push(path);
    }
    return paths;
  };

  // ---- 为已上传、尚未加水印的作品补加水印 ----
  // 从桶里取回现有图片 → 烧入水印 → 以新文件名上传 → 更新页面列表 → 删除无水印的旧图。
  // 任何一张失败：删掉本次新传的图，保留原状，不会出现一半有水印一半没有。
  const retrofitWork = async (w) => {
    const old = w.pages || [];
    const fresh = [];
    try {
      for (let i = 0; i < old.length; i++) {
        setBusy(`《${cleanTitle(w.title)}》补加水印 ${i + 1} / ${old.length} …`);
        let raw;
        try { raw = await showcaseRaw(old[i]); } catch (e) { throw new Error(`第 ${i + 1} 张读取失败：${e.message}`); }
        const blob = await compressImage(raw);          // 尺寸已合规，只加水印并重新编码
        const path = `${w.id}/${String(i + 1).padStart(3, '0')}_wm_${Date.now()}.jpg`;
        try { await showcaseUpload(path, blob); } catch (e) { throw new Error(`第 ${i + 1} 张上传失败：${e.message}`); }
        fresh.push(path);
      }
      const { error } = await supabase.from('showcase_works').update({ pages: fresh, watermarked: true }).eq('id', w.id);
      if (error) throw error;
      if (old.length) await showcaseDelete(old).catch(() => {});
      addLog(`🖋 《${cleanTitle(w.title)}》已补加水印（${fresh.length} 张），无水印旧图已删除`);
      return true;
    } catch (err) {
      if (fresh.length) await showcaseDelete(fresh).catch(() => {});
      addLog(`❌ 《${cleanTitle(w.title)}》补加水印失败，已保留原图: ${err.message}`);
      alert(`《${cleanTitle(w.title)}》补加水印失败：${err.message}`);
      return false;
    }
  };
  const retrofitOne = async (w) => {
    if (!window.confirm(`为《${cleanTitle(w.title)}》的 ${(w.pages || []).length} 张图补加水印？\n请先确认这件作品的缩略图上还没有水印，避免重复加。`)) return;
    await retrofitWork(w); setBusy(''); load();
  };
  const retrofitAll = async () => {
    const todo = works.filter(w => !w.watermarked);
    if (!todo.length) return;
    if (!window.confirm(`为 ${todo.length} 件尚未加水印的作品补加水印？\n过程中请不要关闭页面。`)) return;
    let ok = 0;
    for (const w of todo) { if (await retrofitWork(w)) ok++; }
    setBusy(''); load();
    alert(`补加水印完成：成功 ${ok} 件，失败 ${todo.length - ok} 件。`);
  };

  // 国内副本：把 R2 里的展厅图片（绘本插画厅 + 创作大赛厅封面）补齐到阿里云 OSS 香港，国内访客从那里读取
  const syncCn = async () => {
    if (!window.confirm('把展厅里的全部图片同步一份到国内（阿里云 OSS 香港）？\n已同步过的会跳过。过程中请不要关闭页面。')) return;
    try {
      let done = 0, total = 0, left = 1, fails = [];
      while (left > 0) {
        const r = await showcaseSyncCn();
        done += r.copied; total = r.total; left = r.remaining; fails = fails.concat(r.failed || []);
        setBusy(`同步国内副本：本次已复制 ${done} 张，还剩 ${left} 张（共 ${total} 张）`);
        if (r.copied === 0 && left > 0) break;     // 这一批全部失败，停下来避免空转
      }
      setBusy('');
      addLog(`🇨🇳 国内副本同步完成：复制 ${done} 张，共 ${total} 张${left > 0 ? `，仍有 ${left} 张未同步` : ''}`);
      if (fails.length) addLog(`⚠️ 部分失败：${fails.join('；')}`);
      alert(left > 0 ? `已复制 ${done} 张，仍有 ${left} 张失败，详见日志。` : `国内副本已齐全（共 ${total} 张）。`);
    } catch (e) {
      setBusy('');
      alert('同步失败：' + e.message);
    }
  };

  const togglePublish = async (w) => {
    const { error } = await supabase.from('showcase_works').update({ is_published: !w.is_published }).eq('id', w.id);
    if (error) return alert('操作失败：' + error.message);
    addLog(`🎛️ 《${cleanTitle(w.title)}》已${w.is_published ? '撤下' : '发布'}`);
    load();
  };
  const setCover = async (w, i) => {
    const { error } = await supabase.from('showcase_works').update({ cover_index: i }).eq('id', w.id);
    if (error) return alert('操作失败：' + error.message);
    load();
  };
  const remove = async (w) => {
    if (!window.confirm(`确定删除《${cleanTitle(w.title)}》？图片和动画会一并删除，不可恢复。`)) return;
    const { error } = await supabase.from('showcase_works').delete().eq('id', w.id);
    if (error) return alert('删除失败：' + error.message);
    if ((w.pages || []).length) await showcaseDelete(w.pages).catch(e => addLog(`⚠️ 图片删除失败（记录已删）: ${e.message}`));
    const vk = Object.values(w.videos || {}).flatMap(v => [v.src, v.poster]);
    if (vk.length) await showcaseVideoDelete(vk).catch(e => addLog(`⚠️ 动画删除失败（记录已删）: ${e.message}`));
    addLog(`🗑️ 已删除《${cleanTitle(w.title)}》`);
    load();
  };

  const inp = { width: '100%', padding: '8px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px', boxSizing: 'border-box', fontFamily: 'inherit' };
  const lbl = { display: 'block', marginBottom: '5px', color: '#888', fontSize: '13px' };

  return (
    <div style={{ padding: '20px', background: '#111', border: '1px solid #222', borderRadius: '4px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '15px', flexWrap: 'wrap', gap: '10px' }}>
        <div>
          <h3 style={{ margin: '0 0 6px', color: '#a3be8c' }}>📚 陈伯吹新儿童文学绘本插画大赛厅布展（共 {works.length} 件，已发布 {works.filter(w => w.is_published).length} 件）</h3>
          <p style={{ margin: 0, color: '#64748b', fontSize: '12px' }}>录入历届绘本、插画的 AI 评审佳作。本厅常年开放，不受新艺文社竞赛厅开关影响；布展或整改时可单独锁定本厅。作品发布后即可见，撤下后前台不再显示。</p>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
          <span style={{ color: '#888', fontSize: '13px' }}>
            本厅状态：<strong style={{ color: hallOpen ? '#a3be8c' : '#bf616a' }}>{hallOpen ? '🟢 开放中' : '🔴 已锁定'}</strong>
          </span>
          <button onClick={toggleHall} style={{ padding: '8px 16px', backgroundColor: hallOpen ? '#bf616a' : '#a3be8c', color: hallOpen ? '#fff' : '#000', border: 'none', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>
            {hallOpen ? '🔒 锁定本厅' : '📢 开放本厅'}
          </button>
          {works.some(w => !w.watermarked) && (
            <button onClick={retrofitAll} disabled={!!busy} style={{ padding: '8px 16px', backgroundColor: '#ebcb8b', color: '#000', border: 'none', cursor: busy ? 'wait' : 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>
              🖋 一键补加水印（{works.filter(w => !w.watermarked).length} 件）
            </button>
          )}
          {mediaPrimary !== 'oss' && <button onClick={syncCn} disabled={!!busy} title="把展厅图片同步到阿里云 OSS 香港，供国内访客读取" style={{ padding: '8px 16px', backgroundColor: 'transparent', color: '#88c0d0', border: '1px solid #88c0d0', cursor: busy ? 'wait' : 'pointer', borderRadius: '4px' }}>
            🇨🇳 同步国内副本
          </button>}
          <a href="/gallery?hall=showcase" title="在当前页面打开（登录状态只在本标签页有效）" style={{ color: '#ebcb8b', fontSize: '13px' }}>👁️ 预览展厅</a>
          <button onClick={() => (showForm ? setShowForm(false) : startNew())} style={{ padding: '8px 16px', backgroundColor: '#5e81ac', color: '#fff', border: 'none', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>
            {showForm ? '收起' : '➕ 录入佳作'}
          </button>
        </div>
      </div>

      {!videoReady && (
        <div style={{ color: '#ebcb8b', background: 'rgba(235,203,139,.08)', border: '1px solid #ebcb8b', borderRadius: '4px', padding: '8px 12px', fontSize: '13px', marginBottom: '12px' }}>
          ⚠️ 当前数据库还没有绘本动画字段，"🎬 动画"功能暂不可用。请在本环境的 Supabase SQL Editor 运行 nal-api/sql/showcase_video.sql。
        </div>
      )}
      {busy && !showForm && <div style={{ color: '#ebcb8b', fontSize: '13px', marginBottom: '12px' }}>⏳ {busy}</div>}

      {showForm && (
        <form onSubmit={save} style={{ borderTop: '1px dashed #333', paddingTop: '18px', marginBottom: '20px', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '14px' }}>
          <div>
            <label style={lbl}>类别</label>
            <select value={form.category} onChange={e => setForm({ ...form, category: e.target.value })} style={inp}>
              <option value="picturebook">绘本（翻书阅读）</option>
              <option value="illustration">插画</option>
            </select>
          </div>
          <div>
            <label style={lbl}>届次（分组标题）</label>
            <input value={form.edition} onChange={e => setForm({ ...form, edition: e.target.value })} placeholder="例如：第二届" style={inp} />
          </div>
          <div>
            <label style={lbl}>作品名称（不用加书名号）</label>
            <input value={form.title} onChange={e => setForm({ ...form, title: e.target.value })} style={inp} />
          </div>
          <div>
            <label style={lbl}>署名（选填，需作者授权）</label>
            <input value={form.byline} onChange={e => setForm({ ...form, byline: e.target.value })} placeholder="例如：文 / 某某　图 / 某某" style={inp} />
          </div>
          {form.category === 'picturebook' && (
            <div>
              <label style={lbl}>页面格式</label>
              <select value={form.page_format} onChange={e => setForm({ ...form, page_format: e.target.value })} style={inp}>
                <option value="single">单页（宽屏两页并排、首页为封面）</option>
                <option value="spread">跨页合图（每张图已是左右两页）</option>
              </select>
            </div>
          )}
          <div>
            <label style={lbl}>排序权重（大的靠前）</label>
            <input type="number" value={form.sort_order} onChange={e => setForm({ ...form, sort_order: e.target.value })} style={inp} />
          </div>
          <div style={{ gridColumn: '1 / -1' }}>
            <label style={lbl}>简短判词</label>
            <textarea value={form.verdict} onChange={e => setForm({ ...form, verdict: e.target.value })} rows={3} style={inp}
              placeholder="一两句话，例如佳作报告里作品名后面的那句" />
          </div>
          <div style={{ gridColumn: '1 / -1' }}>
            <label style={lbl}>{form.id ? '重新选择图片（不选则保留原图；新图会自动加水印）' : '作品图片（可多选，按文件名排序，可上下调整；上传时自动加水印）'}</label>
            <input type="file" multiple accept=".jpg,.jpeg,.png,image/jpeg,image/png" onChange={pickFiles} style={{ color: '#ccc' }} />
            {files.length > 0 && (
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginTop: '10px' }}>
                {files.map((f, i) => (
                  <div key={f.name + i} style={{ background: '#222', border: '1px solid #333', borderRadius: '4px', padding: '4px 8px', fontSize: '12px', display: 'flex', alignItems: 'center', gap: '6px' }}>
                    <span style={{ color: '#ebcb8b' }}>{i + 1}</span>
                    <span style={{ maxWidth: '140px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{f.name}</span>
                    <button type="button" onClick={() => move(i, -1)} style={miniBtn}>↑</button>
                    <button type="button" onClick={() => move(i, 1)} style={miniBtn}>↓</button>
                    <button type="button" onClick={() => setFiles(files.filter((_, k) => k !== i))} style={{ ...miniBtn, color: '#bf616a' }}>×</button>
                  </div>
                ))}
              </div>
            )}
          </div>
          <label style={{ gridColumn: '1 / -1', color: '#d8dee9', fontSize: '13px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <input type="checkbox" checked={form.publish} onChange={e => setForm({ ...form, publish: e.target.checked })} /> 保存后立即在展厅发布
          </label>
          <div style={{ gridColumn: '1 / -1', display: 'flex', alignItems: 'center', gap: '15px' }}>
            <button type="submit" disabled={!!busy} style={{ padding: '8px 24px', backgroundColor: busy ? '#444' : '#a3be8c', color: '#000', border: 'none', cursor: busy ? 'wait' : 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>
              {form.id ? '💾 保存修改' : '💾 保存作品'}
            </button>
            {busy && <span style={{ color: '#ebcb8b', fontSize: '13px' }}>{busy}</span>}
          </div>
        </form>
      )}

      {works.length === 0 ? (
        <div style={{ color: '#4c566a', padding: '20px 0' }}>&gt;_ 尚未录入作品。</div>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px', textAlign: 'left' }}>
            <thead>
              <tr style={{ borderBottom: '2px solid #333', color: '#888' }}>
                <th style={{ padding: '8px' }}>类别</th><th style={{ padding: '8px' }}>届次</th><th style={{ padding: '8px' }}>作品</th>
                <th style={{ padding: '8px' }}>封面（点缩略图设为封面）</th><th style={{ padding: '8px' }}>权重</th><th style={{ padding: '8px' }}>状态</th><th style={{ padding: '8px' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {works.map(w => (
                <React.Fragment key={w.id}>
                <tr style={{ borderBottom: videoOpen === w.id ? 'none' : '1px solid #222', verticalAlign: 'top' }}>
                  <td style={{ padding: '8px' }}>{w.category === 'picturebook' ? '绘本' : '插画'}</td>
                  <td style={{ padding: '8px' }}>{w.edition || '—'}</td>
                  <td style={{ padding: '8px', maxWidth: '320px' }}>
                    <div style={{ color: '#eceff4' }}>《{cleanTitle(w.title)}》<span style={{ color: '#888' }}>{w.byline ? `　${w.byline}` : ''}</span></div>
                    <div style={{ color: '#888', fontSize: '12px', marginTop: '4px', lineHeight: 1.5 }}>{w.verdict}</div>
                  </td>
                  <td style={{ padding: '8px' }}>
                    <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap', maxWidth: '260px' }}>
                      {(w.pages || []).slice(0, 12).map((p, i) => (
                        <img key={p} src={showcaseUrl(p)} onError={imgFallback} alt="" onClick={() => setCover(w, i)} title={`第 ${i + 1} 张${i === (w.cover_index || 0) ? '（封面）' : ''}`}
                          style={{ width: '36px', height: '36px', objectFit: 'cover', cursor: 'pointer', border: i === (w.cover_index || 0) ? '2px solid #ebcb8b' : '1px solid #333' }} />
                      ))}
                      {(w.pages || []).length > 12 && <span style={{ color: '#888', fontSize: '11px' }}>共 {w.pages.length} 张</span>}
                    </div>
                  </td>
                  <td style={{ padding: '8px' }}>{w.sort_order}</td>
                  <td style={{ padding: '8px', color: w.is_published ? '#a3be8c' : '#bf616a' }}>
                    {w.is_published ? '已发布' : '未发布'}
                    {!w.watermarked && <div style={{ color: '#ebcb8b', fontSize: '11px', marginTop: '4px' }}>⚠️ 未加水印</div>}
                    {w.category === 'picturebook' && Object.keys(w.videos || {}).length > 0 && (
                      <div style={{ color: w.video_published ? '#a3be8c' : '#888', fontSize: '11px', marginTop: '4px' }}>
                        🎬 动画{w.video_published ? '已发布' : '未发布'}（{Object.keys(w.videos).map(l => (l === 'zh' ? '中' : '英')).join('、')}）
                      </div>
                    )}
                  </td>
                  <td style={{ padding: '8px', whiteSpace: 'nowrap' }}>
                    <button onClick={() => togglePublish(w)} style={actBtn}>{w.is_published ? '撤下' : '发布'}</button>
                    {!w.watermarked && <button onClick={() => retrofitOne(w)} disabled={!!busy} style={{ ...actBtn, color: '#ebcb8b', borderColor: '#ebcb8b' }}>补加水印</button>}
                    <button onClick={() => startEdit(w)} style={actBtn}>编辑</button>
                    {w.category === 'picturebook' && videoReady && <button onClick={() => setVideoOpen(videoOpen === w.id ? null : w.id)} style={{ ...actBtn, color: '#ebcb8b', borderColor: '#ebcb8b' }}>🎬 动画</button>}
                    <button onClick={() => remove(w)} style={{ ...actBtn, color: '#bf616a', borderColor: '#bf616a' }}>删除</button>
                  </td>
                </tr>
                {videoOpen === w.id && (
                  <tr style={{ borderBottom: '1px solid #222' }}>
                    <td colSpan={7} style={{ padding: '0 8px 8px' }}>
                      <VideoPanel work={w} onChanged={load} addLog={addLog} />
                    </td>
                  </tr>
                )}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

const miniBtn = { background: 'none', border: 'none', color: '#88c0d0', cursor: 'pointer', padding: '0 2px', fontSize: '12px' };
const actBtn = { marginRight: '6px', padding: '3px 10px', background: 'transparent', color: '#88c0d0', border: '1px solid #88c0d0', borderRadius: '4px', cursor: 'pointer', fontSize: '12px' };
