// LabBulk.jsx —— AI 实验室 · 大客户批量购买（/lab/bulk，登录后使用）
// 2026-12-11 主编确认：网站自助购买；每批选定档位（前两门 / 三门）和数量；付款后生成消费码，
// 码在付款后 6 个月内有效；学员用"消费码 + 邮箱"注册（老用户登录后输入）即开通，兑换当天起算 1 个月。
import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams, Link } from 'react-router-dom';
import { bulkCheckout, getBulkOrders, fmtDate, TIER_NAME } from './labApi';

const STATUS = { unused: '未兑换', redeemed: '已兑换', void: '已作废' };
const ORDER_STATUS = { paid: '已付款', refunded: '已退款', partially_refunded: '部分退款' };

export default function LabBulk() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [tier, setTier] = useState('full');
  const [qty, setQty] = useState(10);
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(null);
  const paidId = params.get('paid');

  const load = async () => {
    try { const d = await getBulkOrders(); setData(d); return d; } catch (e) { setErr(e.message); return null; }
  };
  useEffect(() => { load(); }, []);

  // 付款回跳：webhook 可能稍晚到达，轮询直到这张订单出现
  useEffect(() => {
    if (!paidId) return;
    setOpen(paidId);
    let n = 0;
    const t = setInterval(async () => {
      n += 1;
      const d = await load();
      if ((d && d.orders.some(o => o.id === paidId)) || n >= 15) clearInterval(t);
    }, 3000);
    return () => clearInterval(t);
  }, [paidId]);

  const unit = data?.unit_cny || { basic: 50, full: 100 };
  const min = data?.min || 2, max = data?.max || 500;
  const q = Math.max(0, Math.floor(Number(qty) || 0));
  const qtyOk = q >= min && q <= max;

  const buy = async () => {
    setErr('');
    if (!qtyOk) { setErr(`数量为 ${min}–${max} 份。`); return; }
    setBusy(true);
    try { const r = await bulkCheckout(tier, q); window.location.href = r.url; }
    catch (e) { setErr(e.message); setBusy(false); }
  };

  const link = (code) => `${window.location.origin}/lab/redeem?code=${code}`;
  const copyUnused = async (o) => {
    const lines = o.codes.filter(c => c.status === 'unused').map(c => `${c.code}  ${link(c.code)}`);
    try { await navigator.clipboard.writeText(lines.join('\n')); alert(`已复制 ${lines.length} 个未兑换的消费码（含兑换链接）。`); }
    catch { alert('复制失败，请改用"下载表格"。'); }
  };
  const downloadCsv = (o) => {
    const rows = [['消费码', '兑换链接', '状态', '兑换截止', '兑换人', '兑换时间']]
      .concat(o.codes.map(c => [c.code, link(c.code), STATUS[c.status] || c.status, fmtDate(c.expires_at), c.redeemed_email || '', c.redeemed_at ? fmtDate(c.redeemed_at) : '']));
    const csv = '﻿' + rows.map(r => r.map(x => `"${String(x).replace(/"/g, '""')}"`).join(',')).join('\r\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    a.download = `NAL-AI实验室消费码-${(o.paid_at || o.created_at || '').slice(0, 10)}-${o.quantity}份.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  };

  return (
    <div style={S.page}>
      <div style={S.top}>
        <button onClick={() => navigate('/lab')} style={S.link}>← AI 实验室</button>
        <b>大客户 · 批量购买</b>
      </div>
      <div style={S.wrap}>
        <section style={S.box}>
          <h2 style={{ margin: '0 0 8px' }}>一次为多位学员购买</h2>
          <p style={S.note}>付款后得到一批消费码，每个码开通一位学员。学员用<b>消费码 + 邮箱</b>注册即可进入课程；已有账号的学员登录后输入消费码。课程从兑换当天起算 1 个月；消费码须在付款后 6 个月内兑换。</p>

          <div style={S.row}>
            {['basic', 'full'].map(k => (
              <label key={k} style={{ ...S.opt, ...(tier === k ? S.optOn : {}) }}>
                <input type="radio" name="tier" checked={tier === k} onChange={() => setTier(k)} style={{ marginRight: 8 }} />
                <b>{TIER_NAME[k]}</b> · ¥{unit[k]} / 人
                <div style={{ fontSize: 13, color: '#6b7280', marginTop: 4 }}>{k === 'full' ? '文字、绘本插画、小模型调教三个实验室 + 教材' : '文字、绘本插画两个实验室 + 教材'}</div>
              </label>
            ))}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', margin: '16px 0' }}>
            <span>数量</span>
            <input type="number" min={min} max={max} value={qty} onChange={e => setQty(e.target.value)} style={S.num} />
            <span style={{ color: '#6b7280', fontSize: 13 }}>{min}–{max} 份；更多请联系 info@nal-ai.org</span>
          </div>
          <div style={{ fontSize: 22, fontWeight: 900, margin: '6px 0 14px' }}>合计 ¥{qtyOk ? unit[tier] * q : '—'}</div>
          {err && <div style={{ color: '#b91c1c', marginBottom: 10 }}>{err}</div>}
          <button onClick={buy} disabled={busy || !qtyOk} style={busy || !qtyOk ? S.btnOff : S.btn}>{busy ? '正在连接支付…' : '去付款'}</button>
          <ul style={S.list}>
            <li>一次性付款，不自动续费；单独收费，不包含在专业会员内</li>
            <li>付款 3 天内，未兑换的消费码可发邮件至 info@nal-ai.org 按数量退款，退款后这些码作废；已兑换的不退。详见 <Link to="/refund" style={{ color: '#4f46e5' }}>退款政策</Link></li>
            <li>需要发票或对公转账，请发邮件至 info@nal-ai.org</li>
          </ul>
        </section>

        <section style={S.box}>
          <h3 style={{ margin: '0 0 10px' }}>我的批量订单</h3>
          {paidId && !data?.orders?.some(o => o.id === paidId) && <p style={{ ...S.note, color: '#1d4ed8' }}>正在确认付款结果、生成消费码，请稍候…</p>}
          {!data ? <p style={S.note}>正在读取…</p> : data.orders.length === 0 ? <p style={S.note}>还没有批量订单。</p> : data.orders.map(o => (
            <div key={o.id} style={S.order}>
              <div style={{ display: 'flex', gap: 14, alignItems: 'center', flexWrap: 'wrap' }}>
                <b>{fmtDate(o.paid_at || o.created_at)}</b>
                <span>{TIER_NAME[o.tier]} × {o.quantity}</span>
                <span>¥{o.amount_cny}</span>
                <span style={{ color: '#065f46' }}>已兑换 {o.redeemed} / {o.quantity}</span>
                <span style={{ color: '#6b7280', fontSize: 13 }}>{ORDER_STATUS[o.status] || o.status}</span>
                <span style={{ flex: 1 }} />
                <button onClick={() => setOpen(open === o.id ? null : o.id)} style={S.small}>{open === o.id ? '收起' : '查看消费码'}</button>
                <button onClick={() => copyUnused(o)} style={S.small}>复制未兑换的码</button>
                <button onClick={() => downloadCsv(o)} style={S.small}>下载表格</button>
              </div>
              {open === o.id && (
                <div style={{ overflowX: 'auto', marginTop: 10 }}>
                  <table style={S.table}>
                    <thead><tr><th style={S.th}>消费码</th><th style={S.th}>状态</th><th style={S.th}>兑换截止</th><th style={S.th}>兑换人</th></tr></thead>
                    <tbody>{o.codes.map(c => (
                      <tr key={c.code}>
                        <td style={{ ...S.td, fontFamily: 'ui-monospace, monospace' }}>{c.code}</td>
                        <td style={S.td}>{STATUS[c.status] || c.status}</td>
                        <td style={S.td}>{fmtDate(c.expires_at)}</td>
                        <td style={S.td}>{c.redeemed_email || ''}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              )}
            </div>
          ))}
        </section>
      </div>
    </div>
  );
}

const S = {
  page: { minHeight: '100vh', background: '#f9fafb', color: '#111827', textAlign: 'left', fontFamily: 'system-ui, sans-serif' },
  top: { display: 'flex', alignItems: 'center', gap: 16, padding: '12px 20px', background: '#fff', borderBottom: '1px solid #e5e7eb' },
  link: { background: 'none', border: 'none', color: '#4f46e5', fontWeight: 'bold', cursor: 'pointer', fontSize: 14, padding: 0 },
  wrap: { maxWidth: 860, margin: '0 auto', padding: '24px 20px 60px' },
  box: { background: '#fff', border: '1px solid #e5e7eb', borderRadius: 16, padding: 24, marginBottom: 20 },
  note: { fontSize: 14, lineHeight: 1.8, color: '#4b5563', margin: '6px 0 14px' },
  row: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12 },
  opt: { border: '1px solid #e5e7eb', borderRadius: 10, padding: '12px 14px', cursor: 'pointer', fontSize: 15 },
  optOn: { borderColor: '#4f46e5', background: '#eef2ff' },
  num: { width: 110, padding: '8px 10px', fontSize: 16, border: '1px solid #d1d5db', borderRadius: 8 },
  btn: { padding: '10px 22px', background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 8, fontWeight: 'bold', cursor: 'pointer', fontSize: 15 },
  btnOff: { padding: '10px 22px', background: '#e5e7eb', color: '#9ca3af', border: 'none', borderRadius: 8, fontWeight: 'bold', cursor: 'not-allowed', fontSize: 15 },
  list: { fontSize: 13.5, lineHeight: 1.9, color: '#4b5563', paddingLeft: 20, margin: '16px 0 0' },
  order: { borderTop: '1px solid #f3f4f6', padding: '12px 0' },
  small: { padding: '5px 12px', background: '#fff', color: '#4f46e5', border: '1px solid #c7d2fe', borderRadius: 7, cursor: 'pointer', fontSize: 13 },
  table: { borderCollapse: 'collapse', width: '100%', fontSize: 13.5 },
  th: { border: '1px solid #e5e7eb', padding: '6px 10px', background: '#f9fafb', textAlign: 'left' },
  td: { border: '1px solid #e5e7eb', padding: '6px 10px' },
};
