// StorageStatus.jsx —— 管理后台"🩺 存储状态"
// 检查 Cloudflare R2（海外）与阿里云 OSS 香港公开桶（展厅图片、绘本动画的国内副本）、
// 私有桶（竞赛厅参赛配图的国内副本）：能否写入、公开地址能否访问、私有桶是否真的私有、展厅图片国内副本是否齐全；
// 以及数据库每日备份（anim-worker 上 ops/db-backup 写入私有桶的 latest.json）是否按时完成、能否恢复。
// 后端接口：GET /api/v1/media/admin/storage-status（写入的测试文件检查完即删除）。
import React, { useState } from 'react';
import { adminStorageStatus } from './media';

const icon = (ok) => (ok === true ? '✅' : ok === false ? '❌' : '⚪');
const color = (ok) => (ok === true ? '#a3be8c' : ok === false ? '#bf616a' : '#888');

export default function StorageStatus({ addLog = () => {} }) {
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [err, setErr] = useState('');

  const check = async () => {
    setBusy(true); setErr('');
    try {
      const r = await adminStorageStatus();
      setRes(r);
      const bad = r.checks.filter(c => c.ok === false);
      addLog(bad.length ? `🩺 存储检查：${bad.length} 项异常（${bad.map(c => `${c.group}·${c.name}`).join('、')}）` : '🩺 存储检查：全部正常');
    } catch (e) {
      setErr(e.message);
    } finally { setBusy(false); }
  };

  const groups = res ? [...new Set(res.checks.map(c => c.group))] : [];
  return (
    <div style={{ background: '#111', border: '1px solid #333', borderRadius: '8px', padding: '20px', margin: '30px 0' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px' }}>
        <div>
          <h2 style={{ margin: 0, color: '#88c0d0', fontSize: '18px' }}>🩺 存储状态</h2>
          <p style={{ margin: '6px 0 0', color: '#888', fontSize: '12px' }}>
            检查海外 R2、阿里云公开桶（展厅图片与动画的国内副本）、私有桶（参赛配图的国内副本），以及数据库每日备份是否按时完成。会写入并立即删除一个测试文件，约需 5–15 秒。
          </p>
        </div>
        <button onClick={check} disabled={busy} style={{ padding: '8px 18px', background: 'transparent', color: '#88c0d0', border: '1px solid #88c0d0', borderRadius: '4px', cursor: busy ? 'wait' : 'pointer' }}>
          {busy ? '⏳ 检查中…' : '开始检查'}
        </button>
      </div>
      {err && <div style={{ color: '#bf616a', marginTop: '12px', fontSize: '13px' }}>检查失败：{err}</div>}
      {res && (
        <div style={{ marginTop: '14px' }}>
          {groups.map(g => (
            <div key={g} style={{ marginBottom: '12px' }}>
              <div style={{ color: '#ebcb8b', fontWeight: 'bold', fontSize: '13px', marginBottom: '4px' }}>{g}</div>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12px' }}>
                <tbody>
                  {res.checks.filter(c => c.group === g).map((c, i) => (
                    <tr key={i} style={{ borderTop: '1px solid #222' }}>
                      <td style={{ padding: '5px 8px', width: '24px' }}>{icon(c.ok)}</td>
                      <td style={{ padding: '5px 8px', width: '140px', color: '#d8dee9' }}>{c.name}</td>
                      <td style={{ padding: '5px 8px', color: color(c.ok) }}>{c.detail}</td>
                      <td style={{ padding: '5px 8px', width: '70px', color: '#555', textAlign: 'right' }}>{c.ms ? `${c.ms} ms` : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
          <div style={{ color: '#555', fontSize: '11px' }}>检查时间：{new Date(res.checked_at * 1000).toLocaleString()}　✅ 正常　❌ 异常　⚪ 未启用或无法判断</div>
        </div>
      )}
    </div>
  );
}
