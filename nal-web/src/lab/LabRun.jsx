// LabRun.jsx —— 打开实验室程序（/lab/run/:name?tab=...）
// 程序不放在公开地址：登录且在有效期内时，从后端取回程序，注入配置后在本站同源的内嵌页里运行。
// 训练数据存在本站同源的浏览器存储里（按账号分库），网站可在课程到期时清空。
import React, { useEffect, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { getLabStatus, fetchLabPage, pickAssetBase, deleteLabData, fmtDate, isSmallScreen, LABS, canUseLab } from './labApi';

export default function LabRun() {
  const { name } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [doc, setDoc] = useState('');
  const [st, setSt] = useState(null);
  const [err, setErr] = useState('');
  const lab = LABS[name];

  useEffect(() => {
    let alive = true;
    (async () => {
      if (!lab) { setErr('没有这个实验室。'); return; }
      try {
        const s = await getLabStatus();
        if (!alive) return;
        setSt(s);
        if (!s.logged_in) { setErr('请先登录。'); return; }
        if (!s.active) { setErr('AI 实验室课程未开通或已到期。'); return; }
        if (!canUseLab(s, name)) { setErr('小模型调教实验室包含在三门课套餐里。可在 AI 实验室页补差价 ¥50 升级，有效期不变。'); return; }
        const html = await fetchLabPage(name);
        if (!alive) return;
        const cfg = { uid: s.uid, expires: s.expires, assetBase: pickAssetBase(s), tab: params.get('tab') || '' };
        const inject = `<script>window.NAL_LAB=${JSON.stringify(cfg).replace(/</g, '\\u003c')};</script>`;
        setDoc(html.replace(/<head>/i, `<head>${inject}`));
      } catch (e) { if (alive) setErr(e.message); }
    })();
    return () => { alive = false; };
  }, [name]);

  const endCourse = async () => {
    if (!st?.uid) return;
    if (!window.confirm('结束课程会清空本浏览器里保存的全部训练数据（所有实验室），不可恢复。课程有效期不受影响。确定吗？')) return;
    setDoc('');                                    // 先关闭实验室，释放它占用的存储
    setTimeout(async () => {
      const ok = await deleteLabData(st.uid);
      alert(ok ? '本浏览器里的训练数据已清空。' : '清空未完成：请关闭其他打开着的实验室页面后，到 AI 实验室页再点一次。');
      navigate('/lab');
    }, 300);
  };

  if (err) {
    return (
      <div style={{ padding: '80px 24px', textAlign: 'center', fontFamily: 'system-ui', color: '#374151' }}>
        <div style={{ fontSize: 40, marginBottom: 12 }}>🔒</div>
        <p style={{ fontSize: 16 }}>{err}</p>
        <button onClick={() => navigate('/lab')} style={{ marginTop: 16, padding: '10px 22px', background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 8, cursor: 'pointer', fontWeight: 'bold' }}>返回 AI 实验室</button>
      </div>
    );
  }

  return (
    <div style={{ position: 'fixed', inset: 0, display: 'flex', flexDirection: 'column', background: '#f7f4ee', zIndex: 1000 }}>
      <div style={bar}>
        <button onClick={() => navigate('/lab')} style={link}>← AI 实验室</button>
        {lab?.course && <button onClick={() => navigate(`/lab/course/${lab.course}`)} style={link}>📖 配套教材</button>}
        <span style={{ color: '#6b7280', fontSize: 13 }}>{lab?.name}{st?.expires ? ` · 课程有效期至 ${fmtDate(st.expires)}` : ''}</span>
        {isSmallScreen() && <span style={{ color: '#b45309', fontSize: 12 }}>建议用电脑打开</span>}
        <span style={{ flex: 1 }} />
        <button onClick={endCourse} style={{ ...link, color: '#b91c1c' }}>结束课程并清空数据</button>
      </div>
      {doc
        ? <iframe title={lab?.name} srcDoc={doc} style={{ flex: 1, border: 'none', width: '100%', background: '#f7f4ee' }} />
        : <div style={{ padding: 60, textAlign: 'center', color: '#6b7280', fontFamily: 'system-ui' }}>正在打开实验室…</div>}
    </div>
  );
}

const bar = { display: 'flex', alignItems: 'center', gap: 16, padding: '8px 16px', background: '#fff', borderBottom: '1px solid #e5e7eb', fontFamily: 'system-ui', flexWrap: 'wrap' };
const link = { background: 'none', border: 'none', color: '#4f46e5', fontWeight: 'bold', cursor: 'pointer', fontSize: 14, padding: 0 };
