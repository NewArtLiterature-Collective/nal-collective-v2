// ContestNews.jsx —— 大赛动态（首页）
// 2026-11-29：由工作台「大赛官方动态」移至首页。只显示信息：
//   · 本届赛事卡片：名称、征稿状态、截稿日期 +「查看赛事章程」链接（弹窗阅读全文）
//   · 最新动态：管理后台发布的消息（置顶优先，按发布时间倒序），附带赛事的显示章程链接
// 数据：site_settings（当前赛事与投稿开关）、contests（章程）、announcements（动态）——均为公开只读。
import React, { useState, useEffect } from 'react';
import { supabase } from '../supabaseClient';

export function RulesModal({ contest, onClose }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  if (!contest) return null;
  return (
    <div style={st.overlay} onClick={onClose}>
      <div style={st.modal} onClick={e => e.stopPropagation()}>
        <div style={st.modalHead}>
          <div>
            <div style={{ fontSize: '13px', color: '#b45309', fontWeight: 'bold', marginBottom: '6px' }}>📜 赛事章程</div>
            <h3 style={{ margin: 0, fontSize: '22px', color: '#111827', lineHeight: 1.4 }}>{contest.name || '赛事章程'}</h3>
            {contest.submission_deadline && (
              <div style={{ marginTop: '6px', fontSize: '13px', color: '#6b7280' }}>截稿日期：{String(contest.submission_deadline).slice(0, 10)}</div>
            )}
          </div>
          <button onClick={onClose} style={st.closeBtn} aria-label="关闭">×</button>
        </div>
        <div style={st.modalBody}>{contest.description || '章程内容尚未发布。'}</div>
      </div>
    </div>
  );
}

export default function ContestNews({ id = 'contest-news' }) {
  const [loading, setLoading] = useState(true);
  const [current, setCurrent] = useState(null);          // 本届赛事（投稿开关打开时）
  const [announcements, setAnnouncements] = useState([]);
  const [linked, setLinked] = useState({});              // 动态里附带的赛事：id → 赛事
  const [rules, setRules] = useState(null);

  useEffect(() => {
    (async () => {
      try {
        const { data: s } = await supabase.from('site_settings')
          .select('is_contest_active, current_contest_id').eq('id', 1).maybeSingle();
        if (s?.is_contest_active && s?.current_contest_id) {
          const { data: c } = await supabase.from('contests')
            .select('id, name, description, submission_deadline').eq('id', s.current_contest_id).maybeSingle();
          if (c) setCurrent(c);
        }
        const { data: list } = await supabase.from('announcements')
          .select('id, title, content, contest_id, is_pinned, created_at')
          .order('is_pinned', { ascending: false })
          .order('created_at', { ascending: false })
          .limit(50);
        const rows = list || [];
        setAnnouncements(rows);
        const ids = [...new Set(rows.map(a => a.contest_id).filter(Boolean))];
        if (ids.length) {
          const { data: cs } = await supabase.from('contests')
            .select('id, name, description, submission_deadline').in('id', ids);
          setLinked(Object.fromEntries((cs || []).map(c => [c.id, c])));
        }
      } catch (err) {
        console.error('⚠️ 读取大赛动态失败:', err);
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const pastDeadline = current?.submission_deadline ? new Date() > new Date(current.submission_deadline) : false;

  return (
    <section id={id} style={st.section}>
      <div style={st.inner}>
        <h2 style={st.title}>大赛动态</h2>

        {loading ? (
          <div style={st.empty}>📡 正在加载…</div>
        ) : (
          <>
            {current && (
              <div style={st.card}>
                <div style={{ ...st.badge, background: pastDeadline ? '#64748b' : '#ef4444' }}>
                  {pastDeadline ? '🛑 已截稿 · 评审进行中' : '🔥 本届赛事 · 征稿进行中'}
                </div>
                <h3 style={st.cardTitle}>{current.name}</h3>
                {current.submission_deadline && (
                  <div style={{ fontSize: '14px', color: '#9ca3af', marginBottom: '16px' }}>截稿日期：{String(current.submission_deadline).slice(0, 10)}</div>
                )}
                <button onClick={() => setRules(current)} style={st.cardLink}>📜 查看赛事章程 →</button>
              </div>
            )}

            <h3 style={st.subTitle}>📰 最新动态</h3>
            {announcements.length === 0 ? (
              <div style={st.empty}>暂无动态消息</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                {announcements.map(a => {
                  const lc = a.contest_id ? (linked[a.contest_id] || (current && current.id === a.contest_id ? current : null)) : null;
                  return (
                    <article key={a.id} style={{ ...st.item, border: a.is_pinned ? '1px solid #fcd34d' : '1px solid #e5e7eb' }}>
                      <div style={{ display: 'flex', alignItems: 'baseline', gap: '10px', flexWrap: 'wrap', marginBottom: '8px' }}>
                        {a.is_pinned && <span style={st.pin}>置顶</span>}
                        <h4 style={{ margin: 0, fontSize: '17px', color: '#111827', lineHeight: 1.5 }}>{a.title}</h4>
                        <span style={{ fontSize: '13px', color: '#9ca3af', marginLeft: 'auto' }}>{new Date(a.created_at).toLocaleDateString('zh-CN')}</span>
                      </div>
                      {a.content && <div style={st.itemBody}>{a.content}</div>}
                      {lc && (
                        <button onClick={() => setRules(lc)} style={st.itemLink}>📜 查看《{lc.name}》赛事章程 →</button>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </>
        )}
      </div>
      <RulesModal contest={rules} onClose={() => setRules(null)} />
    </section>
  );
}

const st = {
  section: { padding: '90px 20px', backgroundColor: '#ffffff', scrollMarginTop: '70px' },
  inner: { maxWidth: '860px', margin: '0 auto', textAlign: 'left' },
  title: { fontSize: '36px', fontWeight: 'bold', marginBottom: '40px', textAlign: 'center', color: '#111827' },
  card: { padding: '28px 32px', borderRadius: '16px', background: 'linear-gradient(145deg, #111827 0%, #1f2937 100%)', border: '1px solid #374151', color: '#f3f4f6', boxShadow: '0 10px 30px rgba(0,0,0,0.1)', marginBottom: '28px' },
  badge: { display: 'inline-block', padding: '4px 12px', color: '#fff', fontSize: '12px', fontWeight: 'bold', borderRadius: '6px', marginBottom: '14px' },
  cardTitle: { fontSize: '26px', color: '#fbbf24', margin: '0 0 10px 0', fontWeight: 900, lineHeight: 1.4 },
  cardLink: { background: 'none', border: 'none', padding: 0, color: '#93c5fd', fontSize: '15px', fontWeight: 'bold', cursor: 'pointer', textDecoration: 'underline', textUnderlineOffset: '4px' },
  subTitle: { margin: '4px 0 12px 0', fontSize: '18px', color: '#111827' },
  empty: { padding: '36px 20px', textAlign: 'center', color: '#9ca3af', background: '#f9fafb', border: '1px dashed #e5e7eb', borderRadius: '12px', fontSize: '14px' },
  item: { background: '#fff', borderRadius: '12px', padding: '20px 24px', boxShadow: '0 1px 3px rgba(0,0,0,0.04)' },
  pin: { fontSize: '12px', fontWeight: 'bold', color: '#b45309', background: '#fef3c7', padding: '2px 8px', borderRadius: '4px' },
  itemBody: { fontSize: '15px', lineHeight: 1.9, color: '#374151', whiteSpace: 'pre-wrap', textAlign: 'justify', wordBreak: 'break-word' },
  itemLink: { marginTop: '10px', background: 'none', border: 'none', padding: 0, color: '#4f46e5', fontSize: '14px', fontWeight: 'bold', cursor: 'pointer', textDecoration: 'underline', textUnderlineOffset: '4px' },
  overlay: { position: 'fixed', inset: 0, backgroundColor: 'rgba(17,24,39,0.6)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: '16px' },
  modal: { backgroundColor: '#fff', borderRadius: '16px', width: '100%', maxWidth: '760px', maxHeight: '85vh', display: 'flex', flexDirection: 'column', textAlign: 'left', boxShadow: '0 20px 50px rgba(0,0,0,0.25)', boxSizing: 'border-box' },
  modalHead: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '16px', padding: '24px 28px 16px', borderBottom: '1px solid #e5e7eb' },
  closeBtn: { background: 'none', border: 'none', fontSize: '26px', color: '#9ca3af', cursor: 'pointer', lineHeight: 1 },
  modalBody: { padding: '20px 28px 28px', overflowY: 'auto', fontSize: '15px', lineHeight: 2, color: '#374151', whiteSpace: 'pre-wrap', textAlign: 'justify', wordBreak: 'break-word' },
};
