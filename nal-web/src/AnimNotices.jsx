// AnimNotices.jsx —— 登录后的绘本动画提醒（2026-12-30：不发邮件，改在站内提醒）。
// 按订单状态算出要提醒的事：待审核（带截止时间）、待补差价、新完成的成片（打开过就不再提醒）、14 天内到期。
// 用在工作台顶部（compact）和绘本动画页顶部。
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { myOrders } from './animApi';
import { noticesOf } from './animNoticeUtil';

export default function AnimNotices({ orders: given, compact = false }) {
  const nav = useNavigate();
  const [fetched, setFetched] = useState(null);         // 没传订单（工作台）时自己取
  useEffect(() => { if (!given) myOrders().then(r => setFetched(r.orders)).catch(() => setFetched([])); }, [given]);
  const list = noticesOf(given || fetched);
  if (!list.length) return null;
  const open = (id) => { nav(`/animation?order=${id}`); };
  const color = { act: ['#fbecea', '#b23a2e'], done: ['#e8f0e8', '#2f6b3a'], warn: ['#fdf3e1', '#8a5a00'] };
  return (
    <div role="status" aria-label="绘本动画提醒" style={{ display: 'grid', gap: 8, margin: compact ? '0 0 16px' : '0 0 20px' }}>
      {list.map(n => (
        <div key={n.id + n.kind} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '10px 14px', borderRadius: 8,
          background: color[n.kind][0], borderLeft: `4px solid ${color[n.kind][1]}`, textAlign: 'left' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 600, color: '#1f2933' }}>{compact && '🎬 '}{n.text}</div>
            {n.sub && <div style={{ fontSize: 13, color: '#52606d', marginTop: 2 }}>{n.sub}</div>}
          </div>
          <button type="button" onClick={() => open(n.id)} style={{ flex: 'none', border: 0, borderRadius: 6, padding: '6px 14px', cursor: 'pointer',
            background: color[n.kind][1], color: '#fff', fontSize: 14 }}>{n.cta}</button>
        </div>
      ))}
    </div>
  );
}
