import React, { useState, useEffect } from 'react';
import { useNavigate, useSearchParams, useLocation } from 'react-router-dom';
import { supabase } from './supabaseClient';
import logo from './assets/nal_logo.png';

// 署名行：文图同一作者 → "文·图 / 某某"；不同 → "文 / 某某　图 / 某某"
function bylineOf(w) {
  const a = (w?.author_name || '').trim();
  const i = (w?.illustrator_name || '').trim();
  if (!a) return '';
  return i && i !== a ? `文 / ${a}　图 / ${i}` : `文·图 / ${a}`;
}
import { API_BASE } from './config';
import { videoBases } from './media';   // 访客所在地（国内走阿里云 OSS 国内副本）

// 国内链接打不开时换用 R2 备用链接（每张图只换一次）
const swapTo = (backup) => (e) => { const el = e.currentTarget; if (backup && !el.dataset.fb) { el.dataset.fb = '1'; el.src = backup; } };
import ShowcaseHall from './Showcase';   // 📚 陈伯吹新儿童文学绘本插画大赛厅（常年开放：历届绘本、插画 AI 评审佳作）
import WritingHall from './WritingHall'; // ✍️ 陈伯吹新儿童文学创作大赛厅（常年开放：历届文字创作佳作，封面 + 正文）

// 🆕 后端地址来自构建期环境变量 VITE_API_BASE_URL（见 config.js），v2 / www 各指各的后端。
//    私有桶下，展厅图片经此签名获取。

export default function Gallery({ session }) {
  const navigate = useNavigate();
  // 返回按钮：从哪里进来回哪里（首页 / 工作台）；直接打开链接时，已登录回工作台，未登录回首页
  const location = useLocation();
  const cameFrom = location.state?.from;
  const backTarget = cameFrom === 'home' ? 'home' : cameFrom === 'dashboard' ? 'dashboard' : (session ? 'dashboard' : 'home');
  const backLabel = backTarget === 'home' ? '返回首页' : '返回工作台';
  const goBack = () => navigate(backTarget === 'home' ? '/' : '/dashboard');
  // 展厅分厅：新艺文社竞赛厅（默认）/ 陈伯吹新儿童文学绘本插画大赛厅（?hall=showcase，可直接分享链接；常年开放，不受竞赛厅开关影响；可在后台单独锁定）
  const [searchParams, setSearchParams] = useSearchParams();
  //   陈伯吹新儿童文学创作大赛厅：?hall=writing（同样常年开放、可单独锁定）
  const hallParam = searchParams.get('hall');
  const hall = ['showcase', 'writing'].includes(hallParam) ? hallParam : 'contest';
  const switchHall = (h) => setSearchParams(h === 'contest' ? {} : { hall: h }, { replace: true });
  
  // 核心状态矩阵
  const [works, setWorks] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  
  // 用于存储当前正在“完整赏析”的作品对象
  const [selectedWork, setSelectedWork] = useState(null);
  
  // 展厅时空大闸状态
  const [galleryState, setGalleryState] = useState({
    isOpen: false,
    message: '展厅正在校验时空坐标...',
    contestName: 'NAL 数字文学展厅'
  });

  useEffect(() => {
    const fetchGalleryData = async () => {
      try {
        // ==========================================
        // 阶段 1：获取当前主赛场指针 & 全局大闸状态
        // ==========================================
        const { data: settings, error: sErr } = await supabase
          .from('site_settings')
          .select('is_contest_active, current_contest_id, is_gallery_active')
          .eq('id', 1)
          .maybeSingle();

        if (sErr) throw sErr;

        let activeContestId = settings?.current_contest_id;

        // 🚨 大闸拦截：如果管理员在后台没有开启 is_gallery_active，直接锁死展厅！
        if (!settings?.is_gallery_active) {
          setGalleryState({ 
            isOpen: false, 
            message: '🔒 展厅大门尚未全网开启。\n目前正处于内部策展与布展阶段，请耐心等待官方放行。' 
          });
          setIsLoading(false);
          return;
        }

        if (!activeContestId) {
          setGalleryState({ isOpen: false, message: '🌙 当前没有正在展出的赛季档案。' });
          setIsLoading(false);
          return;
        }

        // ==========================================
        // 阶段 2：校验具体赛季的时空大闸与名称
        // ==========================================
        const { data: contestData, error: cErr } = await supabase
          .from('contests')
          .select('name, gallery_start_time, gallery_end_time')
          .eq('id', activeContestId)
          .maybeSingle();

        if (cErr) throw cErr;

        if (contestData) {
          setGalleryState(prev => ({ ...prev, contestName: contestData.name }));
          
          const now = new Date();
          const start = contestData.gallery_start_time ? new Date(contestData.gallery_start_time) : null;
          const end = contestData.gallery_end_time ? new Date(contestData.gallery_end_time) : null;

          // 时间逻辑门禁
          if (start && now < start) {
            setGalleryState(prev => ({ ...prev, isOpen: false, message: `⏳ 展厅尚未开放。\n本届展厅启封时间：${start.toLocaleDateString()}` }));
            setIsLoading(false);
            return;
          }
          if (end && now > end) {
            setGalleryState(prev => ({ ...prev, isOpen: false, message: '🌙 本届数字展厅已闭馆，感谢您的关注。' }));
            setIsLoading(false);
            return;
          }
        }

        // ==========================================
        // 阶段 3：策展门禁查询（万无一失的前端绝对过滤法）
        // ==========================================
        // 提取该赛季所有 status 为 success 的作品
        const { data: submissions, error: subErr } = await supabase
          .from('contest_submissions')
          .select('id, title, author_name, illustrator_name, text_content, image_urls, ai_total_score, is_manual_recommended, manual_rank, exhibition_ready, created_at')
          .eq('status', 'success')
          .eq('contest_id', activeContestId);

        if (subErr) throw subErr;

        // 🚨 核心修复：防丢失过滤。只要 exhibition_ready 或 is_manual_recommended 有一个是 true，就绝对放行。
        const exhibitedWorks = (submissions || []).filter(work =>
          work.exhibition_ready === true || work.is_manual_recommended === true
        );

        // 🆕 H2：名次排序。manual_rank 语义 = 名次（1=冠军最靠前）；0/空 = 未排名，排在最后。
        //    同档位按 AI 综合分高→低。
        exhibitedWorks.sort((a, b) => {
          const ra = a.manual_rank && a.manual_rank > 0 ? a.manual_rank : Infinity;
          const rb = b.manual_rank && b.manual_rank > 0 ? b.manual_rank : Infinity;
          if (ra !== rb) return ra - rb;                         // 名次小的在前
          return (b.ai_total_score || 0) - (a.ai_total_score || 0); // 同档分高者在前
        });

        // 🆕 私有桶：向后端换取每件入展作品的图片签名 URL（公开 URL 已失效）
        let worksWithImages = exhibitedWorks.map(w => ({ ...w, signed_urls: [] }));
        if (exhibitedWorks.length > 0) {
          try {
            // 国内访客（按 IP 或时区判断）优先拿阿里云 OSS 国内副本的链接，R2 链接作备用
            const { region } = await videoBases();
            const resp = await fetch(`${API_BASE}/api/v1/gallery/images`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ submission_ids: exhibitedWorks.map(w => w.id), region }),
            });
            const payload = await resp.json();
            const signedMap = payload?.data || {};
            const backupMap = payload?.fallback || {};
            worksWithImages = exhibitedWorks.map(w => ({ ...w, signed_urls: signedMap[w.id] || [], fallback_urls: backupMap[w.id] || [] }));
          } catch (e) {
            console.error("⚠️ 展厅图片签名获取失败，将仅显示文字档案:", e);
          }
        }

        setWorks(worksWithImages);
        setGalleryState(prev => ({ ...prev, isOpen: true }));

      } catch (err) {
        console.error("🚨 展厅数据加载崩溃:", err);
        setGalleryState({ isOpen: false, message: '数据阵列加载异常，请稍后重试。' });
      } finally {
        setIsLoading(false);
      }
    };

    fetchGalleryData();
  }, []);

  return (
    <div style={styles.container}>
      {/* 🚨 沉浸式赏析弹窗 (点击背景或关闭按钮均可退出) */}
      {selectedWork && (
        <div style={styles.modalOverlay} onClick={() => setSelectedWork(null)}>
          <div style={styles.modalContent} onClick={(e) => e.stopPropagation()}>
            <div style={styles.modalHeader}>
              <h2 style={styles.modalTitle}>
                📖 {selectedWork.title ? `《${selectedWork.title}》` : '完整赏析档案'} <span style={styles.modalId}>[{selectedWork.id.substring(0, 8)}]</span>
                {bylineOf(selectedWork) && <div style={{ fontSize: '14px', fontWeight: 'normal', color: '#9ca3af', marginTop: '6px' }}>{bylineOf(selectedWork)}</div>}
              </h2>
              <button onClick={() => setSelectedWork(null)} style={styles.closeBtn}>×</button>
            </div>
            
            <div style={styles.modalBody}>
              <div style={styles.modalScoreBar}>
                <span style={styles.scoreBadge}>AI 综合评级: {selectedWork.ai_total_score?.toFixed(1)}</span>
                {selectedWork.is_manual_recommended && (
                  <span style={styles.goldenBadgeInline}>💎 主编特别推举</span>
                )}
              </div>

              {/* 完整正文渲染 */}
              <div style={styles.modalTextContent}>
                {selectedWork.text_content || <span style={{color: '#6b7280', fontStyle: 'italic'}}>[暂无正文内容]</span>}
              </div>

              {/* 完整插画瀑布流 */}
              {selectedWork.signed_urls && selectedWork.signed_urls.length > 0 && (
                <div style={styles.modalImageGallery}>
                  {selectedWork.signed_urls.map((url, idx) => (
                    <div key={idx} style={styles.modalImageWrapper}>
                      <img src={url} alt={`作品原图 ${idx + 1}`} style={styles.modalImage} loading="lazy" onError={swapTo((selectedWork.fallback_urls || [])[idx])} />
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* 极简顶导 */}
      <nav style={styles.navbar}>
        <div style={styles.navLogoContainer} onClick={() => navigate('/')}>
          <img src={logo} alt="NAL Logo" style={styles.navLogoImg} />
          <div style={styles.logo}>NAL Collective</div>
        </div>
        <button onClick={goBack} style={styles.backBtn}>
          {backLabel}
        </button>
      </nav>

      {/* 展厅主视觉区 */}
      <header style={styles.hero}>
        <h1 style={styles.heroTitle}>🏛️ 典藏文学展厅</h1>
        <p style={styles.heroSubtitle}>{hall === 'showcase' ? '历届绘本 · 插画 AI 评审佳作' : hall === 'writing' ? '历届文字创作 AI 评审佳作' : galleryState.contestName}</p>
        <div style={{ display: 'flex', justifyContent: 'center', gap: '10px', marginTop: '28px', flexWrap: 'wrap' }}>
          {[['contest', '🏆 新艺文社竞赛厅'], ['writing', '✍️ 陈伯吹新儿童文学创作大赛厅'], ['showcase', '📚 陈伯吹新儿童文学绘本插画大赛厅']].map(([k, label]) => (
            <button key={k} onClick={() => switchHall(k)} style={hall === k ? styles.hallTabOn : styles.hallTab}>{label}</button>
          ))}
        </div>
      </header>

      <main style={styles.main}>
        {hall === 'showcase' ? (
          <ShowcaseHall />
        ) : hall === 'writing' ? (
          <WritingHall />
        ) : isLoading ? (
          <div style={styles.statusBox}>
            <span style={{ animation: 'pulse 1.5s infinite', color: '#88c0d0' }}>
              📡 正在提取典藏作品序列...
            </span>
          </div>
        ) : !galleryState.isOpen ? (
          <div style={styles.statusBox}>
            <div style={{ fontSize: '64px', marginBottom: '20px' }}>🔐</div>
            <div style={{ whiteSpace: 'pre-wrap', color: '#d8dee9', lineHeight: '1.8', fontSize: '16px' }}>
              {galleryState.message}
            </div>
            <button onClick={goBack} style={styles.homeBtn}>{backLabel}</button>
          </div>
        ) : works.length === 0 ? (
          <div style={styles.statusBox}>
            <div style={{ fontSize: '48px', marginBottom: '20px' }}>📭</div>
            <div style={{ color: '#d8dee9', lineHeight: '1.8', fontSize: '15px' }}>
              当前展厅暂无展品。<br/>所有投稿均在进行严苛的算法共治与离线会诊中。
            </div>
          </div>
        ) : (
          /* 展厅瀑布流网格 */
          <div style={styles.grid}>
            {works.map((work) => (
              <div key={work.id} style={styles.card}>
                
                {/* 如果有插画则展示插画（私有桶：用后端签名 URL） */}
                {work.signed_urls && work.signed_urls.length > 0 && (
                  <div style={styles.imageContainer}>
                    <img src={work.signed_urls[0]} alt="作品插图预览" style={styles.cardImage} loading="lazy" onError={swapTo((work.fallback_urls || [])[0])} />
                    {/* 左上角特权角标 */}
                    {work.is_manual_recommended && (
                      <div style={styles.goldenBadge}>💎 主编推举</div>
                    )}
                  </div>
                )}

                <div style={styles.cardBody}>
                  {/* 分数与 ID 抬头 */}
                  <div style={styles.cardHeader}>
                    <span style={styles.workId}>UUID: {work.id.substring(0, 8)}</span>
                    <span style={styles.scoreBadge}>
                      评级: {work.ai_total_score?.toFixed(1)}
                    </span>
                  </div>
                  
                  {/* 标题与署名 */}
                  {work.title && <div style={{ fontWeight: 'bold', fontSize: '16px', margin: '10px 0 2px' }}>《{work.title}》</div>}
                  {bylineOf(work) && <div style={{ color: '#9ca3af', fontSize: '13px', marginBottom: '6px' }}>{bylineOf(work)}</div>}

                  {/* 文字截断预览 */}
                  <p style={styles.cardText}>
                    {work.text_content?.substring(0, 120)}
                    {work.text_content?.length > 120 ? '...' : ''}
                  </p>
                  
                  <div style={styles.cardFooter}>
                    {/* 🚨 触发弹窗的赏析入口 */}
                    <button onClick={() => setSelectedWork(work)} style={styles.readMoreBtn}>
                      📖 完整赏析
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </main>

      <style>{`
        @keyframes pulse {
          0% { opacity: 1; transform: scale(1); }
          50% { opacity: 0.5; transform: scale(1.05); }
          100% { opacity: 1; transform: scale(1); }
        }
        
        /* 针对弹窗正文的滚动条美化 */
        .custom-scrollbar::-webkit-scrollbar {
          width: 8px;
        }
        .custom-scrollbar::-webkit-scrollbar-track {
          background: #1f2937;
          border-radius: 4px;
        }
        .custom-scrollbar::-webkit-scrollbar-thumb {
          background: #4b5563;
          border-radius: 4px;
        }
        .custom-scrollbar::-webkit-scrollbar-thumb:hover {
          background: #6b7280;
        }
      `}</style>
    </div>
  );
}

const styles = {
  container: { fontFamily: 'system-ui, sans-serif', backgroundColor: '#0a0a0a', minHeight: '100vh', color: '#e0e0e0', paddingBottom: '60px' },
  
  navbar: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '15px 40px', backgroundColor: 'rgba(10, 10, 10, 0.8)', backdropFilter: 'blur(10px)', borderBottom: '1px solid #222', position: 'sticky', top: 0, zIndex: 100 },
  navLogoContainer: { display: 'flex', alignItems: 'center', gap: '12px', cursor: 'pointer' },
  navLogoImg: { height: '32px', width: 'auto', objectFit: 'contain' },
  logo: { fontSize: '20px', fontWeight: 'bold', color: '#e0e0e0', letterSpacing: '-0.5px' },
  backBtn: { padding: '8px 16px', backgroundColor: 'transparent', color: '#888', border: '1px solid #333', borderRadius: '6px', fontWeight: 'bold', cursor: 'pointer', transition: 'all 0.2s' },

  hero: { padding: '80px 20px 40px', textAlign: 'center', borderBottom: '1px solid #111' },
  heroTitle: { fontSize: '42px', fontWeight: '900', color: '#ebcb8b', margin: '0 0 15px 0', letterSpacing: '2px' },
  heroSubtitle: { fontSize: '16px', color: '#888', letterSpacing: '1px' },
  hallTab: { padding: '10px 24px', background: 'transparent', color: '#9ca3af', border: '1px solid #333', borderRadius: '8px', cursor: 'pointer', fontSize: '15px', fontWeight: 'bold' },
  hallTabOn: { padding: '10px 24px', background: '#1f2937', color: '#ebcb8b', border: '1px solid #ebcb8b', borderRadius: '8px', cursor: 'pointer', fontSize: '15px', fontWeight: 'bold' },

  main: { maxWidth: '1200px', margin: '0 auto', padding: '40px 20px' },
  statusBox: { textAlign: 'center', padding: '80px 20px', backgroundColor: '#111', borderRadius: '12px', border: '1px dashed #333', maxWidth: '600px', margin: '0 auto' },
  homeBtn: { marginTop: '20px', padding: '10px 24px', backgroundColor: '#4c566a', color: '#fff', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 'bold' },

  grid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(320px, 1fr))', gap: '30px' },
  
  card: { backgroundColor: '#111827', borderRadius: '12px', overflow: 'hidden', border: '1px solid #1f2937', transition: 'transform 0.2s, boxShadow 0.2s', boxShadow: '0 4px 6px rgba(0, 0, 0, 0.3)' },
  imageContainer: { position: 'relative', width: '100%', height: '220px', backgroundColor: '#000' },
  cardImage: { width: '100%', height: '100%', objectFit: 'cover', opacity: 0.9 },
  goldenBadge: { position: 'absolute', top: '15px', left: '15px', backgroundColor: '#fbbf24', color: '#000', padding: '6px 12px', fontSize: '11px', fontWeight: 'bold', borderRadius: '4px', boxShadow: '0 2px 10px rgba(0,0,0,0.5)' },
  
  cardBody: { padding: '24px' },
  cardHeader: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '15px' },
  workId: { fontSize: '12px', color: '#6b7280', fontFamily: 'monospace' },
  scoreBadge: { fontSize: '13px', fontWeight: 'bold', color: '#10b981', backgroundColor: 'rgba(16, 185, 129, 0.1)', padding: '4px 10px', borderRadius: '20px', border: '1px solid rgba(16, 185, 129, 0.2)' },
  
  cardText: { fontSize: '14px', lineHeight: '1.8', color: '#9ca3af', marginBottom: '25px', textAlign: 'justify' },
  
  cardFooter: { borderTop: '1px solid #1f2937', paddingTop: '15px', display: 'flex', justifyContent: 'flex-end' },
  readMoreBtn: { background: 'none', border: 'none', color: '#818cf8', fontSize: '14px', fontWeight: 'bold', cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '5px' },

  // ====================================
  // 🚨 弹窗专属样式 (Modal Styles)
  // ====================================
  modalOverlay: {
    position: 'fixed', top: 0, left: 0, right: 0, bottom: 0,
    backgroundColor: 'rgba(0, 0, 0, 0.85)',
    display: 'flex', justifyContent: 'center', alignItems: 'center',
    zIndex: 9999,
    backdropFilter: 'blur(5px)',
    padding: '20px'
  },
  modalContent: {
    backgroundColor: '#111827',
    border: '1px solid #374151',
    borderRadius: '16px',
    width: '100%',
    maxWidth: '900px',
    maxHeight: '90vh',
    display: 'flex',
    flexDirection: 'column',
    boxShadow: '0 25px 50px -12px rgba(0, 0, 0, 0.7)'
  },
  modalHeader: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    padding: '20px 30px',
    borderBottom: '1px solid #1f2937'
  },
  modalTitle: { margin: 0, fontSize: '20px', color: '#f3f4f6', display: 'flex', alignItems: 'center', gap: '10px' },
  modalId: { fontSize: '14px', color: '#6b7280', fontFamily: 'monospace', fontWeight: 'normal' },
  closeBtn: { background: 'none', border: 'none', color: '#9ca3af', fontSize: '28px', cursor: 'pointer', lineHeight: 1 },
  
  modalBody: {
    padding: '30px',
    overflowY: 'auto',
    className: 'custom-scrollbar'
  },
  modalScoreBar: {
    display: 'flex', gap: '15px', alignItems: 'center', marginBottom: '25px',
    backgroundColor: '#1f2937', padding: '12px 20px', borderRadius: '8px'
  },
  goldenBadgeInline: {
    backgroundColor: '#fbbf24', color: '#78350f', padding: '4px 10px',
    fontSize: '12px', fontWeight: 'bold', borderRadius: '4px', border: '1px solid #f59e0b'
  },
  
  modalTextContent: {
    fontSize: '16px',
    lineHeight: '2.0',
    color: '#d1d5db',
    whiteSpace: 'pre-wrap',
    textAlign: 'justify',
    marginBottom: '40px',
    padding: '0 10px'
  },
  
  modalImageGallery: {
    display: 'flex',
    flexDirection: 'column',
    gap: '20px',
    borderTop: '1px dashed #374151',
    paddingTop: '30px'
  },
  modalImageWrapper: {
    width: '100%',
    backgroundColor: '#000',
    borderRadius: '8px',
    overflow: 'hidden',
    border: '1px solid #1f2937'
  },
  modalImage: {
    width: '100%',
    height: 'auto',
    display: 'block'
  }
};
