// Animation.jsx —— 绘本动画（用户端，/animation）
// 下单（上传书页 → 选方案 → 按预估价充值）→ 查看进度 → 审核（原页面 / 改图 / 动作说明 / 旁白，只能修改一轮，24 小时内）
// → 样片与补差价 → 观看与下载正片。生成都在制作服务器上做，本页只调 /api/v1/anim/*。
import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { animSettings, animQuote, myOrders, orderDetail, payOrder, payBalance, confirmOrder, createOrder } from './animApi';
import AnimNotices from './AnimNotices';
import { markSeen } from './animNoticeUtil';
import { TERMS, TERMS_TITLE, TERMS_INTRO, TERMS_VERSION } from './animTerms';
import './animation.css';

const fmt = (s) => (s ? new Date(s).toLocaleString('zh-CN', { hour12: false, month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');
const MODES = {
  2: { name: '模式二 · 电影式改编', desc: '按情节拆成多个镜头，重绘首帧，加过渡镜头' },
  1: { name: '模式一 · 让原画动起来', desc: '一页一个镜头，镜头不动，只让画中人物动' },
};
const ENGINES = {
  foreign: { name: '国外', desc: '效果最好：动作生动，最守原画。按画风自动选用 Gemini 或阿里云模型' },
  domestic: { name: '国内', desc: '作品不出境，只用阿里云模型。适合画面简洁、以光影和氛围为主的书' },
};
const LANG = { zh: '中文', en: '英文', fr: '法文', es: '西班牙文' };
const NARR = {
  book: { name: '朗读书中文字', desc: '按书上印的文字配旁白' },
  ai: { name: 'AI 看图编写', desc: '按画面写旁白，审核时可以修改' },
  user: { name: '我来提供', desc: '在下面逐页填写旁白稿' },
  none: { name: '不要旁白', desc: '只配音乐；书上的文字显示在画面下方' },
};
const BUSY = ['queued', 'preparing', 'revising', 'producing'];
const pillKind = (s) => (['awaiting_confirm', 'awaiting_balance', 'pending_payment', 'failed'].includes(s) ? 'act'
  : s === 'delivered' ? 'ok' : BUSY.includes(s) ? 'run' : '');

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
    <div className="anim">
      <div className="anim-wrap">
        <header className="anim-top">
          <div>
            <h1>绘本动画</h1>
            <p>把您的绘本做成配旁白、配乐的动画。生成视频前，每个镜头都会先请您过目。</p>
          </div>
          <button className="btn quiet" onClick={() => nav('/dashboard')}>返回工作台</button>
        </header>
        {err && <div className="alert">{err}</div>}
        {openId
          ? <OrderView id={openId} onBack={() => { setSp({}); load(); }} />
          : <>
              <AnimNotices orders={orders} />
              <NewOrder cfg={cfg} />
              <OrderList orders={orders} onOpen={(id) => setSp({ order: id })} />
            </>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------ 下单
function NewOrder({ cfg }) {
  const [title, setTitle] = useState('');
  const [author, setAuthor] = useState('');
  const [illus, setIllus] = useState('');
  const [mode, setMode] = useState(2);
  const [engine, setEngine] = useState('foreign');
  const [langs, setLangs] = useState(['zh']);
  const [files, setFiles] = useState([]);
  const [agree, setAgree] = useState(false);
  const [showTerms, setShowTerms] = useState(false);
  const [narration, setNarration] = useState('book');
  const [hd, setHd] = useState(false);
  const [autoConfirm, setAutoConfirm] = useState(false);
  const [texts, setTexts] = useState({});            // 逐页旁白稿：按文件名记，重新选页时同名的保留
  const [q, setQ] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const max = cfg?.max_pages || 30;
  const thumbs = useMemo(() => files.map(f => URL.createObjectURL(f)), [files]);
  useEffect(() => () => thumbs.forEach(u => URL.revokeObjectURL(u)), [thumbs]);

  const langKey = langs.join(',');
  const hdPrice = cfg?.hd_page?.[String(mode)];
  const hdOn = hd && !!hdPrice;                     // 高清版只在提供的模式下生效（目前模式二）
  const nPages = files.length;
  useEffect(() => {
    if (!nPages) return;
    animQuote({ mode, engine, langs: langKey.split(','), pages: nPages, narration, hd: hdOn }).then(setQ).catch(e => setMsg(e.message));
  }, [mode, engine, langKey, nPages, narration, hdOn]);
  const maxText = cfg?.max_text_chars || 300;
  const textList = files.map(f => (texts[f.name] || '').trim());
  const aiFee = cfg?.ai_write ?? 19;

  const [over, setOver] = useState(false);
  const take = (list) => {
    const all = [...list];
    const fs = all.filter(f => /\.(jpe?g|png)$/i.test(f.name)).sort((a, b) => a.name.localeCompare(b.name, 'zh', { numeric: true }));
    if (all.length && !fs.length) { setMsg('只接受 JPG 或 PNG 图片。'); return; }
    if (fs.length > max) { setMsg(`一本最多 ${max} 页，您选了 ${fs.length} 页。`); return; }
    setFiles(fs); setMsg(all.length > fs.length ? `已跳过 ${all.length - fs.length} 个不是 JPG、PNG 的文件。` : ''); if (!fs.length) setQ(null);
  };
  const pick = (e) => { take(e.target.files); e.target.value = ''; };      // 清空，才能再次选同一批文件
  const dragOver = (e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; if (!over) setOver(true); };
  const drop = (e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); };
  useEffect(() => {          // 拖偏了落在框外，浏览器会直接打开图片、丢掉已填内容：整页拦下
    const stop = (e) => { if ([...(e.dataTransfer?.types || [])].includes('Files')) e.preventDefault(); };
    window.addEventListener('dragover', stop); window.addEventListener('drop', stop);
    return () => { window.removeEventListener('dragover', stop); window.removeEventListener('drop', stop); };
  }, []);
  const [langTouched, setLangTouched] = useState(false);
  // 2026-12-31：默认勾着中文，用户点"法文"以为是换成法文，结果下成了中、法两版（多收一种语言费）。
  // 现在第一次点别的语言是"换成"它；之后再点才是加选。下方写明一共出几个版本。
  const toggleLang = (l) => {
    setLangs(ls => {
      if (!langTouched && ls.length === 1 && ls[0] === 'zh' && l !== 'zh') return [l];
      return ls.includes(l) ? (ls.length > 1 ? ls.filter(x => x !== l) : ls) : [...ls, l];
    });
    setLangTouched(true);
  };
  const missing = !title.trim() ? '请填写书名' : !nPages ? '请选择书页'
    : narration === 'user' && !textList.some(Boolean) ? '请至少为一页填写旁白' : !agree ? '请阅读并勾选授权承诺' : '';
  const ready = cfg?.accepting && !missing && !busy;

  const submit = async () => {
    setBusy(true); setMsg('正在上传书页并做内容检查，约需 1 分钟，请不要关闭页面。');
    const sendLangs = narration === 'none' ? langs.slice(0, 1) : langs;
    try { window.location.href = (await createOrder({ title: title.trim(), author: author.trim(), illustrator: illus.trim(), mode, engine, langs: sendLangs, files, agree, narration, texts: textList, hd: hdOn, autoConfirm })).url; }
    catch (e) { setMsg(e.message); setBusy(false); }
  };

  if (cfg && !cfg.accepting) return <div className="panel"><h3>暂停接单</h3><p className="mute">{cfg.note || '绘本动画暂时不接新订单，请稍后再来。'}</p></div>;
  return (
    <div className="order-grid">
      <section className="panel">
        <h2>新建一本</h2>
        <div className="step">
          <div className="step-head"><span className="step-no">1</span><h3>书名和书页</h3></div>
          <div className="step-body">
            <input className="field" value={title} onChange={e => setTitle(e.target.value)} maxLength={60} placeholder="书名，例如：笑魇快跑" aria-label="书名" />
            <div className="credit-row">
              <input className="field" value={author} onChange={e => setAuthor(e.target.value)} maxLength={40} placeholder="作者" aria-label="作者" />
              <input className="field" value={illus} onChange={e => setIllus(e.target.value)} maxLength={40} placeholder="绘者（与作者相同可不填）" aria-label="绘者" />
            </div>
            <div className="small mute">署名写在片尾；不填就不写署名。</div>
            <label className={`drop ${over ? 'over' : ''}`} style={{ marginTop: 10 }}
              onDragEnter={dragOver} onDragOver={dragOver} onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(false); }} onDrop={drop}>
              <input type="file" multiple accept=".jpg,.jpeg,.png" onChange={pick} />
              <span className="btn quiet" aria-hidden>选择书页</span>
              <span className="small mute">{nPages ? `已选 ${nPages} 页，按文件名排序。重新选择或拖入会替换。` : `点这里选择，或把书页拖到这里。JPG 或 PNG，每页一张，按 01、02… 命名，最多 ${max} 页`}</span>
            </label>
            {nPages > 0 && (
              <div className="film" aria-label="已选书页">
                <div className="film-row">
                  {thumbs.map((u, i) => <figure key={u}><img src={u} alt={`第 ${i + 1} 页`} /><figcaption>{i + 1}</figcaption></figure>)}
                </div>
              </div>
            )}
          </div>
        </div>
        <div className="step">
          <div className="step-head"><span className="step-no">2</span><h3>怎么做</h3></div>
          <div className="step-body">
            <div className="subhead">做法</div>
            <div className="choices">
              {[2, 1].map(m => (
                <label key={m} className={`choice ${mode === m ? 'on' : ''}`}>
                  <input type="radio" name="mode" checked={mode === m} onChange={() => setMode(m)} />
                  <b>{MODES[m].name}</b><span>{MODES[m].desc}</span>
                </label>
              ))}
            </div>
            <div className="subhead">视频模型</div>
            <div className="choices">
              {['foreign', 'domestic'].map(k => (
                <label key={k} className={`choice ${engine === k ? 'on' : ''}`}>
                  <input type="radio" name="engine" checked={engine === k} onChange={() => setEngine(k)} />
                  <b>{ENGINES[k].name}</b><span>{ENGINES[k].desc}</span>
                </label>
              ))}
            </div>
            {engine === 'domestic' && (    // 2026-12-31《十一的城市》三家对比：国产视频模型在复杂画面上动作偏小或多画东西
              <div className="small note-box">
                国内模型在角色多、画面密、动作细的页面上，常会动作偏小，或多画出原书没有的东西，成片效果明显不如“国外”。
                这类书建议选“国外”；必须不出境时再选“国内”。
              </div>
            )}
            {hdPrice && <>
              <div className="subhead">画质</div>
              <div className="choices">
                {[false, true].map(v => (
                  <label key={String(v)} className={`choice ${hdOn === v ? 'on' : ''}`}>
                    <input type="radio" name="hd" checked={hdOn === v} onChange={() => setHd(v)} />
                    <b>{v ? '高清 1080p' : '标准 720p'}{v && <em className="fee">每页 ¥{hdPrice}</em>}</b>
                    <span>{v ? '画面更细，适合大屏播放' : '适合手机、电脑观看'}</span>
                  </label>
                ))}
              </div>
            </>}
            <div className="subhead">旁白</div>
            <div className="choices narr">
              {Object.keys(NARR).map(k => (
                <label key={k} className={`choice ${narration === k ? 'on' : ''}`}>
                  <input type="radio" name="narration" checked={narration === k} onChange={() => setNarration(k)} />
                  <b>{NARR[k].name}{k === 'ai' && <em className="fee">另收 ¥{aiFee}</em>}</b><span>{NARR[k].desc}</span>
                </label>
              ))}
            </div>
            {narration === 'user' && (
              nPages ? (
                <ol className="page-texts" aria-label="逐页旁白稿">
                  {files.map((f, i) => (
                    <li key={f.name}>
                      <img src={thumbs[i]} alt={`第 ${i + 1} 页`} />
                      <div>
                        <label htmlFor={`pt-${i}`} className="small">第 {i + 1} 页</label>
                        <textarea id={`pt-${i}`} rows={2} maxLength={maxText} value={texts[f.name] || ''} placeholder="这一页的旁白；不需要旁白就空着"
                          onChange={e => setTexts(t => ({ ...t, [f.name]: e.target.value }))} />
                      </div>
                    </li>
                  ))}
                </ol>
              ) : <p className="small mute">先在第 1 步选好书页，这里会逐页列出，供您填写旁白。</p>
            )}
            {narration !== 'none' ? (
              <>
                <div className="subhead">旁白语言（每种语言出一个版本；第一种含在起步价里，多一种另收费）</div>
                <div className="langs">
                  {Object.entries(cfg?.langs || LANG).map(([k, v]) => (
                    <label key={k} className={`choice ${langs.includes(k) ? 'on' : ''}`}>
                      <input type="checkbox" checked={langs.includes(k)} onChange={() => toggleLang(k)} /><b>{v}</b>
                    </label>
                  ))}
                </div>
                <div className={`small ${langs.length > 1 ? 'note-box' : 'mute'}`} style={{ marginTop: 6 }}>
                  将做 {langs.length} 个版本：{langs.map(l => (cfg?.langs || LANG)[l]).join('、')}
                  {langs.length > 1 && q?.per_lang ? `（多 ${langs.length - 1} 种语言，另收 ¥${(langs.length - 1) * q.per_lang}）。只要一种的话，把不要的取消勾选。` : '。'}
                </div>
              </>
            ) : <p className="small mute" style={{ marginTop: 8 }}>不要旁白时只出一个版本，不收语言费。</p>}
          </div>
        </div>
        <div className="step">
          <div className="step-head"><span className="step-no">3</span><h3>审核与授权</h3></div>
          <div className="step-body" style={{ paddingBottom: 0 }}>
            <label className="agree">
              <input type="checkbox" checked={autoConfirm} onChange={e => setAutoConfirm(e.target.checked)} />
              <span>自动确认：改图和旁白做好后不等我审核，直接生成视频。审核页照样保留可查看，但不能再提修改意见。</span>
            </label>
          </div>
          <div className="step-body">
            <label className="agree">
              <input type="checkbox" checked={agree} onChange={e => setAgree(e.target.checked)} />
              <span>我已阅读并同意<button type="button" className="linkish" onClick={(e) => { e.preventDefault(); setShowTerms(true); }}>《{TERMS_TITLE}》</button>，确认所上传的绘本为本人所有或已获全部权利人授权，并知悉付款后不予退款（本平台原因无法交付的除外）。</span>
            </label>
            {showTerms && <TermsDialog onClose={() => setShowTerms(false)} onAgree={() => { setAgree(true); setShowTerms(false); }} />}
          </div>
        </div>
      </section>

      <aside className="panel price">
        <div className="small mute">预估价</div>
        <div className="price-total"><small>¥</small>{q ? q.total : '—'}</div>
        {q ? (
          <dl>
            <dt>起步价</dt><dd>¥{q.base}</dd>
            <dt>{q.pages} 页 × ¥{q.per_page}{q.hd ? '（高清）' : ''}</dt><dd>¥{q.pages * q.per_page}</dd>
            {q.extra_langs > 0 && <><dt>加 {q.extra_langs} 种语言</dt><dd>¥{q.extra_langs * q.per_lang}</dd></>}
            {q.ai_write > 0 && <><dt>AI 编写旁白</dt><dd>¥{q.ai_write}</dd></>}
          </dl>
        ) : <p className="small mute" style={{ marginBottom: 16 }}>选好书页后显示价格。</p>}
        <button className="btn" disabled={!ready} onClick={submit}>{busy ? '上传中…' : q ? `充值 ¥${q.total}，开始制作` : '充值，开始制作'}</button>
        {(msg || missing) && <div className={`status-msg ${msg && !busy ? 'err' : 'mute'}`}>{msg || missing}</div>}
        <div className="rules">
          <ul>
            <li>先按预估价充值，再开始制作。</li>
            <li>生成视频前请您逐镜头审核，可修改一轮，24 小时内确认；选了自动确认则直接生成。</li>
            <li>成片后按实际价格结算；需补差价时，补齐后取无水印正片。</li>
            <li>成片保存 6 个月，请及时下载。</li>
          </ul>
        </div>
      </aside>
    </div>
  );
}

// ------------------------------------------------------------ 订单列表
function OrderList({ orders, onOpen }) {
  return (
    <section className="panel">
      <h2>我的绘本动画</h2>
      {!orders.length
        ? <p className="empty">还没有订单。在上面选好书页就能开始第一本。</p>
        : <ul className="orders">
            {orders.map(o => (
              <li key={o.id} tabIndex={0} onClick={() => onOpen(o.id)} onKeyDown={e => e.key === 'Enter' && onOpen(o.id)}>
                <div>
                  <div className="o-title">《{o.title}》</div>
                  <div className="o-meta">{MODES[o.mode].name.split(' · ')[0]}，{o.pages} 页，{o.langs.map(l => LANG[l]).join('、')}</div>
                </div>
                <span className={`pill ${pillKind(o.status)}`}>{o.status_text}</span>
                <span className="o-date">{fmt(o.created_at)}</span>
              </li>
            ))}
          </ul>}
    </section>
  );
}

// ------------------------------------------------------------ 订单详情
const TRACK = [
  { key: 'pay', label: '充值', st: ['pending_payment'] },
  { key: 'prep', label: '分镜与配音', st: ['queued', 'preparing', 'revising'] },
  { key: 'review', label: '您来审核', st: ['awaiting_confirm'] },
  { key: 'make', label: '生成视频', st: ['producing', 'failed'] },
  { key: 'done', label: '成片', st: ['awaiting_balance', 'delivered'] },
];

function OrderView({ id, onBack }) {
  const [o, setO] = useState(null);
  const [err, setErr] = useState('');
  const status = o?.status;
  useEffect(() => {
    // 状态没变时保留原数据：每次刷新签名地址都会换，直接替换会让正在播放的视频、试听的旁白重新加载、从头开始
    const keep = (n) => setO(p => (p && p.status === n.status && p.review_round === n.review_round && !BUSY.includes(n.status) ? p : n));
    const load = () => orderDetail(id).then(keep).catch(e => setErr(e.message));
    load();
    if (['delivered', 'expired', 'cancelled', 'refunded'].includes(status)) return undefined;   // 已结束的不用再刷新
    const t = setInterval(load, BUSY.includes(status) ? 15000 : 60000);   // 制作中每 15 秒刷新
    return () => clearInterval(t);
  }, [id, status]);
  const reload = () => orderDetail(id).then(setO).catch(e => setErr(e.message));
  useEffect(() => { if (status === 'delivered') markSeen(id); }, [id, status]);    // 看过成片就不再提醒"已完成"
  if (err) return <div className="panel"><div className="alert">{err}</div><button className="btn quiet" onClick={onBack}>返回列表</button></div>;
  if (!o) return <div className="panel mute">正在读取订单…</div>;
  const go = async (fn) => { try { window.location.href = (await fn(o.id)).url; } catch (e) { setErr(e.message); } };
  // 暂停（failed）停在哪一步：还没确认过审核的，是停在"分镜与配音"；确认过的，停在"生成视频"
  const at = o.status === 'failed' ? (o.confirmed_at ? TRACK.findIndex(t => t.key === 'make') : 1)
    : TRACK.findIndex(t => t.st.includes(o.status));
  const waiting = ['awaiting_confirm', 'awaiting_balance', 'pending_payment', 'failed'].includes(o.status);
  const done = o.status === 'delivered';
  return (
    <>
      <section className="panel">
        <div className="detail-head">
          <div>
            <h2>《{o.title}》</h2>
            <div className="small mute">{MODES[o.mode].name}，{ENGINES[o.engine].name}模型，{o.quote?.hd ? '高清 1080p，' : ''}{o.pages} 页，{o.langs.map(l => LANG[l]).join('、')}。订单号 {o.order_no}</div>
          </div>
          <button className="btn quiet" onClick={onBack}>返回列表</button>
        </div>
        <ol className="track">
          {TRACK.map((t, i) => (
            <li key={t.key} className={[(i < at || done) && 'done', i === at && !done && 'now', i === at && !done && waiting && 'wait'].filter(Boolean).join(' ')}>{t.label}</li>
          ))}
        </ol>
        <div className="now-note">
          <span className={`pill ${pillKind(o.status)}`}>{o.status_text}</span>
          {o.progress?.note && o.progress.note !== o.status_text && <> 当前：{o.progress.note}</>}
          {BUSY.includes(o.status) && <span className="small">。制作在后台进行，可以关闭本页。</span>}
        </div>
        {o.queue && (
          <div className="small" style={{ marginTop: 6 }}>
            排队中：{o.queue.ahead ? `前面还有 ${o.queue.ahead} 单在等，` : '下一个就轮到您，'}
            {o.queue.running ? `${o.queue.running} 单正在制作。` : '马上开始。'}一本书制作通常需要 1–2 小时。
          </div>
        )}
        {BUSY.includes(o.status) && o.progress?.steps && (
          <ol className="substeps" aria-label="当前阶段的步骤">
            {o.progress.steps.map(s => (
              <li key={s.key} className={s.state}>
                {s.name}{s.state === 'now' && o.progress.total ? <em>{o.progress.done}/{o.progress.total}</em> : null}
              </li>
            ))}
          </ol>
        )}
        {BUSY.includes(o.status) && o.progress?.at && <div className="small mute" style={{ marginTop: 6 }}>{fmt(o.progress.at)} 更新</div>}
        <div className="money">
          <span className="mute">预估价 <b>¥{o.estimate_cny}</b></span>
          <span className="mute">已付 <b>¥{o.paid_cny}</b></span>
          {o.actual_cny ? <span className="mute">实际价格 <b>¥{o.actual_cny}</b></span> : null}
        </div>
        {o.status === 'pending_payment' && <div style={{ marginTop: 16 }}><button className="btn" onClick={() => go(payOrder)}>充值 ¥{o.estimate_cny}</button></div>}
      </section>

      {o.status === 'awaiting_confirm' && o.review && <Review o={o} onDone={reload} />}

      {o.status === 'awaiting_balance' && (
        <section className="panel">
          <h3>样片</h3>
          {Object.entries(o.previews || {}).map(([L, u]) => <Player key={L} lang={L} url={u} />)}
          <p style={{ margin: '4px 0 14px' }}>实际价格 ¥{o.actual_cny}，已付 ¥{o.paid_cny}，还需补 <b>¥{o.balance_due}</b>。补齐后即可观看和下载无水印正片。</p>
          <button className="btn seal" onClick={() => go(payBalance)}>补差价 ¥{o.balance_due}</button>
        </section>
      )}
      {done && (
        <section className="panel">
          <h3>成片</h3>
          {Object.entries(o.videos || {}).map(([L, u]) => <Player key={L} lang={L} url={u} download={o.downloads?.[L] || u} />)}
          <p className="small mute">保存到 {fmt(o.expires_at)}，到期前 14 天登录时会提醒，请及时下载备份。</p>
        </section>
      )}
    </>
  );
}

function Player({ lang, url, download }) {
  return (
    <div className="player">
      <div className="player-head"><b>{LANG[lang]}版</b>{download && <a href={download} download>下载 MP4</a>}</div>
      <video src={url} controls preload="metadata" />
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
    if (!withNotes && count && !window.confirm('您填写的修改意见不会提交，确定直接确认吗？')) return;
    if (withNotes && !window.confirm('只能修改一轮。提交后系统重做相关画面和旁白，再请您确认一次，那一次只能确认。确定提交吗？')) return;
    setBusy(true); setMsg('');
    try { await confirmOrder(o.id, withNotes ? notes : null); onDone(); }
    catch (e) { setMsg(e.message); setBusy(false); }
  };
  const revert = async () => {
    if (!window.confirm('将放弃这次修改，按修改前的版本（画面、动作、旁白）生成视频。确定吗？')) return;
    setBusy(true); setMsg('');
    try { await confirmOrder(o.id, null, true); onDone(); }
    catch (e) { setMsg(e.message); setBusy(false); }
  };

  return (
    <section className="panel">
      <div className="review-bar">
        <h3 style={{ margin: 0 }}>{finalRound ? '请确认修改后的版本' : '请逐个镜头审核'}</h3>
        <p className="small" style={{ marginTop: 4 }}>{finalRound
          ? '这是按您的意见修改后的版本。只能修改一轮：满意请确认；如果修改后反而不如原来，可以选择按修改前的版本制作。'
          : '看画面有没有画错、动作对不对、旁白文字和读音对不对。要改的写在对应格子里，写清“应该是什么样”，例如“头发是灰色小发髻”；没问题就空着。只能修改一轮。'}</p>
        <div className="deadline">请在 {fmt(o.confirm_deadline)} 前确认，到时未确认将按现有内容继续制作。</div>
        <div className="actions">
          <button className="btn green" disabled={busy} onClick={() => send(false)}>{finalRound ? '确认修改后的版本，开始生成视频' : '全部确认，开始生成视频'}</button>
          {!finalRound && <button className="btn seal" disabled={busy} onClick={() => send(true)}>提交修改意见{count ? `（${count} 条）` : ''}</button>}
          {finalRound && <button className="btn quiet" disabled={busy} onClick={revert}>按修改前的版本制作</button>}
          {msg && <span className="small" style={{ color: 'var(--seal)' }}>{msg}</span>}
        </div>
      </div>

      {rv.shots.map((s, i) => (
        <div key={s.id} className="shot">
          <div className="shot-head"><b>镜头 {i + 1}</b><span className="small mute">第 {s.page || '?'} 页</span></div>
          <div className={`shot-grid ${s.edited ? '' : 'one'}`}>
            <figure>{s.orig && <img src={s.orig} alt={`镜头 ${i + 1} 原页面`} loading="lazy" />}<figcaption>{rv.mode === 1 ? '原页面，镜头固定，只让画中人物动' : '原页面，红框是这个镜头取用的部分'}</figcaption></figure>
            {s.edited && <figure><img src={s.edited} alt={`镜头 ${i + 1} 首帧`} loading="lazy" /><figcaption>视频的第一个画面</figcaption></figure>}
            <div>
              <div className="act-box"><b>会怎么动：</b>{s.action_zh}</div>
              {!finalRound && <>
                {s.edited && <textarea className="note" placeholder="画面要改：写清应该是什么样" value={notes.shots[s.id]?.image || ''} onChange={e => setShot(s.id, 'image', e.target.value)} />}
                <textarea className="note" placeholder="动作要改：写清应该怎么动" value={notes.shots[s.id]?.action || ''} onChange={e => setShot(s.id, 'action', e.target.value)} />
              </>}
              {s.lines.map(ln => (
                <div key={ln.file_no} className="line-item">
                  <div className="lno">{ln.caption ? `画面文字 ${ln.file_no}（显示在画面下方，不配音）` : `旁白 ${ln.file_no}`}</div>
                  {Object.keys(LANG).filter(l => l in ln).map((l, i) => (
                    <div key={l}>
                      <div className={i || (l === 'zh' && !o.langs.includes('zh')) ? 'mute' : ''}>
                        {l === 'zh' && !o.langs.includes('zh') ? <span className="small">中文底稿（供参考，不配音、不出片）：</span> : i > 0 && <span className="small">{LANG[l]}：</span>}{ln[l]}
                      </div>
                      {ln.audio?.[l] && <audio src={ln.audio[l]} controls preload="none" />}
                    </div>
                  ))}
                  {!finalRound && Object.keys(LANG).filter(l => l in ln).map(l => (
                    <textarea key={l} className="note" placeholder={l === 'zh' ? (ln.caption ? '这段文字怎么改：直接写新句子，或写要求，如“把外婆改成奶奶”' : (o.langs.includes('zh') ? '中文旁白怎么改' : '中文底稿怎么改') + '：直接写新句子，或写要求，如“把外婆改成奶奶”（会全片统一改）；没改的外文按新中文重译') : `${LANG[l]}${ln.caption ? '文字' : '旁白'}怎么改：直接写新句子，或写修改要求`}
                      value={notes.lines[ln.file_no]?.[l] || ''} onChange={e => setLine(ln.file_no, l, e.target.value)} />
                  ))}
                </div>
              ))}
              {!s.lines.length && <div className="small mute">这个镜头没有旁白或文字。</div>}
            </div>
          </div>
          {s.bridge && <div className="bridge">接下来的过渡：{s.bridge}</div>}
        </div>
      ))}
    </section>
  );
}

// ------------------------------------------------------------ 版权声明与授权承诺（可查看）
export function TermsDialog({ onClose, onAgree }) {
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', esc);
    const prev = document.body.style.overflow; document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', esc); document.body.style.overflow = prev; };
  }, [onClose]);
  return (
    <div className="terms-mask" onClick={onClose}>
      <div className="terms" role="dialog" aria-modal="true" aria-labelledby="terms-title" onClick={(e) => e.stopPropagation()}>
        <header>
          <h2 id="terms-title">{TERMS_TITLE}</h2>
          <button type="button" className="btn quiet" onClick={onClose} aria-label="关闭">关闭</button>
        </header>
        <div className="terms-body">
          <p className="small mute">版本：{TERMS_VERSION}</p>
          <p>{TERMS_INTRO}</p>
          {TERMS.map(sec => (
            <section key={sec.h}>
              <h3>{sec.h}</h3>
              {sec.lead && <p>{sec.lead}</p>}
              <ol>
                {sec.items.map((it, i) => (
                  <li key={i}>
                    {it.b && <b>{it.b}：</b>}{it.t}
                    {it.sub && <ul>{it.sub.map((x, j) => <li key={j}>{x}</li>)}</ul>}
                  </li>
                ))}
              </ol>
            </section>
          ))}
        </div>
        {onAgree && (
          <footer>
            <button type="button" className="btn quiet" onClick={onClose}>返回</button>
            <button type="button" className="btn" onClick={onAgree}>我已阅读并同意</button>
          </footer>
        )}
      </div>
    </div>
  );
}
