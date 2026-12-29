// AnimationAdmin.jsx —— 管理后台 · 绘本动画订单（/admin/animation）
// 暂停 / 恢复接单；看订单状态、出错原因、按画风推荐的引擎、成本；处理完异常后重新排队；改实际价格。
// 镜头级的异常（改图质检不过等）仍在制作服务器上用 anim.ps1 log / get / fix 处理，处理完在这里点"重新排队"。
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { adminOrders, adminSettings, adminRequeue, adminActual } from './animApi';

const S = { bg: '#0b0b0b', card: '#111', line: '#333', text: '#d8dee9', mute: '#888', acc: '#88c0d0', bad: '#bf616a', warn: '#ebcb8b', ok: '#a3be8c' };
const b = (c = S.acc) => ({ background: 'transparent', color: c, border: `1px solid ${c}`, borderRadius: 4, padding: '4px 10px', fontSize: 12, cursor: 'pointer', marginRight: 6 });
const fmt = (s) => (s ? new Date(s).toLocaleString('zh-CN', { hour12: false }) : '');
const FILTERS = [['', '全部'], ['failed', '暂停待处理'], ['awaiting_confirm', '待用户审核'], ['producing', '制作中'], ['awaiting_balance', '待补差价'], ['delivered', '已完成']];

export default function AnimationAdmin() {
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [filter, setFilter] = useState('');
  const [msg, setMsg] = useState('');
  const load = () => adminOrders(filter).then(setData).catch(e => setMsg(e.message));
  useEffect(() => { load(); }, [filter]);
  const act = async (fn, ok) => { try { await fn(); setMsg(ok); load(); } catch (e) { setMsg(e.message); } };

  const st = data?.settings;
  const income = (data?.orders || []).reduce((n, o) => n + (o.paid_cny || 0), 0);
  const cost = (data?.orders || []).reduce((n, o) => n + (Number(o.cost_cny) || 0), 0);
  return (
    <div style={{ background: S.bg, minHeight: '100vh', color: S.text, padding: 24, fontFamily: 'system-ui,"PingFang SC",sans-serif' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h1 style={{ color: S.acc, fontSize: 22, margin: 0 }}>🎬 绘本动画订单</h1>
        <button style={b()} onClick={() => nav('/admin')}>返回管理台</button>
      </div>
      {msg && <div style={{ margin: '10px 0', color: S.warn, fontSize: 13 }}>{msg}</div>}
      {st && (
        <div style={{ background: S.card, border: `1px solid ${S.line}`, borderRadius: 8, padding: 14, margin: '14px 0', fontSize: 13 }}>
          接单状态：<b style={{ color: st.accepting ? S.ok : S.bad }}>{st.accepting ? '接单中' : '已暂停'}</b>
          <button style={{ ...b(st.accepting ? S.bad : S.ok), marginLeft: 12 }}
            onClick={() => { const note = st.accepting ? (window.prompt('暂停原因（显示给用户，可留空）', st.note || '') ?? null) : ''; if (note === null) return;
              act(() => adminSettings({ accepting: !st.accepting, note }), st.accepting ? '已暂停接单' : '已恢复接单'); }}>
            {st.accepting ? '暂停接单' : '恢复接单'}</button>
          <span style={{ color: S.mute, marginLeft: 16 }}>本页订单：已收 ¥{income} · 模型成本约 ¥{cost.toFixed(0)}</span>
          <div style={{ color: S.mute, marginTop: 6 }}>价目：模式一 国外 {st.prices?.['1']?.foreign?.base}+{st.prices?.['1']?.foreign?.page}/页，国内 {st.prices?.['1']?.domestic?.base}+{st.prices?.['1']?.domestic?.page}/页，加语言 {st.prices?.['1']?.lang}；
            模式二 国外 {st.prices?.['2']?.foreign?.base}+{st.prices?.['2']?.foreign?.page}/页，国内 {st.prices?.['2']?.domestic?.base}+{st.prices?.['2']?.domestic?.page}/页，加语言 {st.prices?.['2']?.lang}（在数据库 anim_settings.prices 改）</div>
        </div>
      )}
      <div style={{ marginBottom: 10 }}>{FILTERS.map(([k, v]) => <button key={k} style={b(filter === k ? S.warn : S.mute)} onClick={() => setFilter(k)}>{v}</button>)}</div>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
        <thead><tr style={{ color: S.mute, textAlign: 'left' }}>{['订单号', '书名 / 用户', '模式', '状态', '金额', '成本', '时间', '操作'].map(h => <th key={h} style={{ padding: 6 }}>{h}</th>)}</tr></thead>
        <tbody>
          {(data?.orders || []).map(o => (
            <tr key={o.id} style={{ borderTop: `1px solid ${S.line}`, verticalAlign: 'top' }}>
              <td style={{ padding: 6, fontFamily: 'monospace' }}>{o.order_no}</td>
              <td style={{ padding: 6 }}>《{o.title}》<br /><span style={{ color: S.mute }}>{o.user_email}</span></td>
              <td style={{ padding: 6 }}>模式{o.mode === 1 ? '一' : '二'} · {o.engine === 'domestic' ? '国内' : '国外'} · {o.pages} 页<br />
                {o.engine_note?.order && <span style={{ color: S.mute }} title={`${o.engine_note.style || ''}\n${o.engine_note.reason || ''}`}>引擎：{o.engine_note.order.join(' → ')}</span>}</td>
              <td style={{ padding: 6, color: o.status === 'failed' ? S.bad : S.text }}>{o.status_text}<br /><span style={{ color: S.mute }}>{o.progress?.note}</span>
                {o.error && <div style={{ color: S.bad, maxWidth: 320 }}>{o.error}</div>}</td>
              <td style={{ padding: 6 }}>预估 ¥{o.estimate_cny}<br />已付 ¥{o.paid_cny}{o.actual_cny ? <><br />实际 ¥{o.actual_cny}</> : null}</td>
              <td style={{ padding: 6 }}>{o.cost_cny ? `¥${Number(o.cost_cny).toFixed(1)}` : ''}</td>
              <td style={{ padding: 6, color: S.mute }}>{fmt(o.created_at)}</td>
              <td style={{ padding: 6 }}>
                {o.status === 'failed' && <>
                  <button style={b(S.ok)} onClick={() => act(() => adminRequeue(o.id, 'prepare'), '已重新排队（审核前阶段）')}>重排·审核前</button>
                  <button style={b(S.ok)} onClick={() => act(() => adminRequeue(o.id, 'produce'), '已重新排队（生成视频）')}>重排·生成视频</button>
                </>}
                {!['delivered', 'expired', 'cancelled', 'refunded'].includes(o.status) &&
                  <button style={b()} onClick={() => { const v = window.prompt('实际价格（元）', o.actual_cny || o.estimate_cny); if (v) act(() => adminActual(o.id, parseInt(v, 10)), '已改实际价格'); }}>改实际价</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {data && !data.orders.length && <div style={{ color: S.mute, marginTop: 16 }}>没有订单</div>}
    </div>
  );
}
