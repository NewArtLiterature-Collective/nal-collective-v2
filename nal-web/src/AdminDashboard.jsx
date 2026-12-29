import React, { useState, useEffect } from 'react';
import { supabase } from './supabaseClient';

// 署名行：文图同一作者 → "文·图 / 某某"；不同 → "文 / 某某　图 / 某某"
function bylineOf(w) {
  const a = (w?.author_name || '').trim();
  const i = (w?.illustrator_name || '').trim();
  if (!a) return '';
  return i && i !== a ? `文 / ${a}　图 / ${i}` : `文·图 / ${a}`;
}
import { API_BASE } from './config';
import { adminSignContest, swapImg } from './media';   // 参赛配图在 Cloudflare R2 私有桶，签名由后端生成
import ShowcaseAdmin from './ShowcaseAdmin';   // 📚 陈伯吹新儿童文学绘本插画大赛厅布展
import WritingHallAdmin from './WritingHallAdmin';
import StorageStatus from './StorageStatus';   // 🩺 R2 / 阿里云 OSS 存储状态检查   // ✍️ 陈伯吹新儿童文学创作大赛厅布展

export default function AdminDashboard() {

  // 🆕 取当前登录态的 access_token，作为管理员身份传给后端（后端校验 JWT 里 role=admin）
  const authHeaders = async () => {
    const { data: { session } } = await supabase.auth.getSession();
    const token = session?.access_token;
    if (!token) throw new Error("登录态失效，请重新登录管理台");
    return { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` };
  };

  // 🆕 私有桶：用管理员登录态为作品图批量签名（存储策略里 role=admin 可读 contest_works）
  const CONTEST_BUCKET = 'contest_works';
  const extractName = (u) => {
    if (!u) return null;
    const m = `/${CONTEST_BUCKET}/`;
    return String(u).includes(m) ? String(u).split(m)[1].split('?')[0] : String(u).replace(/^\/+/, '');
  };
  const attachSignedUrls = async (rows) => {
    const names = [];
    rows.forEach(r => (r.image_urls || []).forEach(u => { const n = extractName(u); if (n) names.push(n); }));
    if (names.length === 0) return rows.map(r => ({ ...r, signed_urls: [] }));
    let map = {}, fb = {};
    try {
      ({ data: map, fallback: fb } = await adminSignContest(names, true));
    } catch (e) { console.error('⚠️ 管理台图片签名失败:', e); }
    return rows.map(r => {
      const ns = (r.image_urls || []).map(extractName).filter(n => map[n]);
      return { ...r, signed_urls: ns.map(n => map[n]), fallback_urls: ns.map(n => fb[n] || '') };
    });
  };

  // 1. 系统核心基础状态矩阵
  const [galleryTime, setGalleryTime] = useState({ start: '', end: '', deadline: '' });
  const [pendingCount, setPendingCount] = useState(0);
  const [isReviewing, setIsReviewing] = useState(false);
  const [isCurating, setIsCurating] = useState(false);
  const [works, setWorks] = useState([]);
  const [logMessages, setLogMessages] = useState([]);

  // 多赛季全生命周期管理状态
  const [contests, setContests] = useState([]); 
  const [selectedContestId, setSelectedContestId] = useState(''); 
  const [activeContestId, setActiveContestId] = useState(''); 
  const [isContestActive, setIsContestActive] = useState(false); 
  const [isGalleryActive, setIsGalleryActive] = useState(false);

  // 沉浸式作品审阅室与全景沙盘状态
  const [previewWork, setPreviewWork] = useState(null);
  const [showGalleryPreview, setShowGalleryPreview] = useState(false);

  const [newContestName, setNewContestName] = useState('');
  const [newContestDesc, setNewContestDesc] = useState('');
  const [showCreateForm, setShowCreateForm] = useState(false);

  // 📜 赛事章程：查看与修改（针对当前下拉框选中的赛事）
  const [rulesEditing, setRulesEditing] = useState(false);
  const [rulesDraft, setRulesDraft] = useState({ name: '', description: '' });
  const [showRules, setShowRules] = useState(false);

  // 📰 官方动态：发布与删除
  const [announcements, setAnnouncements] = useState([]);
  const [newsForm, setNewsForm] = useState({ title: '', content: '', contest_id: '', is_pinned: false });
  const [newsBusy, setNewsBusy] = useState(false);

  // 2. 模拟终端日志打印器
  const addLog = (msg) => {
    const time = new Date().toLocaleTimeString();
    setLogMessages(prev => [`[${time}] ${msg}`, ...prev]);
  };

  // 3. 初始化实时监听与核心加载大阵
  useEffect(() => {
    fetchContestMetadata();
    
    const subscription = supabase
      .channel('contest-dashboard-radar')
      .on(
        'postgres_changes', 
        { event: 'UPDATE', schema: 'public', table: 'contest_submissions' }, 
        (payload) => {
          const targetId = payload.new.id.substring(0, 8);
          if (payload.old.status === 'pending' && payload.new.status === 'processing') {
             addLog(`⏳ [AI 引擎] 已锁定作品 ${targetId}，正在解析...`);
             fetchDashboardData(selectedContestId); 
          }
          if (payload.new.status === 'success' && payload.old.status !== 'success') {
             addLog(`✅ [实时战报] 作品 ${targetId} 评审完毕！入库成功。`);
             setTimeout(() => fetchDashboardData(selectedContestId), 500); 
          }
          if (payload.new.status === 'invalid') {
             addLog(`❌ [拦截] 作品 ${targetId} 未达参赛门槛，已自动拦截。`);
             fetchDashboardData(selectedContestId);
          }
        }
      )
      .subscribe();

    return () => {
      supabase.removeChannel(subscription);
    };
  }, [selectedContestId]);

  const fetchContestMetadata = async () => {
    try {
      const { data: contestList, error: cErr } = await supabase
        .from('contests')
        .select('*')
        .order('created_at', { ascending: false });

      if (cErr) console.error("🚨 抓取赛事表发生错误:", cErr.message);

      const { data: settings, error: sErr } = await supabase
        .from('site_settings')
        .select('current_contest_id, is_contest_active, is_gallery_active')
        .eq('id', 1)
        .maybeSingle();

      if (settings) {
        setActiveContestId(settings.current_contest_id || '');
        setIsContestActive(settings.is_contest_active);
        setIsGalleryActive(settings.is_gallery_active || false);
      }

      if (contestList && contestList.length > 0) {
        setContests(contestList);
        if (!selectedContestId) {
          const defaultId = settings?.current_contest_id || contestList[0].id;
          setSelectedContestId(defaultId);
          fetchDashboardData(defaultId);
          syncTimeState(defaultId, contestList);
        } else {
          syncTimeState(selectedContestId, contestList);
        }
      } else {
        // 📭 没有任何赛事：不再显示写死的占位赛事，保持空状态，提示管理员去筹备新赛季
        setContests([]);
        setSelectedContestId('');
      }
    } catch (err) {
      console.error('拉取赛季元数据失败:', err);
    }
  };

  const syncTimeState = (contestId, list) => {
    const target = list.find(c => c.id === contestId);
    if (target) {
      setGalleryTime({
        deadline: target.submission_deadline ? target.submission_deadline.substring(0, 10) : '',
        start: target.gallery_start_time ? target.gallery_start_time.substring(0, 10) : '',
        end: target.gallery_end_time ? target.gallery_end_time.substring(0, 10) : ''
      });
    }
  };

  const fetchDashboardData = async (contestId) => {
    if (!contestId) return;
    try {
      const { count: pendingCount, error: pendingError } = await supabase
        .from('contest_submissions')
        .select('*', { count: 'exact', head: true })
        .eq('status', 'pending')
        .eq('contest_id', contestId); 
      
      if (pendingError) console.error("🚨 抓取待审被拦截:", pendingError.message);
      setPendingCount(pendingCount || 0);

      // 🚨 剔除与策展无关的 AI 声明字段，保持纯净
      const { data: submissions, error: successError } = await supabase
        .from('contest_submissions')
        .select('id, title, author_name, illustrator_name, word_count, ai_total_score, ai_variance, ai_scores, ai_review, is_manual_recommended, manual_rank, text_content, image_urls')
        .eq('status', 'success')
        .eq('contest_id', contestId) 
        .order('manual_rank', { ascending: false })
        .order('ai_total_score', { ascending: false });

      if (successError) console.error("🚨 抓取展厅数据被拦截:", successError.message);
      
      // 🆕 私有桶：为每件作品附签名图 URL（公开桶时期也照常工作，部署不挑顺序）
      const signedWorks = await attachSignedUrls(submissions || []);
      setWorks(signedWorks);

      // 更新单篇预览弹窗的内容
      if (previewWork) {
        const updatedWork = signedWorks.find(w => w.id === previewWork.id);
        if (updatedWork) setPreviewWork(updatedWork);
      }
    } catch (err) {
      console.error('管理台数据加载错误:', err);
    }
  };

  const handleCreateNewContest = async (e) => {
    e.preventDefault();
    if (!newContestName) return alert("官方赛季名称不得为空！");
    const systemGeneratedId = 'ct_' + Math.random().toString(36).substring(2, 10) + '_' + Date.now().toString().slice(-4);
    try {
      addLog(`🏗️ 正在云端自动化创生赛季: [${systemGeneratedId}]...`);
      const { error } = await supabase.from('contests').insert({
        id: systemGeneratedId, name: newContestName, description: newContestDesc
      });
      if (error) throw error;
      addLog(`✅ 赛季资产铸造成功！系统已锁定识别码: ${systemGeneratedId}`);
      setNewContestName(''); setNewContestDesc(''); setShowCreateForm(false);
      fetchContestMetadata();
    } catch (err) { alert("创生新赛季失败: " + err.message); }
  };

  // 当前下拉框选中的是否为一个真实存在的赛事（无赛事时为 false，推举与大闸按钮不可点击）
  const hasSelectedContest = contests.some(c => c.id === selectedContestId);
  const selectedContest = contests.find(c => c.id === selectedContestId) || null;

  // ---------- 📜 赛事章程：修改并保存 ----------
  const startEditRules = () => {
    if (!selectedContest) return;
    setRulesDraft({ name: selectedContest.name || '', description: selectedContest.description || '' });
    setRulesEditing(true);
    setShowRules(true);
  };

  const handleSaveRules = async () => {
    if (!selectedContest) return;
    if (!rulesDraft.name.trim()) return alert('赛事名称不得为空！');
    try {
      const { data, error } = await supabase.from('contests')
        .update({ name: rulesDraft.name.trim(), description: rulesDraft.description })
        .eq('id', selectedContest.id).select();
      if (error) throw error;
      if (!data || data.length === 0) {
        addLog('❌ 章程保存未生效：数据库未更新任何记录，请检查管理员权限（改过角色需重新登录）。');
        return alert('保存未生效，请检查管理员权限。');
      }
      addLog(`✅ 赛事章程已更新：【${data[0].name}】`);
      setRulesEditing(false);
      fetchContestMetadata();
    } catch (err) {
      addLog(`❌ 章程保存失败: ${err.message}`);
      alert('保存失败：' + err.message);
    }
  };

  // ---------- 📰 官方动态：读取 / 发布 / 删除 ----------
  const fetchAnnouncements = async () => {
    const { data, error } = await supabase.from('announcements')
      .select('id, title, content, contest_id, is_pinned, created_at')
      .order('is_pinned', { ascending: false })
      .order('created_at', { ascending: false })
      .limit(100);
    if (error) {
      addLog(`❌ 读取官方动态失败: ${error.message}（如提示表不存在，请先在 Supabase 运行 announcements.sql）`);
      return;
    }
    setAnnouncements(data || []);
  };

  useEffect(() => { fetchAnnouncements(); }, []);

  const handlePublishNews = async (e) => {
    e.preventDefault();
    const title = newsForm.title.trim();
    if (!title) return alert('动态标题不得为空！');
    setNewsBusy(true);
    try {
      const { data, error } = await supabase.from('announcements').insert({
        title,
        content: newsForm.content.trim(),
        contest_id: newsForm.contest_id || null,
        is_pinned: newsForm.is_pinned
      }).select();
      if (error) throw error;
      if (!data || data.length === 0) throw new Error('数据库未写入任何记录，请检查管理员权限');
      addLog(`📰 已发布动态：「${title}」`);
      setNewsForm({ title: '', content: '', contest_id: '', is_pinned: false });
      fetchAnnouncements();
    } catch (err) {
      addLog(`❌ 发布动态失败: ${err.message}`);
      alert('发布失败：' + err.message);
    } finally {
      setNewsBusy(false);
    }
  };

  const handleDeleteNews = async (item) => {
    if (!window.confirm(`确定删除动态「${item.title}」吗？删除后前台立即不再显示，且无法恢复。`)) return;
    try {
      const { data, error } = await supabase.from('announcements').delete().eq('id', item.id).select();
      if (error) throw error;
      if (!data || data.length === 0) throw new Error('数据库未删除任何记录，请检查管理员权限');
      addLog(`🗑️ 已删除动态：「${item.title}」`);
      fetchAnnouncements();
    } catch (err) {
      addLog(`❌ 删除动态失败: ${err.message}`);
      alert('删除失败：' + err.message);
    }
  };

  const contestNameOf = (id) => (contests.find(c => c.id === id) || {}).name || id;

  const handleSwitchGlobalActiveContest = async () => {
    if (!hasSelectedContest) return alert('暂无赛事，请先「筹备新赛季」。');
    const targetContest = contests.find(c => c.id === selectedContestId);
    if (!targetContest) return;
    try {
      addLog(`🎯 正在执行全局赛季权力交割...`);
      const { data, error } = await supabase.from('site_settings').upsert({ id: 1, current_contest_id: selectedContestId, is_contest_active: true }).select();
      if (error) throw error;
      if (data && data.length > 0) {
        setActiveContestId(selectedContestId); setIsContestActive(true);
        addLog(`🎉 全网前台已同步聚焦于主赛场：【${targetContest.name}】`);
        alert(`已成功推举【${targetContest.name}】为主赛事！`);
      } else {
        addLog(`❌ 交割未生效：未影响任何行。请检查 site_settings 是否存在 id=1，以及当前管理员 JWT 是否带 role=admin（改过角色需重新登录）。`);
        alert('推举未生效：数据库未更新任何记录，请检查 site_settings 与管理员权限。');
      }
    } catch (err) { addLog(`❌ 交割失败: ${err.message}`); }
  };

  const handleToggleContestActive = async () => {
    const nextStatus = !isContestActive;
    try {
      addLog(`🎛️ 正在将当前主赛事准入大闸调整为: ${nextStatus ? '🟢 开启' : '🔴 关闭'}...`);
      const { data, error } = await supabase.from('site_settings').update({ is_contest_active: nextStatus }).eq('id', 1).select();
      if (error) throw error;
      if (data && data.length > 0) {
        setIsContestActive(data[0].is_contest_active);
        addLog(`✅ 大闸同步成功！当前全网状态：${data[0].is_contest_active ? '激活中' : '休眠中'}`);
      }
    } catch (err) { addLog(`❌ 切换失败: ${err.message}`); }
  };

  const handleToggleGalleryActive = async () => {
    const nextStatus = !isGalleryActive;
    try {
      addLog(`🎛️ 正在将全局展厅大闸调整为: ${nextStatus ? '🟢 正式开放' : '🔴 内部 Preview'}...`);
      const { data, error } = await supabase.from('site_settings').update({ is_gallery_active: nextStatus }).eq('id', 1).select();
      if (error) throw error;
      if (data && data.length > 0) {
        setIsGalleryActive(data[0].is_gallery_active);
        addLog(`✅ 展厅大闸同步成功！当前入展信息对全网作者：${data[0].is_gallery_active ? '可见' : '隐藏'}`);
        // 🚨 如果大闸被开启，自动关闭预览弹窗（防误操作）
        if (data[0].is_gallery_active) setShowGalleryPreview(false);
      }
    } catch (err) { addLog(`❌ 展厅开关切换失败: ${err.message}`); }
  };

  const handleSaveTime = async () => {
    try {
      addLog("⏳ 正在同步截稿时间与展厅大闸至云端...");
      const { error } = await supabase
        .from('contests')
        .update({
          submission_deadline: galleryTime.deadline ? new Date(galleryTime.deadline).toISOString() : null,
          gallery_start_time: galleryTime.start ? new Date(galleryTime.start).toISOString() : null,
          gallery_end_time: galleryTime.end ? new Date(galleryTime.end).toISOString() : null
        })
        .eq('id', selectedContestId);

      if (error) throw error;
      addLog("✅ 该赛季的截稿防线与数字展厅展期已成功锁定！");
      alert("时空大闸配置成功！");
    } catch (err) {
      addLog(`❌ 时间同步失败: ${err.message}`);
    }
  };

  // 评审只能在截稿之后启动（后端同样校验）：以当前下拉框选中赛事的截稿时间为准
  const selectedDeadline = (contests.find(c => c.id === selectedContestId) || {}).submission_deadline || null;
  const deadlinePassed = !!selectedDeadline && new Date() > new Date(selectedDeadline);
  const reviewBlockedReason = !selectedDeadline
    ? '该赛事尚未设置截稿日期，截稿后才能启动评审'
    : (!deadlinePassed ? `截稿后才能启动评审（截稿：${String(selectedDeadline).slice(0, 10)}）` : '');

  const handleStartReviewEngine = async () => {
    if (reviewBlockedReason) { addLog(`❌ ${reviewBlockedReason}`); return; }
    setIsReviewing(true); addLog("⚡ 向中控台发送唤醒指令...");
    try {
      const res = await fetch(`${API_BASE}/admin/engine/start-review`, { method: 'POST', headers: await authHeaders() });
      const data = await res.json();
      if (res.ok && data.status === 'success') addLog("🤖 [SUCCESS] Agent 正在消耗待审队列...");
      else addLog(`❌ 引擎唤醒被拒(${res.status}): ${data.detail || '无管理员权限'}`);
    } catch (err) { addLog(`❌ 引擎唤醒失败: ${err.message}`); }
    finally { setIsReviewing(false); setTimeout(() => fetchDashboardData(selectedContestId), 3000); }
  };

  const handleRunGlobalCuration = async () => {
    setIsCurating(true); addLog("📊 正在下达全局策展指令...");
    try {
      const res = await fetch(`${API_BASE}/admin/engine/run-curation`, { method: 'POST', headers: await authHeaders() });
      const data = await res.json();
      if (res.ok && data.status === 'success') addLog("🏆 [SUCCESS] 动态策展执行完毕！");
      else addLog(`❌ 策展被拒(${res.status}): ${data.detail || '无管理员权限'}`);
    } catch (err) { addLog(`❌ 策展执行失败: ${err.message}`); }
    finally { setIsCurating(false); fetchDashboardData(selectedContestId); }
  };

  // 🆕 G：把卡在“评审中(processing)”的作品退回待审（仅在没有评审批次运行时使用）
  const handleRequeueStuck = async () => {
    if (!window.confirm("将把所有卡在“评审中”的作品重置为“待审”。\n请确认当前没有评审批次正在运行，否则会与在跑的批次冲突。\n继续？")) return;
    addLog("🔧 正在重置卡死的评审...");
    try {
      const res = await fetch(`${API_BASE}/admin/engine/requeue-stuck`, { method: 'POST', headers: await authHeaders() });
      const data = await res.json();
      if (res.ok && data.status === 'success') addLog(`✅ ${data.msg}`);
      else addLog(`❌ 重置被拒(${res.status}): ${data.detail || '无管理员权限'}`);
    } catch (err) { addLog(`❌ 重置失败: ${err.message}`); }
    finally { fetchDashboardData(selectedContestId); }
  };

  const handleToggleManualRecommend = async (id, currentStatus) => {
    try {
      const nextStatus = !currentStatus;
      const { data, error = null } = await supabase.from('contest_submissions').update({ is_manual_recommended: nextStatus }).eq('id', id).select();
      if (error) throw error;
      if (!data || data.length === 0) { addLog(`❌ 推举失败：权限拦截。`); return; }
      addLog(`💎 作品 [${id.substring(0,8)}] 推举已变更为: ${nextStatus ? '开启' : '关闭'}`);
      fetchDashboardData(selectedContestId);
    } catch (err) { addLog(`❌ 推举失败: ${err.message}`); }
  };

  const handleUpdateRank = async (id, rankValue) => {
    try {
      const { data, error } = await supabase.from('contest_submissions').update({ manual_rank: parseInt(rankValue, 10) || 0 }).eq('id', id).select();
      if (error) throw error;
      if (!data || data.length === 0) { addLog(`❌ 权重修正失败：权限拦截。`); return; }
      addLog(`🎯 作品 [${id.substring(0,8)}] 权重修正为: ${rankValue}`);
      fetchDashboardData(selectedContestId);
    } catch (err) { console.error(err); }
  };

  const handleLogout = async () => { await supabase.auth.signOut(); window.location.reload(); };

  const handleContestSelectionChange = (e) => {
    const cid = e.target.value;
    setSelectedContestId(cid);
    setRulesEditing(false);
    fetchDashboardData(cid);
    syncTimeState(cid, contests);
  };

  // 提取已被推举的作品供画廊预览使用
  const curatedWorks = works.filter(w => w.is_manual_recommended);

  return (
    <div style={{ padding: '30px', backgroundColor: '#0a0a0a', minHeight: '100vh', color: '#e0e0e0', fontFamily: 'monospace', position: 'relative' }}>
      
      {/* =========================================================
          🚨 展厅全景沙盘预览弹窗
          ========================================================= */}
      {showGalleryPreview && !isGalleryActive && (
        <div style={styles.overlay} onClick={() => setShowGalleryPreview(false)}>
          <div style={{ ...styles.previewModal, width: '95%', maxWidth: '1400px', height: '95vh', padding: 0, overflow: 'hidden' }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #333', padding: '20px 30px', backgroundColor: '#111827' }}>
              <div>
                <h2 style={{ margin: 0, color: '#ebcb8b', fontSize: '24px' }}>👁️ 展厅全景沙盘 (预览模式)</h2>
                <p style={{ margin: '5px 0 0 0', color: '#888', fontSize: '13px' }}>
                  当前共推举出 <strong style={{ color: '#a3be8c' }}>{curatedWorks.length}</strong> 件入展作品。排版与排序完全对齐前台真实展厅效果。
                </p>
              </div>
              <button onClick={() => setShowGalleryPreview(false)} style={styles.closeBtn}>×</button>
            </div>
            
            <div style={{ padding: '30px', overflowY: 'auto', height: 'calc(100% - 90px)', backgroundColor: '#0a0a0a' }}>
              {curatedWorks.length === 0 ? (
                <div style={{ textAlign: 'center', padding: '100px 0', color: '#4c566a', fontSize: '18px' }}>
                  📭 暂无入展作品。请在列表中点击“⚪ 选入展厅”。
                </div>
              ) : (
                <div style={styles.galleryGrid}>
                  {curatedWorks.map((work) => (
                    <div key={work.id} style={styles.galleryCard}>
                      {work.signed_urls && work.signed_urls.length > 0 && (
                        <div style={styles.galleryImageContainer}>
                          <img src={work.signed_urls[0]} alt="cover" style={styles.galleryCardImage} onError={swapImg((work.fallback_urls || [])[0])} />
                          {work.is_manual_recommended && (
                            <div style={styles.galleryGoldenBadge}>💎 主编推举</div>
                          )}
                        </div>
                      )}
                      <div style={styles.galleryCardBody}>
                        <div style={styles.galleryCardHeader}>
                          <span style={styles.galleryWorkId}>UUID: {work.id.substring(0, 8)}</span>
                          <span style={styles.galleryScoreBadge}>评级: {work.ai_total_score?.toFixed(1)}</span>
                        </div>
                        {work.title && <div style={{ color: '#eceff4', fontWeight: 'bold', fontSize: '15px', margin: '8px 0 2px' }}>《{work.title}》</div>}
                        {bylineOf(work) && <div style={{ color: '#888', fontSize: '12px', marginBottom: '6px' }}>{bylineOf(work)}</div>}
                        <p style={styles.galleryCardText}>
                          {work.text_content?.substring(0, 100)}
                          {work.text_content?.length > 100 ? '...' : ''}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* =========================================================
          🚨 单篇作品沉浸式审阅弹窗
          ========================================================= */}
      {previewWork && (
        <div style={styles.overlay} onClick={() => setPreviewWork(null)}>
          <div style={styles.previewModal} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #333', paddingBottom: '15px', marginBottom: '20px' }}>
              <h2 style={{ margin: 0, color: '#ebcb8b', fontSize: '20px' }}>
                📖 {previewWork.title ? `《${previewWork.title}》` : '策展室单卷审阅'} <span style={{ color: '#888', fontSize: '14px' }}>[{previewWork.id.substring(0,8)}]</span>
                {bylineOf(previewWork) && <div style={{ color: '#d8dee9', fontSize: '14px', fontWeight: 'normal', marginTop: '6px' }}>{bylineOf(previewWork)}</div>}
              </h2>
              <button onClick={() => setPreviewWork(null)} style={styles.closeBtn}>×</button>
            </div>
            
            <div style={{ display: 'flex', gap: '20px', marginBottom: '20px', backgroundColor: '#1a1a1a', padding: '15px', borderRadius: '8px', border: '1px solid #333' }}>
              <div><span style={{ color: '#888' }}>AI 综合分：</span> <strong style={{ color: '#a3be8c', fontSize: '16px' }}>{previewWork.ai_total_score?.toFixed(1)}</strong></div>
              <div><span style={{ color: '#888' }}>AI 方差：</span> <strong style={{ color: previewWork.ai_variance > 20 ? '#bf616a' : '#d8dee9' }}>{previewWork.ai_variance != null ? previewWork.ai_variance.toFixed(2) : '—'}</strong></div>
              <div><span style={{ color: '#888' }}>作者字数：</span> <strong style={{ color: '#d8dee9' }}>{previewWork.word_count}</strong></div>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: '20px', maxHeight: '55vh', overflowY: 'auto', paddingRight: '10px' }}>
              <div>
                <h4 style={{ color: '#88c0d0', margin: '0 0 10px 0', borderBottom: '1px dashed #444', paddingBottom: '5px' }}>📝 作者正文 / 故事大纲</h4>
                <div style={{ backgroundColor: '#111', padding: '20px', borderRadius: '8px', color: '#eceff4', whiteSpace: 'pre-wrap', lineHeight: '1.8', fontSize: '14px', border: '1px solid #222', textAlign: 'justify', wordBreak: 'break-word' }}>
                  {previewWork.text_content || <span style={{ color: '#4c566a' }}>[作者未提供正文描述]</span>}
                </div>
              </div>

              <div>
                <h4 style={{ color: '#b48ead', margin: '0 0 10px 0', borderBottom: '1px dashed #444', paddingBottom: '5px' }}>🎨 视觉附件 ({previewWork.image_urls?.length || 0} 张)</h4>
                {previewWork.signed_urls && previewWork.signed_urls.length > 0 ? (
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: '15px' }}>
                    {previewWork.signed_urls.map((url, i) => (
                      <div key={i} style={{ border: '1px solid #333', borderRadius: '8px', overflow: 'hidden', backgroundColor: '#000' }}>
                        <img src={url} onError={swapImg((previewWork.fallback_urls || [])[i])} alt={`attachment-${i}`} style={{ width: '100%', height: 'auto', display: 'block', objectFit: 'contain', maxHeight: '400px' }} />
                        <div style={{ padding: '8px', textAlign: 'center', backgroundColor: '#222', fontSize: '12px', color: '#888' }}>图 {i + 1}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div style={{ color: '#4c566a', fontStyle: 'italic', padding: '10px' }}>[该作品无视觉附件]</div>
                )}
              </div>

              {/* 🧑‍⚖️ AI 评审意见（仅管理后台可见；含内容风险提示、AIGC 标注等人工复核信息） */}
              <div>
                <h4 style={{ color: '#ebcb8b', margin: '0 0 10px 0', borderBottom: '1px dashed #444', paddingBottom: '5px' }}>🧑‍⚖️ AI 评审意见（三位专家）</h4>
                {previewWork.ai_scores && typeof previewWork.ai_scores === 'object' && Object.keys(previewWork.ai_scores).length > 0 && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px', marginBottom: '12px' }}>
                    {Object.entries(previewWork.ai_scores).map(([dim, v]) => (
                      <span key={dim} style={{ background: '#1a1a1a', border: '1px solid #333', borderRadius: '4px', padding: '4px 10px', fontSize: '13px' }}>
                        <span style={{ color: '#888' }}>{dim}：</span><strong style={{ color: '#a3be8c' }}>{Number(v).toFixed(1)}</strong>
                      </span>
                    ))}
                    <span style={{ color: '#666', fontSize: '12px', alignSelf: 'center' }}>（三位专家平均）</span>
                  </div>
                )}
                {previewWork.ai_review ? (
                  <div style={{ backgroundColor: '#111', padding: '20px', borderRadius: '8px', color: '#d8dee9', whiteSpace: 'pre-wrap', lineHeight: '1.8', fontSize: '14px', border: '1px solid #222', textAlign: 'left', wordBreak: 'break-word' }}>
                    {previewWork.ai_review}
                  </div>
                ) : (
                  <div style={{ color: '#4c566a', fontStyle: 'italic', padding: '10px' }}>[暂无评审意见]</div>
                )}
              </div>
            </div>

            <div style={{ marginTop: '25px', paddingTop: '15px', borderTop: '1px solid #333', display: 'flex', justifyContent: 'flex-end', gap: '15px' }}>
              <button onClick={() => setPreviewWork(null)} style={{ padding: '10px 20px', backgroundColor: 'transparent', color: '#888', border: '1px solid #444', borderRadius: '4px', cursor: 'pointer' }}>返回列表</button>
              <button 
                onClick={() => handleToggleManualRecommend(previewWork.id, previewWork.is_manual_recommended)} 
                style={{ padding: '10px 25px', backgroundColor: previewWork.is_manual_recommended ? '#bf616a' : '#5e81ac', color: '#fff', border: 'none', borderRadius: '4px', cursor: 'pointer', fontWeight: 'bold' }}
              >
                {previewWork.is_manual_recommended ? "撤销展厅推举" : "💎 选入全球展厅"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* =========================================================
          控制台主界面
          ========================================================= */}
      <header style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', borderBottom: '1px solid #333', paddingBottom: '15px', marginBottom: '30px' }}>
        <div>
          <h1 style={{ margin: 0, fontSize: '24px', color: '#fff' }}>🏛️ NAL 中央管理台</h1>
          <p style={{ margin: '5px 0 0 0', color: '#888', fontSize: '13px' }}>算法共治与离线全局策展</p>
        </div>
        <button onClick={handleLogout} style={{ padding: '8px 16px', backgroundColor: '#bf616a', color: '#fff', border: 'none', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>
          退出登入
        </button>
      </header>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: '25px', marginBottom: '30px' }}>
        
        {/* 多赛季全局中控 */}
        <div style={{ padding: '20px', background: '#111', border: '1px solid #222', borderRadius: '4px' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '15px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
              <h3 style={{ margin: 0, color: '#ebcb8b' }}>📅 当前调度赛季视角:</h3>
              <select value={selectedContestId} onChange={handleContestSelectionChange} style={{ padding: '8px 12px', background: '#222', color: '#fff', border: '1px solid #444', fontFamily: 'monospace', cursor: 'pointer', fontSize: '14px', borderRadius: '4px' }}>
                {contests.length === 0
                  ? <option value="">暂无赛事 —— 请先「筹备新赛季」</option>
                  : contests.map(c => <option key={c.id} value={c.id}>{c.name} {c.id === activeContestId ? " 🟢 [激活]" : ""}</option>)}
              </select>
            </div>
            <div style={{ display: 'flex', gap: '10px' }}>
              {(!hasSelectedContest || selectedContestId !== activeContestId) && (
                <button
                  onClick={handleSwitchGlobalActiveContest}
                  disabled={!hasSelectedContest}
                  title={hasSelectedContest ? '' : '暂无赛事，请先「筹备新赛季」'}
                  style={{ padding: '8px 16px', backgroundColor: hasSelectedContest ? '#d08770' : '#444', color: hasSelectedContest ? '#fff' : '#888', border: 'none', cursor: hasSelectedContest ? 'pointer' : 'not-allowed', fontWeight: 'bold', borderRadius: '4px' }}
                >🚀 推举为全局主赛场</button>
              )}
              <button onClick={() => setShowCreateForm(!showCreateForm)} style={{ padding: '8px 16px', backgroundColor: '#5e81ac', color: '#fff', border: 'none', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>
                {showCreateForm ? "收起" : "➕ 筹备新赛季"}
              </button>
            </div>
          </div>

          {showCreateForm && (
            <form onSubmit={handleCreateNewContest} style={{ marginTop: '20px', borderTop: '1px dashed #333', paddingTop: '20px' }}>
              <div style={{ marginBottom: '15px' }}>
                <label style={{ display: 'block', marginBottom: '5px', color: '#888' }}>赛季名称:</label>
                <input type="text" value={newContestName} onChange={e => setNewContestName(e.target.value)} style={{ width: '100%', maxWidth: '600px', padding: '8px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px' }} />
              </div>
              <div style={{ marginBottom: '15px' }}>
                <label style={{ display: 'block', marginBottom: '5px', color: '#888' }}>章程宣发文案:</label>
                <textarea value={newContestDesc} onChange={e => setNewContestDesc(e.target.value)} rows={10} style={{ width: '100%', maxWidth: '900px', padding: '10px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px', lineHeight: 1.7, boxSizing: 'border-box' }} placeholder="创建后可在下方「赛事章程」中随时查看和修改" />
              </div>
              <button type="submit" style={{ padding: '8px 24px', backgroundColor: '#a3be8c', color: '#000', border: 'none', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>🔨 确认铸造新赛季</button>
            </form>
          )}

          <div style={{ marginTop: '20px', paddingTop: '15px', borderTop: '1px solid #222', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span style={{ color: '#888', fontSize: '13px' }}>当前主赛场准入状态：<strong style={{ color: isContestActive ? '#a3be8c' : '#bf616a' }}>{isContestActive ? "🟢 大闸开启中" : "🔴 全网休眠中"}</strong></span>
            {hasSelectedContest && selectedContestId === activeContestId && (
              <button onClick={handleToggleContestActive} style={{ padding: '5px 15px', backgroundColor: isContestActive ? '#bf616a' : '#a3be8c', color: isContestActive ? '#fff' : '#000', border: 'none', cursor: 'pointer', fontWeight: 'bold', fontSize: '12px', borderRadius: '4px' }}>
                {isContestActive ? "封印当前投稿大闸" : "激活当前投稿大闸"}
              </button>
            )}
          </div>

          {/* 📜 赛事章程：查看与修改（当前下拉框选中的赛事） */}
          {selectedContest && (
            <div style={{ marginTop: '15px', paddingTop: '15px', borderTop: '1px solid #222', textAlign: 'left' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
                <span style={{ color: '#ebcb8b', fontWeight: 'bold' }}>📜 赛事章程：{selectedContest.name}</span>
                <div style={{ display: 'flex', gap: '10px' }}>
                  {!rulesEditing && (
                    <button onClick={() => setShowRules(!showRules)} style={{ padding: '5px 15px', backgroundColor: 'transparent', color: '#88c0d0', border: '1px solid #88c0d0', cursor: 'pointer', fontSize: '12px', borderRadius: '4px' }}>
                      {showRules ? '收起章程' : '👁️ 查看章程'}
                    </button>
                  )}
                  {!rulesEditing && (
                    <button onClick={startEditRules} style={{ padding: '5px 15px', backgroundColor: '#5e81ac', color: '#fff', border: 'none', cursor: 'pointer', fontSize: '12px', fontWeight: 'bold', borderRadius: '4px' }}>✏️ 修改章程</button>
                  )}
                </div>
              </div>

              {rulesEditing ? (
                <div style={{ marginTop: '15px' }}>
                  <label style={{ display: 'block', marginBottom: '5px', color: '#888' }}>赛事名称:</label>
                  <input type="text" value={rulesDraft.name} onChange={e => setRulesDraft(d => ({ ...d, name: e.target.value }))} style={{ width: '100%', maxWidth: '600px', padding: '8px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px', boxSizing: 'border-box' }} />
                  <label style={{ display: 'block', margin: '15px 0 5px', color: '#888' }}>章程全文（前台「官方动态」点"查看赛事章程"时显示，换行与空行会原样保留）:</label>
                  <textarea value={rulesDraft.description} onChange={e => setRulesDraft(d => ({ ...d, description: e.target.value }))} rows={18} style={{ width: '100%', padding: '12px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px', lineHeight: 1.8, fontSize: '14px', boxSizing: 'border-box', fontFamily: 'inherit' }} />
                  <div style={{ display: 'flex', gap: '10px', marginTop: '10px' }}>
                    <button onClick={handleSaveRules} style={{ padding: '8px 24px', backgroundColor: '#a3be8c', color: '#000', border: 'none', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>💾 保存章程</button>
                    <button onClick={() => setRulesEditing(false)} style={{ padding: '8px 20px', backgroundColor: 'transparent', color: '#888', border: '1px solid #444', cursor: 'pointer', borderRadius: '4px' }}>取消</button>
                  </div>
                </div>
              ) : showRules && (
                <div style={{ marginTop: '15px', backgroundColor: '#0a0a0a', padding: '20px', borderRadius: '6px', border: '1px solid #222', color: '#d8dee9', whiteSpace: 'pre-wrap', lineHeight: 1.8, fontSize: '14px', textAlign: 'justify', wordBreak: 'break-word', maxHeight: '60vh', overflowY: 'auto' }}>
                  {selectedContest.description || <span style={{ color: '#4c566a' }}>[章程尚未填写，点“修改章程”补充]</span>}
                </div>
              )}
            </div>
          )}
        </div>

        {/* 📰 官方动态：发布与删除 */}
        <div style={{ padding: '20px', background: '#111', border: '1px solid #222', borderRadius: '4px', textAlign: 'left' }}>
          <h3 style={{ margin: '0 0 15px 0', color: '#ebcb8b' }}>📰 官方动态发布（前台「大赛官方动态」栏目）</h3>
          <form onSubmit={handlePublishNews} style={{ display: 'flex', flexDirection: 'column', gap: '12px', paddingBottom: '20px', borderBottom: '1px dashed #333' }}>
            <input type="text" value={newsForm.title} maxLength={100} onChange={e => setNewsForm(f => ({ ...f, title: e.target.value }))} placeholder="动态标题（必填，100 字以内）" style={{ width: '100%', padding: '8px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px', boxSizing: 'border-box' }} />
            <textarea value={newsForm.content} maxLength={5000} onChange={e => setNewsForm(f => ({ ...f, content: e.target.value }))} rows={6} placeholder="动态正文（可留空，5000 字以内；换行会原样保留）" style={{ width: '100%', padding: '10px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px', lineHeight: 1.7, boxSizing: 'border-box', fontFamily: 'inherit' }} />
            <div style={{ display: 'flex', alignItems: 'center', gap: '20px', flexWrap: 'wrap' }}>
              <label style={{ color: '#888', fontSize: '13px', display: 'flex', alignItems: 'center', gap: '8px' }}>
                附带赛事章程链接：
                <select value={newsForm.contest_id} onChange={e => setNewsForm(f => ({ ...f, contest_id: e.target.value }))} style={{ padding: '6px 10px', background: '#222', color: '#fff', border: '1px solid #444', borderRadius: '4px', fontFamily: 'monospace' }}>
                  <option value="">不附带</option>
                  {contests.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </label>
              <label style={{ color: '#888', fontSize: '13px', display: 'flex', alignItems: 'center', gap: '6px', cursor: 'pointer' }}>
                <input type="checkbox" checked={newsForm.is_pinned} onChange={e => setNewsForm(f => ({ ...f, is_pinned: e.target.checked }))} /> 置顶
              </label>
              <button type="submit" disabled={newsBusy} style={{ marginLeft: 'auto', padding: '8px 24px', backgroundColor: '#a3be8c', color: '#000', border: 'none', cursor: newsBusy ? 'wait' : 'pointer', fontWeight: 'bold', borderRadius: '4px', opacity: newsBusy ? 0.6 : 1 }}>
                {newsBusy ? '发布中…' : '📢 发布动态'}
              </button>
            </div>
          </form>

          <div style={{ marginTop: '15px' }}>
            <div style={{ color: '#888', fontSize: '13px', marginBottom: '10px' }}>已发布 {announcements.length} 条</div>
            {announcements.length === 0 ? (
              <div style={{ color: '#4c566a', fontSize: '13px', padding: '10px 0' }}>暂无动态</div>
            ) : announcements.map(a => (
              <div key={a.id} style={{ display: 'flex', gap: '15px', alignItems: 'flex-start', padding: '12px 0', borderBottom: '1px solid #222' }}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ color: '#eceff4', fontWeight: 'bold' }}>
                    {a.is_pinned && <span style={{ color: '#ebcb8b', marginRight: '6px' }}>[置顶]</span>}
                    {a.title}
                    <span style={{ color: '#666', fontSize: '12px', fontWeight: 'normal', marginLeft: '10px' }}>{new Date(a.created_at).toLocaleString('zh-CN', { hour12: false })}</span>
                  </div>
                  {a.content && <div style={{ color: '#9ca3af', fontSize: '13px', marginTop: '4px', whiteSpace: 'pre-wrap', lineHeight: 1.6, maxHeight: '4.8em', overflow: 'hidden', textAlign: 'left' }}>{a.content}</div>}
                  {a.contest_id && <div style={{ color: '#88c0d0', fontSize: '12px', marginTop: '4px' }}>📜 附带章程链接：{contestNameOf(a.contest_id)}</div>}
                </div>
                <button onClick={() => handleDeleteNews(a)} style={{ padding: '4px 12px', backgroundColor: 'transparent', color: '#bf616a', border: '1px solid #bf616a', cursor: 'pointer', fontSize: '12px', borderRadius: '4px', flexShrink: 0 }}>🗑️ 删除</button>
              </div>
            ))}
          </div>
        </div>

        {/* 赛事时空大闸 */}
        <div style={{ padding: '20px', background: '#111', border: '1px solid #222', borderRadius: '4px' }}>
          <h3 style={{ margin: '0 0 20px 0', color: '#ebcb8b', display: 'flex', alignItems: 'center', gap: '8px' }}>⏳ 赛事生命周期与展厅时空大闸</h3>
          
          <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
            <div style={{ display: 'flex', alignItems: 'center', paddingBottom: '15px', borderBottom: '1px dashed #333' }}>
              <label style={{ color: '#d08770', fontWeight: 'bold', display: 'flex', alignItems: 'center' }}>
                🔴 前台截稿死线 (截止后转入死库评审，不可提交新稿): 
                <input 
                  type="date"
                  value={galleryTime.deadline} 
                  onChange={e => setGalleryTime(prev => ({ ...prev, deadline: e.target.value }))} 
                  style={{ marginLeft: '15px', padding: '6px', background: '#222', color: '#fff', border: '1px solid #444', outline: 'none', borderRadius: '4px', fontFamily: 'monospace' }}
                />
              </label>
            </div>

            <div style={{ display: 'flex', gap: '25px', alignItems: 'center', flexWrap: 'wrap' }}>
              <label style={{ color: '#a3be8c', fontWeight: 'bold', display: 'flex', alignItems: 'center' }}>
                🏛️ 展厅启封日期: 
                <input 
                  type="date" 
                  value={galleryTime.start} 
                  onChange={e => setGalleryTime(prev => ({ ...prev, start: e.target.value }))} 
                  style={{ marginLeft: '10px', padding: '6px', background: '#222', color: '#fff', border: '1px solid #444', outline: 'none', borderRadius: '4px', fontFamily: 'monospace' }}
                />
              </label>
              
              <label style={{ color: '#a3be8c', fontWeight: 'bold', display: 'flex', alignItems: 'center' }}>
                展厅闭馆日期: 
                <input 
                  type="date" 
                  value={galleryTime.end} 
                  onChange={e => setGalleryTime(prev => ({ ...prev, end: e.target.value }))} 
                  style={{ marginLeft: '10px', padding: '6px', background: '#222', color: '#fff', border: '1px solid #444', outline: 'none', borderRadius: '4px', fontFamily: 'monospace' }}
                />
              </label>

              <button 
                onClick={handleSaveTime} 
                style={{ marginLeft: 'auto', padding: '8px 20px', backgroundColor: '#a3be8c', color: '#000', border: 'none', borderRadius: '4px', cursor: 'pointer', fontWeight: 'bold' }}
              >
                云端同步锁定
              </button>
            </div>
          </div>
        </div>

        {/* 评审引擎 */}
        <div style={{ padding: '20px', background: '#111', border: '1px solid #222', borderRadius: '4px' }}>
          <h3 style={{ margin: '0 0 15px 0', color: '#88c0d0' }}>⚡ 评审引擎与全局中控</h3>
          <div style={{ display: 'flex', gap: '20px', alignItems: 'center', marginBottom: '20px' }}>
            <div style={{ background: '#222', padding: '10px 20px', borderLeft: '4px solid #bf616a', borderRadius: '4px' }}>
              <span style={{ color: '#888' }}>当前视角下待审 (Pending): </span>
              <strong style={{ fontSize: '20px', color: '#bf616a', marginLeft: '10px' }}>{pendingCount}</strong> 篇
            </div>
            <button onClick={handleStartReviewEngine} disabled={isReviewing || pendingCount === 0 || !!reviewBlockedReason}
              title={reviewBlockedReason || (pendingCount === 0 ? '当前没有待审作品' : '')}
              style={{ padding: '12px 24px', backgroundColor: (pendingCount === 0 || reviewBlockedReason) ? '#444' : '#5e81ac', color: (pendingCount === 0 || reviewBlockedReason) ? '#888' : '#fff', border: 'none', cursor: (pendingCount === 0 || reviewBlockedReason) ? 'not-allowed' : 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>{isReviewing ? "🤖 评审中..." : "⚡ 启动评审"}</button>
            <button onClick={handleRunGlobalCuration} disabled={isCurating || works.length === 0} style={{ padding: '12px 24px', backgroundColor: '#d08770', color: '#fff', border: 'none', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>{isCurating ? "📊 计算中..." : "📊 全局策展划线 (Top 5%)"}</button>
            <button onClick={handleRequeueStuck} title="把卡在“评审中”的作品退回待审（仅在无批次运行时用）" style={{ padding: '12px 20px', backgroundColor: 'transparent', color: '#ebcb8b', border: '1px solid #ebcb8b', cursor: 'pointer', fontWeight: 'bold', borderRadius: '4px' }}>🔧 重置卡死评审</button>
          </div>
          {reviewBlockedReason && (
            <div style={{ color: '#ebcb8b', fontSize: '12px', margin: '-8px 0 12px' }}>⏳ {reviewBlockedReason}</div>
          )}
          <div style={{ background: '#000', padding: '15px', borderRadius: '4px', height: '120px', overflowY: 'auto', border: '1px solid #333', fontSize: '12px', lineHeight: '1.6' }}>
            {logMessages.length === 0 ? <span style={{ color: '#4c566a' }}>&gt;_ 等待中控调度...</span> : logMessages.map((log, i) => <div key={i} style={{ color: log.includes('❌') ? '#bf616a' : log.includes('✅') || log.includes('SUCCESS') ? '#a3be8c' : '#d8dee9' }}>{log}</div>)}
          </div>
        </div>

        {/* 展厅推荐管理 */}
        <div style={{ padding: '20px', background: '#111', border: '1px solid #222', borderRadius: '4px' }}>
          
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', marginBottom: '20px', paddingBottom: '15px', borderBottom: '1px dashed #333' }}>
            <div>
              <h3 style={{ margin: '0 0 10px 0', color: '#b48ead' }}>🏆 新艺文社竞赛厅 · 作品库人工策展（共 {works.length} 篇）</h3>
              <p style={{ margin: 0, color: '#64748b', fontSize: '12px', maxWidth: '600px', lineHeight: '1.5' }}>
                💡 <strong>工作流提示</strong>：您可以在下方列表中单独审阅并挑选作品。选定后，在【闭馆状态下】点击右侧的“预览展厅排版”，即可从上帝视角俯瞰最终展出效果。确认无误后，再开启全网展厅大闸。
              </p>
            </div>
            
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: '10px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '15px' }}>
                <span style={{ color: '#888', fontSize: '13px' }}>
                  全网展出状态：
                  <strong style={{ color: isGalleryActive ? '#a3be8c' : '#bf616a', marginLeft: '5px' }}>
                    {isGalleryActive ? "🟢 已公开" : "🔴 锁定中"}
                  </strong>
                </span>
                
                {/* 🚨 核心逻辑修复：展厅处于未公开（锁定）状态时，才显示预览按钮 */}
                {!isGalleryActive && (
                  <button 
                    onClick={() => setShowGalleryPreview(true)}
                    style={{ padding: '8px 16px', backgroundColor: 'transparent', color: '#ebcb8b', border: '1px solid #ebcb8b', cursor: 'pointer', fontWeight: 'bold', fontSize: '13px', borderRadius: '4px' }}
                  >
                    👁️ 预览展厅最终排版
                  </button>
                )}
              </div>

              <button 
                onClick={handleToggleGalleryActive} 
                style={{ padding: '8px 20px', backgroundColor: isGalleryActive ? '#bf616a' : '#a3be8c', color: isGalleryActive ? '#fff' : '#000', border: 'none', cursor: 'pointer', fontWeight: 'bold', fontSize: '13px', borderRadius: '4px', width: '100%' }}
              >
                {isGalleryActive ? "🔒 紧急闭馆 (隐藏入展信息)" : "📢 确认放行 (全网公开展厅)"}
              </button>
            </div>
          </div>

          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: '13px' }}>
              <thead>
                <tr style={{ borderBottom: '2px solid #333', color: '#888' }}>
                  <th style={{ padding: '10px' }}>作品 UUID</th>
                  <th style={{ padding: '10px' }}>标题 / 署名</th>
                  <th style={{ padding: '10px' }}>字数</th>
                  <th style={{ padding: '10px' }}>AI 综合均分</th>
                  <th style={{ padding: '10px' }}>专家分歧度 (方差)</th>
                  <th style={{ padding: '10px', textAlign: 'center' }}>策展审阅</th>
                  <th style={{ padding: '10px' }}>主编推举金标</th>
                  <th style={{ padding: '10px' }}>展厅展示权重</th>
                </tr>
              </thead>
              <tbody>
                {works.map((work) => (
                  <tr key={work.id} style={{ borderBottom: '1px solid #222' }}>
                    <td style={{ padding: '10px', color: '#a3be8c' }}>{work.id.substring(0, 12)}...</td>
                    <td style={{ padding: '10px' }}>
                      <div style={{ color: '#eceff4' }}>{work.title ? `《${work.title}》` : <span style={{ color: '#4c566a' }}>[无标题]</span>}</div>
                      <div style={{ color: '#888', fontSize: '12px' }}>{bylineOf(work)}</div>
                    </td>
                    <td style={{ padding: '10px' }}>{work.word_count} 字</td>
                    <td style={{ padding: '10px', fontWeight: 'bold', color: '#ebcb8b' }}>{work.ai_total_score?.toFixed(1)}分</td>
                    <td style={{ padding: '10px', color: work.ai_variance > 20 ? '#bf616a' : '#d8dee9' }}>{work.ai_variance != null ? work.ai_variance.toFixed(2) : '—'}</td>
                    <td style={{ padding: '10px', textAlign: 'center' }}>
                      <button 
                        onClick={() => setPreviewWork(work)} 
                        style={{ padding: '4px 10px', backgroundColor: 'transparent', color: '#88c0d0', border: '1px solid #88c0d0', cursor: 'pointer', fontSize: '12px', borderRadius: '4px' }}
                      >
                        👁️ 单卷审阅
                      </button>
                    </td>
                    <td style={{ padding: '10px' }}>
                      <button onClick={() => handleToggleManualRecommend(work.id, work.is_manual_recommended)} style={{ padding: '4px 10px', backgroundColor: work.is_manual_recommended ? '#5e81ac' : '#333', color: '#fff', border: 'none', cursor: 'pointer', fontSize: '11px', borderRadius: '4px' }}>
                        {work.is_manual_recommended ? "💎 已推举" : "⚪ 选入展厅"}
                      </button>
                    </td>
                    <td style={{ padding: '10px' }}>
                      <input type="number" defaultValue={work.manual_rank} onBlur={(e) => handleUpdateRank(work.id, e.target.value)} style={{ width: '50px', padding: '4px', background: '#222', color: '#fff', border: '1px solid #444', textAlign: 'center', borderRadius: '4px' }} placeholder="0"/>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* 📚 陈伯吹新儿童文学绘本插画大赛厅布展 */}
        <ShowcaseAdmin addLog={addLog} />

        {/* ✍️ 陈伯吹新儿童文学创作大赛厅布展 */}
        <WritingHallAdmin addLog={addLog} />

        {/* 🎬 绘本动画订单（独立页面） */}
        <div style={{ background: '#111', border: '1px solid #333', borderRadius: '8px', padding: '20px', margin: '30px 0', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px' }}>
          <div>
            <h2 style={{ margin: 0, color: '#88c0d0', fontSize: '18px' }}>🎬 绘本动画订单</h2>
            <p style={{ margin: '6px 0 0', color: '#888', fontSize: '12px' }}>暂停 / 恢复接单，查看订单与出错原因，处理完后重新排队，改实际价格。</p>
          </div>
          <a href="/admin/animation" style={{ padding: '8px 18px', color: '#88c0d0', border: '1px solid #88c0d0', borderRadius: '4px', textDecoration: 'none' }}>打开</a>
        </div>

        {/* 🩺 存储状态：R2 与阿里云 OSS 公开桶、私有桶 */}
        <StorageStatus addLog={addLog} />

      </div>
    </div>
  );
}

// 统一提取的样式对象
const styles = {
  overlay: {
    position: 'fixed',
    top: 0, left: 0, right: 0, bottom: 0,
    backgroundColor: 'rgba(0,0,0,0.85)',
    display: 'flex',
    justifyContent: 'center',
    alignItems: 'center',
    zIndex: 9999,
    backdropFilter: 'blur(5px)'
  },
  previewModal: {
    backgroundColor: '#0a0a0a',
    border: '1px solid #444',
    borderRadius: '12px',
    padding: '30px',
    width: '90%',
    maxWidth: '900px',
    maxHeight: '90vh',
    display: 'flex',
    flexDirection: 'column',
    boxShadow: '0 20px 50px rgba(0,0,0,0.5)'
  },
  modalHeader: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    borderBottom: '1px solid #333', paddingBottom: '15px', marginBottom: '20px'
  },
  closeBtn: {
    background: 'none', border: 'none', color: '#bf616a', fontSize: '28px', cursor: 'pointer', fontWeight: 'bold'
  },
  galleryGrid: { display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))', gap: '25px' },
  galleryCard: { backgroundColor: '#111827', borderRadius: '12px', overflow: 'hidden', border: '1px solid #1f2937' },
  galleryImageContainer: { position: 'relative', width: '100%', height: '200px', backgroundColor: '#000' },
  galleryCardImage: { width: '100%', height: '100%', objectFit: 'cover', opacity: 0.9 },
  galleryGoldenBadge: { position: 'absolute', top: '12px', left: '12px', backgroundColor: '#fbbf24', color: '#000', padding: '4px 10px', fontSize: '11px', fontWeight: 'bold', borderRadius: '4px' },
  galleryCardBody: { padding: '20px' },
  galleryCardHeader: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '12px' },
  galleryWorkId: { fontSize: '11px', color: '#6b7280', fontFamily: 'monospace' },
  galleryScoreBadge: { fontSize: '12px', fontWeight: 'bold', color: '#10b981', backgroundColor: 'rgba(16, 185, 129, 0.1)', padding: '3px 8px', borderRadius: '20px' },
  galleryCardText: { fontSize: '13px', lineHeight: '1.6', color: '#9ca3af', marginBottom: '10px', textAlign: 'justify' }
};
