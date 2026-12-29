import React, { useState, useEffect, Suspense, lazy } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { supabase, IS_RECOVERY_LINK, IS_AUTH_LINK_ERROR } from './supabaseClient'

import Home from './Home'
import Auth from './Auth'
import Dashboard from './Dashboard'
import Gallery from './Gallery'
import ResetPassword from './ResetPassword'
import EmailConfirm from './EmailConfirm'
import { PricingPage, TermsPage, RefundPage, PrivacyPage, ContestRulesPage, ContactPage } from './LegalPages'

// 🚨 导入后台专用的组件
// 注意：如果你将这两个文件放在了 components 或 pages 文件夹下，请对应修改这里的路径（例如 './components/AdminGuard'）
import AdminGuard from './components/AdminGuard' 
import AdminDashboard from './AdminDashboard'
import { getLabStatus, cleanupLabData } from './lab/labApi'

// 🧪 AI 实验室（按需加载：教材渲染与公式排版只在进入实验室时下载）
const LabHome = lazy(() => import('./lab/LabHome'))
const LabCourse = lazy(() => import('./lab/LabCourse'))
const LabBulk = lazy(() => import('./lab/LabBulk'))
const LabRedeem = lazy(() => import('./lab/LabRedeem'))
const LabRun = lazy(() => import('./lab/LabRun'))
const Animation = lazy(() => import('./Animation'))            // 🎬 绘本动画（用户端）
const AnimationAdmin = lazy(() => import('./AnimationAdmin'))  // 🎬 绘本动画订单（管理端）
const LabFallback = <div style={{ padding: 60, textAlign: 'center', color: '#6b7280' }}>正在加载…</div>

// 《新儿童文学研究》是 public/journal/ 下的静态页面，由服务器直接返回。
// 只有漏了末尾斜杠的地址（如 /journal、/journal/v1）才会落到这里：补上斜杠后整页跳转到静态页面。
function JournalRedirect() {
  const { pathname, search, hash } = useLocation()
  useEffect(() => {
    const target = pathname.endsWith('/') ? '/journal/' : `${pathname}/${search}${hash}`
    window.location.replace(target)
  }, [pathname, search, hash])
  return null
}

// 🚨 参赛者路由守卫：确保未登录用户无法进入 Dashboard
function ProtectedRoute({ session, children }) {
  const location = useLocation();
  if (!session) {
    return <Navigate to={`/login${location.search}`} replace />;
  }
  return children;
}

// 🚨 参赛者登录页逻辑包装
function LoginWrapper({ session }) {
  const location = useLocation();
  // 注册刚完成时（nal_registered 标记存在），即便注册瞬间产生了临时会话，也不自动跳转到工作区，
  // 让 Auth 停在"注册成功"页；用户点"前往登录"清除标记后，正常登录才会进工作区。
  let justRegistered = false;
  try { justRegistered = !!sessionStorage.getItem('nal_registered'); } catch {}
  if (session && !justRegistered) {
    // 用消费码注册的新用户：邮箱激活回来后先去 AI 实验室，自动兑换暂存的消费码
    let pendingLab = false;
    try { pendingLab = !!localStorage.getItem('nal_lab_pending_code'); } catch {}
    return <Navigate to={pendingLab ? '/lab' : `/dashboard${location.search}`} replace />;
  }
  return <Auth />;
}

// 🔑 重置密码链接兜底：若 Supabase 因白名单不符把链接退回到首页等其他地址，
//    这里仍把用户送到"设置新密码"页，而不是带着临时会话直接进工作台。
function RecoveryRedirect() {
  const location = useLocation();
  if (IS_RECOVERY_LINK && location.pathname !== '/reset-password') {
    return <Navigate to="/reset-password" replace />;
  }
  // 邮件链接已失效（如注册确认链接过期）被带回首页等处 → 转到确认页，说明原因并可重新发送
  if (IS_AUTH_LINK_ERROR && !IS_RECOVERY_LINK && !['/reset-password', '/auth/confirm'].includes(location.pathname)) {
    return <Navigate to="/auth/confirm" replace />;
  }
  return null;
}

function App() {
  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const initializeAuth = async () => {
      const { data: { session: currentSession } } = await supabase.auth.getSession()
      setSession(currentSession)
      setLoading(false)
    }

    initializeAuth()

    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, newSession) => {
      setSession(newSession)
      setLoading(false)
    })

    return () => subscription.unsubscribe()
  }, [])

  // 🧪 清理本浏览器里已到期的 AI 实验室训练数据（当前账号以服务端的最新课程状态为准）
  useEffect(() => {
    if (loading) return
    if (!session) { cleanupLabData(null, null); return }
    getLabStatus().then(s => { if (s.logged_in) cleanupLabData(s.uid, s.active ? s.expires : null) }).catch(() => {})
  }, [loading, session?.user?.id])

  if (loading) return null

  return (
    <BrowserRouter>
      <RecoveryRedirect />
      <Routes>
        {/* 1. 公共主页 */}
        <Route path="/" element={<Home />} />
        
        {/* 2. 公共展厅（传递 session 用于判断前台导航栏的登录状态） */}
        <Route path="/gallery" element={<Gallery session={session} />} />
        
        {/* 3. 前台认证页 (参赛者专属) */}
        <Route 
          path="/login" 
          element={<LoginWrapper session={session} />} 
        />
        
        {/* 4. 受保护的选手工作台 */}
        <Route 
          path="/dashboard" 
          element={
            <ProtectedRoute session={session}>
              <Dashboard session={session} />
            </ProtectedRoute>
          } 
        />

        {/* 🚨 5. NAL 中央管理台 (完全独立的管理员路由与守卫) */}
        {/* 这里不需要传入普通的 session，AdminGuard 内部会自行接管高权限身份的校验 */}
        <Route 
          path="/admin" 
          element={
            <AdminGuard>
              <AdminDashboard />
            </AdminGuard>
          } 
        />
        
        {/* 🎬 绘本转动画服务 */}
        <Route path="/animation" element={<ProtectedRoute session={session}><Suspense fallback={null}><Animation /></Suspense></ProtectedRoute>} />
        <Route path="/admin/animation" element={<AdminGuard><Suspense fallback={null}><AnimationAdmin /></Suspense></AdminGuard>} />

        {/* 🔑 设置新密码（忘记密码邮件的回跳页，公开访问） */}
        <Route path="/reset-password" element={<ResetPassword />} />

        {/* 📧 注册邮箱确认 / 重新发送确认邮件（公开访问） */}
        <Route path="/auth/confirm" element={<EmailConfirm />} />

        {/* 📜 合规页面（公开访问，支付宝 / 微信支付 / Stripe 审核需要） */}
        <Route path="/pricing" element={<PricingPage />} />
        <Route path="/terms" element={<TermsPage />} />
        <Route path="/refund" element={<RefundPage />} />
        <Route path="/privacy" element={<PrivacyPage />} />
        <Route path="/contest-rules" element={<ContestRulesPage />} />
        <Route path="/contact" element={<ContactPage />} />

        {/* 🧪 AI 实验室：介绍与购买（公开）；教材与实验室（登录且课程有效期内） */}
        <Route path="/lab" element={<Suspense fallback={LabFallback}><LabHome session={session} /></Suspense>} />
        <Route path="/lab/course/:name" element={<ProtectedRoute session={session}><Suspense fallback={LabFallback}><LabCourse /></Suspense></ProtectedRoute>} />
        <Route path="/lab/bulk" element={<ProtectedRoute session={session}><Suspense fallback={LabFallback}><LabBulk /></Suspense></ProtectedRoute>} />
        <Route path="/lab/redeem" element={<Suspense fallback={LabFallback}><LabRedeem session={session} /></Suspense>} />
        <Route path="/lab/run/:name" element={<ProtectedRoute session={session}><Suspense fallback={LabFallback}><LabRun /></Suspense></ProtectedRoute>} />

        {/* 兜底：访问不存在的路径一律退回首页 */}
        <Route path="/journal/*" element={<JournalRedirect />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  )
}

export default App
