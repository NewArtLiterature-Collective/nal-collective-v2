// Animation.jsx —— 绘本转动画（用户端，/animation）
// 下单（上传书页 → 预估价 → 充值）→ 查看进度 → 审核（原页面 / 改图 / 动作说明 / 旁白，只能修改一轮，24 小时内）
// → 样片与补差价 → 观看与下载正片。生成都在制作服务器上做，本页只调 /api/v1/anim/*。
import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { animSettings, animQuote, myOrders, orderDetail, payOrder, payBalance, confirmOrder, createOrder } from './animApi';

const C = { bg: '#f8fafc', card: '#fff', line: '#e2e8f0', text: '#1e293b', mute: '#64748b', pri: '#4f46e5', warn: '#b45309', bad: '#b91c1c', ok: '#047857' };
const card = { background: C.card, border: `1px solid ${C.line}`, borderRadius: 10, padding: 18, marginBottom: 16 };
const btn = (bg = C.pri, dis) => ({ background: dis ? '#94a3b8' : bg, color: '#fff', border: 'none', borderRadius: 6, padding: '9px 18px', fontSize: 14, cursor: dis ? 'not-allowed' : 'pointer' });
const ghost = { background: 'transparent', color: C.pri, border: `1px solid ${C.pri}`, borderRadius: 6, padding: '7px 14px', fontSize: 13, cursor: 'pointer' };
const ta = { width: '100%', boxSizing: 'border-box', minHeight: 34, margin: '3px 0', font: 'inherit', fontSize: 13, border: `1px solid ${C.line}`, borderRadius: 4, padding: 5 };
const fmt = (s) => (s ? new Date(s).toLocaleString('zh-CN', { hour12: false }) : '');
const MODE = { 1: '模式一 · 让原作动起来', 2: '模式二 · 电影级改编' };
const ENGINE = { foreign: '国外', domestic: '国内（作品不出境）' };

export default function Animation() {
  const nav = useNavigate();
  const [sp, setSp] = useSearchParams();
  const [cfg, setCfg] = useState(null);
  const [orders, setOrders] = useState([]);
  const [err, setErr] = useState('');
  const openId = sp.get('order');

  const load = () => myOrders().then(r => setOrders(r.orders)).catch(e => setErr(e.message));
  useEffect(() => { animSettings().then(setCfg).catch(e => setErr(e.message)); load(); }, []);

  return (
    <div style={{ background: C.bg, minHeight: '100vh', color: C.text, fontFamily: 'system-ui,"PingFang SC","Microsoft YaHei",sans-serif' }}>
      <div style={{ maxWidth: 1180, margin: '0 auto', padding: '24px 16px' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <h1 style={{ margin: 0, fontSize: 24 }}>🎬 绘本动画</h1>
          <button style={ghost} onClick={() => nav('/dashboard')}>返回工作台</button>
        </div>
        {err && <div style={{ ...card, color: C.bad }}>{err}</div>}
        {openId
          ? <OrderView id={openId} onBack={() => { setSp({}); load(); }} />
          : <>
              <NewOrder cfg={cfg} onCreated={load} />
              <OrderList orders={orders} onOpen={(id) => setSp({ order: id })} />
            </>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------ 下单
function NewOrder({ cfg }) {
  const [title, setTitle] = useState('');
  const [mode, setMode] = useState(2);
  const [engine, setEngine] = useState('foreign');
  const [langs, setLangs] = useState(['zh']);
  const [files, setFiles] = useState([]);
  const [agree, setAgree] = useState(false);
  const [q, setQ] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const max = cfg?.max_pages || 30;

  const langKey = langs.join(',');
  const nPages = files.length;
  useEffect(() => {
    if (!nPages) return;
    animQuote({ mode, engine, langs: langKey.split(','), pages: nPages }).then(setQ).catch(e => setMsg(e.message));
  }, [mode, engine, langKey, nPages]);

  const pick = (e) => {
    const fs = [...e.target.files].filter(f => /\.(jpe?g|png)$/i.test(f.name)).sort((a, b) => a.name.localeCompare(b.name, 'zh', { numeric: true }));
    if (fs.length > max) { setMsg(`最多 ${max} 页`); return; }
    setFiles(fs); setMsg(''); if (!fs.length) setQ(null);
  };
  const toggleLang = (l) => setLangs(ls => ls.includes(l) ? (ls.length > 1 ? ls.filter(x => x !== l) : ls) : [...ls, l]);
  const ready = cfg?.accepting && title.trim() && files.length && agree && !busy;

  const submit = async () => {
    setBusy(true); setMsg('正在上传书页并检查内容，约需 1 分钟…');
    try {
      const r = await createOrder({ title: title.trim(), mode, engine, langs, files, agree });
      window.location.href = r.url;
    } catch (e) { setMsg(e.message); setBusy(false); }
  };

  if (cfg && !cfg.accepting) return <div style={card}>⏸ 绘本动画暂停接单{cfg.note ? `：${cfg.note}` : '。'}</div>;
  return (
    <div style={card}>
      <h2 style={{ margin: '0 0 12px', fontSize: 18 }}>新建绘本动画</h2>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(260px,1fr))', gap: 14 }}>
        <label>书名<br /><input value={title} onChange={e => setTitle(e.target.value)} maxLength={60} style={{ ...ta, minHeight: 0, padding: 8 }} /></label>
        <label>书页（JPG / PNG，按 01、02… 命名，最多 {max} 页）<br /><input type="file" multiple accept=".jpg,.jpeg,.png" onChange={pick} /></label>
        <div>模式<br />{[2, 1].map(m => <label key={m} style={{ marginRight: 14 }}><input type="radio" checked={mode === m} onChange={() => setMode(m)} /> {MODE[m]}</label>)}</div>
        <div>主镜头<br />{['foreign', 'domestic'].map(e => <label key={e} style={{ marginRight: 14 }}><input type="radio" checked={engine === e} onChange={() => setEngine(e)} /> {ENGINE[e]}</label>)}</div>
        <div>语言（第一种含在起步价里）<br />{Object.entries(cfg?.langs || { zh: '中文', en: '英文' }).map(([k, v]) => <label key={k} style={{ marginRight: 14 }}><input type="checkbox" checked={langs.includes(k)} onChange={() => toggleLang(k)} /> {v}</label>)}</div>
      </div>
      {files.length > 0 && <div style={{ color: C.mute, fontSize: 13, marginTop: 10 }}>已选 {files.length} 页：{files.slice(0, 6).map(f => f.name).join('、')}{files.length > 6 ? ' …' : ''}</div>}
      {q && <div style={{ marginTop: 12, padding: 12, background: '#eef2ff', borderRadius: 8, fontSize: 14 }}>
        预估价 <b style={{ fontSize: 20 }}>¥{q.total}</b>
        <span style={{ color: C.mute, marginLeft: 10 }}>起步 ¥{q.base} + {q.pages} 页 × ¥{q.per_page}{q.extra_langs ? ` + ${q.extra_langs} 种语言 × ¥${q.per_lang}` : ''}</span>
        <div style={{ color: C.mute, fontSize: 12, marginTop: 6 }}>先按预估价充值后开始制作。生成视频前会请您逐镜头审核（可修改一轮，24 小时内）；成片后按实际价格结算，如需补差价，补齐后取正片。本服务不退款，因本平台原因无法交付的除外。</div>
      </div>}
      <label style={{ display: 'block', marginTop: 12, fontSize: 13 }}>
        <input type="checkbox" checked={agree} onChange={e => setAgree(e.target.checked)} /> 我已阅读并同意《绘本转动画服务 版权声明与授权承诺》，确认所上传素材为本人所有或已获全部权利人授权，并知悉付款后不予退款（本平台原因无法交付的除外）。
      </label>
      <div style={{ marginTop: 12, display: 'flex', alignItems: 'center', gap: 12 }}>
        <button style={btn(C.pri, !ready)} disabled={!ready} onClick={submit}>{busy ? '处理中…' : q ? `充值 ¥${q.total} 并开始` : '充值并开始'}</button>
        {msg && <span style={{ fontSize: 13, color: busy ? C.mute : C.bad }}>{msg}</span>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------ 订单列表
function OrderList({ orders, onOpen }) {
  if (!orders.length) return null;
  return (
    <div style={card}>
      <h2 style={{ margin: '0 0 12px', fontSize: 18 }}>我的绘本动画</h2>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
        <tbody>
          {orders.map(o => (
            <tr key={o.id} style={{ borderTop: `1px solid ${C.line}`, cursor: 'pointer' }} onClick={() => onOpen(o.id)}>
              <td style={{ padding: 8 }}>《{o.title}》</td>
              <td style={{ padding: 8, color: C.mute }}>{MODE[o.mode].split(' ')[0]} · {o.pages} 页</td>
              <td style={{ padding: 8, color: o.status === 'awaiting_confirm' || o.status === 'awaiting_balance' ? C.warn : o.status === 'failed' ? C.bad : C.text }}>{o.status_text}</td>
              <td style={{ padding: 8, color: C.mute }}>{fmt(o.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ------------------------------------------------------------ 订单详情
function OrderView({ id, onBack }) {
  const [o, setO] = useState(null);
  const [err, setErr] = useState('');
  const load = () => orderDetail(id).then(setO).catch(e => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [id]);
  if (err) return <div style={{ ...card, color: C.bad }}>{err} <button style={ghost} onClick={onBack}>返回</button></div>;
  if (!o) return <div style={card}>加载中…</div>;
  const go = async (fn) => { try { window.location.href = (await fn(o.id)).url; } catch (e) { setErr(e.message); } };
  return (
    <>
      <div style={card}>
        <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 10 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 20 }}>《{o.title}》</h2>
            <div style={{ color: C.mute, fontSize: 13, marginTop: 4 }}>{MODE[o.mode]} · {ENGINE[o.engine]} · {o.pages} 页 · {o.langs.map(l => l === 'zh' ? '中文' : '英文').join('、')} · 订单号 {o.order_no}</div>
          </div>
          <button style={ghost} onClick={onBack}>返回列表</button>
        </div>
        <div style={{ marginTop: 12, fontSize: 15 }}>状态：<b>{o.status_text}</b>{o.progress?.note && o.progress.note !== o.status_text ? ` · ${o.progress.note}` : ''}</div>
        <div style={{ color: C.mute, fontSize: 13, marginTop: 4 }}>预估价 ¥{o.estimate_cny} · 已付 ¥{o.paid_cny}{o.actual_cny ? ` · 实际价格 ¥${o.actual_cny}` : ''}</div>
        {o.status === 'pending_payment' && <button style={{ ...btn(), marginTop: 12 }} onClick={() => go(payOrder)}>去充值 ¥{o.estimate_cny}</button>}
        {['queued', 'preparing', 'revising', 'producing'].includes(o.status) && <div style={{ color: C.mute, fontSize: 13, marginTop: 8 }}>制作在后台进行，可以关闭本页；需要您审核或完成时会发邮件通知。</div>}
      </div>
      {o.status === 'awaiting_confirm' && o.review && <Review o={o} onDone={load} />}
      {o.status === 'awaiting_balance' && (
        <div style={card}>
          <h3 style={{ marginTop: 0 }}>样片</h3>
          {Object.entries(o.previews || {}).map(([L, u]) => <Player key={L} lang={L} url={u} />)}
          <p style={{ fontSize: 14 }}>实际价格 ¥{o.actual_cny}，已付 ¥{o.paid_cny}，需补差价 <b>¥{o.balance_due}</b>。补齐后即可观看、下载无水印正片。</p>
          <button style={btn()} onClick={() => go(payBalance)}>补差价 ¥{o.balance_due}</button>
        </div>
      )}
      {o.status === 'delivered' && (
        <div style={card}>
          <h3 style={{ marginTop: 0 }}>成片</h3>
          {Object.entries(o.videos || {}).map(([L, u]) => <Player key={L} lang={L} url={u} download />)}
          <p style={{ color: C.mute, fontSize: 13 }}>保存到 {fmt(o.expires_at)}，到期前 14 天邮件提醒，请及时下载备份。</p>
        </div>
      )}
    </>
  );
}

function Player({ lang, url, download }) {
  return (
    <div style={{ marginBottom: 14 }}>
      <div style={{ fontSize: 13, color: C.mute, marginBottom: 4 }}>{lang === 'zh' ? '中文版' : '英文版'}{download && <a href={url} download style={{ marginLeft: 12 }}>下载 MP4</a>}</div>
      <video src={url} controls preload="metadata" style={{ width: '100%', maxWidth: 860, borderRadius: 8, background: '#000' }} />
    </div>
  );
}

// ------------------------------------------------------------ 用户审核
function Review({ o, onDone }) {
  const rv = o.review;
  const [notes, setNotes] = useState({ shots: {}, lines: {} });
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const count = useMemo(() => Object.values(notes.shots).reduce((n, v) => n + Object.values(v).filter(x => x.trim()).length, 0)
    + Object.values(notes.lines).reduce((n, v) => n + Object.values(v).filter(x => x.trim()).length, 0), [notes]);
  const setShot = (sid, k, v) => setNotes(n => ({ ...n, shots: { ...n.shots, [sid]: { ...(n.shots[sid] || {}), [k]: v } } }));
  const setLine = (no, k, v) => setNotes(n => ({ ...n, lines: { ...n.lines, [no]: { ...(n.lines[no] || {}), [k]: v } } }));
  const finalRound = rv.final_round || o.review_round >= 1;

  const send = async (withNotes) => {
    if (withNotes && !count) { setMsg('还没有填写修改意见。没问题请点“全部确认”。'); return; }
    if (!withNotes && count && !window.confirm('您填写的修改意见将不会提交，确定直接确认吗？')) return;
    if (withNotes && !window.confirm('只能修改一轮。提交后系统重做相关画面和旁白，再请您确认一次（那一次只能确认）。确定提交吗？')) return;
    setBusy(true); setMsg('');
    try { await confirmOrder(o.id, withNotes ? notes : null); onDone(); }
    catch (e) { setMsg(e.message); setBusy(false); }
  };

  return (
    <div style={card}>
      <div style={{ position: 'sticky', top: 0, zIndex: 5, background: '#fffbe6', border: '1px solid #f0d878', borderRadius: 8, padding: '10px 14px', marginBottom: 14 }}>
        <div style={{ fontSize: 14 }}>{finalRound
          ? '这是按您的意见修改后的版本。按规定只能修改一轮，请直接确认。'
          : '请逐个镜头核对：画面有没有画错、动作对不对、旁白文字和读音对不对。需要改的写在对应格子里，请写清“应该是什么样”（例如“头发是灰色小发髻”）；没问题就空着。只能修改一轮。'}</div>
        <div style={{ fontSize: 13, color: C.warn, marginTop: 4 }}>请在 {fmt(o.confirm_deadline)} 前确认；到时未确认，将按现有内容继续制作。</div>
        <div style={{ marginTop: 8, display: 'flex', gap: 10, alignItems: 'center' }}>
          <button style={btn(C.ok, busy)} disabled={busy} onClick={() => send(false)}>全部确认，开始生成视频</button>
          {!finalRound && <button style={btn(C.warn, busy)} disabled={busy} onClick={() => send(true)}>提交修改意见（{count} 条）</button>}
          {msg && <span style={{ color: C.bad, fontSize: 13 }}>{msg}</span>}
        </div>
      </div>
      {rv.shots.map((s, i) => (
        <div key={s.id} style={{ borderTop: `1px solid ${C.line}`, padding: '14px 0' }}>
          <div style={{ fontWeight: 600, marginBottom: 8 }}>镜头 {i + 1} <span style={{ color: C.mute, fontWeight: 400, fontSize: 13 }}>{s.id} · 第 {s.page || '?'} 页</span></div>
          <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}>
            <figure style={{ margin: 0, width: 360 }}>{s.orig && <img src={s.orig} style={{ width: '100%', border: `1px solid ${C.line}` }} />}<figcaption style={{ fontSize: 12, color: C.mute }}>{rv.mode === 1 ? '原页面（镜头固定，只让画中人物动）' : '原页面（红框为这个镜头取用的范围）'}</figcaption></figure>
            {s.edited && <figure style={{ margin: 0, width: 360 }}><img src={s.edited} style={{ width: '100%', border: `1px solid ${C.line}` }} /><figcaption style={{ fontSize: 12, color: C.mute }}>改图：视频的第一个画面</figcaption></figure>}
            <div style={{ flex: 1, minWidth: 300, fontSize: 14 }}>
              <div style={{ background: '#f1f5ff', padding: 8, borderRadius: 4, marginBottom: 6 }}><b>会怎么动：</b>{s.action_zh}</div>
              {!finalRound && <>
                {s.edited && <textarea style={ta} placeholder="画面有问题，写清应该是什么样（例如：落下的是鸟屎，不是树叶）" value={notes.shots[s.id]?.image || ''} onChange={e => setShot(s.id, 'image', e.target.value)} />}
                <textarea style={ta} placeholder="动作要调整，写在这里（不改就空着）" value={notes.shots[s.id]?.action || ''} onChange={e => setShot(s.id, 'action', e.target.value)} />
              </>}
              {s.lines.map(ln => (
                <div key={ln.file_no} style={{ borderTop: `1px dashed ${C.line}`, padding: '6px 0' }}>
                  <div style={{ fontSize: 12, color: C.mute }}>旁白 {ln.file_no}</div>
                  <div>中文：{ln.zh} {ln.audio?.zh && <audio src={ln.audio.zh} controls preload="none" style={{ height: 28, verticalAlign: 'middle' }} />}</div>
                  <div>英文：{ln.en} {ln.audio?.en && <audio src={ln.audio.en} controls preload="none" style={{ height: 28, verticalAlign: 'middle' }} />}</div>
                  {!finalRound && <>
                    <textarea style={ta} placeholder="中文旁白要改成（不改就空着）" value={notes.lines[ln.file_no]?.zh || ''} onChange={e => setLine(ln.file_no, 'zh', e.target.value)} />
                    <textarea style={ta} placeholder="英文旁白要改成（不改就空着）" value={notes.lines[ln.file_no]?.en || ''} onChange={e => setLine(ln.file_no, 'en', e.target.value)} />
                  </>}
                </div>
              ))}
              {!s.lines.length && <div style={{ color: C.mute, fontSize: 13 }}>这个镜头没有旁白</div>}
            </div>
          </div>
          {s.bridge && <div style={{ fontSize: 13, color: C.mute, marginTop: 8, padding: 6, background: '#f8fafc', borderRadius: 4 }}>接下来是场与场之间的过渡：{s.bridge}</div>}
        </div>
      ))}
    </div>
  );
}
