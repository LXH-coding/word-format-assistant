import { Spinner } from '../icons';
import type { UpdateState } from '../types';

type UpdatePromptAction = 'install' | 'exit' | 'dismiss';

interface UpdatePromptModalProps {
  state: UpdateState;
  busy: boolean;
  error: string;
  onAction: (action: UpdatePromptAction) => void;
  onOpenSettings: () => void;
}

export default function UpdatePromptModal({
  state,
  busy,
  error,
  onAction,
  onOpenSettings,
}: UpdatePromptModalProps) {
  const canInstall = state.can_install && state.frozen;
  const currentVersion = state.current_version || '—';

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-slate-950/35 p-3"
      data-testid="update-prompt-overlay"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="update-prompt-title"
        data-testid="update-prompt-modal"
        className="flex max-h-[92vh] w-full max-w-[380px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_24px_64px_rgba(24,24,27,0.2)]"
      >
        <header className="flex flex-none items-start justify-between gap-2 border-b border-slate-100 px-4 py-3">
          <div className="min-w-0">
            <h2
              id="update-prompt-title"
              className="text-[14px] font-semibold tracking-tight text-slate-900"
            >
              新版本已下载完成
            </h2>
            <p className="mt-0.5 text-[11px] text-slate-500">
              v{currentVersion} → v{state.version}
            </p>
          </div>
          <button
            type="button"
            aria-label="稍后提醒"
            title="稍后提醒"
            disabled={busy}
            onClick={() => onAction('dismiss')}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <span aria-hidden="true" className="text-[15px] leading-none">
              ×
            </span>
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
          <div className="rounded-xl bg-blue-50/70 px-3 py-2 text-[11px] leading-relaxed text-blue-900">
            更新包已通过签名与 SHA-256 校验，请选择是否现在重启并安装更新。
          </div>
          <div className="mt-3 text-[10.5px] font-semibold text-slate-500">更新说明</div>
          <div
            data-testid="update-prompt-notes"
            className="selectable mt-1 max-h-44 overflow-y-auto whitespace-pre-wrap break-words rounded-xl bg-slate-50 px-3 py-2 text-[11px] leading-relaxed text-slate-600"
          >
            {state.notes || '本次更新暂无说明。'}
          </div>
          {!canInstall && (
            <div className="mt-2 text-[10.5px] leading-relaxed text-amber-700">
              当前为源码运行模式或更新文件不可用，无法自动重启安装；可在设置栏中查看更新状态。
            </div>
          )}
          {error && (
            <div
              data-testid="update-prompt-error"
              role="alert"
              className="mt-2 break-words rounded-lg bg-red-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-red-700"
            >
              {error}
            </div>
          )}
        </div>

        <footer className="flex-none border-t border-slate-100 px-4 py-3">
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              data-testid="update-prompt-install"
              disabled={busy || !canInstall}
              onClick={() => onAction('install')}
              className="col-span-2 inline-flex h-9 items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-2 text-[11.5px] font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {busy && <Spinner className="h-3.5 w-3.5" />}
              立即重启并安装
            </button>
            <button
              type="button"
              data-testid="update-prompt-exit"
              disabled={busy || !canInstall}
              onClick={() => onAction('exit')}
              className="inline-flex h-8 items-center justify-center rounded-lg border border-slate-200 bg-white px-1.5 text-[10.5px] text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              退出时安装
            </button>
            <button
              type="button"
              data-testid="update-prompt-dismiss"
              disabled={busy}
              onClick={() => onAction('dismiss')}
              className="inline-flex h-8 items-center justify-center rounded-lg px-1.5 text-[10.5px] text-slate-500 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              稍后提醒
            </button>
          </div>
          <button
            type="button"
            data-testid="update-prompt-settings"
            disabled={busy}
            onClick={onOpenSettings}
            className="mt-2 inline-flex h-7 w-full items-center justify-center text-[10.5px] text-slate-500 transition hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            查看设置中的更新详情
          </button>
        </footer>
      </div>
    </div>
  );
}
