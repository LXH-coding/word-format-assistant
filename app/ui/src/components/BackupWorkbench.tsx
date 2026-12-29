import { useEffect, useMemo, useRef, useState } from 'react';
import { callApi } from '../api';
import type { BackupDeleteFailed, BackupItem, BackupSummary } from '../types';
import { copyText, formatBytes } from '../utils';
import { IconRefresh, IconX, Spinner } from '../icons';

interface BackupWorkbenchProps {
  closeRequestTick: number;
  refreshTick: number;
  onClose: () => void;
  onBackupsChanged: () => void;
}

type DeleteConfirm = {
  ids: string[];
  mode: 'single' | 'bulk' | 'all';
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export default function BackupWorkbench({
  closeRequestTick,
  refreshTick,
  onClose,
  onBackupsChanged,
}: BackupWorkbenchProps) {
  const [backups, setBackups] = useState<BackupItem[]>([]);
  const [summary, setSummary] = useState<BackupSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [localBusy, setLocalBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [failed, setFailed] = useState<BackupDeleteFailed[]>([]);
  const [search, setSearch] = useState('');
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [activeId, setActiveId] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<DeleteConfirm | null>(null);
  const [copyState, setCopyState] = useState<'idle' | 'ok' | 'fail'>('idle');
  const mountedRef = useRef(true);
  const requestSeq = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadBackups = async (showSpinner: boolean) => {
    const seq = ++requestSeq.current;
    if (showSpinner) setLoading(true);
    setError('');
    try {
      const res = await callApi('list_backups');
      if (!mountedRef.current || seq !== requestSeq.current) return;
      const nextBackups = res.backups || [];
      setBackups(nextBackups);
      setSummary(res.summary);
      const nextIds = new Set(nextBackups.map((item) => item.id));
      setSelectedIds((current) => new Set([...current].filter((id) => nextIds.has(id))));
      setActiveId((current) => {
        if (current && nextIds.has(current)) return current;
        return nextBackups[0]?.id || null;
      });
    } catch (err) {
      if (mountedRef.current && seq === requestSeq.current) setError(errorMessage(err));
    } finally {
      if (mountedRef.current && seq === requestSeq.current) setLoading(false);
    }
  };

  useEffect(() => {
    void loadBackups(true);
    // 仅在挂载时加载一次。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (refreshTick === 0) return;
    void loadBackups(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshTick]);

  useEffect(() => {
    if (closeRequestTick === 0) return;
    if (confirmDelete) {
      setConfirmDelete(null);
      return;
    }
    if (!localBusy) onClose();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [closeRequestTick]);

  const working = Boolean(localBusy) || loading;
  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return backups;
    return backups.filter((item) => {
      return (
        item.doc_name.toLowerCase().includes(term) ||
        item.file_name.toLowerCase().includes(term) ||
        (item.source_path || '').toLowerCase().includes(term)
      );
    });
  }, [backups, search]);

  const selectedCount = selectedIds.size;
  const active = backups.find((item) => item.id === activeId) || null;
  const allFilteredSelected =
    filtered.length > 0 && filtered.every((item) => selectedIds.has(item.id));
  const confirmNames = confirmDelete
    ? confirmDelete.ids
        .map((id) => backups.find((item) => item.id === id)?.doc_name || id)
        .filter(Boolean)
    : [];

  const runAction = async (label: string, action: () => Promise<void>) => {
    if (working) return;
    setLocalBusy(label);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (err) {
      if (mountedRef.current) setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLocalBusy('');
    }
  };

  const handleCopyPath = async (path: string) => {
    const ok = await copyText(path);
    setCopyState(ok ? 'ok' : 'fail');
    window.setTimeout(() => setCopyState('idle'), 1800);
  };

  const openConfirmDelete = (ids: string[], mode: DeleteConfirm['mode']) => {
    if (working || ids.length === 0) return;
    setConfirmDelete({ ids, mode });
  };

  const executeDelete = async () => {
    if (!confirmDelete || working) return;
    const { ids } = confirmDelete;
    setConfirmDelete(null);
    setLocalBusy('delete');
    setError('');
    setNotice('');
    try {
      const res = await callApi('delete_backups', ids);
      if (!mountedRef.current) return;
      const nextBackups = res.backups || [];
      setBackups(nextBackups);
      setSummary(res.summary);
      setFailed(res.failed || []);
      const nextIds = new Set(nextBackups.map((item) => item.id));
      setSelectedIds((current) => new Set([...current].filter((id) => nextIds.has(id))));
      setActiveId((current) => {
        if (current && nextIds.has(current)) return current;
        return nextBackups[0]?.id || null;
      });
      setNotice(
        res.failed.length > 0
          ? `已删除 ${res.deleted} 次备份，${res.failed.length} 项未能删除`
          : `已删除 ${res.deleted} 次备份`,
      );
      onBackupsChanged();
    } catch (err) {
      if (mountedRef.current) setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setLocalBusy('');
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-3">
      <div
        data-testid="backup-workbench"
        role="dialog"
        aria-modal="true"
        aria-labelledby="backup-workbench-title"
        className="relative flex h-[92vh] max-h-[92vh] w-full max-w-[900px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_24px_64px_rgba(24,24,27,0.22)]"
      >
        <header className="flex flex-none items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
          <div className="min-w-0">
            <h2 id="backup-workbench-title" className="text-[14px] font-semibold tracking-tight text-slate-900">
              备份管理
            </h2>
            <div className="mt-0.5 text-[10.5px] text-slate-500 tabular-nums">
              {summary
                ? `共 ${summary.count} 次备份 · 占用 ${formatBytes(summary.total_bytes)}`
                : '正在读取备份列表…'}
            </div>
          </div>
          <button
            type="button"
            aria-label="关闭备份管理"
            disabled={Boolean(localBusy)}
            onClick={onClose}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
          >
            <IconX className="h-4 w-4" />
          </button>
        </header>

        <div className="flex flex-none flex-wrap items-center gap-2 border-b border-slate-100 bg-[#f8f8f9] px-4 py-2.5">
          <input
            type="search"
            aria-label="搜索备份"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="按文档名、文件名或原路径搜索"
            className="control-field h-8 min-w-[180px] flex-1 px-2.5 text-[11px] text-slate-700 outline-none placeholder:text-slate-400"
          />
          <button
            type="button"
            disabled={working}
            onClick={() => void loadBackups(true)}
            className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
          >
            {loading ? <Spinner className="h-3 w-3" /> : <IconRefresh className="h-3 w-3" />}
            刷新
          </button>
          <button
            type="button"
            disabled={working}
            onClick={() =>
              void runAction('open-dir', async () => {
                await callApi('open_data_dir', 'backups');
              })
            }
            className="inline-flex h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
          >
            在文件夹中打开备份目录
          </button>
          <div className="ml-auto flex items-center gap-1.5">
            <button
              type="button"
              data-testid="backup-delete-selected"
              disabled={working || selectedCount === 0}
              onClick={() => openConfirmDelete([...selectedIds], 'bulk')}
              className="inline-flex h-8 items-center rounded-lg border border-red-200 bg-white px-2.5 text-[11px] font-medium text-red-600 transition hover:bg-red-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:text-slate-400 disabled:opacity-60"
            >
              删除所选（{selectedCount}）
            </button>
            {backups.length > 0 && (
              <button
                type="button"
                data-testid="backup-clear-all"
                disabled={working}
                onClick={() => openConfirmDelete(backups.map((item) => item.id), 'all')}
                className="inline-flex h-8 items-center rounded-lg bg-red-600 px-2.5 text-[11px] font-medium text-white transition hover:bg-red-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                清空全部备份…
              </button>
            )}
          </div>
        </div>

        {(error || notice || failed.length > 0) && (
          <div className="flex-none space-y-1.5 px-4 py-2">
            {error && (
              <div className="flex items-start gap-2 rounded-lg bg-red-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-red-700">
                <span className="min-w-0 flex-1 break-words">{error}</span>
                <button type="button" aria-label="关闭错误提示" onClick={() => setError('')}>
                  <IconX className="h-3 w-3" />
                </button>
              </div>
            )}
            {notice && (
              <div className="flex items-start gap-2 rounded-lg border border-emerald-200/70 bg-emerald-50/80 px-2.5 py-2 text-[10.5px] leading-relaxed text-emerald-800">
                <span className="min-w-0 flex-1 break-words">{notice}</span>
                <button type="button" aria-label="关闭提示" onClick={() => setNotice('')}>
                  <IconX className="h-3 w-3" />
                </button>
              </div>
            )}
            {failed.length > 0 && (
              <div
                data-testid="backup-delete-failed"
                className="flex items-start gap-2 rounded-lg border border-amber-200/80 bg-amber-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-amber-800"
              >
                <div className="min-w-0 flex-1 space-y-0.5">
                  <div className="font-medium">以下备份未能删除：</div>
                  {failed.map((item) => (
                    <div key={item.id} className="break-words">
                      · {item.name}：{item.reason}
                    </div>
                  ))}
                </div>
                <button type="button" aria-label="关闭失败提示" onClick={() => setFailed([])}>
                  <IconX className="h-3 w-3" />
                </button>
              </div>
            )}
          </div>
        )}

        <div className="flex min-h-0 flex-1 overflow-hidden">
          <div className="flex min-w-0 flex-1 flex-col border-r border-slate-200/80">
            <div className="flex flex-none items-center justify-between gap-2 border-b border-slate-100 bg-[#f8f8f9] px-3 py-2">
              <label className="flex items-center gap-1.5 text-[10.5px] font-medium text-slate-600">
                <input
                  type="checkbox"
                  checked={allFilteredSelected}
                  disabled={filtered.length === 0}
                  onChange={(event) => {
                    setSelectedIds((current) => {
                      const next = new Set(current);
                      if (event.target.checked) {
                        for (const item of filtered) next.add(item.id);
                      } else {
                        for (const item of filtered) next.delete(item.id);
                      }
                      return next;
                    });
                  }}
                  className="h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
                />
                全选当前筛选结果（{filtered.length}）
              </label>
              <span className="text-[10px] text-slate-400">共 {backups.length} 条</span>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto bg-white">
              {loading && backups.length === 0 ? (
                <div className="flex h-full items-center justify-center gap-2 text-[11px] text-slate-500">
                  <Spinner className="h-3.5 w-3.5" />
                  正在读取备份列表…
                </div>
              ) : filtered.length === 0 ? (
                <div className="px-4 py-10 text-center text-[11px] leading-relaxed text-slate-500">
                  {backups.length === 0
                    ? '暂无备份。每次实时应用修改前会自动生成一份内存快照备份。'
                    : '没有符合搜索条件的备份记录。'}
                </div>
              ) : (
                filtered.map((item) => {
                  const checked = selectedIds.has(item.id);
                  const isActive = item.id === activeId;
                  return (
                    <div
                      key={item.id}
                      data-testid={`backup-row-${item.id}`}
                      onClick={() => setActiveId(item.id)}
                      className={`flex cursor-pointer items-start gap-2.5 border-b border-slate-100 px-3 py-2.5 transition ${
                        isActive ? 'bg-blue-50/70' : 'hover:bg-slate-50/70'
                      }`}
                    >
                      <input
                        type="checkbox"
                        aria-label={`选择备份 ${item.doc_name}`}
                        checked={checked}
                        onClick={(event) => event.stopPropagation()}
                        onChange={(event) => {
                          setSelectedIds((current) => {
                            const next = new Set(current);
                            if (event.target.checked) next.add(item.id);
                            else next.delete(item.id);
                            return next;
                          });
                        }}
                        className="mt-0.5 h-3.5 w-3.5 shrink-0 rounded border-slate-300 accent-blue-600"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="min-w-0 flex-1 truncate text-[11.5px] font-medium text-slate-800" title={item.doc_name}>
                            {item.doc_name}
                          </span>
                          <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[9.5px] text-slate-500">
                            {item.ext}
                          </span>
                        </div>
                        <div className="mt-0.5 flex items-center justify-between gap-2 text-[10px] text-slate-500 tabular-nums">
                          <span>{item.created_at}</span>
                          <span>{formatBytes(item.size_bytes)}</span>
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </div>

          <aside className="flex w-[310px] shrink-0 flex-col overflow-y-auto bg-[#f8f8f9] p-3.5">
            {active ? (
              <div className="space-y-3">
                <div>
                  <div className="text-[10px] font-medium text-slate-500">文档名</div>
                  <div className="selectable mt-1 break-words text-[13px] font-semibold text-slate-900">
                    {active.doc_name}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2 text-[10.5px]">
                  <div className="rounded-lg bg-white px-2.5 py-2">
                    <div className="text-slate-400">备份时间</div>
                    <div className="mt-0.5 text-slate-700 tabular-nums">{active.created_at}</div>
                  </div>
                  <div className="rounded-lg bg-white px-2.5 py-2">
                    <div className="text-slate-400">大小与格式</div>
                    <div className="mt-0.5 text-slate-700 tabular-nums">
                      {formatBytes(active.size_bytes)} · {active.ext}
                    </div>
                  </div>
                </div>

                <div className="rounded-lg bg-white px-2.5 py-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[10px] font-medium text-slate-500">备份文件完整路径</span>
                    <button
                      type="button"
                      onClick={() => void handleCopyPath(active.file_path)}
                      className="shrink-0 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-[9.5px] text-slate-600 hover:bg-slate-50"
                    >
                      {copyState === 'ok' ? '已复制' : copyState === 'fail' ? '复制失败' : '复制路径'}
                    </button>
                  </div>
                  <div className="selectable mt-1 break-all text-[10px] leading-relaxed text-slate-600">
                    {active.file_path}
                  </div>
                </div>

                <div className="rounded-lg bg-white px-2.5 py-2">
                  <div className="text-[10px] font-medium text-slate-500">原文件完整路径</div>
                  {active.source_path ? (
                    <>
                      <div className="selectable mt-1 break-all text-[10px] leading-relaxed text-slate-600">
                        {active.source_path}
                      </div>
                      {!active.source_exists && (
                        <div className="mt-1.5 rounded-md bg-amber-50 px-2 py-1 text-[10px] text-amber-800">
                          原文件已移动或删除
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="mt-1 text-[10px] leading-relaxed text-slate-400">
                      未记录（升级前的旧备份）
                    </div>
                  )}
                </div>

                <div className="space-y-1.5">
                  <button
                    type="button"
                    disabled={working}
                    onClick={() =>
                      void runAction('reveal', async () => {
                        await callApi('reveal_backup', active.id);
                      })
                    }
                    className="inline-flex h-9 w-full items-center justify-center rounded-lg bg-blue-600 px-3 text-[11.5px] font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                  >
                    在文件夹中显示
                  </button>
                  <button
                    type="button"
                    disabled={working}
                    onClick={() =>
                      void runAction('open', async () => {
                        await callApi('open_backup', active.id);
                      })
                    }
                    className="inline-flex h-8 w-full items-center justify-center rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    打开备份文件
                  </button>
                  <button
                    type="button"
                    disabled={working || !active.source_path || !active.source_exists}
                    title={
                      !active.source_path
                        ? '升级前的旧备份未记录原文件路径'
                        : !active.source_exists
                          ? '原文件已移动或删除'
                          : '在资源管理器中定位原文档'
                    }
                    onClick={() =>
                      void runAction('reveal-source', async () => {
                        await callApi('reveal_source_doc', active.id);
                      })
                    }
                    className="inline-flex h-8 w-full items-center justify-center rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    打开原文档所在文件夹
                  </button>
                  <button
                    type="button"
                    disabled={working}
                    onClick={() => openConfirmDelete([active.id], 'single')}
                    className="inline-flex h-8 w-full items-center justify-center rounded-lg border border-red-200 bg-white px-3 text-[11px] font-medium text-red-600 transition hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    删除该备份
                  </button>
                </div>

                <div className="space-y-1.5 rounded-lg border border-slate-200/80 bg-white px-2.5 py-2 text-[10px] leading-relaxed text-slate-500">
                  <p>备份为修改前的内存快照副本。查看后如需恢复，请在 Word/WPS 中「另存为」到目标位置，勿直接覆盖重要文档。</p>
                  {active.ext === '.xml' && (
                    <p className="text-amber-700">该备份为 .xml 格式，可用 Word 打开后另存为 .docx。</p>
                  )}
                </div>
              </div>
            ) : (
              <div className="flex h-full items-center justify-center px-4 text-center text-[11px] leading-relaxed text-slate-500">
                选择左侧一条备份记录查看详情
              </div>
            )}
          </aside>
        </div>

        {confirmDelete && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-slate-950/25 p-4">
            <div
              role="alertdialog"
              aria-modal="true"
              className="w-full max-w-[400px] rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_20px_48px_rgba(24,24,27,0.2)]"
            >
              <h3 className="text-[13px] font-semibold text-slate-900">
                {confirmDelete.mode === 'all'
                  ? `清空全部 ${confirmDelete.ids.length} 次备份（共 ${formatBytes(summary?.total_bytes || 0)}）？`
                  : confirmDelete.mode === 'single'
                    ? '确认删除该备份？'
                    : `确认删除所选 ${confirmDelete.ids.length} 次备份？`}
              </h3>
              <p className="mt-1.5 text-[11px] leading-relaxed text-slate-600">
                {confirmNames.length > 0 && (
                  <>
                    涉及文档：
                    {confirmNames.slice(0, 3).join('、')}
                    {confirmNames.length > 3 ? ` 等 ${confirmNames.length} 份` : ''}
                    。
                  </>
                )}
              </p>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
                将优先移入 Windows 回收站；若回收站不可用则直接删除。
              </p>
              <div className="mt-3 flex items-center justify-end gap-2">
                <button
                  type="button"
                  disabled={Boolean(localBusy)}
                  onClick={() => setConfirmDelete(null)}
                  className="h-8 rounded-lg border border-slate-200 bg-white px-3 text-[11.5px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  取消
                </button>
                <button
                  type="button"
                  data-testid="backup-delete-confirm"
                  disabled={Boolean(localBusy)}
                  onClick={() => void executeDelete()}
                  className="h-8 rounded-lg bg-red-600 px-3 text-[11.5px] font-semibold text-white hover:bg-red-700 disabled:opacity-50"
                >
                  确认删除
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
