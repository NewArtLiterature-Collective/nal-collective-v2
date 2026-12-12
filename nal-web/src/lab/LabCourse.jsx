// LabCourse.jsx —— AI 实验室配套教材（/lab/course/:name）
// 教材正文从后端取回（有效期内才发），按"## 第 N 课"分节阅读；每课"动手实验"旁有"打开实验室"按钮，直接跳到对应分页。
import React, { useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import { fetchCourse, COURSES, LABS, isSmallScreen } from './labApi';

// 每课的动手实验主要用到实验室的哪一页
const LESSON_TAB = {
  text: { 1: 'corpus', 2: 'corpus', 3: 'train', 4: 'train', 5: 'train', 6: 'arch', 7: 'qa', 8: 'qa', 9: 'corpus' },
  picturebook: { 1: 'data', 2: 'data', 3: 'train', 4: 'train', 5: 'read', 6: 'train', 7: 'read', 8: 'read' },
  tuning: { 1: 'base', 2: 'sft', 3: 'sft', 4: 'sft', 5: 'dpo', 6: 'dpo', 7: 'cmp', 8: 'rm' },
};
const TAB_LABEL = {
  corpus: '1 语料', train: '2 训练过程', arch: '3 Transformer 结构', qa: '4 回答时如何得出答案',
  data: '1 绘本素材', read: '3 读图',
  base: '1 底座与提示', sft: '2 指令微调', dpo: '3 偏好对齐', cmp: '4 三代对比与检验', rm: '5 打分器',
};
const CN_NUM = { 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9, 十: 10 };

function splitSections(md) {
  const parts = md.split(/^## /m);
  const head = parts.shift() || '';
  const title = (head.match(/^# (.+)$/m) || [])[1] || '';
  const byline = head.replace(/^# .+$/m, '').trim();
  const sections = parts.map(p => {
    const nl = p.indexOf('\n');
    const h = (nl < 0 ? p : p.slice(0, nl)).trim();
    const m = h.match(/^第(.)课/);
    return { heading: h, body: nl < 0 ? '' : p.slice(nl + 1), lesson: m ? CN_NUM[m[1]] : null };
  });
  return { title, byline, sections };
}
const textOf = (children) => React.Children.toArray(children).map(c => (typeof c === 'string' ? c : textOf(c?.props?.children))).join('');

export default function LabCourse() {
  const { name } = useParams();
  const navigate = useNavigate();
  const course = COURSES[name];
  const [md, setMd] = useState('');
  const [err, setErr] = useState('');
  const [idx, setIdx] = useState(() => { const n = parseInt((window.location.hash || '').slice(1), 10); return Number.isFinite(n) ? n : 0; });

  useEffect(() => {
    if (!course) { setErr('没有这套教材。'); return; }
    fetchCourse(name).then(setMd).catch(e => setErr(e.message));
  }, [name]);

  const doc = useMemo(() => (md ? splitSections(md) : null), [md]);
  // 窄屏（iPad 竖屏、手机）：目录改成正文上方的下拉选择，不再固定在顶部（否则会盖住正文）
  const [narrow, setNarrow] = useState(() => typeof window !== 'undefined' && window.innerWidth < 960);
  useEffect(() => {
    const on = () => setNarrow(window.innerWidth < 960);
    window.addEventListener('resize', on);
    return () => window.removeEventListener('resize', on);
  }, []);
  const sec = doc?.sections[Math.min(idx, (doc?.sections.length || 1) - 1)];
  useEffect(() => { window.location.hash = String(idx); window.scrollTo({ top: 0 }); }, [idx]);

  const openLab = (lesson) => {
    const tab = LESSON_TAB[name]?.[lesson];
    navigate(`/lab/run/${course.lab}${tab ? `?tab=${tab}` : ''}`);
  };

  if (err) {
    return (
      <div style={{ padding: '80px 24px', textAlign: 'center', fontFamily: 'system-ui', color: '#374151' }}>
        <div style={{ fontSize: 40, marginBottom: 12 }}>🔒</div><p>{err}</p>
        <button onClick={() => navigate('/lab')} style={S.btn}>返回 AI 实验室</button>
      </div>
    );
  }
  if (!doc) return <div style={{ padding: 60, textAlign: 'center', color: '#6b7280', fontFamily: 'system-ui' }}>正在载入教材…</div>;

  const components = {
    h3: ({ children }) => {
      const t = textOf(children);
      const tab = sec?.lesson ? LESSON_TAB[name]?.[sec.lesson] : null;
      return (
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', margin: '28px 0 10px' }}>
          <h3 style={{ margin: 0, fontSize: 19 }}>{children}</h3>
          {t.startsWith('动手实验') && sec?.lesson && (
            <button onClick={() => openLab(sec.lesson)} disabled={isSmallScreen()} style={S.labBtn} title={isSmallScreen() ? '请用电脑打开实验室' : ''}>
              🧪 打开实验室{tab ? `（${TAB_LABEL[tab]}）` : ''}
            </button>
          )}
        </div>
      );
    },
    table: ({ children }) => <div style={{ overflowX: 'auto' }}><table style={S.table}>{children}</table></div>,
    th: ({ children }) => <th style={S.th}>{children}</th>,
    td: ({ children }) => <td style={S.td}>{children}</td>,
    img: ({ src, alt }) => <img src={src} alt={alt || ''} style={{ maxWidth: '100%', display: 'block', margin: '16px auto', borderRadius: 8 }} />,
  };

  return (
    <div style={S.page}>
      <div style={S.top}>
        <button onClick={() => navigate('/lab')} style={S.link}>← AI 实验室</button>
        <span style={{ fontWeight: 'bold' }}>{doc.title || course.title}</span>
        <span style={{ color: '#9ca3af', fontSize: 13 }}>{doc.byline}</span>
        <span style={{ flex: 1 }} />
        <button onClick={() => navigate(`/lab/run/${course.lab}`)} disabled={isSmallScreen()} style={S.labBtn}>🧪 打开{LABS[course.lab].name}</button>
      </div>
      <div style={S.body}>
        {narrow ? (
          <select value={idx} onChange={e => setIdx(Number(e.target.value))} style={S.tocSelect} aria-label="选择课次">
            {doc.sections.map((s, i) => <option key={i} value={i}>{s.heading}</option>)}
          </select>
        ) : (
          <aside style={S.toc}>
            {doc.sections.map((s, i) => (
              <button key={i} onClick={() => setIdx(i)} style={{ ...S.tocItem, ...(i === idx ? S.tocOn : {}) }}>{s.heading}</button>
            ))}
          </aside>
        )}
        <article style={narrow ? { ...S.article, ...S.articleNarrow } : S.article}>
          <h2 style={{ fontSize: 26, margin: '0 0 18px' }}>{sec.heading}</h2>
          <ReactMarkdown remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]} components={components}>{sec.body}</ReactMarkdown>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 40, paddingTop: 16, borderTop: '1px solid #e5e7eb' }}>
            <button disabled={idx === 0} onClick={() => setIdx(idx - 1)} style={idx === 0 ? S.navOff : S.navBtn}>← {idx > 0 ? doc.sections[idx - 1].heading : ''}</button>
            <button disabled={idx >= doc.sections.length - 1} onClick={() => setIdx(idx + 1)} style={idx >= doc.sections.length - 1 ? S.navOff : S.navBtn}>{idx < doc.sections.length - 1 ? doc.sections[idx + 1].heading : ''} →</button>
          </div>
        </article>
      </div>
    </div>
  );
}

const S = {
  page: { position: 'fixed', inset: 0, overflowY: 'auto', background: '#fbf8f1', color: '#1f2937', textAlign: 'left', fontFamily: 'system-ui, sans-serif', zIndex: 900 },
  top: { position: 'sticky', top: 0, zIndex: 2, display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap', padding: '10px 20px', background: '#fff', borderBottom: '1px solid #e5e7eb' },
  link: { background: 'none', border: 'none', color: '#4f46e5', fontWeight: 'bold', cursor: 'pointer', fontSize: 14, padding: 0 },
  btn: { marginTop: 16, padding: '10px 22px', background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 8, cursor: 'pointer', fontWeight: 'bold' },
  labBtn: { padding: '6px 14px', background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 7, cursor: 'pointer', fontWeight: 'bold', fontSize: 13 },
  body: { display: 'flex', gap: 28, maxWidth: 1200, margin: '0 auto', padding: '24px 20px 60px', flexWrap: 'wrap' },
  toc: { flex: '0 0 230px', display: 'flex', flexDirection: 'column', gap: 2, alignSelf: 'flex-start', position: 'sticky', top: 64, background: '#fbf8f1', maxHeight: 'calc(100vh - 80px)', overflowY: 'auto' },
  tocSelect: { flex: '1 1 100%', fontSize: 16, padding: '10px 12px', border: '1px solid #d1d5db', borderRadius: 8, background: '#fff', color: '#1f2937' },
  articleNarrow: { flex: '1 1 100%', padding: '20px 18px' },
  tocItem: { textAlign: 'left', background: 'none', border: 'none', padding: '8px 10px', borderRadius: 6, cursor: 'pointer', fontSize: 14, color: '#374151', lineHeight: 1.5 },
  tocOn: { background: '#eef2ff', color: '#4338ca', fontWeight: 'bold' },
  article: { flex: '1 1 600px', minWidth: 0, fontSize: 16, lineHeight: 1.95, fontFamily: '"Songti SC","STSong","Noto Serif SC",serif', background: '#fff', border: '1px solid #ece6da', borderRadius: 12, padding: '28px 36px' },
  table: { borderCollapse: 'collapse', width: '100%', fontSize: 14, margin: '12px 0', fontFamily: 'system-ui, sans-serif' },
  th: { border: '1px solid #e5e7eb', padding: '6px 10px', background: '#f9fafb', textAlign: 'left' },
  td: { border: '1px solid #e5e7eb', padding: '6px 10px', verticalAlign: 'top' },
  navBtn: { background: 'none', border: '1px solid #c7d2fe', color: '#4338ca', borderRadius: 8, padding: '8px 14px', cursor: 'pointer', fontSize: 14 },
  navOff: { visibility: 'hidden' },
};
