import React, { useState, useEffect } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { LegalFooterLinks } from './LegalPages';
import logo from './assets/nal_logo.png'; 
import { supabase } from './supabaseClient'; 
import ContestNews from './components/ContestNews';   // 大赛动态（2026-11-29 由工作台移至首页）

// 右边栏：放在页面主栏（#root，宽 1126px、居中，见 index.css）右侧的空白处，固定在顶栏下方。
// 右侧空白不足 RAIL_MIN 时不设右边栏，大赛动态排到首屏下方。
const ROOT_W = 1126;
const RAIL_GAP = 20;
const RAIL_MIN = 300;
const RAIL_MAX = 400;

function useViewportWidth() {
  const [w, setW] = useState(() => (typeof window !== 'undefined' ? window.innerWidth : ROOT_W));
  useEffect(() => {
    const on = () => setW(window.innerWidth);
    window.addEventListener('resize', on);
    return () => window.removeEventListener('resize', on);
  }, []);
  return w;
}

export default function Home() {
  const navigate = useNavigate();
  const vw = useViewportWidth();
  const railSpace = (vw - ROOT_W) / 2 - RAIL_GAP * 2;     // 主栏右侧可用宽度
  const hasRail = railSpace >= RAIL_MIN;
  const railStyle = hasRail ? {
    ...styles.rail,
    left: `calc(50% + ${ROOT_W / 2 + RAIL_GAP}px)`,
    width: `${Math.min(RAIL_MAX, railSpace)}px`,
  } : null;
  
  // 核心控制状态矩阵
  const [isContestActive, setIsContestActive] = useState(true);
  const [currentContestId, setCurrentContestId] = useState('');
  const [contests, setContests] = useState([]); // 🌟 存储全量赛事列表
  

  useEffect(() => {
    const fetchSiteSettings = async () => {
      try {
        // 阶梯 1：优先拉取全局总控表，获取当前的激活状态以及指向主赛场的指针
        const { data: settings, error: sErr } = await supabase
          .from('site_settings')
          .select('is_contest_active, current_contest_id')
          .eq('id', 1)
          .maybeSingle();
          
        if (!sErr && settings) {
          setIsContestActive(settings.is_contest_active);
          setCurrentContestId(settings.current_contest_id || '');
        }

        // 阶梯 2：无条件抓取系统中已经创生的所有赛事资产，按时间倒序排列
        const { data: contestList, error: cErr } = await supabase
          .from('contests')
          .select('*')
          .order('created_at', { ascending: false });

        if (!cErr && contestList) {
          setContests(contestList);
        }
      } catch (err) {
        console.error("⚠️ 首页多赛季生命周期联合检索失败:", err);
      }
    };
    
    fetchSiteSettings();
  }, []);

  // 🚨 统一的「报名通道是否开放」判定（与工作区同口径）：
  //    大闸开 + 有当前赛事 + （未设截稿 或 未过截稿）。任一不满足即封闭。
  const currentContest = contests.find(c => c.id === currentContestId);
  const pastDeadline = currentContest?.submission_deadline
    ? new Date() > new Date(currentContest.submission_deadline)
    : false;
  const registrationOpen = isContestActive && !!currentContestId && !pastDeadline;

  return (
    <div style={styles.container}>
      {/* 🧱 积木 1：顶部导航栏 */}
      <nav style={styles.navbar}>
        <div style={styles.navLogoContainer} onClick={() => window.location.reload()}>
          <img src={logo} alt="NAL Logo" style={styles.navLogoImg} />
          <div style={styles.logo}>NAL Collective</div>
        </div>
        <div style={styles.navLinks}>
          
          <span
            onClick={() => navigate('/lab')}
            style={{...styles.navLink, color: '#b45309', fontWeight: 'bold', cursor: 'pointer'}}
          >
            AI 实验室
          </span>
          <span 
            onClick={() => navigate('/gallery', { state: { from: 'home' } })} 
            style={{...styles.navLink, color: '#4f46e5', fontWeight: 'bold', cursor: 'pointer'}}
          >
            作品展厅
          </span>
          <button onClick={() => navigate('/login')} style={styles.loginBtn}>
            登录 / 注册
          </button>
        </div>
      </nav>
  
      {/* 📰 右边栏：大赛动态（主栏右侧空白处，固定在顶栏下方，内容多时栏内滚动）。屏幕不够宽时改为排在首屏下方 */}
      {hasRail && (
        <aside style={railStyle}>
          <ContestNews variant="sidebar" />
        </aside>
      )}

      <div>

      {/* 🧱 积木 2：首屏视觉区 (Hero) */}
      <header style={styles.hero}>
        <img src={logo} alt="New Art Literature Collective" style={styles.heroLogoImg} />
        
        <h1 style={styles.heroTitle}>
          汇聚先进技术和人类智慧<br/>
          为童书创作保驾护航
        </h1>
        <p style={styles.heroSubtitle}>
          NewArtLiterature - Collective 新艺文社数字化平台
        </p>
      </header>

      {/* 窄屏：大赛动态排在首屏下方 */}
      {!hasRail && (
        <div style={{ padding: '30px 16px', backgroundColor: '#f9fafb' }}>
          <ContestNews variant="sidebar" />
        </div>
      )}

      {/* 🧱 积木 3：核心价值区 (Features) */}
      <section style={styles.section}>
        <h2 style={styles.sectionTitle}>突破传统，重塑童心叙事</h2>
        <div style={styles.grid}>
          <div style={styles.featureCard}>
            <div style={styles.featureIcon}><span role="img" aria-label="text">📝</span></div>
            <h3 style={styles.featureTitle}>深度文本评审</h3>
            <p style={styles.featureDesc}>精准识别刻板说教与“人造儿童”现象，提供具有双重阅读价值的文学修改建议。</p>
          </div>
          <div style={styles.featureCard}>
            <div style={styles.featureIcon}><span role="img" aria-label="paint">🎨</span></div>
            <h3 style={styles.featureTitle}>绘本分镜解析</h3>
            <p style={styles.featureDesc}>多维度评估绘本插画视觉张力与图文互文效果，打破“弱文本”的绘本创作瓶颈。</p>
          </div>
          <div style={styles.featureCard}>
            <div style={styles.featureIcon}><span role="img" aria-label="brain">🧠</span></div>
            <h3 style={styles.featureTitle}>七大专家模型</h3>
            <p style={styles.featureDesc}>独家内置“首席专家锐评”、“宽泛理论”等 7 个垂直儿童文学学术模型，多视角交叉会诊。</p>
          </div>
        </div>
      </section>

      {/* 🧱 积木 4：版本对比区 (Pricing) */}
      <section style={{...styles.section, backgroundColor: '#f3f4f6'}}>
        <h2 style={styles.sectionTitle}>选择您的创作通行证</h2>
        <div style={styles.pricingGrid}>
          
          {/* 普通用户卡片 */}
          <div style={styles.pricingCard}>
            <h3 style={styles.planName}><span role="img" aria-label="free">☕</span> 普通用户</h3>
            <div style={styles.planPrice}>免费体验</div>
            <ul style={styles.planFeatures}>
              <li>✓ 默认赠送 3 次基础算力</li>
              <li>✓ 支持 50KB Word 文档</li>
              <li>✓ 单次最多 2 张评审图片 (限1MB)</li>
              <li>✓ 仅限使用 2 个通用模型</li>
              <li>✗ 仅提供大纲，无高光片段试写</li>
            </ul>
            <button onClick={() => navigate('/login')} style={styles.planBtnFree}>立即注册</button>
          </div>

          {/* 参赛选手卡片 */}
          {isContestActive && (
            <div style={{...styles.pricingCard, border: '2px solid #4f46e5', transform: 'scale(1.05)', zIndex: 10}}>
              <div style={styles.popularBadge}>2026 评审季推荐</div>
              <h3 style={styles.planName}><span role="img" aria-label="contestant">🏆</span> 参赛选手</h3>
              <div style={styles.planPrice}>￥20 <span style={styles.priceUnit}>/ 报名费</span></div>
              <ul style={styles.planFeatures}>
                <li>✓ 获得大赛官方作品提交资格</li>
                <li>✓ 赠送高级权益 1 次</li>
                <li>✓ 解锁 <b>高级文学引擎</b></li>
                <li>✓ 支持 150KB 文档 / 5张图片(限1.5MB)</li>
                <li>✓ 提供约 300 字高光片段试写</li>
              </ul>
              {registrationOpen ? (
                <button onClick={() => navigate('/login?intent=contestant')} style={styles.planBtnContest}>立即报名参赛</button>
              ) : (
                <button disabled style={styles.planBtnContestDisabled}>本届报名已截止</button>
              )}
            </div>
          )}

          {/* 专业会员卡片 */}
          <div style={{...styles.pricingCard, background: '#111827', color: 'white'}}>
            <h3 style={{...styles.planName, color: '#a78bfa'}}><span role="img" aria-label="pro">✨</span> 专业会员</h3>
            <div style={styles.planPrice}>￥500 <span style={{...styles.priceUnit, color: '#9ca3af'}}>/ 年</span></div>
            <ul style={{...styles.planFeatures, color: '#d1d5db'}}>
              <li>✓ <b>{isContestActive ? "包含参赛资格及所有评审功能" : "完全解锁全场景深度视觉与文本评审"}</b></li>
              <li>✓ 解锁 <b>文学专业旗舰算力</b></li>
              <li>✓ 解锁全部 7 个细分学术模型</li>
              <li>✓ 支持 10MB 文档 / 50张图片(限10MB)</li>
              <li>✓ 提供约 800 字深度高光片段试写</li>
            </ul>
            <button onClick={() => navigate('/login?intent=pro')} style={styles.planBtnPro}>升级专业会员</button>
          </div>

        </div>
        {/* 📜 价格、交付与退款说明（支付审核要求公开展示） */}
        <p style={{ marginTop: '40px', fontSize: '13px', color: '#6b7280', textAlign: 'center', maxWidth: '760px', lineHeight: 1.8 }}>
          价格以人民币（CNY）计，一次性付款、不自动续费。全部为线上数字服务，付款成功后权益自动开通。参赛报名费与资源加油包不退款；Pro 会员开通 3 天内且未使用任何评审服务可全额退款；AI 实验室课程（前两门 ¥50、三门 ¥100，有效期 1 个月；前两门可补差价 ¥50 升级；学校机构可批量购买消费码）开通 3 天内且未打开过实验室可全额退款；批量购买的消费码付款 3 天内未兑换的可按数量退款。
          详见 <Link to="/pricing" style={{ color: '#4f46e5' }}>服务与价格</Link>、<Link to="/refund" style={{ color: '#4f46e5' }}>退款政策</Link>。
        </p>
      </section>

      {/* 🧱 积木 5：页脚 */}
      <footer style={styles.footer}>
        <p>© 2026 NewArtLiterature Collective. All rights reserved.</p>
        <p style={{fontSize: '12px', marginTop: '8px', color: '#6b7280'}}>数字时代的文学审美与插画艺术先锋</p>
        <LegalFooterLinks dark />
      </footer>
      </div>
    </div>
  );
}

const styles = {
  container: { fontFamily: 'system-ui, sans-serif', color: '#111827', overflowX: 'hidden' },
  
  // 🏢 导航栏
  navbar: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '15px 50px', backgroundColor: 'rgba(255,255,255,0.9)', backdropFilter: 'blur(10px)', position: 'fixed', top: 0, left: 0, right: 0, zIndex: 100, borderBottom: '1px solid #f3f4f6' },
  navLogoContainer: { display: 'flex', alignItems: 'center', gap: '12px', cursor: 'pointer' },
  navLogoImg: { height: '38px', width: 'auto', objectFit: 'contain' },
  logo: { fontSize: '22px', fontWeight: 'bold', color: '#4f46e5', letterSpacing: '-0.5px' },
  navLinks: { display: 'flex', gap: '30px', alignItems: 'center' },
  navLink: { color: '#4b5563', fontWeight: '500', cursor: 'pointer', fontSize: '15px', userSelect: 'none' },
  loginBtn: { padding: '10px 24px', backgroundColor: '#111827', color: 'white', borderRadius: '10px', border: 'none', fontWeight: 'bold', cursor: 'pointer', fontSize: '14px' },
  
  // 🚀 主视觉迎宾区
  hero: { minHeight: '85vh', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', backgroundColor: '#f9fafb', padding: '100px 20px 20px', textAlign: 'center', boxSizing: 'border-box' },
  // 右边栏：主栏右侧空白处，固定在顶栏下方（left / width 按屏幕宽度计算）
  rail: { position: 'fixed', top: '86px', zIndex: 50, textAlign: 'left' },
  heroLogoImg: { width: '180px', height: 'auto', marginBottom: '24px', objectFit: 'contain' },
  heroTitle: { fontSize: '54px', fontWeight: '800', lineHeight: '1.2', marginBottom: '24px', maxWidth: '900px', background: 'linear-gradient(to right, #111827, #4f46e5)', WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent', letterSpacing: '-1px' },
  heroSubtitle: { fontSize: '22px', color: '#6b7280', fontWeight: '500', letterSpacing: '1px' },
  
  // 🧩 特性版块
  section: { padding: '100px 20px', display: 'flex', flexDirection: 'column', alignItems: 'center', backgroundColor: 'white' },
  sectionTitle: { fontSize: '36px', fontWeight: 'bold', marginBottom: '60px', textAlign: 'center' },
  grid: { display: 'flex', gap: '30px', maxWidth: '1200px', width: '100%', flexWrap: 'wrap', justifyContent: 'center' },
  featureCard: { flex: '1 1 300px', padding: '40px 30px', backgroundColor: '#f9fafb', borderRadius: '16px', border: '1px solid #f3f4f6', cursor: 'default' },
  featureIcon: { fontSize: '40px', marginBottom: '20px' },
  featureTitle: { fontSize: '22px', fontWeight: 'bold', marginBottom: '15px' },
  featureDesc: { color: '#6b7280', lineHeight: '1.6' },
  
  // 💰 计费版块
  pricingGrid: { display: 'flex', gap: '30px', maxWidth: '1100px', width: '100%', alignItems: 'center', justifyContent: 'center', flexWrap: 'wrap' },
  pricingCard: { flex: '1 1 300px', padding: '40px', backgroundColor: 'white', borderRadius: '24px', border: '1px solid #e5e7eb', position: 'relative', transition: 'all 0.3s ease' },
  popularBadge: { position: 'absolute', top: '-15px', left: '50%', transform: 'translateX(-50%)', backgroundColor: '#4f46e5', color: 'white', padding: '6px 16px', borderRadius: '20px', fontSize: '12px', fontWeight: 'bold' },
  planName: { fontSize: '20px', fontWeight: 'bold', marginBottom: '15px' },
  planPrice: { fontSize: '36px', fontWeight: '900', marginBottom: '30px' },
  priceUnit: { fontSize: '16px', fontWeight: 'normal', color: '#6b7280' },
  planFeatures: { listStyle: 'none', padding: 0, margin: '0 0 30px 0', lineHeight: '2.4', color: '#4b5563', fontSize: '14px' },
  planBtnFree: { width: '100%', padding: '14px', backgroundColor: '#f3f4f6', color: '#111827', border: 'none', borderRadius: '12px', fontWeight: 'bold', cursor: 'pointer' },
  planBtnContest: { width: '100%', padding: '14px', backgroundColor: '#4f46e5', color: 'white', border: 'none', borderRadius: '12px', fontWeight: 'bold', cursor: 'pointer' },
  planBtnContestDisabled: { width: '100%', padding: '14px', backgroundColor: '#e5e7eb', color: '#9ca3af', border: 'none', borderRadius: '12px', fontWeight: 'bold', cursor: 'not-allowed' },
  planBtnPro: { width: '100%', padding: '14px', backgroundColor: 'transparent', color: '#a78bfa', border: '2px solid #a78bfa', borderRadius: '12px', fontWeight: 'bold', cursor: 'pointer' },
  
  // 🗺️ 页脚
  footer: { padding: '60px 40px', textAlign: 'center', backgroundColor: '#111827', color: '#9ca3af', borderTop: '1px solid #374151' }
};
