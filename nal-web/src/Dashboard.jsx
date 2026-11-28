import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useNavigate } from 'react-router-dom'; 
import { supabase } from './supabaseClient';
import { usePayment } from './hooks/usePayment';
import { useEvaluation } from './hooks/useEvaluation';
import { API_BASE } from './config';
import logo from './assets/nal_logo.png';

// 🚨 提交格式硬约束：全站仅接受 JPG/PNG（与后端 PIL 管线及 OSS 安全策略对齐）
const ALLOWED_IMAGE_TYPES = ['image/jpeg', 'image/png'];
const ALLOWED_IMAGE_EXTS = ['jpg', 'jpeg', 'png'];
const IMAGE_ACCEPT_ATTR = '.jpg,.jpeg,.png,image/jpeg,image/png';
const validateImageFiles = (files) => {
  const invalid = files.filter(f => {
    const ext = (f.name.split('.').pop() || '').toLowerCase();
    return !ALLOWED_IMAGE_TYPES.includes(f.type) || !ALLOWED_IMAGE_EXTS.includes(ext);
  });
  return invalid;
};
// 扩展名由已校验的 MIME 推导，绝不信任用户文件名（防公开桶投毒）
const safeExtFromType = (f) => (f.type === 'image/png' ? 'png' : 'jpg');

export default function Dashboard({ session }) {
  const navigate = useNavigate();

  // --- 注销账号 ---
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [delPassword, setDelPassword] = useState('');
  const [delConfirm, setDelConfirm] = useState('');
  const [delBusy, setDelBusy] = useState(false);
  const closeDeleteModal = () => { if (delBusy) return; setShowDeleteModal(false); setDelPassword(''); setDelConfirm(''); };
  const handleDeleteAccount = async () => {
    if (delConfirm.trim() !== '注销') return alert('请输入“注销”二字确认。');
    if (!delPassword) return alert('请输入登录密码。');
    setDelBusy(true);
    try {
      const { data: { session: cur } } = await supabase.auth.getSession();
      const token = cur?.access_token;
      if (!token) throw new Error('登录已失效，请重新登录后再操作。');
      const resp = await fetch(`${API_BASE}/api/v1/account/delete`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
        body: JSON.stringify({ password: delPassword, confirm_text: delConfirm.trim() }),
      });
      let payload = null;
      try { payload = await resp.json(); } catch { payload = null; }
      if (!resp.ok) throw new Error((typeof payload?.detail === 'string' ? payload.detail : '') || `注销失败（${resp.status}），请稍后重试。`);
      try { sessionStorage.clear(); } catch {}
      await supabase.auth.signOut().catch(() => {});
      alert('您的账号已注销，相关数据已删除。感谢您曾经的参与。');
      window.location.href = '/';
    } catch (err) {
      alert('❌ ' + (err.message === 'Failed to fetch' ? '网络连接失败，请检查网络后重试。' : err.message));
      setDelBusy(false);
    }
  };

  // --- 1. 核心状态管理 ---
  const [activeTab, setActiveTab] = useState('text'); 
  const [workText, setWorkText] = useState('');
  const [selectedImages, setSelectedImages] = useState([]);
  const [selectedDocx, setSelectedDocx] = useState(null); 
  
  // 动态多赛季全局中控状态
  const [isContestActive, setIsContestActive] = useState(false);
  const [activeContestId, setActiveContestId] = useState(''); 
  const [contestName, setContestName] = useState('');
  const [contestDescription, setContestDescription] = useState('');
  const [submissionDeadline, setSubmissionDeadline] = useState(null);

  // 📰 官方动态：后台发布的新闻消息；赛事章程以链接形式在弹窗中查看
  const [announcements, setAnnouncements] = useState([]);
  const [linkedContests, setLinkedContests] = useState({});   // 动态里关联的赛事：id → { id, name, description, submission_deadline }
  const [rulesModal, setRulesModal] = useState(null);          // 正在查看章程的赛事

  // 🚨 新增：全局展厅开关状态，用于控制是否向作者公开入展信息
  const [isGalleryActive, setIsGalleryActive] = useState(false); 

  // imageTexts 已移除（v3 全量读取模式不再需要逐页文字）

  // --- 报名与规则确认大闸状态 ---
  const [showRegModal, setShowRegModal] = useState(false);
  const [isUpdatingReg, setIsUpdatingReg] = useState(false);
  const [regForm, setRegForm] = useState({
    name: '',
    pen_name: '',      // 展出署名（笔名或真实姓名）
    gender: '保密',
    phone: '',
    region: '',        // 国家/地区（选填）
    is_minor: false,   // 未满 18 岁
    guardian_name: '',
    guardian_phone: '',
    guardian_consent: false,   // 监护人确认声明（未满 18 岁时必勾）
    agreed: false
  });

  // 🚨 全局 AI 辅助强制声明状态 (''=未选择, 'no'=未使用, 'yes'=已使用)
  const [aiDeclaration, setAiDeclaration] = useState(''); 

  // 参赛作品专属状态
  const [contestText, setContestText] = useState('');
  const [contestTitle, setContestTitle] = useState('');            // 作品标题（不计入正文字数）
  const [contestAuthor, setContestAuthor] = useState('');          // 文字作者署名（默认取报名署名）
  const [contestIllustrator, setContestIllustrator] = useState(''); // 插画作者署名（选填，空 = 与文字作者相同）
  // 参赛正文字数：按征稿启事 800–1000 字（不计空格与换行）
  const CONTEST_MIN_CHARS = 800;
  const CONTEST_MAX_CHARS = 1000;
  const contestCharCount = contestText.replace(/\s/g, '').length;
  const contestCharOk = contestCharCount >= CONTEST_MIN_CHARS && contestCharCount <= CONTEST_MAX_CHARS;
  const [contestImages, setContestImages] = useState([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  
  // 评审进度相关
  const [userSubmissions, setUserSubmissions] = useState([]); 
  const [isRefreshing, setIsRefreshing] = useState(false); 
  // 本届是否已因内容违规被取消参赛资格（contest_blocks 有记录）
  const [contestBlock, setContestBlock] = useState(null);

  // 专家模型与引擎配置状态
  const [models, setModels] = useState([]);
  const [selectedModelId, setSelectedModelId] = useState('');
  const [imageType, setImageType] = useState('picturebook'); 
  const [pageFormat, setPageFormat] = useState('single'); // 'single' 单页 / 'spread' 跨页合图
  const [currentImagePage, setCurrentImagePage] = useState(0);    // 当前翻页查看的索引
  const [imageDimensions, setImageDimensions] = useState({});     // { index: {w, h} }

  // 防止 undefined 穿透
  const initialMeta = session?.user?.user_metadata || {};
  const [rawUserMetadata, setRawUserMetadata] = useState(initialMeta);

  // 🔒 权益权威来源 = app_metadata（用户不可改）：role / 额度 / 到期 / 门票。
  const appMeta = session?.user?.app_metadata || {};
  const appRole = appMeta.role;

  const [usage, setUsage] = useState({
    flash: appMeta.flash_left !== undefined ? appMeta.flash_left : 3,
    pro_credits: appMeta.pro_credits || 0,
    pro_eval_count: appMeta.pro_eval_count || 0   // 📊 Pro 本期已用评审次数
  });

  // 身份确权判定，拦截管理员误入普通用户控制台
  const isAdmin = appRole === 'admin';

  // 1. 动态判定 Pro 是否过期
  let processedRole = appRole;
  let isProExpired = false;
  if (processedRole === 'pro' && appMeta.expiry_date) {
    if (new Date() > new Date(appMeta.expiry_date)) {
      processedRole = null;
      isProExpired = true;
    }
  }

  // 2. 赛事门票动态防线（与当前激活的主赛场 ID 强绑定）
  const isCurrentContestant = appRole === 'contestant' &&
                              appMeta.paid_contest_id === activeContestId;

  const userRole = isProExpired ? 'free' : (processedRole || (isCurrentContestant ? 'contestant' : 'free'));
  const isPro = userRole === 'pro';
  const isContestant = userRole === 'contestant';

  // 📊 Pro 退款窗口：开通 3 天内且未使用任何评审服务可全额退款（与退款政策一致）
  const proActivatedAt = appMeta.pro_activated_at ? new Date(appMeta.pro_activated_at) : null;
  const proRefundDeadlineDate = proActivatedAt ? new Date(proActivatedAt.getTime() + 3 * 24 * 3600 * 1000) : null;
  const proRefundDeadline = (isPro && proRefundDeadlineDate && new Date() < proRefundDeadlineDate)
    ? proRefundDeadlineDate.toLocaleString('zh-CN', { hour12: false })
    : null;

  // --- 判断用户是否已经报名并同意当前赛季规则 ---
  const hasAgreedToCurrentContest = rawUserMetadata.agreed_contests?.includes(activeContestId);

  // 3. 额度动态洗白
  const displayUsage = {
    flash: (isProExpired && usage.flash >= 9999) ? 3 : Math.max(0, Number(usage.flash || 0)),
    pro_credits: (isProExpired && usage.pro_credits >= 9999) ? 0 : Math.max(0, Number(usage.pro_credits || 0))
  };

  const hasAddon = !isProExpired && (displayUsage.pro_credits > 0);
  const isEligibleForContest = isContestant || isPro;

  // 🚨 根据用户类型与图片类型计算上传数量上限
  const maxImageCount = (() => {
    if (imageType === 'illustration') return isPro ? 10 : (isContestant || hasAddon ? 5 : 2);
    return isPro ? 50 : (isContestant || hasAddon ? 5 : 2); 
  })();

  // 🚨 严格执行设定的各项配额
  // 🚨 配额拆分为文档/图片两个明确物种，避免未来改配额时改错行
  const currentLimits = (() => {
     // 🚀 Pro 用户：Word 10MB, 图片 10MB
     if (isPro) return { count: maxImageCount, docxBytes: 10 * 1024 * 1024, docxDisplay: '10MB', imageMB: 10 };
     // 🚀 参赛/加油包用户：Word 150KB, 图片 1.5MB
     if (isContestant || hasAddon) return { count: maxImageCount, docxBytes: 150 * 1024, docxDisplay: '150KB', imageMB: 1.5 };
     // 🚀 免费普通用户：Word 50KB, 图片 1MB
     return { count: maxImageCount, docxBytes: 50 * 1024, docxDisplay: '50KB', imageMB: 1 };
  })();

  const maxDocxSize = currentLimits.docxBytes;
  const maxImageSizeMB = currentLimits.imageMB;
  const maxDocSizeDisplay = currentLimits.docxDisplay;

  const { payLoading, handlePayment, setPayLoading } = usePayment();
  const { loading, report, evaluate } = useEvaluation(userRole, usage); 

  // --- 2. 初始化与监听逻辑 ---

  const fetchUserSubmissions = useCallback(async () => {
    if (!session?.user?.id || isAdmin) return;
    setIsRefreshing(true);
    
    const { data } = await supabase
      .from('contest_submissions')
      .select('id, status, created_at, ai_total_score, error_msg, exhibition_ready, is_manual_recommended, contest_id') 
      .eq('user_id', session.user.id)
      .eq('contest_id', activeContestId) 
      .order('created_at', { ascending: false });
    
    if (data) setUserSubmissions(data);

    // 本届是否已被取消参赛资格（投稿时被平台内容审核拦截）
    const { data: blocks } = await supabase
      .from('contest_blocks')
      .select('id, created_at')
      .eq('user_id', session.user.id)
      .eq('contest_id', activeContestId)
      .limit(1);
    setContestBlock(blocks && blocks.length > 0 ? blocks[0] : null);

    setTimeout(() => setIsRefreshing(false), 500); 
  }, [session?.user?.id, activeContestId, isAdmin]);

  const refreshUserMetadata = async () => {
    if (isAdmin) return;
    const { data: { session: currentSession } } = await supabase.auth.refreshSession();
    const user = currentSession?.user || session?.user;
    if (user) {
      const meta = user.user_metadata || {};   // 资料：姓名/电话/gender/agreed_contests
      const aMeta = user.app_metadata || {};    // 🔒 权益：额度（用户不可改）
      setRawUserMetadata(meta);
      setUsage({
        flash: aMeta.flash_left !== undefined ? aMeta.flash_left : 3,
        pro_credits: aMeta.pro_credits || 0,
        pro_eval_count: aMeta.pro_eval_count || 0
      });
      // 初始化报名表单数据
      setRegForm(prev => ({
        ...prev,
        name: meta.real_name || '',
        pen_name: meta.pen_name || '',
        gender: meta.gender || '保密',
        phone: meta.phone || '',
        region: meta.region || ''
      }));
      // 投稿页的署名默认取报名署名（用户可修改）
      setContestAuthor(prev => prev || meta.pen_name || meta.real_name || '');
    }
  };

  const fetchSiteSettings = async () => {
    try {
      const { data: settings } = await supabase.from('site_settings').select('*').eq('id', 1).maybeSingle();
      if (settings) {
        setIsContestActive(settings.is_contest_active);
        setIsGalleryActive(settings.is_gallery_active || false); // 🚨 读取展厅大闸状态
        if (settings.current_contest_id) {
          setActiveContestId(settings.current_contest_id); 
          const { data: contestData } = await supabase.from('contests').select('*').eq('id', settings.current_contest_id).maybeSingle();
          if (contestData) {
            setContestName(contestData.name);
            setContestDescription(contestData.description);
            setSubmissionDeadline(contestData.submission_deadline); 
          }
        }
        if (activeTab === 'text' && settings.is_contest_active) setActiveTab('dynamics');
      }
    } catch (err) {
      console.error("⚠️ 读取全局配置失败:", err);
    }
  };
  
  // 📰 读取官方动态（置顶优先，其余按发布时间倒序），并取回动态里关联的赛事章程
  const fetchAnnouncements = async () => {
    try {
      const { data, error } = await supabase.from('announcements')
        .select('id, title, content, contest_id, is_pinned, created_at')
        .order('is_pinned', { ascending: false })
        .order('created_at', { ascending: false })
        .limit(50);
      if (error) throw error;
      const list = data || [];
      setAnnouncements(list);
      const ids = [...new Set(list.map(a => a.contest_id).filter(Boolean))];
      if (ids.length > 0) {
        const { data: cs } = await supabase.from('contests')
          .select('id, name, description, submission_deadline').in('id', ids);
        setLinkedContests(Object.fromEntries((cs || []).map(c => [c.id, c])));
      }
    } catch (err) {
      console.error('⚠️ 读取官方动态失败:', err);
    }
  };

  useEffect(() => {
    fetchSiteSettings();
    fetchAnnouncements();
    if (!isAdmin) {
      refreshUserMetadata();
    }
    
    const fetchModels = async () => {
      const { data } = await supabase.from('evaluation_models').select('id, name, description');
      if (data) {
        let filtered = isPro ? data : data.filter(m => m.name.includes('全景综合') || m.name.includes('首席专家'));
        setModels(filtered);
        const defaultModel = filtered.find(m => m.name.includes('首席专家'));
        if (defaultModel) setSelectedModelId(defaultModel.id);
        else if (filtered.length > 0) setSelectedModelId(filtered[0].id);
      }
    };
    fetchModels();
  }, [userRole, isPro, isAdmin]);

  useEffect(() => {
    if (activeContestId && session?.user?.id && !isAdmin) {
      fetchUserSubmissions();
      const submissionSubscription = supabase
        .channel('contest_changes')
        .on('postgres_changes', { event: '*', schema: 'public', table: 'contest_submissions', filter: `user_id=eq.${session.user.id}` }, () => fetchUserSubmissions())
        .subscribe();
      return () => supabase.removeChannel(submissionSubscription);
    }
  }, [activeContestId, session?.user?.id, fetchUserSubmissions, isAdmin]);

  // --- 3. 业务处理函数 ---

  // 处理报名信息提交
  const handleRegisterSubmit = async () => {
    if (!regForm.name.trim() || !regForm.phone.trim()) {
      return alert("请填写完整的姓名和联系电话，以便获奖后与您取得联系。");
    }
    if (!regForm.pen_name.trim()) {
      return alert("请填写展出署名（可以是笔名，也可以是真实姓名）。");
    }
    if (regForm.is_minor && !regForm.guardian_consent) {
      return alert("未满 18 岁的参赛者，须由监护人勾选确认声明后才能报名。");
    }
    if (regForm.is_minor && (!regForm.guardian_name.trim() || !regForm.guardian_phone.trim())) {
      return alert("未满 18 岁的参赛者须填写监护人姓名和联系电话。");
    }
    
    setIsUpdatingReg(true);
    try {
      // 🆕 D：手机号去重落库（同一手机号每届仅限一次，跨账号也拦）。
      //     归一化为纯数字，upsert 到本账号本届的报名行；若手机号已被【别的账号】占用，
      //     会触发 (contest_id, phone_norm) 唯一冲突(23505) → 友好拦截，不予报名。
      const phoneNorm = (regForm.phone || '').replace(/\D/g, '');
      if (!phoneNorm) { setIsUpdatingReg(false); return alert("请输入有效的联系电话。"); }

      const { error: regErr } = await supabase
        .from('contest_registrations')
        .upsert({
          user_id: session?.user?.id,
          contest_id: activeContestId,
          real_name: regForm.name,
          phone: regForm.phone,
          phone_norm: phoneNorm,
          pen_name: regForm.pen_name.trim(),
          region: regForm.region.trim() || null,
          is_minor: !!regForm.is_minor,
          guardian_name: regForm.is_minor ? regForm.guardian_name.trim() : null,
          guardian_phone: regForm.is_minor ? regForm.guardian_phone.trim() : null
        }, { onConflict: 'contest_id,user_id' });

      if (regErr) {
        if (regErr.code === '23505' || /duplicate|unique/i.test(regErr.message || '')) {
          setIsUpdatingReg(false);
          return alert("该手机号已在本届大赛报名，不能重复报名（每个手机号每届仅限一次）。");
        }
        throw regErr;
      }

      const updatedAgreedContests = [...(rawUserMetadata.agreed_contests || []), activeContestId];

      const { data, error } = await supabase.auth.updateUser({
        data: {
          real_name: regForm.name,
          pen_name: regForm.pen_name.trim(),
          gender: regForm.gender,
          phone: regForm.phone,
          region: regForm.region.trim(),
          agreed_contests: updatedAgreedContests
        }
      });

      if (error) throw error;

      setRawUserMetadata(data.user.user_metadata);
      setContestAuthor(prev => prev || regForm.pen_name.trim());
      setShowRegModal(false); // 提交成功，关闭弹窗，瞬间解锁上传大厅
    } catch (error) {
      alert("信息提交失败: " + error.message);
    } finally {
      setIsUpdatingReg(false);
    }
  };

  const removeContestImage = (index) => setContestImages(prev => prev.filter((_, i) => i !== index));
  const removeSelectedImage = (index) => {
    setSelectedImages(prev => {
      const next = prev.filter((_, i) => i !== index);
      setCurrentImagePage(p => Math.min(p, Math.max(0, next.length - 1)));
      return next;
    });
    setImageDimensions(prev => {
      const next = {};
      Object.entries(prev).forEach(([k, v]) => {
        const ki = parseInt(k);
        if (ki < index) next[ki] = v;
        else if (ki > index) next[ki - 1] = v;
      });
      return next;
    });
  };

  // 🚨 页序调整：页序直接决定 AI 的图文叙事评审
  const moveSelectedImage = (index, direction) => {
    const target = index + direction;
    setSelectedImages(prev => {
      if (target < 0 || target >= prev.length) return prev;
      const next = [...prev];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };

  const handleImageChange = useCallback((e) => {
    const files = Array.from(e.target.files);
    setSelectedImages(prev => {
      const newList = [...prev, ...files];
      if (newList.length > maxImageCount) {
        alert(`数量超限！当前账户最多允许上传 ${maxImageCount} 张图片。`);
        return prev; 
      }
      // 🚨 格式白名单：仅 JPG/PNG（MIME 与扩展名双重校验）
      const invalidFiles = validateImageFiles(files);
      if (invalidFiles.length > 0) {
        alert(`格式不支持！仅接受 JPG/PNG 格式。\n问题文件：${invalidFiles.map(f => f.name).join('、')}`);
        return prev;
      }
      const oversizedFiles = files.filter(f => f.size > maxImageSizeMB * 1024 * 1024);
      if (oversizedFiles.length > 0) {
        alert(`文件过大！单张不超过 ${maxImageSizeMB}MB。`);
        return prev;
      }
      return newList;
    });
  }, [maxImageCount, maxImageSizeMB]);
  
  const handleDocxChange = useCallback((e) => {
    if (e.target.files.length > 0) {
      const file = e.target.files[0];
      if (file.size > maxDocxSize) return alert(`文件过大！您当前账户状态最多上传 ${maxDocSizeDisplay} 的文档。`);
      setSelectedDocx(file);
    }
  }, [maxDocxSize, maxDocSizeDisplay]); 
  
  // 参赛配图大小上限：所有参赛者统一 10MB，不分身份（日常评审仍按身份区分）
  const CONTEST_IMAGE_MB = 10;

  const handleContestImageUpload = (e) => {
    const files = Array.from(e.target.files);
    // 🚨 格式白名单：仅 JPG/PNG（MIME 与扩展名双重校验）
    const invalidFiles = validateImageFiles(files);
    if (invalidFiles.length > 0) return alert(`格式不支持！仅接受 JPG/PNG 格式。\n问题文件：${invalidFiles.map(f => f.name).join('、')}`);
    const oversizedFiles = files.filter(f => f.size > CONTEST_IMAGE_MB * 1024 * 1024);
    if (oversizedFiles.length > 0) { e.target.value = ''; return alert(`文件过大！参赛配图不得超过 ${CONTEST_IMAGE_MB}MB。`); }
    // 本届征稿启事：每件作品必须且只配一幅图
    setContestImages(files.slice(0, 1));
    e.target.value = '';
  };

  const triggerEvaluation = async () => {
    const success = await evaluate({
      activeTab,
      workText,
      selectedImages,
      selectedDocx,
      imageType,
      selectedModelId,
      ai_declaration: aiDeclaration,
      page_format: imageType === 'picturebook' ? pageFormat : 'single'
    });
    setTimeout(refreshUserMetadata, 1500);
    if (success) {
      setWorkText('');
      setSelectedImages([]);
      setCurrentImagePage(0);
      setImageDimensions({});
      setSelectedDocx(null);
      setAiDeclaration('');
      setPageFormat('single');
    }
  };

  const submitContestWork = async () => {
    if (!contestTitle.trim()) return alert("请填写作品标题。");
    if (contestTitle.trim().length > 50) return alert("作品标题请控制在 50 字以内。");
    if (!contestAuthor.trim()) return alert("请填写文字作者署名。");
    if (contestImages.length !== 1) return alert("请上传 1 幅配图（每件作品必须且只配一幅图）。");
    if (!contestCharOk) return alert(`参赛正文须为 ${CONTEST_MIN_CHARS}–${CONTEST_MAX_CHARS} 字（不计空格与换行），当前 ${contestCharCount} 字。`);
    
    const hasExisting = userSubmissions.some(s => s.status !== 'invalid');
    if (hasExisting) return alert("您已经提交过参赛作品，每个账户限投一次。");

    // 🚨 M1：必须有明确的当前赛事 ID（= current_contest_id）。不再用硬编码兜底，
    //    否则 contest_id 与 current_contest_id 不符会被 RLS 直接拒、且上传出孤儿图。
    if (!activeContestId) return alert("当前没有正在进行的赛事，暂时无法提交，请稍后再试或联系管理员。");

    if (contestBlock) return alert("您的本届参赛资格已因内容违规被取消，不能再提交作品。");
    if (aiDeclaration !== 'yes' && aiDeclaration !== 'no') return alert("请先完成 AI 辅助创作声明。");

    setIsSubmitting(true);
    try {
      // 投稿统一经后端：后端校验资格与格式、做平台级内容拦截，通过后才保存配图并写入作品库
      const { data: { session: cur } } = await supabase.auth.getSession();
      const token = cur?.access_token;
      if (!token) throw new Error("登录已失效，请重新登录后再提交。");

      const form = new FormData();
      form.append('title', contestTitle.trim());
      form.append('author_name', contestAuthor.trim());
      form.append('illustrator_name', contestIllustrator.trim());
      form.append('text_content', contestText);
      form.append('ai_declaration', aiDeclaration);
      form.append('image', contestImages[0]);

      const resp = await fetch(`${API_BASE}/api/v1/contest/submit`, {
        method: 'POST',
        headers: { 'Authorization': `Bearer ${token}` },
        body: form,
      });
      let payload = null;
      try { payload = await resp.json(); } catch { payload = null; }

      if (!resp.ok) {
        const detail = payload?.detail;
        const code = detail?.code;
        const message = (typeof detail === 'string' ? detail : detail?.message) || `提交失败（${resp.status}），请稍后重试。`;
        if (code === 'content_blocked') {
          setContestBlock({ id: 'local', created_at: new Date().toISOString() });
          setContestText(''); setContestTitle(''); setContestIllustrator(''); setContestImages([]);
          alert("⛔ " + message);
          return;
        }
        if (code === 'duplicate') fetchUserSubmissions();
        alert("❌ " + message);
        return;
      }

      alert("🎉 提交成功！您的作品已封存并进入智能评审大阵，请在右侧追踪进度。");
      setContestText('');
      setContestTitle('');
      setContestIllustrator('');
      setContestImages([]);
      setAiDeclaration(''); // 提交成功后重置选项
      fetchUserSubmissions(); 
    } catch (error) {
      alert("❌ 提交失败：" + (error.message === 'Failed to fetch' ? '网络连接失败，请检查网络后重试。' : error.message));
    } finally {
      setIsSubmitting(false);
    }
  };

  const renderStatusBadge = (status) => {
    const badges = {
      pending: { label: '⏳ 待校验', color: '#94a3b8' },
      processing: { label: '🧠 评审中', color: '#4f46e5' },
      success: { label: '✅ 评审通过', color: '#10b981' },
      selected: { label: '🎉 评审通过', color: '#10b981' }, // 🚨 注意：即便是 selected 也只显示评审通过，绝不提前剧透入展信息
      rejected: { label: '🥀 遗憾落选', color: '#64748b' },
      invalid: { label: '❌ 未通过', color: '#ef4444' },
      content_blocked: { label: '⛔ 内容未通过·不予入围', color: '#b91c1c' }
    };
    const b = badges[status] || { label: status, color: '#374151' };
    return <span style={{ backgroundColor: b.color, color: 'white', padding: '4px 8px', borderRadius: '4px', fontSize: '11px', fontWeight: 'bold' }}>{b.label}</span>;
  };

  if (isAdmin) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '100vh', backgroundColor: '#0a0a0a', color: '#fff', fontFamily: 'monospace', padding: '20px', textAlign: 'center' }}>
        <div style={{ fontSize: '64px', marginBottom: '25px', animation: 'pulse 2s infinite' }}>🚧</div>
        <h2 style={{ color: '#ef4444', fontSize: '24px', fontWeight: 'bold', marginBottom: '15px', letterSpacing: '1px' }}>
          安全拦截：管理员账户禁止访问创作者终端
        </h2>
        <p style={{ color: '#9ca3af', fontSize: '14px', lineHeight: '1.8', maxWidth: '520px', marginBottom: '35px', textAlign: 'justify' }}>
          检测到您当前登录的是 NAL 全局管理账号。为确保分布式评审数据流与赛季总控大闸的绝对隔离，防止发生账户状态交叉污染，管理员身份已被限制在用户工作区之外。请移步至专属的中央调度台。
        </p>
        <div style={{ display: 'flex', gap: '20px' }}>
          <button 
            onClick={() => navigate('/admin')} 
            style={{ padding: '14px 30px', backgroundColor: '#4f46e5', color: '#fff', border: 'none', borderRadius: '8px', fontWeight: 'bold', cursor: 'pointer', fontSize: '14px', boxShadow: '0 4px 15px rgba(79, 70, 229, 0.3)' }}
          >
            🏛️ 前往中央管理台
          </button>
          <button 
            onClick={() => { supabase.auth.signOut(); window.location.reload(); }}
            style={{ padding: '14px 30px', backgroundColor: 'transparent', color: '#9ca3af', border: '1px solid #374151', borderRadius: '8px', fontWeight: 'bold', cursor: 'pointer', fontSize: '14px' }}
          >
            安全撤离并退出
          </button>
        </div>
      </div>
    );
  }

  const alreadySubmitted = userSubmissions.some(s => s.status !== 'invalid');
  const now = new Date();
  const isPastDeadline = submissionDeadline ? now > new Date(submissionDeadline) : false;
  const isContestBlocked = !!contestBlock;
  const canSubmitNew = isContestActive && isEligibleForContest && !alreadySubmitted && !isPastDeadline && !isContestBlocked;
  // 本届投过稿（含被拦截、不合格的）或已被取消资格的用户：投稿关闭后仍可进入"参赛作品与档案"查看状态，只是不能再投
  const hasContestRecord = userSubmissions.length > 0 || isContestBlocked;
  const showContestTab = (isContestActive && isEligibleForContest) || hasContestRecord;

  // 🚨 统一的「报名通道是否开放」判定：大闸开 + 有当前赛事 + 未过截稿。
  //    任一不满足即视为封闭，所有报名入口须置灰/隐藏，不得进入支付。
  const registrationOpen = isContestActive && !!activeContestId && !isPastDeadline;

  // 🚨 直达支付：从首页/登录页带着 ?intent=contestant 进入工作区的未获资格用户，
  //    在报名通道开放时自动跳转 Stripe 支付；支付完成后方由 Webhook 授予参赛资格并进入工作区。
  //    - 已是 contestant/pro（从 JWT 同步识别）不会触发，避免重复扣费；
  //    - 通道封闭（过截稿/大闸关）不触发，用户停留在动态页看到「报名已截止」；
  //    - 触发后清除 URL 上的 intent，支付取消返回 /dashboard 不会再次触发。
  const intentHandledRef = useRef(false);
  useEffect(() => {
    if (intentHandledRef.current || isAdmin) return;
    let intent = '';
    try { intent = new URLSearchParams(window.location.search).get('intent') || ''; } catch {}
    if (intent === 'contestant' && !isEligibleForContest && registrationOpen && !payLoading) {
      intentHandledRef.current = true;
      try { window.history.replaceState({}, '', '/dashboard'); } catch {}
      handlePayment('contestant');
    }
  }, [registrationOpen, isEligibleForContest, isAdmin, payLoading]);

  // 🌟 核心引擎显示策略：优先展示并消耗 Pro 额度
  const engineName = isPro ? "文学专业旗舰版" : 
                     (displayUsage.pro_credits > 0 ? "高级版 (优先消耗 Pro 额度)" : 
                     (isContestant ? "高级文学引擎" : "基础版"));

  // 🆕 v3 全量读取模式：仅校验整体故事说明（绘本必填，插画不要求）
  let isPictureBookValid = true;
  let warningMessage = "";

  if (activeTab === 'picturebook' && selectedImages.length > 0) {
    if (imageType === 'picturebook' && (!workText || workText.trim().length === 0)) {
      isPictureBookValid = false;
      warningMessage = `🚨 请在下方填写作品的【整体故事说明】（绘本必填，AI 将与故事还原结果进行比对分析）。`;
    }
  }

  return (
    <div style={styles.dashboard}>
      {/* 支付状态遮罩层 */}
      {payLoading && (
        <div style={styles.overlay}>
          <div style={styles.paymentModal}>
            <div style={styles.spinner}></div>
            <h3 style={{ margin: '20px 0 10px 0', color: '#111827' }}>正在连接支付网关...</h3>
            <button onClick={() => setPayLoading(false)} style={styles.cancelPayBtn}>返回</button>
          </div>
        </div>
      )}

      {/* 📜 赛事章程查看弹窗（官方动态中的赛事链接） */}
      {rulesModal && (
        <div style={styles.overlay} onClick={() => setRulesModal(null)}>
          <div style={{ backgroundColor: '#fff', borderRadius: '16px', width: '92%', maxWidth: '760px', maxHeight: '85vh', display: 'flex', flexDirection: 'column', textAlign: 'left', boxShadow: '0 20px 50px rgba(0,0,0,0.25)', boxSizing: 'border-box' }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '16px', padding: '24px 28px 16px', borderBottom: '1px solid #e5e7eb' }}>
              <div>
                <div style={{ fontSize: '13px', color: '#b45309', fontWeight: 'bold', marginBottom: '6px' }}>📜 赛事章程</div>
                <h3 style={{ margin: 0, fontSize: '22px', color: '#111827', lineHeight: 1.4 }}>{rulesModal.name || '赛事章程'}</h3>
                {rulesModal.submission_deadline && (
                  <div style={{ marginTop: '6px', fontSize: '13px', color: '#6b7280' }}>截稿日期：{String(rulesModal.submission_deadline).slice(0, 10)}</div>
                )}
              </div>
              <button onClick={() => setRulesModal(null)} style={{ background: 'none', border: 'none', fontSize: '26px', color: '#9ca3af', cursor: 'pointer', lineHeight: 1 }}>×</button>
            </div>
            <div style={{ padding: '20px 28px 28px', overflowY: 'auto', fontSize: '15px', lineHeight: 2, color: '#374151', whiteSpace: 'pre-wrap', textAlign: 'justify', wordBreak: 'break-word' }}>
              {rulesModal.description || '章程内容尚未发布。'}
            </div>
          </div>
        </div>
      )}

      {/* 注销账号确认弹窗 */}
      {showDeleteModal && (
        <div style={styles.overlay} onClick={closeDeleteModal}>
          <div style={{...styles.paymentModal, maxWidth: '480px', textAlign: 'left', padding: '32px', maxHeight: '90vh', overflowY: 'auto', boxSizing: 'border-box'}} onClick={e => e.stopPropagation()}>
            <h3 style={{ margin: '0 0 16px 0', color: '#b91c1c', fontSize: '20px' }}>⚠️ 注销账号</h3>
            <p style={{ fontSize: '14px', color: '#374151', lineHeight: '1.7', margin: '0 0 12px' }}>注销后账号将<strong>立即永久删除，无法恢复</strong>：</p>
            <ul style={{ fontSize: '13px', color: '#4b5563', lineHeight: '1.8', paddingLeft: '20px', margin: '0 0 16px' }}>
              <li>参赛作品、参赛配图和报名信息一并删除，已入展的作品也会从展厅撤下；</li>
              <li>评审时上传的图片一并删除；</li>
              <li>尚未使用的付费权益（Pro 会员、加油包额度等）一并作废，<strong>不予退款</strong>；</li>
              <li>支付记录由支付服务商 Stripe 依法保留，本平台无法删除。</li>
            </ul>
            <div style={{ fontSize: '12px', color: '#92400e', background: '#fffbeb', border: '1px solid #fde68a', borderRadius: '8px', padding: '10px 12px', marginBottom: '18px', lineHeight: '1.6' }}>
              如您的 Pro 会员开通未满 3 天且未使用任何评审服务，可先发邮件至 info@nal-ai.org 申请全额退款，退款完成后再注销。
            </div>
            <label style={styles.regLabel}>登录密码</label>
            <input type="password" style={{...styles.regInput, marginBottom: '14px'}} value={delPassword} onChange={e => setDelPassword(e.target.value)} autoComplete="current-password" />
            <label style={styles.regLabel}>请输入“注销”二字确认</label>
            <input type="text" style={styles.regInput} value={delConfirm} onChange={e => setDelConfirm(e.target.value)} placeholder="注销" />
            <div style={{ display: 'flex', gap: '12px', marginTop: '24px' }}>
              <button onClick={closeDeleteModal} disabled={delBusy} style={{...styles.cancelPayBtn, flex: 1}}>取消</button>
              <button
                onClick={handleDeleteAccount}
                disabled={delBusy || delConfirm.trim() !== '注销' || !delPassword}
                style={{ flex: 1, padding: '12px', border: 'none', borderRadius: '8px', fontWeight: 'bold', color: '#fff',
                  backgroundColor: (delBusy || delConfirm.trim() !== '注销' || !delPassword) ? '#fca5a5' : '#dc2626',
                  cursor: (delBusy || delConfirm.trim() !== '注销' || !delPassword) ? 'not-allowed' : 'pointer' }}
              >
                {delBusy ? '正在注销…' : '永久注销'}
              </button>
            </div>
          </div>
        </div>
      )}

      {showRegModal && (
        <div style={styles.overlay}>
          <div style={{...styles.paymentModal, maxWidth: '550px', textAlign: 'left', padding: '35px', maxHeight: '90vh', overflowY: 'auto', boxSizing: 'border-box'}}>
            <h3 style={{ margin: '0 0 20px 0', color: '#111827', borderBottom: '1px solid #e5e7eb', paddingBottom: '15px', fontSize: '20px' }}>
              📝 完善报名信息与参赛声明
            </h3>
            
            <div style={{ marginBottom: '16px' }}>
              <label style={styles.regLabel}>真实姓名 <span style={{color: '#ef4444'}}>*</span></label>
              <input type="text" style={styles.regInput} value={regForm.name} onChange={e => setRegForm({...regForm, name: e.target.value})} placeholder="仅用于发奖核实身份，不公开" />
            </div>

            <div style={{ marginBottom: '16px' }}>
              <label style={styles.regLabel}>展出署名 <span style={{color: '#ef4444'}}>*</span></label>
              <input type="text" style={styles.regInput} value={regForm.pen_name} maxLength={40} onChange={e => setRegForm({...regForm, pen_name: e.target.value})} placeholder="展厅与杂志上显示的名字，可填笔名或真实姓名" />
            </div>
            
            <div style={{ marginBottom: '20px', display: 'flex', gap: '15px' }}>
              <div style={{ flex: 1 }}>
                <label style={styles.regLabel}>性别</label>
                <select style={styles.regInput} value={regForm.gender} onChange={e => setRegForm({...regForm, gender: e.target.value})}>
                  <option value="保密">保密</option>
                  <option value="男">男</option>
                  <option value="女">女</option>
                </select>
              </div>
              <div style={{ flex: 2 }}>
                <label style={styles.regLabel}>联系电话 <span style={{color: '#ef4444'}}>*</span></label>
                <input type="tel" style={styles.regInput} value={regForm.phone} onChange={e => setRegForm({...regForm, phone: e.target.value})} placeholder="非常重要，用于入围与发奖联系" />
              </div>
            </div>

            <div style={{ marginBottom: '16px' }}>
              <label style={styles.regLabel}>国家/地区</label>
              <input type="text" style={styles.regInput} value={regForm.region} maxLength={40} onChange={e => setRegForm({...regForm, region: e.target.value})} placeholder="选填，例如：中国上海、加拿大安大略省" />
            </div>

            <label style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: regForm.is_minor ? '12px' : '20px', fontSize: '13px', color: '#1f2937', cursor: 'pointer', userSelect: 'none' }}>
              <input type="checkbox" checked={regForm.is_minor} onChange={e => setRegForm({...regForm, is_minor: e.target.checked})} style={{ transform: 'scale(1.2)', cursor: 'pointer' }} />
              我未满 18 岁（须在监护人同意下参赛，奖金向监护人发放）
            </label>
            {regForm.is_minor && (
              <div style={{ marginBottom: '20px', display: 'flex', gap: '15px' }}>
                <div style={{ flex: 1 }}>
                  <label style={styles.regLabel}>监护人姓名 <span style={{color: '#ef4444'}}>*</span></label>
                  <input type="text" style={styles.regInput} value={regForm.guardian_name} onChange={e => setRegForm({...regForm, guardian_name: e.target.value})} />
                </div>
                <div style={{ flex: 1 }}>
                  <label style={styles.regLabel}>监护人电话 <span style={{color: '#ef4444'}}>*</span></label>
                  <input type="tel" style={styles.regInput} value={regForm.guardian_phone} onChange={e => setRegForm({...regForm, guardian_phone: e.target.value})} />
                </div>
              </div>
            )}
            {regForm.is_minor && (
              <label style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', marginBottom: '20px', padding: '12px', background: '#fffbeb', border: '1px solid #fde68a', borderRadius: '8px', fontSize: '13px', color: '#78350f', cursor: 'pointer', userSelect: 'none', lineHeight: '1.6' }}>
                <input type="checkbox" checked={regForm.guardian_consent} onChange={e => setRegForm({...regForm, guardian_consent: e.target.checked})} style={{ marginTop: '3px', transform: 'scale(1.2)', cursor: 'pointer' }} />
                <span><strong>监护人确认（须由监护人勾选）</strong>：我是上述参赛者的父母或法定监护人，已阅读并同意《参赛规则》和《隐私政策》，同意孩子参加本届比赛、提交作品并署名展出；获奖奖金向我发放。</span>
              </label>
            )}

            <label style={styles.regLabel}>大赛参赛规则与版权声明</label>
            <div style={styles.rulesBox}>
              <p>1. <strong>原创与未发表</strong>：参赛作品的文字与配图须为本人（或合作者）原创、未公开发表，严禁抄袭、洗稿或剽窃。因侵权引发的纠纷与法律责任由参赛者承担。</p>
              <p>2. <strong>如实声明 AI 辅助</strong>：投稿时须如实声明是否使用 AI 工具辅助。系统查出 AI 生成痕迹而声明不符的，取消本届参赛资格。</p>
              <p>3. <strong>版权与使用授权</strong>：作品著作权（含署名权）归作者所有。投稿即同意新艺文社为本届评审、在线展厅展出及相关宣传署名使用作品；在线杂志刊登另行征得作者同意。</p>
              <p>4. <strong>每账号限投一件</strong>：每个账号每届限投 1 件作品，提交后不可撤回或修改，请确认为最终版本再提交。</p>
              <p>5. <strong>取消资格</strong>：提交时系统会进行内容安全检查，未通过平台内容审核的，本届取消参赛资格、不能再投稿。抄袭、已发表或 AI 声明不实的作品，一经查实即取消资格，已发放的奖金将追回。未尽事宜以本届征稿启事、参赛规则与服务条款为准。</p>
            </div>

            <label style={{ display: 'flex', alignItems: 'flex-start', gap: '10px', marginTop: '20px', fontSize: '13px', cursor: 'pointer', color: '#1f2937', userSelect: 'none' }}>
              <input type="checkbox" checked={regForm.agreed} onChange={e => setRegForm({...regForm, agreed: e.target.checked})} style={{ marginTop: '2px', transform: 'scale(1.2)', cursor: 'pointer' }} />
              <span style={{ lineHeight: '1.5' }}>我已仔细阅读并完全理解、同意上述《NAL Collective 参赛规则与版权声明》。</span>
            </label>

            <div style={{ display: 'flex', gap: '12px', marginTop: '30px' }}>
              <button onClick={() => setShowRegModal(false)} style={{...styles.cancelPayBtn, flex: 1}}>取消返回</button>
              <button 
                onClick={handleRegisterSubmit} 
                disabled={isUpdatingReg || !regForm.agreed} 
                style={{...styles.submitBtn, flex: 2, padding: '12px', backgroundColor: (!regForm.agreed || isUpdatingReg) ? '#94a3b8' : '#4f46e5', cursor: (!regForm.agreed || isUpdatingReg) ? 'not-allowed' : 'pointer', marginTop: 0}}
              >
                {isUpdatingReg ? '信息提交中...' : '确认同意并前往上传大厅'}
              </button>
            </div>
          </div>
        </div>
      )}

      <aside style={styles.sidebar}>
        <div>
          <div style={styles.sidebarHeader} onClick={() => window.location.reload()}>
            <img src={logo} alt="NAL Logo" style={styles.sidebarLogoImg} />
            <h2 style={styles.logo}>NAL Collective</h2>
          </div>
          <nav style={styles.nav}>
            {(isContestActive || announcements.length > 0) && (
              <button onClick={() => setActiveTab('dynamics')} style={activeTab === 'dynamics' ? {...styles.navActive, backgroundColor: '#b45309'} : { ...styles.navBtn, color: '#fbbf24' }}>
                🔥 大赛官方动态
              </button>
            )}
            
            <button onClick={() => setActiveTab('guide')} style={activeTab === 'guide' ? styles.navActive : styles.navBtn}>💡 创作指导</button>
            <button onClick={() => setActiveTab('text')} style={activeTab === 'text' ? styles.navActive : styles.navBtn}>📝 文字评审</button>
            <button onClick={() => setActiveTab('picturebook')} style={activeTab === 'picturebook' ? styles.navActive : styles.navBtn}>🎨 绘本插画</button>
            <button onClick={() => navigate('/gallery', { state: { from: 'dashboard' } })} style={{...styles.navBtn, border: '1px solid #4b5563', marginTop: '10px', color: '#fff'}}>🏛️ 访问文学展厅</button>
            
            {showContestTab && (
              <button 
                onClick={() => setActiveTab('contest')} 
                style={activeTab === 'contest' ? { ...styles.navActive, backgroundColor: '#4f46e5', marginTop: '10px' } : { ...styles.navBtn, color: '#818cf8', marginTop: '10px' }}
              >
                🏆 参赛作品与档案
              </button>
            )}
          </nav>
        </div>
        
        <div style={{ marginTop: 'auto' }}>
          <div style={styles.upgradeBox}>
            <h4 style={styles.upgradeTitle}>{isContestActive ? (contestName || "NAL官方征文大赛") : "NAL 专属资源中心"}</h4>
            {isContestActive && (
              (isContestant || isPro) ? (
                <div style={{ color: '#10b981', fontSize: '12px', marginBottom: '10px', textAlign: 'center', fontWeight: 'bold' }}>✅ 已获参赛资格</div>
              ) : registrationOpen ? (
                <button onClick={() => handlePayment('contestant')} style={styles.payBtn}>🚀 立即报名</button>
              ) : (
                <div style={{ color: '#94a3b8', fontSize: '12px', marginBottom: '10px', textAlign: 'center', fontWeight: 'bold', background: 'rgba(148,163,184,0.12)', padding: '8px', borderRadius: '8px' }}>🛑 本届报名已截止</div>
              )
            )}
            {(!isPro && usage.flash <= 0 && usage.pro_credits <= 0) && (
              <button onClick={() => handlePayment('addon')} style={styles.addonBtn}>🔋 购买资源加油包</button>
            )}
            {!isPro && (
              <button onClick={() => handlePayment('pro')} style={styles.proBtn}>✨ 升级专业会员</button>
            )}
            {isPro && (
              <div style={{ fontSize: '12px', color: '#c4b5fd', textAlign: 'center', lineHeight: 1.7, marginTop: '6px' }}>
                {appMeta.expiry_date && <>Pro 有效期至 {String(appMeta.expiry_date).slice(0, 10)}<br /></>}
                本期已使用 {usage.pro_eval_count} 次
                {proRefundDeadline && usage.pro_eval_count === 0 && (
                  <div style={{ color: '#9ca3af', marginTop: '4px' }}>
                    开通 3 天内未使用任何评审服务可申请全额退款（截至 {proRefundDeadline}）
                  </div>
                )}
              </div>
            )}
          </div>
                    
          <div style={styles.userSection}>
            <div style={styles.roleLabel}>{session?.user?.email || '加载中...'}</div>
            <button onClick={() => supabase.auth.signOut()} style={styles.logoutBtn}>退出登录</button>
            <button onClick={() => setShowDeleteModal(true)} style={{ width: '100%', marginTop: '8px', background: 'none', border: 'none', color: '#9ca3af', fontSize: '12px', cursor: 'pointer', textDecoration: 'underline' }}>注销账号</button>
          </div>
        </div>
      </aside>

      <main style={styles.main}>
        <div style={styles.header}>
          <h2 style={{ margin: '0', fontSize: '20px', color: '#111827', fontWeight: 'bold' }}>
            {activeTab === 'dynamics' && '🔥 大赛官方动态'}
            {activeTab === 'contest' && '🏆 参赛作品与进度'}
            {activeTab === 'guide' && '💡 创作指导'}
            {activeTab === 'text' && '📝 文字评审'}
            {activeTab === 'picturebook' && '🎨 绘本插画'}
          </h2>

          <div style={styles.statusRow}>
             <div style={styles.statusItem}>
               <span style={styles.statusLabel}>当前引擎</span>
               <span style={styles.statusValue}>{engineName}</span>
             </div>
             {isPro ? (
               <>
                 <div style={styles.statusItem}>
                   <span style={styles.statusLabel}>Pro 额度</span>
                   <span style={styles.statusValue}>无限</span>
                 </div>
                 <div style={styles.statusItem}>
                   <span style={styles.statusLabel}>本期已使用</span>
                   <span style={styles.statusValue}>{usage.pro_eval_count} 次</span>
                 </div>
               </>
             ) : (isContestant || hasAddon) ? (
               <>
                 <div style={styles.statusItem}>
                   <span style={styles.statusLabel}>Flash 剩余</span>
                   <span style={styles.statusValue}>{displayUsage.flash}</span>
                 </div>
                <div style={styles.statusItem}>
                   <span style={styles.statusLabel}>Pro 额度剩余</span>
                   <span style={styles.statusValue}>{displayUsage.pro_credits}</span>
                 </div>
               </>
             ) : (
               <div style={styles.statusItem}>
                 <span style={styles.statusLabel}>Flash 剩余</span>
                 <span style={styles.statusValue}>{displayUsage.flash}</span>
               </div>
             )}
          </div>
        </div>

        <div style={styles.content}>
          {activeTab === 'dynamics' ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', textAlign: 'left' }}>
              {/* 当前赛事：只显示信息，章程以链接形式查看（报名、投稿入口在左侧栏） */}
              {isContestActive && activeContestId && (
                <div style={{ padding: '28px 32px', borderRadius: '16px', background: 'linear-gradient(145deg, #111827 0%, #1f2937 100%)', border: '1px solid #374151', color: '#f3f4f6', boxShadow: '0 10px 30px rgba(0,0,0,0.1)' }}>
                  <div style={{ display: 'inline-block', padding: '4px 12px', background: isPastDeadline ? '#64748b' : '#ef4444', color: '#fff', fontSize: '12px', fontWeight: 'bold', borderRadius: '6px', marginBottom: '14px' }}>
                    {isPastDeadline ? '🛑 已截稿 · 评审进行中' : '🔥 本届赛事 · 征稿进行中'}
                  </div>
                  <h2 style={{ fontSize: '26px', color: '#fbbf24', margin: '0 0 10px 0', fontWeight: '900', lineHeight: 1.4 }}>
                    {contestName || 'NAL 年度文学大赏'}
                  </h2>
                  {submissionDeadline && (
                    <div style={{ fontSize: '14px', color: '#9ca3af', marginBottom: '16px' }}>截稿日期：{String(submissionDeadline).slice(0, 10)}</div>
                  )}
                  <button
                    onClick={() => setRulesModal({ id: activeContestId, name: contestName, description: contestDescription, submission_deadline: submissionDeadline })}
                    style={{ background: 'none', border: 'none', padding: 0, color: '#93c5fd', fontSize: '15px', fontWeight: 'bold', cursor: 'pointer', textDecoration: 'underline', textUnderlineOffset: '4px' }}
                  >
                    📜 查看赛事章程 →
                  </button>
                </div>
              )}

              {/* 动态消息列表 */}
              <div>
                <h3 style={{ margin: '4px 0 12px 0', fontSize: '17px', color: '#111827' }}>📰 最新动态</h3>
                {announcements.length === 0 ? (
                  <div style={{ padding: '40px 20px', textAlign: 'center', color: '#9ca3af', background: '#f9fafb', border: '1px dashed #e5e7eb', borderRadius: '12px', fontSize: '14px' }}>
                    暂无动态消息
                  </div>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                    {announcements.map(a => {
                      const lc = a.contest_id ? (linkedContests[a.contest_id] || (a.contest_id === activeContestId ? { id: activeContestId, name: contestName, description: contestDescription, submission_deadline: submissionDeadline } : null)) : null;
                      return (
                        <article key={a.id} style={{ background: '#fff', border: a.is_pinned ? '1px solid #fcd34d' : '1px solid #e5e7eb', borderRadius: '12px', padding: '20px 24px', boxShadow: '0 1px 3px rgba(0,0,0,0.04)' }}>
                          <div style={{ display: 'flex', alignItems: 'baseline', gap: '10px', flexWrap: 'wrap', marginBottom: '8px' }}>
                            {a.is_pinned && <span style={{ fontSize: '12px', fontWeight: 'bold', color: '#b45309', background: '#fef3c7', padding: '2px 8px', borderRadius: '4px' }}>置顶</span>}
                            <h4 style={{ margin: 0, fontSize: '17px', color: '#111827', lineHeight: 1.5 }}>{a.title}</h4>
                            <span style={{ fontSize: '13px', color: '#9ca3af', marginLeft: 'auto' }}>{new Date(a.created_at).toLocaleDateString('zh-CN')}</span>
                          </div>
                          {a.content && (
                            <div style={{ fontSize: '15px', lineHeight: 1.9, color: '#374151', whiteSpace: 'pre-wrap', textAlign: 'justify', wordBreak: 'break-word' }}>{a.content}</div>
                          )}
                          {lc && (
                            <button
                              onClick={() => setRulesModal(lc)}
                              style={{ marginTop: '10px', background: 'none', border: 'none', padding: 0, color: '#4f46e5', fontSize: '14px', fontWeight: 'bold', cursor: 'pointer', textDecoration: 'underline', textUnderlineOffset: '4px' }}
                            >
                              📜 查看《{lc.name}》赛事章程 →
                            </button>
                          )}
                        </article>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          ) : activeTab === 'contest' ? (
            <div style={{ display: 'flex', flexDirection: 'row', gap: '2%', alignItems: 'flex-start' }}>
              
              <div style={{...styles.reportBox, width: '68%', boxSizing: 'border-box', padding: '30px', margin: 0 }}>
                {/* 拦截1：未获取资格、未开赛或已提交 */}
                {!canSubmitNew ? (
                  <div style={{ textAlign: 'center', padding: '80px 20px', backgroundColor: '#f8fafc', borderRadius: '12px', border: '2px dashed #cbd5e1' }}>
                    <div style={{ fontSize: '48px', marginBottom: '20px' }}>🔒</div>
                    <h3 style={{ color: '#1e293b', marginBottom: '15px', fontSize: '20px' }}>
                      {isContestBlocked ? '本届参赛资格已取消'
                        : alreadySubmitted ? '作品已提交'
                        : !isContestActive ? '当前赛季未开放'
                        : (!isEligibleForContest ? '您未获得参赛资格' : '本届征稿通道已关闭')}
                    </h3>
                    <p style={{ color: '#64748b', fontSize: '15px', lineHeight: '1.8', maxWidth: '400px', margin: '0 auto' }}>
                      {isContestBlocked
                        ? '您提交的作品未能通过平台的内容审核。依据参赛规则，本届参赛资格已取消，不能再提交作品。如您认为这是误判，请发邮件至 info@nal-ai.org 说明情况。'
                        : alreadySubmitted
                        ? ((isContestActive && !isPastDeadline)
                          ? '您的作品已提交，不能修改或重复投稿。请在右侧关注评审进度。'
                          : '本届投稿通道已关闭。您的作品已提交，请在右侧查看评审状态。')
                        : !isContestActive
                        ? '本届投稿通道已关闭。'
                        : (!isEligibleForContest
                          ? '请点击左侧栏下方的“立即报名”获取本届赛事的参赛资格。'
                          : '截稿时间已过，投稿通道已关闭。')}
                    </p>
                  </div>
                ) : 
                
                /* 拦截2：有参赛资格，但尚未同意【本届规则】。展示报名引导卡片 */
                !hasAgreedToCurrentContest ? (
                  <div style={{ textAlign: 'center', padding: '60px 20px', backgroundColor: '#f0f9ff', borderRadius: '12px', border: '2px dashed #bae6fd' }}>
                    <div style={{ fontSize: '48px', marginBottom: '20px' }}>✍️</div>
                    <h3 style={{ color: '#0369a1', marginBottom: '15px', fontSize: '20px' }}>
                      最后一步：完善报名信息并确认规则
                    </h3>
                    <p style={{ color: '#0c4a6e', fontSize: '15px', lineHeight: '1.8', maxWidth: '450px', margin: '0 auto 30px auto' }}>
                      系统检测到您已获得本届大赛的参选资格。在正式解锁上传大厅之前，我们需要您登记联系方式，并确认大赛的版权与原创声明。
                    </p>
                    <button 
                      onClick={() => setShowRegModal(true)} 
                      style={{ padding: '14px 32px', backgroundColor: '#0284c7', color: '#fff', border: 'none', borderRadius: '8px', fontWeight: 'bold', cursor: 'pointer', fontSize: '15px', boxShadow: '0 4px 10px rgba(2, 132, 199, 0.3)' }}
                    >
                      📝 立即填写报名信息
                    </button>
                  </div>
                ) : 

                /* 拦截3：已同意规则，一切就绪，展示正式上传大厅 */
                (
                  <>
                    <div style={{ marginBottom: '20px' }}>
                      <label style={{ display: 'block', fontSize: '14px', fontWeight: 'bold', color: '#374151', marginBottom: '8px' }}>作品标题 <span style={{color: '#ef4444'}}>*</span></label>
                      <input type="text" style={styles.regInput} value={contestTitle} maxLength={50}
                        onChange={e => setContestTitle(e.target.value)} placeholder="不计入正文字数，50 字以内" />
                      <div style={{ display: 'flex', gap: '15px', marginTop: '15px' }}>
                        <div style={{ flex: 1 }}>
                          <label style={{ display: 'block', fontSize: '14px', fontWeight: 'bold', color: '#374151', marginBottom: '8px' }}>文字作者署名 <span style={{color: '#ef4444'}}>*</span></label>
                          <input type="text" style={styles.regInput} value={contestAuthor} maxLength={40}
                            onChange={e => setContestAuthor(e.target.value)} placeholder="展厅展出时显示的名字" />
                        </div>
                        <div style={{ flex: 1 }}>
                          <label style={{ display: 'block', fontSize: '14px', fontWeight: 'bold', color: '#374151', marginBottom: '8px' }}>插画作者署名</label>
                          <input type="text" style={styles.regInput} value={contestIllustrator} maxLength={40}
                            onChange={e => setContestIllustrator(e.target.value)} placeholder="与文字作者相同可不填" />
                        </div>
                      </div>
                    </div>

                    <div style={{ marginTop: '0px' }}>
                      <label style={{ display: 'block', fontSize: '14px', fontWeight: 'bold', color: '#374151', marginBottom: '8px' }}>作品正文（800–1000 字，不计空格与换行）</label>
                      <textarea 
                        style={{ ...styles.textarea, height: '380px', width: '100%', boxSizing: 'border-box', backgroundColor: '#f9fafb', resize: 'none' }}
                        placeholder="在此粘贴您的参赛作品文字内容..."
                        value={contestText}
                        onChange={(e) => setContestText(e.target.value)}
                      />
                      <div style={{ textAlign: 'right', fontSize: '12px', color: contestCharCount === 0 ? '#94a3b8' : (contestCharOk ? '#10b981' : '#ef4444'), marginTop: '5px' }}>
                        {contestCharCount} 字（要求 {CONTEST_MIN_CHARS}–{CONTEST_MAX_CHARS} 字）
                        {contestCharCount > CONTEST_MAX_CHARS && `，超出 ${contestCharCount - CONTEST_MAX_CHARS} 字`}
                        {contestCharCount > 0 && contestCharCount < CONTEST_MIN_CHARS && `，还差 ${CONTEST_MIN_CHARS - contestCharCount} 字`}
                      </div>
                    </div>

                    <div style={{ marginTop: '20px' }}>
                      <label style={{ display: 'block', fontSize: '14px', fontWeight: 'bold', color: '#374151', marginBottom: '10px' }}>
                        作品配图 (必须且只配 1 幅，JPG/PNG，不超过 <strong>{CONTEST_IMAGE_MB}MB</strong>)
                      </label>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                        {contestImages.map((file, index) => (
                          <div key={index} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '10px 15px', backgroundColor: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: '8px' }}>
                            <span style={{ fontSize: '13px', color: '#166534', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '80%' }}>
                              🖼️ {file.name} ({(file.size / 1024 / 1024).toFixed(1)}MB)
                            </span>
                            <button onClick={() => removeContestImage(index)} style={{ background: 'none', border: 'none', color: '#ef4444', cursor: 'pointer', fontSize: '12px', fontWeight: 'bold' }}>移除</button>
                          </div>
                        ))}
                        {contestImages.length < 1 && (
                          <div style={{...styles.uploadArea, padding: '15px'}}>
                            <input type="file" id="c-img" hidden accept={IMAGE_ACCEPT_ATTR} onChange={handleContestImageUpload} />
                            <label htmlFor="c-img" style={{...styles.uploadBtn, fontSize: '13px'}}>➕ 上传配图</label>
                          </div>
                        )}
                      </div>
                    </div>

                    {/* 🚨 参赛作品专属 AI 声明 (带强烈警告样式) */}
                    <div style={{ marginTop: '20px', padding: '15px', backgroundColor: '#fef2f2', borderRadius: '8px', border: '1px solid #fecaca' }}>
                      <label style={{ display: 'block', fontSize: '14px', fontWeight: 'bold', color: '#991b1b', marginBottom: '10px' }}>
                        🚨 参赛诚信与 AI 辅助声明 <span style={{ color: '#ef4444' }}>* (必选)</span>
                      </label>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px', fontSize: '13px', color: '#7f1d1d' }}>
                        <label style={{ display: 'flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}>
                          <input type="radio" name="contest_ai_dec" checked={aiDeclaration === 'no'} onChange={() => setAiDeclaration('no')} style={{ cursor: 'pointer' }} />
                          <span>我郑重声明：本作品为纯人类原创，未使用任何 AI 工具。（若被检测出高度 AI 生成，直接落选）</span>
                        </label>
                        <label style={{ display: 'flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}>
                          <input type="radio" name="contest_ai_dec" checked={aiDeclaration === 'yes'} onChange={() => setAiDeclaration('yes')} style={{ cursor: 'pointer' }} />
                          <span>我如实声明：本作品在创作过程中使用了 AI 工具进行辅助/润色。（允许适度辅助，拒绝全篇代写）</span>
                        </label>
                      </div>
                    </div>

                    <button 
                      onClick={submitContestWork} 
                      disabled={isSubmitting || aiDeclaration === ''} 
                      style={{ ...styles.submitBtn, width: '100%', marginTop: '30px', backgroundColor: (isSubmitting || aiDeclaration === '') ? '#94a3b8' : '#4f46e5', cursor: (isSubmitting || aiDeclaration === '') ? 'not-allowed' : 'pointer' }}
                    >
                      {isSubmitting ? "正在进行内容安全检查并提交，约需 10–60 秒，请勿关闭页面..." : (aiDeclaration === '' ? "⛔ 请先勾选上方 AI 声明" : "📤 确认提交参赛作品")}
                    </button>
                  </>
                )}
              </div>

              <div style={{...styles.reportBox, width: '30%', boxSizing: 'border-box', padding: '20px', margin: 0, backgroundColor: '#f8fafc' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '15px' }}>
                  <h4 style={{ margin: 0, color: '#334155', fontSize: '14px' }}>📊 本届战绩档案</h4>
                  <div style={{ width: '8px', height: '8px', borderRadius: '50%', backgroundColor: '#10b981', animation: 'pulse 2s infinite' }}></div>
                </div>

                {userSubmissions.length === 0 ? (
                  <p style={{fontSize: '12px', color: '#94a3b8', textAlign: 'center', padding: '20px 0'}}>暂无记录</p>
                ) : (
                  <div style={{display: 'flex', flexDirection: 'column', gap: '10px'}}>
                    {userSubmissions.map(sub => {
                      // 🚨 核心大闸逻辑：只有在作品被人工或AI标记为可展出，并且全局展厅开关开启时，才显示“成功入展”！
                      const isActuallyExhibited = (sub.exhibition_ready || sub.is_manual_recommended) && isGalleryActive;
                      return (
                        <div key={sub.id} style={{padding: '12px', background: 'white', borderRadius: '8px', border: '1px solid #e2e8f0', boxShadow: '0 2px 4px rgba(0,0,0,0.02)'}}>
                          <div style={{display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px'}}>
                            <span style={{fontSize: '11px', color: '#94a3b8'}}>{new Date(sub.created_at).toLocaleDateString()}</span>
                            {isActuallyExhibited ? (
                              <span style={{ backgroundColor: '#fbbf24', color: '#78350f', padding: '4px 8px', borderRadius: '4px', fontSize: '11px', fontWeight: 'bold', border: '1px solid #f59e0b' }}>
                                🏆 成功入展
                              </span>
                            ) : (
                              renderStatusBadge(sub.status)
                            )}
                          </div>
                          <div style={{fontSize: '11px', fontWeight: 'bold', color: '#1e293b', fontFamily: 'monospace'}}>ID: {sub.id.substring(0,8)}</div>
                          
                          {(sub.status === 'success' || sub.status === 'selected') && sub.ai_total_score > 0 && (
                            <div style={{fontSize: '12px', color: '#10b981', marginTop: '6px', fontWeight: 'bold'}}>评分: {sub.ai_total_score.toFixed(1)}</div>
                          )}
                          {sub.status === 'rejected' && sub.ai_total_score > 0 && (
                            <div style={{fontSize: '12px', color: '#64748b', marginTop: '6px', fontWeight: 'bold'}}>评分: {sub.ai_total_score.toFixed(1)}</div>
                          )}
                          {sub.status === 'invalid' && sub.error_msg && (
                            <div style={{fontSize: '10px', color: '#ef4444', marginTop: '6px', lineHeight: '1.4'}}>⚠️ {sub.error_msg}</div>
                          )}
                          {sub.status === 'content_blocked' && sub.error_msg && (
                            <div style={{fontSize: '10px', color: '#b91c1c', marginTop: '6px', lineHeight: '1.4', whiteSpace: 'pre-wrap'}}>{sub.error_msg}</div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
                
                <button 
                  onClick={fetchUserSubmissions} 
                  disabled={isRefreshing}
                  style={{marginTop: '15px', width: '100%', padding: '8px', background: '#fff', border: '1px solid #cbd5e1', borderRadius: '6px', fontSize: '11px', cursor: 'pointer', color: '#64748b'}}
                >
                  {isRefreshing ? "同步中..." : "🔄 刷新状态"}
                </button>
              </div>
            </div>
          ) : (
            <div style={{ ...styles.reportBox, margin: 0 }}>
              <div style={{ display: 'flex', gap: '20px', marginBottom: '25px', backgroundColor: '#f8fafc', padding: '16px', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
                {activeTab !== 'picturebook' && (
                  <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <label style={{ fontSize: '13px', fontWeight: 'bold', color: '#475569' }}>💡 选择专家模型</label>
                    <select value={selectedModelId} onChange={(e) => setSelectedModelId(e.target.value)} style={{ padding: '10px', borderRadius: '6px', border: '1px solid #cbd5e1', backgroundColor: 'white', color: '#1e293b', outline: 'none', cursor: 'pointer' }}>
                      {models.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
                    </select>
                    {(() => {
                      const currentModel = models.find(m => m.id === selectedModelId);
                      if (currentModel && currentModel.description) {
                        return (
                          <div style={styles.descCard}>
                            <strong style={styles.descTitle}>📜 学术底色：</strong>
                            <p style={styles.descText}>{currentModel.description}</p>
                          </div>
                        );
                      }
                      return null;
                    })()}
                  </div>
                )}

                {activeTab === 'picturebook' && (
                  <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <label style={{ fontSize: '13px', fontWeight: 'bold', color: '#475569' }}>🎨 选择插画类型</label>
                    <select value={imageType} onChange={(e) => { setImageType(e.target.value); if (e.target.value === 'illustration') setPageFormat('single'); }} style={{ padding: '10px', borderRadius: '6px', border: '1px solid #cbd5e1', backgroundColor: 'white', color: '#1e293b', outline: 'none', cursor: 'pointer' }}>
                      <option value="picturebook">绘本分镜分析</option>
                      <option value="illustration">单幅插画审美</option>
                    </select>
                  </div>
                )}

                {activeTab === 'picturebook' && imageType === 'picturebook' && (
                  <div style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <label style={{ fontSize: '13px', fontWeight: 'bold', color: '#475569' }}>📐 图片格式</label>
                    <select value={pageFormat} onChange={(e) => setPageFormat(e.target.value)} style={{ padding: '10px', borderRadius: '6px', border: '1px solid #cbd5e1', backgroundColor: 'white', color: '#1e293b', outline: 'none', cursor: 'pointer' }}>
                      <option value="single">单页图（每张为单独一页）</option>
                      <option value="spread">跨页合图（每张含左右两页）</option>
                    </select>
                    {pageFormat === 'spread' && (
                      <p style={{ fontSize: '11px', color: '#6366f1', margin: 0, lineHeight: '1.5' }}>
                        ✨ 跨页模式：AI 将重点评审跨页构图张力、装订线两侧视觉平衡与翻页悬念设计。
                      </p>
                    )}
                  </div>
                )}
              </div>

              {activeTab === 'guide' && <p style={styles.helpText}>请在下方输入您的故事灵感、大纲结构或角色设定，NAL AI 专家将为您提供深度的创作指导和理论支持。</p>}
              
              {/* 🚨 针对 text 模式的特定文案更新 */}
              {activeTab === 'text' && <p style={styles.helpText}>请上传 Word 评审文档。限制：每次限上传 <strong>1</strong> 份 .docx 文件，文件大小不超过 <strong style={{color: '#4f46e5'}}>{maxDocSizeDisplay}</strong>。</p>}
              
              {activeTab === 'picturebook' && <p style={styles.helpText}>请上传绘本插画素材。当前最多允许批量上传 <strong style={{color: '#4f46e5'}}>{maxImageCount}</strong> 张图片，单张大小不超过 <strong style={{color: '#4f46e5'}}>{maxImageSizeMB}MB</strong> (格式：JPG/PNG)。</p>}

              {activeTab === 'picturebook' && (
                <div style={{ marginBottom: '20px' }}>
                  {selectedImages.length > 0 && (() => {
                    const isSingleIllustration = imageType === 'illustration' && selectedImages.length === 1;
                    const file = selectedImages[currentImagePage];
                    const previewUrl = URL.createObjectURL(file);
                    const dim = imageDimensions[currentImagePage];
                    const total = selectedImages.length;

                    return (
                      <div style={{ marginBottom: '20px' }}>
                        {/* 图片显示区 */}
                        <div style={{ position: 'relative', borderRadius: '10px', overflow: 'hidden', border: `2px solid ${imageType === 'picturebook' ? '#6366f1' : '#10b981'}`, backgroundColor: '#0f0f0f', textAlign: 'center' }}>
                          <img
                            src={previewUrl}
                            alt={`第 ${currentImagePage + 1} 页`}
                            style={{ maxWidth: '100%', maxHeight: '420px', objectFit: 'contain', display: 'block', margin: '0 auto' }}
                            onLoad={(e) => {
                              URL.revokeObjectURL(previewUrl);
                              setImageDimensions(prev => ({ ...prev, [currentImagePage]: { w: e.target.naturalWidth, h: e.target.naturalHeight } }));
                            }}
                          />
                        </div>

                        {/* 翻页控件行 */}
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginTop: '10px', padding: '8px 12px', backgroundColor: '#f8fafc', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
                          
                          {/* 左：页序调整 */}
                          <div style={{ display: 'flex', gap: '6px' }}>
                            <button
                              onClick={() => { moveSelectedImage(currentImagePage, -1); setCurrentImagePage(p => Math.max(0, p - 1)); }}
                              disabled={currentImagePage === 0}
                              title="上移（调整页序）"
                              style={{ padding: '4px 8px', borderRadius: '4px', border: '1px solid #cbd5e1', background: currentImagePage === 0 ? '#f1f5f9' : 'white', color: currentImagePage === 0 ? '#cbd5e1' : '#6366f1', cursor: currentImagePage === 0 ? 'not-allowed' : 'pointer', fontSize: '13px', fontWeight: 'bold' }}
                            >↑</button>
                            <button
                              onClick={() => { moveSelectedImage(currentImagePage, 1); setCurrentImagePage(p => Math.min(total - 1, p + 1)); }}
                              disabled={currentImagePage === total - 1}
                              title="下移（调整页序）"
                              style={{ padding: '4px 8px', borderRadius: '4px', border: '1px solid #cbd5e1', background: currentImagePage === total - 1 ? '#f1f5f9' : 'white', color: currentImagePage === total - 1 ? '#cbd5e1' : '#6366f1', cursor: currentImagePage === total - 1 ? 'not-allowed' : 'pointer', fontSize: '13px', fontWeight: 'bold' }}
                            >↓</button>
                          </div>

                          {/* 中：翻页（单幅插画隐藏） */}
                          {!isSingleIllustration ? (
                            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                              <button
                                onClick={() => setCurrentImagePage(p => Math.max(0, p - 1))}
                                disabled={currentImagePage === 0}
                                style={{ width: '32px', height: '32px', borderRadius: '50%', border: '1px solid #cbd5e1', background: currentImagePage === 0 ? '#f1f5f9' : 'white', color: currentImagePage === 0 ? '#cbd5e1' : '#111827', cursor: currentImagePage === 0 ? 'not-allowed' : 'pointer', fontSize: '18px', fontWeight: 'bold', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
                              >‹</button>
                              <span style={{ fontSize: '13px', color: '#475569', fontWeight: 'bold', minWidth: '60px', textAlign: 'center' }}>
                                {currentImagePage + 1} / {total}
                              </span>
                              <button
                                onClick={() => setCurrentImagePage(p => Math.min(total - 1, p + 1))}
                                disabled={currentImagePage === total - 1}
                                style={{ width: '32px', height: '32px', borderRadius: '50%', border: '1px solid #cbd5e1', background: currentImagePage === total - 1 ? '#f1f5f9' : 'white', color: currentImagePage === total - 1 ? '#cbd5e1' : '#111827', cursor: currentImagePage === total - 1 ? 'not-allowed' : 'pointer', fontSize: '18px', fontWeight: 'bold', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
                              >›</button>
                            </div>
                          ) : (
                            <span style={{ fontSize: '12px', color: '#94a3b8' }}>单幅插画</span>
                          )}

                          {/* 右：移除当前页 */}
                          <button
                            onClick={() => removeSelectedImage(currentImagePage)}
                            style={{ padding: '4px 10px', borderRadius: '4px', border: '1px solid #fca5a5', background: '#fff5f5', color: '#ef4444', cursor: 'pointer', fontSize: '12px', fontWeight: 'bold' }}
                          >移除</button>
                        </div>

                        {/* 图片信息行 */}
                        <div style={{ marginTop: '6px', fontSize: '11px', color: '#94a3b8', textAlign: 'center' }}>
                          {imageType === 'picturebook' ? `📖 第 ${currentImagePage + 1} 页／跨页` : `🖼️ 第 ${currentImagePage + 1} 幅`}
                          　{file.name.length > 30 ? `${file.name.substring(0, 28)}...` : file.name}
                          　{(file.size / 1024 / 1024).toFixed(1)}MB
                          {dim ? `　${dim.w} × ${dim.h} px` : ''}
                        </div>
                      </div>
                    );
                  })()}
                  {selectedImages.length < maxImageCount && (
                    <div style={styles.uploadArea}>
                      <input type="file" id="up" hidden multiple onChange={handleImageChange} accept={IMAGE_ACCEPT_ATTR} />
                      <label htmlFor="up" style={styles.uploadBtn}>➕ 点击上传插画素材 (还可传 {maxImageCount - selectedImages.length} 张)</label>
                      {imageType === 'picturebook' && (
                        <p style={{ fontSize: '12px', color: '#94a3b8', marginTop: '8px', marginBottom: 0 }}>📖 请按翻页顺序上传（仅限 JPG/PNG）——页序将直接决定 AI 对图文叙事的评审，上传后可用 ⬆️⬇️ 调整。</p>
                      )}
                    </div>
                  )}
                </div>
              )}
              
              {activeTab === 'text' && (
                <div style={{ ...styles.uploadArea, marginBottom: '20px' }}>
                  <input type="file" id="docx-up" hidden accept=".docx" onChange={handleDocxChange} />
                  <label htmlFor="docx-up" style={styles.uploadBtn}>{selectedDocx ? `✅ 已选择: ${selectedDocx.name}` : "📄 上传 Word 评审文档 (.docx)"}</label>
                </div>
              )}
              
              {/* 🚨 整体大纲/故事说明：仅针对绘本、插画、指导模式开放。文字模式已彻底纯净 */}
              {(activeTab === 'picturebook' || activeTab === 'guide') && (
                <div style={{ marginTop: activeTab === 'picturebook' ? '20px' : '0' }}>
                  <label style={{ display: 'block', fontSize: '14px', fontWeight: 'bold', color: '#374151', marginBottom: '8px' }}>
                    {activeTab === 'picturebook' ? '整体故事说明 (必填)' : '大纲与设定内容'}
                  </label>
                  <textarea 
                    style={{ ...styles.textarea, width: '100%', boxSizing: 'border-box' }} 
                    placeholder={activeTab === 'picturebook' ? "请输入作品的整体故事梗概、背景设定或核心主旨..." : "在此输入需要指导的故事灵感或大纲..."} 
                    value={workText} 
                    onChange={(e) => setWorkText(e.target.value)} 
                  />
                </div>
              )}
              
              {/* 🚨 常规文字与绘本插画的全局 AI 声明选项 (强制要求勾选单选框) */}
              {(activeTab === 'text' || activeTab === 'picturebook') && (
                <div style={{ marginTop: '20px', padding: '15px', backgroundColor: '#f8fafc', borderRadius: '8px', border: '1px solid #e2e8f0' }}>
                  <label style={{ display: 'block', fontSize: '13px', fontWeight: 'bold', color: '#1e293b', marginBottom: '10px' }}>
                    🤖 AI 辅助创作声明 <span style={{ color: '#ef4444' }}>* (必选)</span>
                  </label>
                  <div style={{ display: 'flex', gap: '20px', fontSize: '13px', color: '#475569' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}>
                      <input type="radio" name="general_ai_dec" checked={aiDeclaration === 'no'} onChange={() => setAiDeclaration('no')} style={{ cursor: 'pointer' }} />
                      <span>纯人类原创，未使用 AI 工具</span>
                    </label>
                    <label style={{ display: 'flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}>
                      <input type="radio" name="general_ai_dec" checked={aiDeclaration === 'yes'} onChange={() => setAiDeclaration('yes')} style={{ cursor: 'pointer' }} />
                      <span>使用了 AI 工具进行辅助</span>
                    </label>
                  </div>
                </div>
              )}

              {activeTab === 'picturebook' && warningMessage && <div style={{ padding: '12px', backgroundColor: '#fef2f2', borderLeft: '4px solid #ef4444', color: '#991b1b', fontSize: '13px', marginTop: '20px', borderRadius: '4px' }}>{warningMessage}</div>}

              {/* 🚨 按钮动态控制逻辑：如果没选 AI 声明，或在 text 模式没传文件，或在绘本模式没填整体说明，按钮变灰且不让点击 */}
              {(() => {
                const isEvalDisabled = loading || 
                  (activeTab === 'picturebook' && (!isPictureBookValid || selectedImages.length === 0)) ||
                  (activeTab === 'text' && !selectedDocx) || // 文字评审模式必须传 Word
                  ((activeTab === 'text' || activeTab === 'picturebook') && aiDeclaration === '');

                let btnText = "启动评审分析";
                if (loading) btnText = "AI 专家计算中...";
                else if ((activeTab === 'text' || activeTab === 'picturebook') && aiDeclaration === '') btnText = "⛔ 请先完成上方 AI 声明";
                else if (activeTab === 'text' && !selectedDocx) btnText = "⛔ 请先上传 Word 评审文档";
                else if (activeTab === 'picturebook' && (!workText || workText.trim().length === 0)) btnText = "⛔ 请填写整体故事说明";
                else if (activeTab === 'picturebook') btnText = "启动视觉与图文协作评审";
                else if (activeTab === 'guide') btnText = "启动创作指导";

                return (
                  <button 
                    onClick={triggerEvaluation} 
                    disabled={isEvalDisabled} 
                    style={{ ...styles.submitBtn, width: '100%', marginTop: '20px', backgroundColor: isEvalDisabled ? '#94a3b8' : '#111827', cursor: isEvalDisabled ? 'not-allowed' : 'pointer' }}
                  >
                    {btnText}
                  </button>
                );
              })()}
            </div>
          )}
        </div>

        {report && activeTab !== 'contest' && activeTab !== 'dynamics' && (
          <div style={styles.reportBox}>
            <h3 style={{marginTop: 0, fontSize: '18px', borderBottom: '1px solid #eee', paddingBottom: '10px'}}>🏛️ NAL 专家分析结果</h3>
            <div style={styles.reportTxt}>{report}</div>
          </div>
        )}
      </main>
      
      <style>{`
        @keyframes pulse { 0% { opacity: 1; transform: scale(1); } 50% { opacity: 0.5; transform: scale(1.02); } 100% { opacity: 1; transform: scale(1); } }
        @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }
      `}</style>
    </div>
  );
}

const styles = {
  dashboard: { display: 'flex', height: '100vh', backgroundColor: '#f3f4f6', fontFamily: 'system-ui' },
  overlay: { position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(0,0,0,0.6)', display: 'flex', zIndex: 1000, backdropFilter: 'blur(3px)' },
  paymentModal: { margin: 'auto', backgroundColor: 'white', padding: '40px', borderRadius: '24px', textAlign: 'center', width: '90%', maxWidth: '400px', boxShadow: '0 20px 50px rgba(0,0,0,0.2)' },
  spinner: { width: '40px', height: '40px', border: '4px solid #f3f4f6', borderTop: '4px solid #4f46e5', borderRadius: '50%', margin: '0 auto', animation: 'spin 1s linear infinite' },
  cancelPayBtn: { background: 'none', border: '1px solid #d1d5db', color: '#6b7280', padding: '10px 20px', borderRadius: '10px', cursor: 'pointer', fontSize: '14px', fontWeight: 'bold' },
  sidebar: { width: '240px', backgroundColor: '#111827', color: 'white', padding: '30px 20px', display: 'flex', flexDirection: 'column' },
  logo: { fontSize: '20px', fontWeight: 'bold', color: '#a78bfa', marginBottom: '40px' },
  nav: { flex: 1, display: 'flex', flexDirection: 'column', gap: '8px' },
  navBtn: { padding: '12px', textAlign: 'left', background: 'none', border: 'none', color: '#9ca3af', cursor: 'pointer', borderRadius: '8px' },
  navActive: { padding: '12px', textAlign: 'left', background: '#374151', border: 'none', color: 'white', cursor: 'pointer', borderRadius: '8px', fontWeight: 'bold' },
  userSection: { borderTop: '1px solid #374151', paddingTop: '20px' },
  roleLabel: { fontSize: '12px', color: '#9ca3af', textAlign: 'center', marginBottom: '18px', wordBreak: 'break-all', padding: '4px', backgroundColor: 'rgba(255,255,255,0.03)', borderRadius: '4px' },
  logoutBtn: { width: '100%', background: '#374151', border: 'none', color: '#f3f4f6', padding: '10px', borderRadius: '8px', cursor: 'pointer', fontWeight: 'bold' },
  main: { flex: 1, padding: '30px', overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '20px' },
  sidebarHeader: {display: 'flex', alignItems: 'center', gap: '10px', padding: '20px 16px', cursor: 'pointer', borderBottom: '1px solid rgba(0, 0, 0, 0.05)', marginBottom: '15px'},
  sidebarLogoImg: {height: '32px', width: 'auto', objectFit: 'contain'},
  header: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', backgroundColor: 'white', padding: '20px 30px', borderRadius: '12px', boxShadow: '0 1px 2px rgba(0,0,0,0.05)' },
  statusRow: { display: 'flex', gap: '30px', alignItems: 'center' },
  statusItem: { display: 'flex', flexDirection: 'column', alignItems: 'flex-end' }, 
  descCard: {backgroundColor: '#f0fdf4', borderLeft: '5px solid #16a34a', padding: '16px', borderRadius: '8px', marginTop: '8px', boxShadow: '0 2px 8px rgba(22, 163, 74, 0.03)'},
  descTitle: {color: '#15803d', fontSize: '14px', fontWeight: 'bold', display: 'block', marginBottom: '6px'},
  descText: {color: '#1e293b', fontSize: '13px', margin: 0, lineHeight: '1.6'},
  statusLabel: { fontSize: '10px', color: '#9ca3af', textTransform: 'uppercase' },
  statusValue: { fontSize: '15px', fontWeight: 'bold', color: '#111827' },
  content: { display: 'flex', flexDirection: 'column', gap: '15px' },
  textarea: { padding: '20px', borderRadius: '12px', border: '1px solid #d1d5db', fontSize: '16px', lineHeight: '1.7', outline: 'none' },
  helpText: { fontSize: '13px', color: '#64748b', marginBottom: '20px', lineHeight: '1.5' },
  uploadArea: { padding: '25px', border: '2px dashed #d1d5db', borderRadius: '12px', textAlign: 'center', backgroundColor: '#f8fafc' },
  uploadBtn: { cursor: 'pointer', color: '#6366f1', fontWeight: 'bold' },
  submitBtn: { padding: '16px', color: 'white', border: 'none', borderRadius: '12px', fontWeight: 'bold' },
  reportBox: { padding: '40px', backgroundColor: 'white', borderRadius: '12px', border: '1px solid #e5e7eb', textAlign: 'left' },
  reportTxt: { whiteSpace: 'pre-wrap', lineHeight: '2.0', color: '#374151', fontSize: '16px' },
  upgradeBox: { backgroundColor: '#1f2937', padding: '16px', borderRadius: '12px', marginBottom: '20px', border: '1px solid #374151' },
  upgradeTitle: { color: '#f9fafb', fontSize: '14px', fontWeight: 'bold', marginTop: '0', marginBottom: '8px' },
  payBtn: { width: '100%', backgroundColor: '#6366f1', color: 'white', border: 'none', padding: '10px', borderRadius: '8px', fontSize: '13px', fontWeight: 'bold', cursor: 'pointer', marginBottom: '8px' },
  addonBtn: { width: '100%', backgroundColor: '#10b981', color: 'white', border: 'none', padding: '10px', borderRadius: '8px', fontSize: '13px', fontWeight: 'bold', cursor: 'pointer', marginBottom: '8px' },
  proBtn: { width: '100%', backgroundColor: 'transparent', color: '#a78bfa', border: '1px solid #a78bfa', padding: '8px', borderRadius: '8px', fontSize: '12px', fontWeight: 'bold', cursor: 'pointer' },
  regLabel: { display: 'block', fontSize: '13px', fontWeight: 'bold', color: '#374151', marginBottom: '6px' },
  regInput: { width: '100%', padding: '10px', borderRadius: '8px', border: '1px solid #d1d5db', outline: 'none', fontSize: '14px', boxSizing: 'border-box' },
  rulesBox: { backgroundColor: '#f8fafc', padding: '15px', borderRadius: '8px', border: '1px solid #e2e8f0', fontSize: '12px', color: '#475569', height: '140px', overflowY: 'auto', lineHeight: '1.6' }
};
