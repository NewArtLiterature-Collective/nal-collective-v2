// LabHome.jsx —— AI 实验室（/lab）：课程介绍、购买、进入三个实验室与配套教材
// ¥50，有效期 1 个月，只针对注册用户，不含在 Pro 内，到期后才能再买（2026-11-30 主编确认）
import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams, Link } from 'react-router-dom';
import { usePayment } from '../hooks/usePayment';
import { getLabStatus, cleanupLabData, deleteLabData, fmtDate, isSmallScreen, LABS } from './labApi';
import logo from '../assets/nal_logo.png';

export default function LabHome({ session }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { payLoading, handlePayment } = usePayment();
  const [st, setSt] = useState(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);

  const load = async () => {
    try {
      const s = await getLabStatus();
      setSt(s);
      if (s.logged_in) cleanupLabData(s.uid, s.active ? s.expires : null);
    } catch (e) { setErr(e.message); }
  };
  useEffect(() => { load(); }, [session?.user?.id]);

  // 付款回跳：webhook 可能稍晚到达，轮询几次直到开通
  useEffect(() => {
    if (params.get('paid') !== '1') return;
    let n = 0;
    const t = setInterval(async () => {
      n += 1;
      try { const s = await getLabStatus(); setSt(s); if (s.active || n >= 10) clearInterval(t); } catch { if (n >= 10) clearInterval(t); }
    }, 3000);
    return () => clearInterval(t);
  }, [params]);

  const endCourse = async () => {
    if (!st?.uid) return;
    if (!window.confirm('结束课程会清空本浏览器里保存的全部训练数据（所有实验室的语料、绘本图片和训练进度），不可恢复。\n课程有效期不受影响，之后仍可从头开始。确定吗？')) return;
    setBusy(true);
    const ok = await deleteLabData(st.uid);
    setBusy(false);
    alert(ok ? '本浏览器里的训练数据已清空。' : '清空未完成：请先关闭所有打开着的实验室页面，再点一次。');
  };

  const active = !!st?.active;
  const small = isSmallScreen();

  return (
    <div style={S.page}>
      <nav style={S.nav}>
        <div style={S.brand} onClick={() => navigate('/')}><img src={logo} alt="" style={{ height: 34 }} /><b style={{ color: '#4f46e5', fontSize: 20 }}>NAL Collective</b></div>
        <div style={{ display: 'flex', gap: 16, alignItems: 'center' }}>
          <Link to="/gallery" style={S.navLink}>作品展厅</Link>
          {session ? <Link to="/dashboard" style={S.navLink}>工作台</Link> : <button onClick={() => navigate('/login')} style={S.loginBtn}>登录 / 注册</button>}
        </div>
      </nav>

      <header style={S.hero}>
        <div style={S.kicker}>新艺文社 NAL · AI 实验室</div>
        <h1 style={S.h1}>亲手训练一个小模型，看懂大模型在做什么</h1>
        <p style={S.lead}>用你熟悉的文学作品和绘本页面，在浏览器里从零训练一个微型 Transformer。不写代码，配套教材一课一课带你看清：模型怎样学、怎样“读”、怎样“回答”，以及它做不到什么。</p>
      </header>

      {small && <div style={S.warn}>📱 实验室需要用电脑上的新版 Chrome 或 Edge 浏览器打开，手机屏幕太小，训练也会很慢。</div>}

      <section style={S.grid}>
        {[
          { k: 'transformer', icon: '📜', desc: '读入中西经典，训练一个“猜下一个字”的小语言模型：看它从乱码学到文风，拆开每一层，看每个字是怎样选出来的。', lessons: '九课' },
          { k: 'picturebook', icon: '🎨', desc: '读入你的绘本页面，先让模型学会“补画”，再学会把插画和文字对上号：看它在画面上看哪里，认为这页讲的是什么。', lessons: '八课' },
          { k: 'tuning', icon: '🎛️', desc: '接着用你在文字实验室练好的模型，亲手“调教”它：指令微调、LoRA、按人的偏好对齐、训练一个打分器，看清调教改变了什么、代价是什么、又改变不了什么。', lessons: '八课（编写中）', after: '建议先完成《微型 Transformer 实验室》' },
        ].map(x => (
          <div key={x.k} style={S.card}>
            <div style={{ fontSize: 32 }}>{x.icon}</div>
            <h3 style={S.cardTitle}>{LABS[x.k].name}</h3>
            <p style={S.cardDesc}>{x.desc}</p>
            <div style={{ fontSize: 13, color: '#6b7280', marginBottom: 14 }}>配套教材 {x.lessons}{x.after ? ` · ${x.after}` : ''}</div>
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              {LABS[x.k].course
                ? <button disabled={!active} onClick={() => navigate(`/lab/course/${LABS[x.k].course}`)} style={active ? S.btn2 : S.btnOff}>📖 阅读教材</button>
                : <button disabled style={S.btnOff}>📖 教材编写中</button>}
              <button disabled={!active || small} onClick={() => navigate(`/lab/run/${x.k}`)} style={active && !small ? S.btn1 : S.btnOff}>🧪 进入实验室</button>
            </div>
          </div>
        ))}
      </section>

      <section style={S.buyBox}>
        {err && <div style={{ color: '#b91c1c', marginBottom: 10 }}>{err}</div>}
        {!st ? <div style={{ color: '#6b7280' }}>正在读取课程状态…</div>
          : !st.logged_in ? (
            <>
              <div style={S.price}>¥50 <span style={S.priceUnit}>/ 1 个月</span></div>
              <p style={S.note}>AI 实验室课程只对注册用户开放，单独收费，不包含在专业会员内。</p>
              <button onClick={() => navigate('/login')} style={S.btn1}>登录后购买</button>
            </>
          ) : active ? (
            <>
              <div style={{ fontSize: 18, fontWeight: 'bold', color: '#065f46' }}>✅ 课程已开通，有效期至 {fmtDate(st.expires)}</div>
              <p style={S.note}>训练进度自动保存在这台电脑的浏览器里，下次打开可以接着练；换电脑或换浏览器看不到。课程到期后，保存的训练数据会被清空。</p>
              <button onClick={endCourse} disabled={busy} style={S.btnDanger}>{busy ? '正在清空…' : '结束课程并清空本机训练数据'}</button>
            </>
          ) : (
            <>
              <div style={S.price}>¥50 <span style={S.priceUnit}>/ 1 个月</span></div>
              {st.expires && <p style={{ ...S.note, color: '#92400e' }}>您上一期课程已于 {fmtDate(st.expires)} 到期，本浏览器保存的训练数据已清空。</p>}
              {params.get('paid') === '1' && <p style={{ ...S.note, color: '#1d4ed8' }}>正在确认付款结果，请稍候…</p>}
              <ul style={S.list}>
                <li>三个实验室（文字、绘本插画、小模型调教）+ 配套教材，开通后 1 个月内不限次数使用；调教实验室的教材正在编写，完成后免费加入</li>
                <li>全部在你的浏览器里运行，作品和图片不会上传</li>
                <li>单独收费，不包含在专业会员内；有效期内不能重复购买，到期后可再次购买</li>
                <li>开通 3 天内、从未打开过实验室，可发邮件至 info@nal-ai.org 申请全额退款，详见 <Link to="/refund" style={{ color: '#4f46e5' }}>退款政策</Link></li>
              </ul>
              <button onClick={() => handlePayment('lab')} disabled={payLoading} style={S.btn1}>{payLoading ? '正在连接支付…' : '立即购买（¥50）'}</button>
            </>
          )}
      </section>

      <footer style={S.footer}>© 2026 NewArtLiterature Collective · 新艺文社 NAL</footer>
    </div>
  );
}

const S = {
  page: { minHeight: '100vh', background: '#f9fafb', color: '#111827', textAlign: 'left', fontFamily: 'system-ui, sans-serif' },
  nav: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '14px 28px', background: '#fff', borderBottom: '1px solid #f3f4f6' },
  brand: { display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer' },
  navLink: { color: '#4f46e5', fontWeight: 'bold', textDecoration: 'none', fontSize: 15 },
  loginBtn: { padding: '8px 18px', background: '#111827', color: '#fff', border: 'none', borderRadius: 8, fontWeight: 'bold', cursor: 'pointer' },
  hero: { maxWidth: 860, margin: '0 auto', padding: '56px 24px 24px' },
  kicker: { color: '#b45309', fontWeight: 'bold', fontSize: 14, marginBottom: 10 },
  h1: { fontSize: 34, lineHeight: 1.3, margin: '0 0 14px' },
  lead: { fontSize: 16, lineHeight: 1.9, color: '#374151', margin: 0 },
  warn: { maxWidth: 812, margin: '0 auto 16px', padding: '12px 16px', background: '#fef3c7', color: '#92400e', borderRadius: 10, fontSize: 14 },
  grid: { maxWidth: 860, margin: '0 auto', padding: '8px 24px', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 20 },
  card: { background: '#fff', border: '1px solid #e5e7eb', borderRadius: 16, padding: 24 },
  cardTitle: { margin: '10px 0 8px', fontSize: 20 },
  cardDesc: { fontSize: 14.5, lineHeight: 1.8, color: '#4b5563', margin: '0 0 10px' },
  btn1: { padding: '10px 20px', background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 8, fontWeight: 'bold', cursor: 'pointer', fontSize: 14 },
  btn2: { padding: '10px 20px', background: '#fff', color: '#4f46e5', border: '1px solid #4f46e5', borderRadius: 8, fontWeight: 'bold', cursor: 'pointer', fontSize: 14 },
  btnOff: { padding: '10px 20px', background: '#e5e7eb', color: '#9ca3af', border: 'none', borderRadius: 8, fontWeight: 'bold', cursor: 'not-allowed', fontSize: 14 },
  btnDanger: { padding: '9px 18px', background: '#fff', color: '#b91c1c', border: '1px solid #fca5a5', borderRadius: 8, cursor: 'pointer', fontSize: 14 },
  buyBox: { maxWidth: 812, margin: '24px auto', padding: 24, background: '#fff', border: '1px solid #e5e7eb', borderRadius: 16 },
  price: { fontSize: 32, fontWeight: 900, marginBottom: 6 },
  priceUnit: { fontSize: 15, fontWeight: 'normal', color: '#6b7280' },
  note: { fontSize: 14, lineHeight: 1.8, color: '#4b5563', margin: '8px 0 14px' },
  list: { fontSize: 14, lineHeight: 2, color: '#4b5563', paddingLeft: 20, margin: '8px 0 16px' },
  footer: { textAlign: 'center', color: '#9ca3af', fontSize: 13, padding: '30px 0 40px' },
};
