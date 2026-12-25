import React, { useState, useEffect, useRef } from 'react';
import { supabase } from '../supabaseClient'; 
import { ADMIN_ACTIVITY_KEY, keepAlive } from '../media';

// 空闲自动退出：管理员 3 分钟没有操作（鼠标、键盘、滚动、触屏）就自动退出登录。
// · 最后 30 秒在页面顶部倒计时提醒，点"继续使用"或任意操作即可续期
// · 多个后台标签页共用同一个"最后操作时间"（localStorage），在任一标签页操作都算
// · 上传视频、同步国内副本等长时间任务进行中会自动续期（media.js keepAlive），不会中途退出
// · 关掉浏览器后再打开，若距上次操作已超过 3 分钟，直接要求重新登录
const IDLE_LIMIT_MS = 3 * 60 * 1000;
const WARN_BEFORE_MS = 30 * 1000;
const lastActivity = () => { try { return Number(localStorage.getItem(ADMIN_ACTIVITY_KEY)) || 0; } catch { return 0; } };

export default function AdminGuard({ children }) {
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  
  // 🌟 登录表单状态：改用 username 而不是 email
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const [idleLeft, setIdleLeft] = useState(null);     // 剩余秒数（进入提醒阶段后才有值）
  const [idleNotice, setIdleNotice] = useState('');
  const signingOut = useRef(false);

  useEffect(() => {
    // 检查当前是否有登录会话；距上次操作已超时则直接退出
    supabase.auth.getSession().then(async ({ data: { session } }) => {
      const last = lastActivity();
      if (session && session.user?.app_metadata?.role === 'admin' && last && Date.now() - last > IDLE_LIMIT_MS) {
        await supabase.auth.signOut();
        setIdleNotice('距上次操作已超过 3 分钟，请重新登录。');
        session = null;
      }
      setSession(session);
      setLoading(false);
    });

    // 监听登录状态变化
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, session) => {
      setSession(session);
    });

    return () => subscription.unsubscribe();
  }, []);

  const isAdminSession = session?.user?.app_metadata?.role === 'admin';

  // 空闲计时：只在管理员已登录时运行
  useEffect(() => {
    if (!isAdminSession) { setIdleLeft(null); return; }
    signingOut.current = false;
    keepAlive();
    let lastMark = 0;
    const onActivity = () => {
      const now = Date.now();
      if (now - lastMark > 1000) { lastMark = now; keepAlive(); }   // 每秒最多写一次
    };
    const evs = ['mousemove', 'mousedown', 'keydown', 'wheel', 'scroll', 'touchstart'];
    evs.forEach(ev => window.addEventListener(ev, onActivity, { passive: true, capture: true }));
    const timer = setInterval(async () => {
      const idle = Date.now() - lastActivity();
      if (idle >= IDLE_LIMIT_MS) {
        if (signingOut.current) return;
        signingOut.current = true;
        clearInterval(timer);
        await supabase.auth.signOut();
        setIdleNotice('因 3 分钟没有操作，已自动退出登录。');
        setIdleLeft(null);
      } else if (idle >= IDLE_LIMIT_MS - WARN_BEFORE_MS) {
        setIdleLeft(Math.ceil((IDLE_LIMIT_MS - idle) / 1000));
      } else {
        setIdleLeft(null);
      }
    }, 1000);
    return () => { clearInterval(timer); evs.forEach(ev => window.removeEventListener(ev, onActivity, { capture: true })); };
  }, [isAdminSession]);

  const handleLogin = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    
    // 🌟 核心暗箱操作：如果输入的是 admin，自动在底层映射为真实邮箱以获取数据库 RLS 权限
    let loginEmail = username.trim();
    if (loginEmail.toLowerCase() === 'admin') {
      loginEmail = 'admin@nal-ai.org';
    }

    const { error } = await supabase.auth.signInWithPassword({
      email: loginEmail,
      password: password,
    });
    
    if (error) {
      setErrorMsg("登录失败：识别码或密钥不正确");
    } else {
      keepAlive();
      setIdleNotice('');
    }
  };

  if (loading) return <div style={{ padding: '50px', textAlign: 'center', backgroundColor: '#0a0a0a', color: '#fff', height: '100vh', fontFamily: 'monospace' }}>核验安保身份中...</div>;

  // 🔒 仅 app_metadata.role === 'admin' 才算管理员（用户不可伪造）
  const isAdmin = session?.user?.app_metadata?.role === 'admin';

  // 已登录但不是管理员：拒绝进入后台（否则任何登录用户都能看到管理台 UI）
  if (session && !isAdmin) {
    return (
      <div style={{ display: 'flex', height: '100vh', backgroundColor: '#0a0a0a', fontFamily: 'monospace', color: '#fff' }}>
        <div style={{ margin: 'auto', textAlign: 'center', maxWidth: '420px', padding: '40px' }}>
          <div style={{ fontSize: '56px', marginBottom: '20px' }}>🚫</div>
          <h2 style={{ color: '#bf616a', marginBottom: '12px' }}>无管理员权限</h2>
          <p style={{ color: '#9ca3af', fontSize: '14px', lineHeight: '1.8', marginBottom: '28px' }}>
            当前账号不具备 NAL 中央控制台的访问权限。如需管理操作，请使用管理员账号登录。
          </p>
          <button
            onClick={async () => { await supabase.auth.signOut(); setSession(null); }}
            style={{ padding: '12px 28px', background: '#d08770', color: '#fff', border: 'none', borderRadius: '6px', fontWeight: 'bold', cursor: 'pointer' }}
          >
            退出并切换账号
          </button>
        </div>
      </div>
    );
  }

  // 如果没有 session，说明没登录，展示控制台专属暗黑登录框
  if (!session) {
    return (
      <div style={{ display: 'flex', height: '100vh', backgroundColor: '#0a0a0a', fontFamily: 'monospace' }}>
        <div style={{ width: '100%', maxWidth: '380px', margin: 'auto', padding: '40px', backgroundColor: '#111', border: '1px solid #333', borderRadius: '12px', boxShadow: '0 20px 40px rgba(0,0,0,0.8)' }}>
          <div style={{ textAlign: 'center', marginBottom: '30px' }}>
            <h2 style={{ color: '#fff', fontSize: '24px', margin: '0 0 10px 0', letterSpacing: '1px' }}>🏛️ NAL 中央控制台</h2>
            <p style={{ color: '#666', fontSize: '12px', margin: 0 }}>身份验证与加密接入</p>
          </div>
          
          {idleNotice && !errorMsg && <div style={{ padding: '10px', backgroundColor: 'rgba(235, 203, 139, 0.1)', color: '#ebcb8b', border: '1px solid #ebcb8b', borderRadius: '6px', fontSize: '13px', marginBottom: '20px', textAlign: 'center' }}>⏱️ {idleNotice}</div>}
          {errorMsg && <div style={{ padding: '10px', backgroundColor: 'rgba(191, 97, 106, 0.1)', color: '#bf616a', border: '1px solid #bf616a', borderRadius: '6px', fontSize: '13px', marginBottom: '20px', textAlign: 'center' }}>{errorMsg}</div>}
          
          <form onSubmit={handleLogin} style={{ display: 'flex', flexDirection: 'column', gap: '20px' }}>
            <div>
              <label style={{ display: 'block', color: '#888', fontSize: '12px', marginBottom: '8px' }}>管理账号 (Username)</label>
              <input 
                type="text" // 👈 已经去掉了 type="email" 限制，支持纯英文字母
                placeholder="请输入管理员账号" 
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                style={{ width: '100%', padding: '12px', background: '#000', color: '#a3be8c', border: '1px solid #333', borderRadius: '6px', outline: 'none', boxSizing: 'border-box', fontFamily: 'monospace' }}
                required
              />
            </div>
            
            <div>
              <label style={{ display: 'block', color: '#888', fontSize: '12px', marginBottom: '8px' }}>访问密钥 (Password)</label>
              <input 
                type="password" 
                placeholder="••••••••" 
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                style={{ width: '100%', padding: '12px', background: '#000', color: '#a3be8c', border: '1px solid #333', borderRadius: '6px', outline: 'none', boxSizing: 'border-box', fontFamily: 'monospace', letterSpacing: '2px' }}
                required
              />
            </div>
            
            <button type="submit" style={{ width: '100%', padding: '14px', background: '#d08770', color: '#fff', fontWeight: 'bold', border: 'none', borderRadius: '6px', cursor: 'pointer', marginTop: '10px', fontSize: '15px' }}>
              ⚡ 接入系统
            </button>
          </form>
          
          <div style={{ textAlign: 'center', marginTop: '25px', color: '#444', fontSize: '11px' }}>
            Powered by NAL Collective Engine
          </div>
        </div>
      </div>
    );
  }

  // 验证通过，渲染真正的后台界面 (AdminDashboard)；最后 30 秒在顶部倒计时提醒
  return (
    <>
      {idleLeft !== null && (
        <div style={{ position: 'fixed', top: 0, left: 0, right: 0, zIndex: 10000, background: '#ebcb8b', color: '#111', padding: '10px 16px', textAlign: 'center', fontFamily: 'monospace', fontSize: '14px', boxShadow: '0 4px 12px rgba(0,0,0,.5)' }}>
          ⏱️ 已经一段时间没有操作，<strong>{idleLeft}</strong> 秒后将自动退出登录。
          <button onClick={() => { keepAlive(); setIdleLeft(null); }} style={{ marginLeft: '12px', padding: '4px 14px', background: '#111', color: '#ebcb8b', border: 'none', borderRadius: '4px', cursor: 'pointer', fontWeight: 'bold' }}>继续使用</button>
        </div>
      )}
      {children}
    </>
  );
}
