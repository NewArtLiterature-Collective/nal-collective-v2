// LabRedeem.jsx —— AI 实验室 · 兑换消费码（/lab/redeem?code=…，公开访问）
// 新用户：消费码 + 邮箱 + 密码注册；邮箱激活后登录，打开 AI 实验室即自动开通（码暂存在本浏览器）。
// 老用户：登录后在这里输入消费码。课程从兑换当天起算 1 个月。
import React, { useEffect, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { supabase } from '../supabaseClient';
import { checkCode, redeemCode, savePendingCode, clearPendingCode, fmtDate, TIER_NAME } from './labApi';

export default function LabRedeem({ session }) {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [code, setCode] = useState(params.get('code') || '');
  const [info, setInfo] = useState(null);
  const [email, setEmail] = useState('');
  const [pw, setPw] = useState('');
  const [pw2, setPw2] = useState('');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);

  const verify = async (c = code) => {
    setErr(''); setInfo(null);
    if (!c.trim()) return null;
    try {
      const r = await checkCode(c.trim());
      if (!r.valid) { setErr(r.reason); return null; }
      setInfo(r); return r;
    } catch (e) { setErr(e.message); return null; }
  };
  useEffect(() => { if (code) verify(code); }, []);

  const redeemNow = async (c) => {
    const r = await redeemCode(c);
    clearPendingCode();
    setDone(r);
  };

  const onRedeem = async () => {
    setBusy(true); setErr('');
    try { const ok = await verify(); if (ok) await redeemNow(ok.code); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  };

  const onRegister = async () => {
    setErr(''); setMsg('');
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) { setErr('请填写有效的邮箱。'); return; }
    if (pw.length < 6) { setErr('密码至少 6 位。'); return; }
    if (pw !== pw2) { setErr('两次输入的密码不一致。'); return; }
    setBusy(true);
    try {
      const ok = await verify();
      if (!ok) { setBusy(false); return; }
      const { data, error } = await supabase.auth.signUp({
        email: email.trim(), password: pw,
        options: { emailRedirectTo: `${window.location.origin}/login` },
      });
      if (error) throw error;
      if (data?.user && Array.isArray(data.user.identities) && data.user.identities.length === 0) {
        setErr('这个邮箱已经注册过了。请先登录，再回到本页输入消费码兑换。');
        savePendingCode(ok.code, email);
        setBusy(false); return;
      }
      savePendingCode(ok.code, email);
      if (data?.session) {
        await redeemNow(ok.code);       // 未开启邮箱确认：注册即登录，直接兑换
      } else {
        setMsg(`账号已创建！请到 ${email.trim()} 的邮箱点击激活链接，然后登录；登录后会自动打开 AI 实验室并开通课程。请在这台电脑、这个浏览器上完成登录。`);
      }
    } catch (e) {
      setErr(/already registered/i.test(e.message || '') ? '这个邮箱已经注册过了。请先登录，再回到本页输入消费码兑换。' : e.message);
    }
    setBusy(false);
  };

  const toLogin = () => { if (info) savePendingCode(info.code, ''); navigate('/login'); };

  if (done) {
    return (
      <div style={S.page}><div style={S.box}>
        <div style={{ fontSize: 40 }}>🎉</div>
        <h2 style={{ margin: '8px 0' }}>课程已开通</h2>
        <p style={S.note}>已开通 AI 实验室{TIER_NAME[done.tier]}课程，有效期至 {fmtDate(done.expires)}。</p>
        <button onClick={() => navigate('/lab')} style={S.btn}>进入 AI 实验室</button>
      </div></div>
    );
  }

  return (
    <div style={S.page}>
      <div style={S.box}>
        <button onClick={() => navigate('/lab')} style={S.link}>← AI 实验室</button>
        <h2 style={{ margin: '12px 0 6px' }}>兑换 AI 实验室消费码</h2>
        <p style={S.note}>消费码由学校或机构统一购买后发给你。课程从兑换当天起算 1 个月。</p>

        <label style={S.label}>消费码</label>
        <input value={code} onChange={e => { setCode(e.target.value); setInfo(null); }} onBlur={() => verify()} placeholder="NAL-XXXX-XXXX-XXXX" style={{ ...S.input, fontFamily: 'ui-monospace, monospace', letterSpacing: 1 }} />
        {info && <div style={{ color: '#065f46', fontSize: 14, margin: '6px 0 0' }}>✅ 可以使用：{TIER_NAME[info.tier]}课程，{fmtDate(info.expires_at)} 前兑换有效</div>}

        {session ? (
          <>
            <p style={{ ...S.note, marginTop: 16 }}>当前账号：{session.user?.email}</p>
            {err && <div style={S.err}>{err}</div>}
            <button onClick={onRedeem} disabled={busy || !code.trim()} style={busy || !code.trim() ? S.btnOff : S.btn}>{busy ? '正在兑换…' : '兑换并开通课程'}</button>
          </>
        ) : msg ? (
          <p style={{ ...S.note, color: '#1d4ed8', marginTop: 16 }}>{msg}</p>
        ) : (
          <>
            <div style={{ marginTop: 18, fontWeight: 'bold' }}>新用户：用邮箱注册</div>
            <label style={S.label}>邮箱</label>
            <input type="email" value={email} onChange={e => setEmail(e.target.value)} placeholder="you@example.com" style={S.input} autoComplete="email" />
            <label style={S.label}>设置密码</label>
            <input type="password" value={pw} onChange={e => setPw(e.target.value)} placeholder="至少 6 位" style={S.input} autoComplete="new-password" />
            <label style={S.label}>再输一次密码</label>
            <input type="password" value={pw2} onChange={e => setPw2(e.target.value)} style={S.input} autoComplete="new-password" />
            {err && <div style={S.err}>{err}</div>}
            <button onClick={onRegister} disabled={busy} style={busy ? S.btnOff : S.btn}>{busy ? '正在处理…' : '注册并兑换'}</button>
            <p style={{ ...S.note, marginTop: 16 }}>已有账号？<button onClick={toLogin} style={S.link}>先登录</button>，登录后会自动打开 AI 实验室兑换。</p>
          </>
        )}
      </div>
    </div>
  );
}

const S = {
  page: { minHeight: '100vh', background: '#f9fafb', color: '#111827', textAlign: 'left', fontFamily: 'system-ui, sans-serif', padding: '48px 16px' },
  box: { maxWidth: 460, margin: '0 auto', background: '#fff', border: '1px solid #e5e7eb', borderRadius: 16, padding: 28 },
  link: { background: 'none', border: 'none', color: '#4f46e5', fontWeight: 'bold', cursor: 'pointer', fontSize: 14, padding: 0 },
  note: { fontSize: 14, lineHeight: 1.8, color: '#4b5563', margin: '4px 0 10px' },
  label: { display: 'block', fontSize: 14, color: '#374151', margin: '12px 0 6px' },
  input: { width: '100%', boxSizing: 'border-box', padding: '10px 12px', fontSize: 16, border: '1px solid #d1d5db', borderRadius: 8 },
  err: { color: '#b91c1c', fontSize: 14, margin: '10px 0' },
  btn: { marginTop: 16, width: '100%', padding: '12px', background: '#4f46e5', color: '#fff', border: 'none', borderRadius: 8, fontWeight: 'bold', cursor: 'pointer', fontSize: 15 },
  btnOff: { marginTop: 16, width: '100%', padding: '12px', background: '#e5e7eb', color: '#9ca3af', border: 'none', borderRadius: 8, fontWeight: 'bold', cursor: 'not-allowed', fontSize: 15 },
};
