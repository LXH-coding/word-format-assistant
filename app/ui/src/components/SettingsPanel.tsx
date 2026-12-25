import { useCallback, useEffect, useRef, useState } from 'react';
import { callApi } from '../api';
import logoUrl from '../assets/logo.png';
import type { PresetItem, SettingsOverview, UpdateState } from '../types';
import { IconCopy, IconImport, IconRefresh, IconX, Spinner } from '../icons';

type DataDirKind = 'presets' | 'backups' | 'logs';
type UpdateBusyAction = '' | 'check' | 'install' | 'exit' | 'dismiss';

interface SettingsPanelProps {
  onClose: () => void;
  presets: PresetItem[];
  presetId: string;
  onSelectPreset: (id: string) => void;
  onPresetsChange: (presets: PresetItem[]) => void;
  onTop: boolean;
  onChangeOnTop: (next: boolean) => Promise<void>;
  onImportTemplate: () => void;
  importBusy: boolean;
  busy: boolean;
  bootstrapVersion: string;
}

const DEFAULT_REPO_URL = 'https://github.com/LXH-coding/word-format-assistant';

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  if (unitIndex === 0) return `${Math.round(value)} B`;
  const rounded = value >= 100 ? value.toFixed(0) : value.toFixed(1).replace(/\.0$/, '');
  return `${rounded} ${units[unitIndex]}`;
}

function SettingSwitch({
  label,
  checked,
  testId,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  testId: string;
  disabled: boolean;
  onChange: () => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      data-testid={testId}
      disabled={disabled}
      onClick={onChange}
      className="flex w-full items-center justify-between gap-2 rounded-lg px-1 py-1.5 text-left text-[11.5px] text-slate-700 transition hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50"
    >
      <span className="min-w-0 flex-1">{label}</span>
      <span
        aria-hidden="true"
        className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition ${
          checked ? 'bg-blue-600' : 'bg-slate-300'
        }`}
      >
        <span
          className={`absolute h-4 w-4 rounded-full bg-white shadow-sm transition-transform ${
            checked ? 'translate-x-[18px]' : 'translate-x-0.5'
          }`}
        />
      </span>
    </button>
  );
}

export default function SettingsPanel({
  onClose,
  presets,
  presetId,
  onSelectPreset,
  onPresetsChange,
  onTop,
  onChangeOnTop,
  onImportTemplate,
  importBusy,
  busy,
  bootstrapVersion,
}: SettingsPanelProps) {
  const [overview, setOverview] = useState<SettingsOverview | null>(null);
  const [overviewLoading, setOverviewLoading] = useState(false);
  const [autoCheck, setAutoCheck] = useState(true);
  const [autoBusy, setAutoBusy] = useState(false);
  const [onTopBusy, setOnTopBusy] = useState(false);
  const [settingsError, setSettingsError] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [presetBusyId, setPresetBusyId] = useState('');
  const [openingDir, setOpeningDir] = useState<DataDirKind | null>(null);

  const [updateState, setUpdateState] = useState<UpdateState | null>(null);
  const [updateBusy, setUpdateBusy] = useState<UpdateBusyAction>('');
  const [updateActionError, setUpdateActionError] = useState('');
  const [updateNotice, setUpdateNotice] = useState('');
  const [copyStatus, setCopyStatus] = useState<'' | 'copied' | 'error'>('');

  const mountedRef = useRef(true);
  const updateMutationRef = useRef(0);
  const copyTimerRef = useRef<number | undefined>(undefined);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (copyTimerRef.current !== undefined) window.clearTimeout(copyTimerRef.current);
    };
  }, []);

  const loadOverview = useCallback(async () => {
    setOverviewLoading(true);
    setSettingsError('');
    try {
      const data = await callApi<SettingsOverview>('get_settings_overview');
      if (!mountedRef.current) return;
      setOverview(data);
      setAutoCheck(data.settings?.auto_check_update ?? true);
    } catch (error) {
      if (mountedRef.current) setSettingsError(errorMessage(error));
    } finally {
      if (mountedRef.current) setOverviewLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    setConfirmDeleteId(null);
  }, [presetId]);

  const applyUpdateState = (next: UpdateState) => {
    if (!mountedRef.current) return;
    updateMutationRef.current += 1;
    setUpdateState(next);
  };

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    const poll = async () => {
      const mutationAtStart = updateMutationRef.current;
      let next: UpdateState | null = null;
      try {
        const response = await callApi<{ state: UpdateState }>('get_update_state');
        next = response.state ?? null;
      } catch {
        next = null;
      }
      if (cancelled || !mountedRef.current) return;
      if (next && mutationAtStart === updateMutationRef.current) {
        setUpdateState(next);
      }
      const delay =
        next && (next.status === 'checking' || next.status === 'downloading') ? 500 : 3000;
      timer = window.setTimeout(() => void poll(), delay);
    };

    void poll();
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, []);

  const handleOnTopToggle = async () => {
    if (busy || onTopBusy) return;
    setOnTopBusy(true);
    setSettingsError('');
    try {
      await onChangeOnTop(!onTop);
    } catch (error) {
      if (mountedRef.current) setSettingsError(errorMessage(error));
    } finally {
      if (mountedRef.current) setOnTopBusy(false);
    }
  };

  const handleAutoCheckToggle = async () => {
    if (busy || autoBusy) return;
    const previous = autoCheck;
    const next = !previous;
    setAutoCheck(next);
    setAutoBusy(true);
    setSettingsError('');
    try {
      await callApi('set_auto_check_update', next);
      if (!mountedRef.current) return;
      setOverview((current) =>
        current
          ? {
              ...current,
              settings: { ...current.settings, auto_check_update: next },
            }
          : current,
      );
    } catch (error) {
      if (!mountedRef.current) return;
      setAutoCheck(previous);
      setSettingsError(errorMessage(error));
    } finally {
      if (mountedRef.current) setAutoBusy(false);
    }
  };

  const handleUsePreset = (id: string) => {
    if (busy || presetBusyId) return;
    setConfirmDeleteId(null);
    setSettingsError('');
    onSelectPreset(id);
  };

  const handleDeletePreset = async (id: string) => {
    if (busy || presetBusyId) return;
    setPresetBusyId(id);
    setSettingsError('');
    try {
      const response = await callApi<{ presets?: PresetItem[] }>('delete_custom_preset', id);
      if (!mountedRef.current) return;
      const nextPresets = Array.isArray(response.presets)
        ? response.presets
        : presets.filter((preset) => preset.id !== id);
      onPresetsChange(nextPresets);
      setConfirmDeleteId(null);
      if (id === presetId) onSelectPreset(nextPresets[0]?.id || '');
    } catch (error) {
      if (mountedRef.current) setSettingsError(errorMessage(error));
    } finally {
      if (mountedRef.current) setPresetBusyId('');
    }
  };

  const handleOpenDir = async (kind: DataDirKind) => {
    if (openingDir) return;
    setOpeningDir(kind);
    setSettingsError('');
    try {
      await callApi('open_data_dir', kind);
    } catch (error) {
      if (mountedRef.current) setSettingsError(errorMessage(error));
    } finally {
      if (mountedRef.current) setOpeningDir(null);
    }
  };

  const updateActive =
    updateState?.status === 'checking' || updateState?.status === 'downloading';
  const updateFrozen = updateState?.frozen ?? overview?.frozen ?? false;

  const handleCheckUpdate = async () => {
    if (busy || updateBusy || updateActive) return;
    setUpdateBusy('check');
    setUpdateActionError('');
    setUpdateNotice('');
    try {
      const response = await callApi<{ state: UpdateState }>('check_update');
      if (response.state) applyUpdateState(response.state);
    } catch (error) {
      if (mountedRef.current) setUpdateActionError(errorMessage(error));
    } finally {
      if (mountedRef.current) setUpdateBusy('');
    }
  };

  const handleInstallNow = async () => {
    if (updateBusy || !updateFrozen) return;
    setUpdateBusy('install');
    setUpdateActionError('');
    setUpdateNotice('');
    try {
      const response = await callApi<{ state?: UpdateState; closing?: boolean }>(
        'install_update_now',
      );
      if (response.state) applyUpdateState(response.state);
      if (mountedRef.current) {
        setUpdateNotice(response.closing ? '正在重启并安装更新…' : '正在启动更新安装…');
      }
    } catch (error) {
      if (mountedRef.current) setUpdateActionError(errorMessage(error));
    } finally {
      if (mountedRef.current) setUpdateBusy('');
    }
  };

  const handleInstallOnExit = async () => {
    if (updateBusy || !updateFrozen) return;
    setUpdateBusy('exit');
    setUpdateActionError('');
    setUpdateNotice('');
    try {
      const response = await callApi<{ state?: UpdateState; message?: string }>(
        'install_update_on_exit',
      );
      if (response.state) applyUpdateState(response.state);
      if (mountedRef.current) {
        setUpdateNotice(response.message || '已登记退出时安装，关闭窗口后自动更新');
      }
    } catch (error) {
      if (mountedRef.current) setUpdateActionError(errorMessage(error));
    } finally {
      if (mountedRef.current) setUpdateBusy('');
    }
  };

  const handleDismissUpdate = async () => {
    if (updateBusy) return;
    setUpdateBusy('dismiss');
    setUpdateActionError('');
    setUpdateNotice('');
    try {
      const response = await callApi<{ state: UpdateState }>('dismiss_update');
      if (response.state) applyUpdateState(response.state);
      if (mountedRef.current) setUpdateNotice('已设为稍后提醒');
    } catch (error) {
      if (mountedRef.current) setUpdateActionError(errorMessage(error));
    } finally {
      if (mountedRef.current) setUpdateBusy('');
    }
  };

  const currentVersion =
    updateState?.current_version || overview?.version || bootstrapVersion || '—';
  const publisher = overview?.publisher || 'LXH';
  const repoUrl = overview?.repo_url || DEFAULT_REPO_URL;
  const customPresets = presets.filter((preset) => !preset.builtin);
  const backupSummary = overview
    ? `备份文件：${overview.backup?.count ?? 0} 个 · ${formatBytes(overview.backup?.total_bytes ?? 0)}`
    : overviewLoading
      ? '备份文件：读取中…'
      : '备份文件：暂无数据';

  const handleCopyRepoUrl = async () => {
    let copied = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(repoUrl);
        copied = true;
      }
    } catch {
      copied = false;
    }

    if (!copied) {
      let textarea: HTMLTextAreaElement | null = null;
      try {
        textarea = document.createElement('textarea');
        textarea.value = repoUrl;
        textarea.setAttribute('readonly', '');
        textarea.style.position = 'fixed';
        textarea.style.opacity = '0';
        textarea.style.pointerEvents = 'none';
        document.body.appendChild(textarea);
        textarea.focus();
        textarea.select();
        copied = document.execCommand('copy');
      } catch {
        copied = false;
      } finally {
        textarea?.remove();
      }
    }

    if (!mountedRef.current) return;
    if (copyTimerRef.current !== undefined) window.clearTimeout(copyTimerRef.current);
    if (copied) {
      setCopyStatus('copied');
      copyTimerRef.current = window.setTimeout(() => {
        if (mountedRef.current) setCopyStatus('');
      }, 1800);
    } else {
      setCopyStatus('error');
    }
  };

  const renderUpdateStatus = () => {
    const status = updateState?.status || 'idle';
    if (status === 'checking') {
      return (
        <div className="flex items-center gap-1.5 text-[11px] text-blue-700">
          <Spinner className="h-3.5 w-3.5" />
          <span>正在检查更新…</span>
        </div>
      );
    }
    if (status === 'downloading') {
      return (
        <div>
          <div className="h-1.5 overflow-hidden rounded-full bg-blue-100">
            <div className="h-full w-1/3 animate-progress rounded-full bg-blue-600" />
          </div>
          <div className="mt-2 break-words text-[10.5px] leading-relaxed text-blue-700">
            正在下载 {updateState?.filename || '更新包'}（{formatBytes(updateState?.size ?? 0)}）
          </div>
        </div>
      );
    }
    if (status === 'ready' && updateState) {
      return (
        <div>
          <div className="text-[11.5px] font-semibold text-slate-800">
            新版本 v{updateState.version} 已就绪
          </div>
          {updateState.dismissed && (
            <div className="mt-0.5 text-[10.5px] text-slate-500">已设为稍后提醒</div>
          )}
          {updateState.pending_on_exit && (
            <div className="mt-0.5 text-[10.5px] text-emerald-700">已登记退出时安装</div>
          )}
          <div
            data-testid="update-notes"
            className="selectable mt-2 max-h-28 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-slate-600"
          >
            {updateState.notes || '本次更新暂无说明。'}
          </div>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <button
              type="button"
              data-testid="update-install-now"
              disabled={Boolean(updateBusy) || !updateFrozen}
              onClick={() => void handleInstallNow()}
              className="col-span-2 inline-flex h-8 items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-2 text-[11px] font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {updateBusy === 'install' && <Spinner className="h-3 w-3" />}
              立即重启安装
            </button>
            <button
              type="button"
              data-testid="update-install-exit"
              disabled={Boolean(updateBusy) || !updateFrozen}
              onClick={() => void handleInstallOnExit()}
              className="inline-flex h-8 items-center justify-center rounded-lg border border-slate-200 bg-white px-1.5 text-[10.5px] text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {updateBusy === 'exit' && <Spinner className="mr-1 h-3 w-3" />}
              退出时安装
            </button>
            <button
              type="button"
              data-testid="update-dismiss"
              disabled={Boolean(updateBusy)}
              onClick={() => void handleDismissUpdate()}
              className="inline-flex h-8 items-center justify-center rounded-lg px-1.5 text-[10.5px] text-slate-500 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              稍后
            </button>
          </div>
          {!updateFrozen && (
            <div
              data-testid="update-frozen-hint"
              className="mt-2 text-[10.5px] leading-relaxed text-amber-700"
            >
              源码运行模式不支持自替换安装，打包安装版可用
            </div>
          )}
        </div>
      );
    }
    if (status === 'up_to_date') {
      return <div className="text-[11px] font-medium text-emerald-700">当前已是最新版本</div>;
    }
    if (status === 'error') {
      return (
        <div
          data-testid="update-error"
          className="break-words rounded-lg bg-red-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-red-700"
        >
          {updateState?.error || updateState?.message || '检查更新失败'}
        </div>
      );
    }
    return <div className="text-[11px] text-slate-500">尚未检查更新</div>;
  };

  return (
    <aside
      data-testid="settings-sidebar"
      className="flex h-full w-[248px] shrink-0 flex-col border-r border-slate-200/80 bg-[#f6f6f7]"
    >
      <div className="flex h-12 flex-none items-center justify-between border-b border-slate-200/80 bg-white px-3">
        <h2 className="text-[13px] font-semibold tracking-tight text-slate-900">设置</h2>
        <button
          type="button"
          data-testid="settings-close"
          aria-label="关闭设置"
          title="关闭设置"
          onClick={onClose}
          className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
        >
          <IconX className="h-4 w-4" />
        </button>
      </div>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-3 py-3">
        {settingsError && (
          <div
            data-testid="settings-error"
            role="alert"
            className="sticky top-0 z-10 break-words rounded-lg bg-red-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-red-700 shadow-sm"
          >
            {settingsError}
          </div>
        )}

        <section data-testid="settings-section-general">
          <h3 className="mb-2 px-0.5 text-[11px] font-semibold tracking-wide text-slate-500">
            常规
          </h3>
          <div className="surface-card divide-y divide-slate-100 px-2.5 py-1">
            <SettingSwitch
              label="窗口置顶"
              checked={onTop}
              testId="settings-on-top"
              disabled={busy || onTopBusy}
              onChange={() => void handleOnTopToggle()}
            />
            <SettingSwitch
              label="启动时自动检查更新"
              checked={autoCheck}
              testId="settings-auto-update"
              disabled={busy || autoBusy || overviewLoading}
              onChange={() => void handleAutoCheckToggle()}
            />
          </div>
        </section>

        <section data-testid="settings-section-presets">
          <h3 className="mb-2 px-0.5 text-[11px] font-semibold tracking-wide text-slate-500">
            预设与模板
          </h3>
          <div className="surface-card p-2.5">
            <button
              type="button"
              data-testid="import-template"
              disabled={busy || importBusy}
              onClick={onImportTemplate}
              className="inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 text-[11px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {importBusy ? <Spinner className="h-3.5 w-3.5" /> : <IconImport className="h-3.5 w-3.5" />}
              导入模板
            </button>

            <div className="mt-3 text-[10.5px] font-medium text-slate-500">自定义预设</div>
            {customPresets.length === 0 ? (
              <div className="mt-1.5 rounded-lg border border-dashed border-slate-200 bg-slate-50/70 px-2.5 py-2.5 text-[10.5px] leading-relaxed text-slate-500">
                暂无自定义预设，可导入 .docx 模板生成
              </div>
            ) : (
              <div className="mt-1.5 divide-y divide-slate-100 overflow-hidden rounded-lg border border-slate-200/80 bg-white">
                {customPresets.map((preset) => {
                  const confirming = confirmDeleteId === preset.id;
                  const current = preset.id === presetId;
                  return (
                    <div
                      key={preset.id}
                      className="px-2.5 py-2"
                    >
                      <div className="flex items-center gap-1.5">
                        <span
                          className="min-w-0 flex-1 truncate text-[11px] font-medium text-slate-700"
                          title={preset.name}
                        >
                          {preset.name}
                        </span>
                        {current ? (
                          <span className="shrink-0 rounded-full bg-blue-50 px-2 py-0.5 text-[10.5px] font-medium text-blue-700">
                            当前使用
                          </span>
                        ) : (
                          <button
                            type="button"
                            data-testid={`preset-use-${preset.id}`}
                            disabled={busy || Boolean(presetBusyId)}
                            onClick={() => handleUsePreset(preset.id)}
                            className="shrink-0 rounded-md px-1.5 py-0.5 text-[10.5px] font-medium text-blue-600 transition hover:bg-blue-50 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            使用
                          </button>
                        )}
                        {!confirming && (
                          <button
                            type="button"
                            data-testid={`preset-delete-${preset.id}`}
                            disabled={busy || Boolean(presetBusyId)}
                            onClick={() => {
                              setConfirmDeleteId(preset.id);
                              setSettingsError('');
                            }}
                            className="shrink-0 rounded-md px-1.5 py-0.5 text-[10.5px] text-slate-500 transition hover:bg-red-50 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            删除
                          </button>
                        )}
                      </div>
                      {confirming && (
                        <div className="mt-1.5 flex items-center gap-1.5 border-t border-slate-100 pt-2">
                          <span className="min-w-0 flex-1 text-[10.5px] font-medium text-red-600">
                            确认删除？
                          </span>
                          <button
                            type="button"
                            data-testid={`preset-delete-confirm-${preset.id}`}
                            disabled={busy || presetBusyId === preset.id}
                            onClick={() => void handleDeletePreset(preset.id)}
                            className="rounded-md bg-red-600 px-2 py-1 text-[10.5px] font-medium text-white transition hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            {presetBusyId === preset.id ? '删除中…' : '确认'}
                          </button>
                          <button
                            type="button"
                            data-testid={`preset-delete-cancel-${preset.id}`}
                            disabled={presetBusyId === preset.id}
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded-md px-2 py-1 text-[10.5px] text-slate-500 transition hover:bg-slate-100 disabled:opacity-50"
                          >
                            取消
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            <button
              type="button"
              data-testid="open-presets-dir"
              disabled={openingDir !== null}
              onClick={() => void handleOpenDir('presets')}
              className="mt-2.5 inline-flex h-8 w-full items-center justify-center rounded-lg border border-slate-200 bg-white px-2 text-[10.5px] text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {openingDir === 'presets' ? <Spinner className="mr-1 h-3 w-3" /> : null}
              打开预设目录
            </button>
          </div>
        </section>

        <section data-testid="settings-section-backup">
          <h3 className="mb-2 px-0.5 text-[11px] font-semibold tracking-wide text-slate-500">
            备份与日志
          </h3>
          <div className="surface-card p-2.5">
            <div className="flex items-center gap-2">
              <span
                data-testid="backup-summary"
                className="min-w-0 flex-1 text-[10.5px] leading-relaxed text-slate-600 tabular-nums"
              >
                {backupSummary}
              </span>
              <button
                type="button"
                data-testid="settings-refresh-backup"
                aria-label="刷新备份统计"
                title="刷新备份统计"
                disabled={overviewLoading}
                onClick={() => void loadOverview()}
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {overviewLoading ? (
                  <Spinner className="h-3 w-3" />
                ) : (
                  <IconRefresh className="h-3 w-3" />
                )}
              </button>
            </div>
            <div className="mt-2.5 space-y-1.5">
              <button
                type="button"
                data-testid="open-backups-dir"
                disabled={openingDir !== null}
                onClick={() => void handleOpenDir('backups')}
                className="inline-flex h-8 w-full items-center justify-center rounded-lg border border-slate-200 bg-white px-2 text-[10.5px] text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {openingDir === 'backups' ? <Spinner className="mr-1 h-3 w-3" /> : null}
                打开备份目录
              </button>
              <button
                type="button"
                data-testid="open-logs-dir"
                disabled={openingDir !== null}
                onClick={() => void handleOpenDir('logs')}
                className="inline-flex h-8 w-full items-center justify-center rounded-lg border border-slate-200 bg-white px-2 text-[10.5px] text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {openingDir === 'logs' ? <Spinner className="mr-1 h-3 w-3" /> : null}
                打开日志目录
              </button>
            </div>
          </div>
        </section>

        <section data-testid="settings-section-update">
          <h3 className="mb-2 px-0.5 text-[11px] font-semibold tracking-wide text-slate-500">
            软件更新
          </h3>
          <div className="surface-card p-2.5">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-[12px] font-semibold text-slate-800 tabular-nums">
                v{currentVersion}
              </span>
              <span className="shrink-0 text-[10.5px] text-slate-500">GitHub Releases</span>
            </div>
            <div className="mt-0.5 text-[10.5px] leading-relaxed text-slate-500">
              公开更新源 · GitHub Releases（免 Token）
            </div>
            <div
              data-testid="update-inline-status"
              aria-live="polite"
              className="mt-2 rounded-lg bg-slate-50 px-2.5 py-2"
            >
              {renderUpdateStatus()}
            </div>
            {updateNotice && (
              <div
                data-testid="update-action-notice"
                className="mt-2 rounded-lg bg-emerald-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-emerald-700"
              >
                {updateNotice}
              </div>
            )}
            {updateActionError && (
              <div
                data-testid="update-action-error"
                className="mt-2 break-words rounded-lg bg-red-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-red-700"
              >
                {updateActionError}
              </div>
            )}
            <button
              type="button"
              data-testid="update-check-btn"
              disabled={busy || Boolean(updateBusy) || updateActive}
              onClick={() => void handleCheckUpdate()}
              className="mt-2.5 inline-flex h-8 w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2 text-[11px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {updateBusy === 'check' && <Spinner className="h-3 w-3" />}
              检查更新
            </button>
          </div>
        </section>

        <section data-testid="settings-section-about">
          <h3 className="mb-2 px-0.5 text-[11px] font-semibold tracking-wide text-slate-500">
            关于
          </h3>
          <div className="surface-card p-2.5">
            <div className="flex items-center gap-2">
              <img
                src={logoUrl}
                alt="Word 排版助手"
                className="h-11 w-11 shrink-0 rounded-xl"
              />
              <div className="min-w-0">
                <div
                  data-testid="about-version"
                  className="text-[11.5px] font-semibold leading-relaxed text-slate-800"
                >
                  Word 排版助手 v{currentVersion}
                </div>
                <div className="text-[10.5px] text-slate-500">发布者：{publisher}</div>
              </div>
            </div>
            <div className="mt-2.5 border-t border-slate-100 pt-2.5">
              <div className="text-[10.5px] font-medium text-slate-500">项目仓库</div>
              <div className="selectable mt-0.5 break-all text-[10.5px] leading-relaxed text-slate-600">
                {repoUrl}
              </div>
              <div className="mt-2 flex items-center gap-2">
                <button
                  type="button"
                  data-testid="copy-repo-url"
                  onClick={() => void handleCopyRepoUrl()}
                  className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-[10.5px] text-slate-600 transition hover:border-slate-300 hover:bg-slate-50"
                >
                  <IconCopy className="h-3 w-3" />
                  复制链接
                </button>
                {copyStatus && (
                  <span
                    data-testid="copy-repo-feedback"
                    aria-live="polite"
                    className={`text-[10.5px] ${
                      copyStatus === 'copied' ? 'text-emerald-600' : 'text-red-600'
                    }`}
                  >
                    {copyStatus === 'copied' ? '已复制' : '复制失败'}
                  </span>
                )}
              </div>
            </div>
          </div>
        </section>
      </div>

      <div className="flex-none border-t border-slate-200/80 bg-white p-2.5">
        <button
          type="button"
          data-testid="settings-collapse"
          onClick={onClose}
          className="inline-flex h-9 w-full items-center justify-center rounded-lg border border-slate-200 bg-white px-2 text-[11.5px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50"
        >
          收起设置
        </button>
      </div>
    </aside>
  );
}
