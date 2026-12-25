import { useCallback, useEffect, useRef, useState } from 'react';
import { callApi } from './api';

interface UpdateState {
  status: 'idle' | 'checking' | 'up_to_date' | 'downloading' | 'ready' | 'error' | string;
  current_version: string;
  version: string;
  notes: string;
  published_at: string;
  path: string;
  filename: string;
  size: number;
  sha256: string;
  error: string;
  message: string;
  last_checked: number;
  dismissed: boolean;
  can_install: boolean;
  pending_on_exit: boolean;
}

interface UpdateBarProps {
  version: string;
}

export default function UpdateBar({ version }: UpdateBarProps) {
  const [state, setState] = useState<UpdateState | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState('');
  const [manualError, setManualError] = useState('');
  const [notice, setNotice] = useState('');
  const mountedRef = useRef(true);
  const rootRef = useRef<HTMLDivElement>(null);

  const panelOpen = open || Boolean(manualError);

  useEffect(() => {
    if (!panelOpen) return;
    const onDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
        setManualError('');
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
      setManualError('');
    };
    window.addEventListener('mousedown', onDown);
    window.addEventListener('keydown', onKeyDown, true);
    return () => {
      window.removeEventListener('mousedown', onDown);
      window.removeEventListener('keydown', onKeyDown, true);
    };
  }, [panelOpen]);

  const applyState = useCallback((next: UpdateState, fromManual = false) => {
    setState(next);
    if (next.status === 'error') {
      if (fromManual) setManualError(next.error || next.message || '检查更新失败');
    } else if (fromManual) {
      setManualError('');
    }
  }, []);

  const refresh = useCallback(async (): Promise<UpdateState | null> => {
    try {
      const res = await callApi<{ state: UpdateState }>('get_update_state');
      if (mountedRef.current) {
        setState(res.state);
      }
      return res.state;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    let cancelled = false;
    let timer = 0;
    const tick = async () => {
      const next = await refresh();
      if (cancelled) return;
      const delay = next && (next.status === 'checking' || next.status === 'downloading') ? 500 : 3000;
      timer = window.setTimeout(() => void tick(), delay);
    };
    void tick();
    return () => {
      cancelled = true;
      mountedRef.current = false;
      window.clearTimeout(timer);
    };
  }, [refresh]);

  const handleCheck = async () => {
    if (busy || state?.status === 'checking' || state?.status === 'downloading') return;
    setBusy('check');
    setManualError('');
    setNotice('');
    try {
      const res = await callApi<{ state: UpdateState }>('check_update');
      applyState(res.state, true);
      if (res.state.status === 'ready' && !res.state.dismissed) setOpen(true);
    } catch (err) {
      setManualError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy('');
    }
  };

  const handleInstallNow = async () => {
    setBusy('install');
    setManualError('');
    setNotice('');
    try {
      await callApi('install_update_now');
      setNotice('正在重启并安装更新…');
    } catch (err) {
      setManualError(err instanceof Error ? err.message : String(err));
      setOpen(true);
    } finally {
      setBusy('');
    }
  };

  const handleInstallOnExit = async () => {
    setBusy('exit');
    setManualError('');
    setNotice('');
    try {
      const res = await callApi<{ state?: UpdateState; message?: string }>('install_update_on_exit');
      if (res.state) applyState(res.state);
      setNotice(res.message || '已登记退出时安装，关闭窗口后自动更新');
      setOpen(true);
    } catch (err) {
      setManualError(err instanceof Error ? err.message : String(err));
      setOpen(true);
    } finally {
      setBusy('');
    }
  };

  const handleDismiss = async () => {
    setBusy('dismiss');
    setNotice('');
    try {
      const res = await callApi<{ state: UpdateState }>('dismiss_update');
      applyState(res.state);
      setManualError('');
      setOpen(false);
    } catch (err) {
      setManualError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy('');
    }
  };

  const checking = busy === 'check' || state?.status === 'checking';
  const downloading = state?.status === 'downloading';
  const ready = state?.status === 'ready' && Boolean(state.version) && !state.dismissed;
  const showVersionBadge = Boolean(state?.version) && state?.dismissed === false && (ready || downloading);
  const badgeText = downloading
    ? `发现新版本 v${state?.version} · 下载中…`
    : state?.pending_on_exit
      ? `v${state?.version} 已登记退出安装`
      : `新版本 v${state?.version} 已就绪，重启生效`;
  return (
    <div ref={rootRef} className="relative flex min-w-0 flex-1 items-center gap-1.5 text-[11px]" data-testid="update-bar">
      <span className="shrink-0 text-slate-400">v{version}</span>
      <button
        type="button"
        data-testid="update-check-btn"
        className="shrink-0 rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
        disabled={checking || downloading || busy === 'install'}
        onClick={() => void handleCheck()}
        title="手动检查 GitHub Releases 更新"
      >
        {checking ? '检查中…' : downloading ? '下载中…' : '检查更新'}
      </button>
      {showVersionBadge && (
        <button
          type="button"
          className="min-w-0 truncate rounded bg-blue-50 px-1.5 py-0.5 text-[11px] font-medium text-blue-700 hover:bg-blue-100"
          onClick={() => setOpen((value) => !value)}
          title={badgeText}
        >
          {badgeText}
        </button>
      )}
      {state?.status === 'up_to_date' && !manualError && (
        <span className="truncate text-emerald-600" title="当前已是最新版本">
          已是最新
        </span>
      )}
      {panelOpen && (
        <div
          data-testid="update-popover"
          className="absolute bottom-full left-0 z-50 mb-1.5 w-72 max-w-[calc(100vw-24px)] rounded-lg border border-slate-200 bg-white p-2.5 text-[11px] text-slate-700 shadow-xl"
        >
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0 font-semibold text-slate-800">
              {ready
                ? `新版本 v${state?.version} 已就绪，重启生效`
                : downloading
                  ? `正在下载 v${state?.version}`
                  : '检查更新'}
            </div>
            <button
              type="button"
              className="shrink-0 text-slate-400 hover:text-slate-600"
              onClick={() => {
                setOpen(false);
                setManualError('');
              }}
              title="关闭"
            >
              ✕
            </button>
          </div>
          {state?.notes && (
            <div className="mt-1.5 max-h-36 overflow-y-auto whitespace-pre-wrap break-words leading-relaxed text-slate-600">
              {state.notes}
            </div>
          )}
          {manualError && (
            <div className="mt-2 break-words rounded border border-red-200 bg-red-50 p-1.5 leading-relaxed text-red-700">
              {manualError}
            </div>
          )}
          {notice && (
            <div className="mt-2 rounded border border-emerald-200 bg-emerald-50 p-1.5 leading-relaxed text-emerald-700">
              {notice}
            </div>
          )}
          {ready && (
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              <button
                type="button"
                className="rounded bg-blue-600 px-2 py-1 font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                disabled={Boolean(busy)}
                onClick={() => void handleInstallNow()}
              >
                {busy === 'install' ? '正在启动…' : '立即重启安装'}
              </button>
              <button
                type="button"
                className="rounded border border-slate-300 bg-white px-2 py-1 text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                disabled={Boolean(busy)}
                onClick={() => void handleInstallOnExit()}
              >
                {busy === 'exit' ? '登记中…' : '退出时安装'}
              </button>
              <button
                type="button"
                className="rounded px-2 py-1 text-slate-500 hover:bg-slate-100 disabled:opacity-50"
                disabled={Boolean(busy)}
                onClick={() => void handleDismiss()}
              >
                稍后
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
