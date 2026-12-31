// animNoticeUtil.js —— 绘本动画站内提醒的计算（AnimNotices.jsx 用；看过的成片记在本机浏览器）。
const SEEN_KEY = 'anim_seen_delivered';
const seen = () => { try { return JSON.parse(localStorage.getItem(SEEN_KEY) || '[]'); } catch { return []; } };
export const markSeen = (id) => {
  try { const s = new Set(seen()); s.add(id); localStorage.setItem(SEEN_KEY, JSON.stringify([...s].slice(-200))); } catch { /* 无痕模式等 */ }
};

const left = (iso) => {
  const ms = new Date(iso) - Date.now();
  if (!(ms > 0)) return '';
  const h = Math.floor(ms / 3600000);
  return h >= 24 ? `${Math.floor(h / 24)} 天` : h >= 1 ? `${h} 小时` : `${Math.max(1, Math.floor(ms / 60000))} 分钟`;
};
const at = (iso) => new Date(iso).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });

export function noticesOf(orders) {
  const s = new Set(seen()); const out = [];
  for (const o of orders || []) {
    const t = `《${o.title}》`;
    if (o.status === 'awaiting_confirm') {
      const l = o.confirm_deadline && left(o.confirm_deadline);
      out.push({ id: o.id, kind: 'act', text: `${t}${o.review_round ? '已按您的意见修改，请确认' : '的镜头和旁白已做好，请审核'}`,
        sub: l ? `还剩 ${l}（${at(o.confirm_deadline)} 截止），逾期按现有内容继续制作` : '', cta: o.review_round ? '去确认' : '去审核' });
    } else if (o.status === 'awaiting_balance') {
      const due = (o.actual_cny || 0) - (o.paid_cny || 0);
      out.push({ id: o.id, kind: 'act', text: `${t}动画已完成，补差价 ¥${due} 后取正片`, sub: '可以先看带水印的样片', cta: '去看看' });
    } else if (o.status === 'delivered') {
      const l = o.expires_at && left(o.expires_at);
      if (!s.has(o.id)) out.push({ id: o.id, kind: 'done', text: `${t}动画已完成`, sub: '可以观看和下载', cta: '去观看' });
      else if (l && new Date(o.expires_at) - Date.now() < 14 * 86400000)
        out.push({ id: o.id, kind: 'warn', text: `${t}的成片将在 ${l}后删除`, sub: '请及时下载备份', cta: '去下载' });
    }
  }
  return out;
}

