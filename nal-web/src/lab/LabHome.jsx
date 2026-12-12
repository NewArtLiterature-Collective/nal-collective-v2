// LabHome.jsx —— AI 实验室（/lab）：课程介绍、购买、进入三个实验室与配套教材
// 有效期 1 个月，只针对注册用户，不含在 Pro 内，到期后才能再买（2026-11-30 主编确认）
// 两档（2026-12-10 主编确认）：前两门（文字、绘本插画）¥50；三门（加小模型调教）¥100；
// 有效期内的前两门可补差价 ¥50 升级为三门，到期时间不变
import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams, Link } from 'react-router-dom';
import { usePayment } from '../hooks/usePayment';
import { getLabStatus, cleanupLabData, deleteLabData, fmtDate, isSmallScreen, LABS, canUseLab, takePendingCode, clearPendingCode, redeemCode, TIER_NAME } from './labApi';
import logo from '../assets/nal_logo.png';

export default function LabHome({ session }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { payLoading, handlePayment } = usePayment();
  const [st, setSt] = useState(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [redeemMsg, setRedeemMsg] = useState('');

  const load = async () => {
    try {
      const s = await getLabStatus();
      setSt(s);
      if (s.logged_in) cleanupLabData(s.uid, s.active ? s.expires : null);
      // 用消费码注册的新用户（或先登录再兑换的老用户）：自动兑换暂存在本浏览器的消费码
      const pending = s.logged_in ? takePendingCode(session?.user?.email) : null;
      if (pending) {
        if (s.active) { clearPendingCode(); setRedeemMsg('您的课程仍在有效期内，消费码没有使用，可留给其他人或到期后再兑换。'); }
        else {
          try {
            const r = await redeemCode(pending);
            clearPendingCode();
            setRedeemMsg(`🎉 已用消费码开通${TIER_NAME[r.tier]}课程。`);
            setSt(await getLabStatus());
          } catch (e) { clearPendingCode(); setRedeemMsg(`消费码兑换未成功：${e.message}`); }
        }
      }
    } catch (e) { setErr(e.message); }
  };
  useEffect(() => { load(); }, [session?.user?.id]);

  // 付款回跳：webhook 可能稍晚到达，轮询几次直到开通（升级则等到变成三门）
  const paid = params.get('paid');
  useEffect(() => {
    if (paid !== '1' && paid !== 'upgrade') return;
    let n = 0;
    const done = (s) => (paid === 'upgrade' ? s.tier === 'full' : s.active);
    const t = setInterval(async () => {
      n += 1;
      try { const s = await getLabStatus(); setSt(s); if (done(s) || n >= 10) clearInterval(t); } catch { if (n >= 10) clearInterval(t); }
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
  const full = active && st?.tier === 'full';
  const small = isSmallScreen();
  const included = (
    <ul style={S.list}>
      <li><b>前两门 ¥50</b>：微型 Transformer 实验室、绘本插画模型实验室 + 两套配套教材</li>
      <li><b>三门 ¥100</b>：再加小模型调教实验室 + 配套教材</li>
      <li>开通后 1 个月内不限次数使用；已买前两门的，有效期内可补差价 ¥50 升级为三门，到期时间不变</li>
      <li>全部在你的浏览器里运行，作品和图片不会上传</li>
      <li>单独收费，不包含在专业会员内；有效期内不能重复购买，到期后可再次购买</li>
      <li>开通 3 天内、从未打开过实验室，可发邮件至 info@nal-ai.org 申请全额退款；升级款在升级 3 天内、未打开过调教实验室可退。详见 <Link to="/refund" style={{ color: '#4f46e5' }}>退款政策</Link></li>
    </ul>
  );
  const priceRow = (
    <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap', alignItems: 'baseline' }}>
      <div style={S.price}>¥50 <span style={S.priceUnit}>前两门 / 1 个月</span></div>
      <div style={S.price}>¥100 <span style={S.priceUnit}>三门 / 1 个月</span></div>
    </div>
  );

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
          { k: 'tuning', icon: '🎛️', desc: '接着用你在文字实验室练好的模型，亲手“调教”它：指令微调、LoRA、按人的偏好对齐、训练一个打分器，看清调教改变了什么、代价是什么、又改变不了什么。', lessons: '八课', after: '建议先完成《微型 Transformer 实验室》' },
        ].map(x => { const ok = canUseLab(st, x.k); return (
          <div key={x.k} style={S.card}>
            <div style={{ fontSize: 32 }}>{x.icon}</div>
            <h3 style={S.cardTitle}>{LABS[x.k].name}{LABS[x.k].full && <span style={S.tag}>三门套餐</span>}</h3>
            <p style={S.cardDesc}>{x.desc}</p>
            <div style={{ fontSize: 13, color: '#6b7280', marginBottom: 14 }}>配套教材 {x.lessons}{x.after ? ` · ${x.after}` : ''}</div>
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <button disabled={!ok} onClick={() => navigate(`/lab/course/${LABS[x.k].course}`)} style={ok ? S.btn2 : S.btnOff}>📖 阅读教材</button>
              <button disabled={!ok || small} onClick={() => navigate(`/lab/run/${x.k}`)} style={ok && !small ? S.btn1 : S.btnOff}>🧪 进入实验室</button>
            </div>
            {active && !ok && <div style={{ fontSize: 13, color: '#92400e', marginTop: 10 }}>补差价 ¥50 升级为三门即可使用，有效期不变（见下方）。</div>}
          </div>
        ); })}
      </section>

      <section style={S.buyBox}>
        {redeemMsg && <div style={{ marginBottom: 12, padding: '10px 14px', background: '#ecfdf5', color: '#065f46', borderRadius: 8, fontSize: 14 }}>{redeemMsg}</div>}
        {err && <div style={{ color: '#b91c1c', marginBottom: 10 }}>{err}</div>}
        {!st ? <div style={{ color: '#6b7280' }}>正在读取课程状态…</div>
          : !st.logged_in ? (
            <>
              {priceRow}
              <p style={S.note}>AI 实验室课程只对注册用户开放，单独收费，不包含在专业会员内。</p>
              {included}
              <button onClick={() => navigate('/login')} style={S.btn1}>登录后购买</button>
            </>
          ) : active ? (
            <>
              <div style={{ fontSize: 18, fontWeight: 'bold', color: '#065f46' }}>✅ 已开通{full ? '三门课' : '前两门课'}，有效期至 {fmtDate(st.expires)}</div>
              {!full && (
                <div style={S.upBox}>
                  <div style={{ fontWeight: 'bold', marginBottom: 4 }}>升级为三门：补差价 ¥50，加入小模型调教实验室和配套教材，到期时间不变</div>
                  {paid === 'upgrade' && <p style={{ ...S.note, color: '#1d4ed8', margin: '4px 0' }}>正在确认付款结果，请稍候…</p>}
                  <button onClick={() => handlePayment('lab_upgrade')} disabled={payLoading} style={S.btn1}>{payLoading ? '正在连接支付…' : '补差价升级（¥50）'}</button>
                </div>
              )}
              <p style={S.note}>训练进度自动保存在这台电脑的浏览器里，下次打开可以接着练；换电脑或换浏览器看不到。课程到期后，保存的训练数据会被清空。</p>
              <button onClick={endCourse} disabled={busy} style={S.btnDanger}>{busy ? '正在清空…' : '结束课程并清空本机训练数据'}</button>
            </>
          ) : (
            <>
              {priceRow}
              {st.expires && <p style={{ ...S.note, color: '#92400e' }}>您上一期课程已于 {fmtDate(st.expires)} 到期，本浏览器保存的训练数据已清空。</p>}
              {paid === '1' && <p style={{ ...S.note, color: '#1d4ed8' }}>正在确认付款结果，请稍候…</p>}
              {included}
              <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                <button onClick={() => handlePayment('lab_full')} disabled={payLoading} style={S.btn1}>{payLoading ? '正在连接支付…' : '购买三门（¥100）'}</button>
                <button onClick={() => handlePayment('lab')} disabled={payLoading} style={S.btn2}>{payLoading ? '正在连接支付…' : '只买前两门（¥50）'}</button>
              </div>
            </>
          )}
      </section>

      <section style={{ ...S.buyBox, display: 'flex', gap: 20, flexWrap: 'wrap', alignItems: 'center' }}>
        <div style={{ flex: '1 1 300px' }}>
          <b>学校、机构团体购买</b>
          <p style={{ ...S.note, margin: '4px 0 0' }}>一次为多位学员购买，付款后得到一批消费码；学员用消费码 + 邮箱注册即可进入课程，从兑换当天起算 1 个月。</p>
        </div>
        <button onClick={() => navigate(session ? '/lab/bulk' : '/login')} style={S.btn2}>{session ? '批量购买' : '登录后批量购买'}</button>
        <button onClick={() => navigate('/lab/redeem')} style={S.btn2}>🎟️ 我有消费码</button>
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
  tag: { marginLeft: 8, fontSize: 12, fontWeight: 'bold', color: '#92400e', background: '#fef3c7', padding: '2px 8px', borderRadius: 6, verticalAlign: 'middle' },
  upBox: { margin: '12px 0 16px', padding: '14px 16px', background: '#eef2ff', borderRadius: 10, fontSize: 14, color: '#3730a3' },
  priceUnit: { fontSize: 15, fontWeight: 'normal', color: '#6b7280' },
  note: { fontSize: 14, lineHeight: 1.8, color: '#4b5563', margin: '8px 0 14px' },
  list: { fontSize: 14, lineHeight: 2, color: '#4b5563', paddingLeft: 20, margin: '8px 0 16px' },
  footer: { textAlign: 'center', color: '#9ca3af', fontSize: 13, padding: '30px 0 40px' },
};
