// AnimationAdmin.jsx —— 管理后台 · 绘本动画订单（/admin/animation）
// 暂停 / 恢复接单；按状态看订单；点开一行看当前步骤、出错原因、按画风推荐的引擎与理由、成本；处理完异常后重新排队；改实际价格。
// 镜头级的异常（改图质检不过等）仍在制作服务器上用 anim.ps1 log / get / fix 处理，处理完在这里点"重新排队"。
import { Fragment, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { adminOrders, adminSettings, adminRequeue, adminActual } from './animApi';
import './animation.css';

const NARR_NAME = { book: '朗读书中文字', ai: 'AI 看图编写', user: '用户逐页提供', none: '不要旁白' };

const fmt = (s) => (s ? new Date(s).toLocaleString('zh-CN', { hour12: false, month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '');
const ENG = { gemini: 'Gemini', hwan: 'HappyWan', wan: 'Wan' };
const GROUPS = [
  { key: '', label: '全部', st: null },
  { key: 'failed', label: '暂停待处理', st: ['failed'] },
  { key: 'running', label: '制作中', st: ['queued', 'preparing', 'revising', 'producing'] },
  { key: 'confirm', label: '待用户审核', st: ['awaiting_confirm'] },
  { key: 'balance', label: '待补差价', st: ['awaiting_balance'] },
  { key: 'done', label: '已完成', st: ['delivered'] },
];
const stKind = (s) => (s === 'failed' ? 'bad' : ['awaiting_confirm', 'awaiting_balance', 'pending_payment'].includes(s) ? 'act'
  : s === 'delivered' ? 'ok' : ['queued', 'preparing', 'revising', 'producing'].includes(s) ? 'run' : '');
const priceLine = (p) => p && `模式一 国外 ${p['1']?.foreign?.base}+${p['1']?.foreign?.page}/页，国内 ${p['1']?.domestic?.base}+${p['1']?.domestic?.page}/页，加一种语言 ${p['1']?.lang}；`
  + `模式二 国外 ${p['2']?.foreign?.base}+${p['2']?.foreign?.page}/页，国内 ${p['2']?.domestic?.base}+${p['2']?.domestic?.page}/页，加一种语言 ${p['2']?.lang}。`;

export default function AnimationAdmin() {
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [group, setGroup] = useState('');
  const [open, setOpen] = useState(null);
  const [msg, setMsg] = useState('');
  const load = () => adminOrders().then(setData).catch(e => setMsg(e.message));
  useEffect(() => {
    const f = () => adminOrders().then(setData).catch(e => setMsg(e.message));
    f(); const t = setInterval(f, 30000); return () => clearInterval(t);
  }, []);
  const [busy, setBusy] = useState(false);
  // 操作期间按钮不可再点（连点会排出两份任务）；操作完立刻刷新
  const act = async (fn, ok, ask) => {
    if (busy || (ask && !window.confirm(ask))) return;
    setBusy(true);
    try { await fn(); setMsg(ok); } catch (e) { setMsg(e.message); }
    finally { setBusy(false); load(); }
  };
  useEffect(() => { const t = setInterval(load, 30000); return () => clearInterval(t); }, []);   // 每 30 秒自动刷新，免得对着过时的状态操作

  const all = data?.orders || [];
  const st = data?.settings;
  const g = GROUPS.find(x => x.key === group);
  const rows = g?.st ? all.filter(o => g.st.includes(o.status)) : all;
  const count = (x) => (x.st ? all.filter(o => x.st.includes(o.status)).length : all.length);
  const income = all.reduce((n, o) => n + (o.paid_cny || 0), 0);
  const cost = all.reduce((n, o) => n + (Number(o.cost_cny) || 0), 0);

  const toggleAccept = () => {
    if (st.accepting) {
      const note = window.prompt('暂停原因（会显示给用户，可留空）', st.note || '');
      if (note === null) return;
      act(() => adminSettings({ accepting: false, note }), '已暂停接单');
    } else act(() => adminSettings({ accepting: true, note: '' }), '已恢复接单');
  };

  return (
    <div className="anim-admin">
      <div className="adm-wrap">
        <div className="adm-top">
          <h1>绘本动画订单</h1>
          <button className="adm-btn" onClick={() => nav('/admin')}>返回管理台</button>
        </div>
        {msg && <div className="adm-msg">{msg}</div>}

        {st && (
          <>
            <div className="adm-stats">
              <div className="accept">
                <div><div className="k">接单</div><div className={`v ${st.accepting ? 'on' : 'off'}`}>{st.accepting ? '接单中' : '已暂停'}</div></div>
                <button className={`adm-btn ${st.accepting ? 'bad' : 'ok'}`} onClick={toggleAccept}>{st.accepting ? '暂停接单' : '恢复接单'}</button>
              </div>
              <div><div className="k">要处理</div><div className="v" style={{ color: count(GROUPS[1]) ? 'var(--bad)' : undefined }}>{count(GROUPS[1])}</div></div>
              <div><div className="k">制作中</div><div className="v">{count(GROUPS[2])}</div></div>
              <div><div className="k">已收（近 200 单）</div><div className="v">¥{income}</div></div>
              <div><div className="k">模型成本</div><div className="v">¥{cost.toFixed(0)}</div></div>
            </div>
            <div className="adm-prices">价目：{priceLine(st.prices)}在数据库 anim_settings.prices 修改。</div>
          </>
        )}

        <div className="adm-tabs">
          {GROUPS.map(x => <button key={x.key} className={`adm-tab ${group === x.key ? 'on' : ''}`} onClick={() => setGroup(x.key)}>{x.label}<em>{count(x)}</em></button>)}
        </div>

        {data && !rows.length ? <div className="adm-empty">这一类没有订单。</div> : (
          <table className="adm-table">
            <thead><tr><th>书名</th><th className="hide-sm">用户</th><th>做法</th><th>状态</th><th>已付 / 应付</th><th className="hide-sm">下单</th></tr></thead>
            <tbody>
              {rows.map(o => (
                <Fragment key={o.id}>
                  <tr className="row" onClick={() => setOpen(open === o.id ? null : o.id)}>
                    <td><div className="t">《{o.title}》</div><div className="id">{o.order_no}</div></td>
                    <td className="hide-sm">{o.user_email}</td>
                    <td>模式{o.mode === 1 ? '一' : '二'}，{o.engine === 'domestic' ? '国内' : '国外'}，{o.pages} 页</td>
                    <td><span className={`st ${stKind(o.status)}`}>{o.status_text}</span>{o.progress?.note && o.progress.note !== o.status_text && <div style={{ color: 'var(--mute)', marginTop: 3 }}>{o.progress.note}</div>}</td>
                    <td className="num">¥{o.paid_cny} / ¥{o.actual_cny || o.estimate_cny}</td>
                    <td className="hide-sm num" style={{ color: 'var(--mute)' }}>{fmt(o.created_at)}</td>
                  </tr>
                  {open === o.id && (
                    <tr className="adm-detail"><td colSpan={6}>
                      <dl>
                        <dt>当前步骤</dt><dd>{o.progress?.note || '—'}{o.progress?.at && <span style={{ color: 'var(--mute)' }}>（{fmt(o.progress.at)} 更新）</span>}</dd>
                        {o.error && <><dt>出错原因</dt><dd className="err">{o.error}</dd></>}
                        {o.progress?.warnings?.length > 0 && <><dt>需抽查</dt><dd className="err">{o.progress.warnings.map((w, i) => <div key={i}>{w}</div>)}</dd></>}
                        <dt>署名</dt><dd>{o.credit ? [o.credit.author && `作者 ${o.credit.author}`, o.credit.illustrator && `绘者 ${o.credit.illustrator}`].filter(Boolean).join('，') : '未填（片尾不写署名）'}</dd>
                        <dt>审核</dt><dd>{o.auto_confirm ? '下单时选了自动确认' : '用户审核'}</dd>
                        <dt>画质</dt><dd>{o.quote?.hd ? '高清 1080p' : '标准 720p'}</dd>
                        <dt>旁白</dt><dd>{NARR_NAME[o.narration] || o.narration}{o.narration_texts && <span style={{ color: 'var(--mute)' }}>（用户填了 {o.narration_texts.filter(Boolean).length}/{o.narration_texts.length} 页）</span>}</dd>
                        {o.engine_note?.order && <><dt>视频引擎</dt><dd>首选 {ENG[o.engine_note.order[0]] || o.engine_note.order[0]}{o.engine_note.order.length > 1 ? `，被否决依次补拍 ${o.engine_note.order.slice(1).map(e => ENG[e] || e).join('、')}` : ''}{o.engine_note.style && <div style={{ color: 'var(--mute)' }}>画风：{o.engine_note.style}</div>}{o.engine_note.reason && <div style={{ color: 'var(--mute)' }}>{o.engine_note.reason}</div>}</dd></>}
                        <dt>金额</dt><dd>预估 ¥{o.estimate_cny}，已付 ¥{o.paid_cny}{o.actual_cny ? `，实际 ¥${o.actual_cny}` : ''}{o.cost_cny ? `，模型成本 ¥${Number(o.cost_cny).toFixed(1)}` : ''}</dd>
                        <dt>审核</dt><dd>{o.review_round ? '已用掉一轮修改' : '未修改'}{o.confirm_deadline && o.status === 'awaiting_confirm' ? `，${fmt(o.confirm_deadline)} 前确认` : ''}</dd>
                        <dt>服务器日志</dt><dd style={{ fontFamily: 'ui-monospace, Consolas, monospace' }}>tail -f /srv/anim/work/{o.order_no}/run.log</dd>
                      </dl>
                      <div className="actions">
                        {o.status === 'failed' && <>
                          <button className="adm-btn ok" disabled={busy} onClick={() => act(() => adminRequeue(o.id, 'prepare'), '已重新排队：从审核前的步骤接着做', '重新排队：从审核前的步骤接着做，做完会发审核页给用户。确定吗？')}>重新排队：审核前</button>
                          {(o.confirmed_at || o.auto_confirm) &&      // 用户确认过审核才能直接接着生成视频
                            <button className="adm-btn ok" disabled={busy} onClick={() => act(() => adminRequeue(o.id, 'produce'), '已重新排队：接着生成视频', '重新排队：接着生成视频（用户已确认过审核）。确定吗？')}>重新排队：生成视频</button>}
                        </>}
                        {!['delivered', 'expired', 'cancelled', 'refunded'].includes(o.status) &&
                          <button className="adm-btn" onClick={() => { const v = window.prompt('实际价格（元）', o.actual_cny || o.estimate_cny); if (v) act(() => adminActual(o.id, parseInt(v, 10)), '已改实际价格'); }}>改实际价格</button>}
                      </div>
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
