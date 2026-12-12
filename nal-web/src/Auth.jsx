// Auth.jsx 修改版 (SVG 图标版 + 物理分流防线)
import React, { useState, useEffect } from 'react';
import { supabase } from './supabaseClient';
import { useSearchParams, useNavigate } from 'react-router-dom';
import logo from './assets/nal_logo.png';
import { resendConfirmation, RESEND_COOLDOWN } from './authEmail';

// --- 提取通用的 SVG 图标组件，保持代码整洁 ---
const EyeOpenIcon = () => (
  <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#6b7280" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path>
    <circle cx="12" cy="12" r="3"></circle>
  </svg>
);

const EyeClosedIcon = () => (
  <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#6b7280" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"></path>
    <line x1="1" y1="1" x2="23" y2="23"></line>
  </svg>
);

export default function Auth() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const intent = searchParams.get('intent'); 

  // --- 状态管理 ---
  const [authMode, setAuthMode] = useState(searchParams.get('mode') === 'reset' ? 'reset' : 'login'); // 'login', 'signup', 'reset'
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [successMsg, setSuccessMsg] = useState('');

  // 📧 确认邮件重新发送：登录时提示"邮箱未确认"、或注册成功页上使用
  const [needConfirm, setNeedConfirm] = useState(false);
  const [resendBusy, setResendBusy] = useState(false);
  const [resendCooldown, setResendCooldown] = useState(0);
  useEffect(() => {
    if (resendCooldown <= 0) return;
    const t = setTimeout(() => setResendCooldown(c => c - 1), 1000);
    return () => clearTimeout(t);
  }, [resendCooldown]);
  const readRegEmail = () => { try { return sessionStorage.getItem('nal_registered_email') || ''; } catch { return ''; } };
  const handleResend = async (addr) => {
    setResendBusy(true); setErrorMsg(''); setSuccessMsg('');
    const r = await resendConfirmation(addr);
    setResendBusy(false);
    if (r.ok) { setSuccessMsg('📧 ' + r.message); setResendCooldown(RESEND_COOLDOWN); }
    else setErrorMsg(r.message);
  };
  
  // 控制密码显示的 state
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);

  // 注册完成后的"成功页"状态（显示成功提示 + 前往登录按钮，不自动进工作区）
  // 用 sessionStorage 持久化，抵御注册瞬间的会话抖动导致组件卸载/重挂。
  const readReg = () => { try { return sessionStorage.getItem('nal_registered') || ''; } catch { return ''; } };
  const [registered, setRegistered] = useState(() => !!readReg());
  const [registeredMsg, setRegisteredMsg] = useState(() => (readReg() && readReg() !== 'pending') ? readReg() : '');

  // --- 核心逻辑 ---
  const handleAuth = async (e) => {
    e.preventDefault();
    setLoading(true);
    setErrorMsg('');
    setSuccessMsg('');
    setNeedConfirm(false);

    // 注册时的双重密码校验
    if (authMode === 'signup' && password !== confirmPassword) {
      setErrorMsg('两次输入的密码不一致，请重新检查');
      setLoading(false);
      return;
    }

    try {
      if (authMode === 'login') {
        // 🌟 核心分流大闸：登录认证链路
        const { data, error } = await supabase.auth.signInWithPassword({ email, password });
        if (error) throw error;
        
        if (data?.user) {
          // 🔒 role 权威来源 = app_metadata（用户不可改）
          const currentRole = data.user.app_metadata?.role;

          // 🚨 物理分流防线：严禁角色错位
          if (currentRole === 'admin') {
            alert('🏛️ 识别到最高管理特权凭证，正在接入中央控制台...');
            navigate('/admin'); // 将管理员遣送至后台
          } else {
            let pendingLab = false;   // 用消费码注册 / 兑换的用户：登录后先去 AI 实验室自动兑换
            try { pendingLab = !!localStorage.getItem('nal_lab_pending_code'); } catch {}
            navigate(pendingLab ? '/lab' : '/dashboard'); // 普通创作者放行至工作台
          }
        }
      } else if (authMode === 'signup') {
        // 🔒 注册不写任何权益字段：role / flash_left / pro_credits 全归 app_metadata，
        //    仅 service_role 可写。新用户默认 free；免费额度由后端读取时缺省为 3 次；
        //    付费后由支付 webhook 授予 contestant/pro。修掉“?intent=pro 注册即免费拿 Pro”。
        // 提前占位：抑制注册瞬间若产生会话时 App 的自动跳转（见 App.jsx LoginWrapper）
        try { sessionStorage.setItem('nal_registered', 'pending'); } catch {}

        const { data, error } = await supabase.auth.signUp({
          email, password,
          options: { emailRedirectTo: `${window.location.origin}/login` },
        });
        if (error) {
          try { sessionStorage.removeItem('nal_registered'); } catch {}
          throw error;
        }

        // 🚨 正确流程：注册完成后【不自动进工作区】，显示"注册成功"页，由用户点"前往登录"去登录。
        //    若 Supabase 关闭了邮箱确认，signUp 会直接返回会话 → 立刻登出，避免自动入场；
        //    若开启了邮箱确认，signUp 不返回会话，提示去邮箱激活后登录。
        let regMsg;
        if (data?.session) {
          await supabase.auth.signOut();
          regMsg = '您的账号已创建成功，请点击下方按钮前往登录。';
        } else {
          regMsg = '您的账号已创建成功！请先前往邮箱点击激活链接，再返回登录。';
        }
        try { sessionStorage.setItem('nal_registered', regMsg); sessionStorage.setItem('nal_registered_email', email.trim()); } catch {}
        setRegisteredMsg(regMsg);
        setPassword('');
        setConfirmPassword('');
        setRegistered(true);   // 切到"注册成功"页
      } else if (authMode === 'reset') {
        const { error } = await supabase.auth.resetPasswordForEmail(email, {
          // 邮件链接回到"设置新密码"页（该地址须在 Supabase → Authentication → URL Configuration → Redirect URLs 白名单内）
          redirectTo: `${window.location.origin}/reset-password`,
        });
        if (error) throw error;
        setSuccessMsg('📧 重置邮件已发送！请检查您的收件箱。');
      }
    } catch (error) {
      if (error.message.includes("Invalid login credentials")) {
        setErrorMsg('未注册用户或密码错误，请先注册');
      } else if (/email not confirmed/i.test(error.message || '')) {
        // 注册后未点确认链接，或确认链接已过期
        setErrorMsg('您的邮箱尚未确认。请点击注册确认邮件里的链接；链接过期或没收到的话，可以重新发送。');
        setNeedConfirm(true);
      } else {
        setErrorMsg(error.message || '操作失败，请重试');
      }
    } finally {
      setLoading(false);
    }
  };

  // 前往登录：从"注册成功"页切回登录表单
  const goToLogin = () => {
    try { sessionStorage.removeItem('nal_registered'); sessionStorage.removeItem('nal_registered_email'); } catch {}
    setRegistered(false);
    setRegisteredMsg('');
    setErrorMsg('');
    setSuccessMsg('');
    setAuthMode('login');
    setPassword('');
    setConfirmPassword('');
  };

  // 🎉 注册成功页：只显示成功提示 + "前往登录" 按钮（不自动进工作区）
  if (registered) {
    return (
      <div style={styles.container}>
        <nav style={styles.navbar}>
          <div style={styles.navLogoContainer} onClick={() => navigate('/')}>
            <img src={logo} alt="NAL Logo" style={styles.navLogoImg} />
            <div style={styles.logo}>NAL Collective</div>
          </div>
          <button onClick={() => navigate('/')} style={styles.navBackBtn}>← 返回首页</button>
        </nav>

        <div style={styles.authCard}>
          <div style={{ textAlign: 'center' }}>
            <div style={{ fontSize: '56px', marginBottom: '16px' }}>🎉</div>
            <h2 style={styles.title}>注册成功</h2>
            <p style={{ ...styles.subtitle, lineHeight: '1.8', marginTop: '12px' }}>{registeredMsg}</p>
            <button onClick={goToLogin} style={{ ...styles.submitBtn, width: '100%', marginTop: '28px' }}>
              前往登录
            </button>
            {readRegEmail() && /邮箱/.test(registeredMsg) && (
              <div style={{ marginTop: '18px', fontSize: '13px', color: '#6b7280' }}>
                没收到邮件，或链接已过期？
                <button onClick={() => handleResend(readRegEmail())} disabled={resendBusy || resendCooldown > 0} style={styles.inlineLink}>
                  {resendBusy ? '发送中…' : resendCooldown > 0 ? `${resendCooldown} 秒后可重发` : '重新发送确认邮件'}
                </button>
                {successMsg && <div style={{ ...styles.successBox, marginTop: '12px', textAlign: 'left' }}>{successMsg}</div>}
                {errorMsg && <div style={{ ...styles.errorBox, marginTop: '12px', textAlign: 'left' }}>{errorMsg}</div>}
              </div>
            )}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div style={styles.container}>
      <nav style={styles.navbar}>
        <div style={styles.navLogoContainer} onClick={() => navigate('/')}>
          <img src={logo} alt="NAL Logo" style={styles.navLogoImg} />
          <div style={styles.logo}>NAL Collective</div>
        </div>
        <button onClick={() => navigate('/')} style={styles.navBackBtn}>← 返回首页</button>
      </nav>

      <div style={styles.authCard}>
        <div style={styles.header}>
          <h2 style={styles.title}>
            {authMode === 'login' ? '欢迎回来' : (authMode === 'signup' ? '创建创作者账号' : '重置密码')}
          </h2>
          <p style={styles.subtitle}>
            {intent === 'pro' && <span style={{color:'#8b5cf6', fontWeight:'bold'}}>✨ 即将为您解锁专业会员特权</span>}
            {intent === 'contestant' && <span style={{color:'#4f46e5', fontWeight:'bold'}}>🏆 即将为您开启赛事报名通道</span>}
          </p>
        </div>

        <form onSubmit={handleAuth} style={styles.form}>
          <div style={styles.inputGroup}>
            <label style={styles.label}>邮箱地址</label>
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} style={styles.input} placeholder="you@example.com" required />
          </div>

          {authMode !== 'reset' && (
            <>
              <div style={styles.inputGroup}>
                <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                  <label style={styles.label}>输入密码</label>
                  {authMode === 'login' && <button type="button" onClick={() => setAuthMode('reset')} style={styles.inlineLink}>忘记密码？</button>}
                </div>
                
                <div style={{ position: 'relative', width: '100%' }}>
                  <input 
                    type={showPassword ? "text" : "password"} 
                    value={password} 
                    onChange={(e) => setPassword(e.target.value)} 
                    style={{ ...styles.input, width: '100%', boxSizing: 'border-box', paddingRight: '40px' }} 
                    placeholder="至少 6 位字符" 
                    required 
                  />
                  <button 
                    type="button" 
                    onClick={() => setShowPassword(!showPassword)}
                    style={styles.eyeBtn}
                    title={showPassword ? "隐藏密码" : "显示密码"}
                  >
                    {showPassword ? <EyeClosedIcon /> : <EyeOpenIcon />}
                  </button>
                </div>
              </div>

              {authMode === 'signup' && (
                <div style={styles.inputGroup}>
                  <label style={styles.label}>确认密码</label>
                  <div style={{ position: 'relative', width: '100%' }}>
                    <input 
                      type={showConfirmPassword ? "text" : "password"} 
                      value={confirmPassword} 
                      onChange={(e) => setConfirmPassword(e.target.value)} 
                      style={{ ...styles.input, width: '100%', boxSizing: 'border-box', paddingRight: '40px' }} 
                      placeholder="请再次输入密码" 
                      required 
                    />
                    <button 
                      type="button" 
                      onClick={() => setShowConfirmPassword(!showConfirmPassword)}
                      style={styles.eyeBtn}
                      title={showConfirmPassword ? "隐藏密码" : "显示密码"}
                    >
                      {showConfirmPassword ? <EyeClosedIcon /> : <EyeOpenIcon />}
                    </button>
                  </div>
                </div>
              )}
            </>
          )}

          {errorMsg && <div style={styles.errorBox}>{errorMsg}</div>}
          {needConfirm && authMode === 'login' && (
            <button type="button" onClick={() => handleResend(email)} disabled={resendBusy || resendCooldown > 0}
              style={{ ...styles.submitBtn, backgroundColor: '#4f46e5', opacity: (resendBusy || resendCooldown > 0) ? 0.6 : 1 }}>
              {resendBusy ? '发送中…' : resendCooldown > 0 ? `${resendCooldown} 秒后可再次发送` : '📧 重新发送确认邮件'}
            </button>
          )}
          {successMsg && <div style={styles.successBox}>{successMsg}</div>}

          <button type="submit" disabled={loading} style={styles.submitBtn}>
            {loading ? '处理中...' : (authMode === 'login' ? '立即登录' : (authMode === 'signup' ? '免费注册' : '发送邮件'))}
          </button>
        </form>

        <div style={styles.footer}>
          <button 
            onClick={() => { 
              setAuthMode(authMode === 'login' ? 'signup' : 'login'); 
              setErrorMsg(''); 
              setPassword('');
              setConfirmPassword('');
              setShowPassword(false);
              setShowConfirmPassword(false);
            }} 
            style={styles.switchBtn}
          >
            {authMode === 'login' ? '还没有账号？免费注册' : '已有账号？直接登录'}
          </button>
        </div>
      </div>
    </div>
  );
}

const styles = {
  container: { display: 'flex', flexDirection: 'column', height: '100vh', backgroundColor: '#f9fafb', fontFamily: 'system-ui' },
  navbar: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '20px 50px', position: 'absolute', top: 0, left: 0, right: 0 },
  navLogoContainer: { display: 'flex', alignItems: 'center', gap: '12px', cursor: 'pointer' },
  navLogoImg: { height: '38px', width: 'auto', objectFit: 'contain' },
  logo: { fontSize: '22px', fontWeight: 'bold', color: '#4f46e5', cursor: 'pointer' },
  navBackBtn: { background: '#f3f4f6', border: 'none', color: '#4b5563', padding: '8px 16px', borderRadius: '8px', cursor: 'pointer', fontWeight: '600' },
  authCard: { margin: 'auto', width: '100%', maxWidth: '420px', backgroundColor: 'white', borderRadius: '24px', padding: '40px', boxShadow: '0 10px 25px rgba(0,0,0,0.05)', border: '1px solid #f3f4f6' },
  header: { textAlign: 'center', marginBottom: '30px' },
  title: { fontSize: '28px', fontWeight: 'bold', color: '#111827', margin: '0' },
  subtitle: { fontSize: '14px', color: '#6b7280', marginTop: '10px' },
  form: { display: 'flex', flexDirection: 'column', gap: '20px' },
  inputGroup: { display: 'flex', flexDirection: 'column', gap: '8px' },
  label: { fontSize: '14px', fontWeight: '600', color: '#374151' },
  input: { padding: '12px 16px', borderRadius: '12px', border: '1px solid #d1d5db', fontSize: '15px', outline: 'none', color: '#1f2937' },
  inlineLink: { background: 'none', border: 'none', color: '#4f46e5', fontSize: '12px', cursor: 'pointer' },
  submitBtn: { padding: '14px', backgroundColor: '#111827', color: 'white', border: 'none', borderRadius: '12px', fontSize: '16px', fontWeight: 'bold', cursor: 'pointer' },
  errorBox: { padding: '12px', backgroundColor: '#fef2f2', color: '#b91c1c', borderRadius: '8px', fontSize: '13px' },
  successBox: { padding: '12px', backgroundColor: '#ecfdf5', color: '#047857', borderRadius: '8px', fontSize: '13px' },
  footer: { marginTop: '25px', textAlign: 'center' },
  switchBtn: { background: 'none', border: 'none', color: '#4f46e5', fontWeight: 'bold', cursor: 'pointer', fontSize: '14px' },
  eyeBtn: { position: 'absolute', right: '12px', top: '50%', transform: 'translateY(-50%)', background: 'none', border: 'none', cursor: 'pointer', padding: '4px', display: 'flex', alignItems: 'center', justifyContent: 'center', outline: 'none' }
};
