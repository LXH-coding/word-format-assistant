import type { PresetItem, ScopeKey } from '../types';
import { SCOPE_OPTIONS } from '../types';
import { presetDescription, scopeLabel } from '../planGroups';
import {
  IconAlertTriangle,
  IconLayers,
  IconRefresh,
  IconSearch,
  IconShield,
  IconWand,
  IconX,
} from '../icons';

interface HomeViewProps {
  ready: boolean;
  docsCount: number;
  preset: PresetItem | undefined;
  scope: ScopeKey;
  onScopeChange: (scope: ScopeKey) => void;
  busy: boolean;
  refreshing: boolean;
  onRefresh: () => void;
  notice: string;
  onDismissNotice: () => void;
  onOpenBatch: () => void;
}

function scopeButtonLabel(value: ScopeKey): string {
  if (value === 'all') return '全部格式';
  return SCOPE_OPTIONS.find((item) => item.value === value)?.label.replace(/^只做/, '') ?? value;
}

export default function HomeView({
  ready,
  docsCount,
  preset,
  scope,
  onScopeChange,
  busy,
  refreshing,
  onRefresh,
  notice,
  onDismissNotice,
  onOpenBatch,
}: HomeViewProps) {
  if (!ready) {
    return (
      <div className="space-y-3" aria-label="正在初始化">
        <div className="surface-card p-3">
          <div className="h-3 w-20 animate-pulse rounded bg-slate-200" />
          <div className="mt-2 h-5 w-44 animate-pulse rounded bg-slate-200" />
          <div className="mt-3 h-10 animate-pulse rounded-lg bg-slate-100" />
        </div>
        <div className="surface-card p-3">
          <div className="h-3 w-16 animate-pulse rounded bg-slate-200" />
          <div className="mt-2 h-10 animate-pulse rounded-lg bg-slate-100" />
        </div>
        <div className="py-2 text-center text-[11px] text-slate-500">
          正在连接文档列表…
        </div>
      </div>
    );
  }

  const selectedScope = SCOPE_OPTIONS.find((item) => item.value === scope) ?? SCOPE_OPTIONS[0];

  return (
    <div data-testid="home-view" className="space-y-3">
      {docsCount === 0 && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-200/80 bg-amber-50/80 px-3 py-2.5 text-[11.5px] leading-relaxed text-amber-900">
          <IconAlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <div className="min-w-0 flex-1">
            <div className="font-medium">未发现已打开的 Word / WPS 文档</div>
            <div className="mt-0.5 text-amber-800/80">请先打开文档，再刷新文档列表。</div>
          </div>
          <button
            type="button"
            disabled={refreshing}
            onClick={onRefresh}
            className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-amber-300/80 bg-white px-2.5 text-[11px] font-medium text-amber-900 transition hover:bg-amber-100 disabled:opacity-50"
          >
            {refreshing ? (
              <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" />
            ) : (
              <IconRefresh className="h-3 w-3" />
            )}
            刷新
          </button>
        </div>
      )}

      {notice && (
        <div className="selectable flex items-start gap-2 rounded-xl border border-emerald-200/70 bg-emerald-50/70 px-3 py-2.5 text-[11.5px] leading-relaxed text-emerald-800">
          <span className="min-w-0 flex-1 break-all">{notice}</span>
          <button
            type="button"
            aria-label="关闭提示"
            onClick={onDismissNotice}
            className="shrink-0 rounded-md p-0.5 text-emerald-500 transition hover:bg-emerald-100 hover:text-emerald-700"
          >
            <IconX className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <section className="surface-card overflow-hidden">
        <div className="px-3 pb-3 pt-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] font-medium text-slate-500">当前预设</span>
            <span
              className={`shrink-0 rounded-md px-2 py-0.5 text-[10.5px] font-medium ${
                preset?.builtin ? 'bg-slate-100 text-slate-600' : 'bg-blue-50 text-blue-700'
              }`}
            >
              {preset?.builtin ? '内置' : '自定义'}
            </span>
          </div>
          <h2
            className="mt-1 truncate text-[15px] font-semibold tracking-tight text-slate-900"
            title={preset?.name}
          >
            {preset?.name ?? '未选择预设'}
          </h2>
          <p className="mt-1 text-[11.5px] leading-relaxed text-slate-500">
            {presetDescription(preset)}
          </p>
        </div>

        <div className="border-t border-slate-100 px-3 py-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11.5px] font-medium text-slate-600">作用范围</span>
            <span className="text-[11px] text-slate-500">{scopeLabel(scope)}</span>
          </div>
          <div
            className="mt-2 grid grid-cols-3 gap-1 rounded-xl bg-slate-100 p-1"
            role="group"
            aria-label="作用范围"
          >
            {SCOPE_OPTIONS.map((item) => {
              const active = scope === item.value;
              return (
                <button
                  key={item.value}
                  type="button"
                  data-scope={item.value}
                  aria-pressed={active}
                  title={item.hint}
                  disabled={busy}
                  onClick={() => onScopeChange(item.value)}
                  className={`h-8 rounded-lg px-1 text-[11.5px] font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
                    active
                      ? 'bg-white text-blue-700 shadow-sm ring-1 ring-black/[0.04]'
                      : 'text-slate-600 hover:bg-white/60 hover:text-slate-900'
                  }`}
                >
                  {scopeButtonLabel(item.value)}
                </button>
              );
            })}
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-slate-500">{selectedScope.hint}</p>
        </div>
      </section>

      <section
        className="surface-card grid grid-cols-2 divide-x divide-slate-100 overflow-hidden"
        aria-label="两种操作方式"
      >
        <div className="min-w-0 px-3 py-2.5">
          <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-slate-700">
            <IconSearch className="h-3.5 w-3.5 shrink-0 text-slate-400" />
            先检查
          </div>
          <p className="mt-1 text-[10.5px] leading-relaxed text-slate-500">
            只读报告，不改文档
          </p>
        </div>
        <div className="min-w-0 px-3 py-2.5">
          <div className="flex items-center gap-1.5 text-[11.5px] font-medium text-slate-700">
            <IconWand className="h-3.5 w-3.5 shrink-0 text-blue-600" />
            规范化
          </div>
          <p className="mt-1 text-[10.5px] leading-relaxed text-slate-500">
            先预览确认，再备份应用
          </p>
        </div>
      </section>

      <section className="surface-card flex items-center gap-2.5 px-3 py-2.5">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500">
          <IconShield className="h-4 w-4" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[11.5px] font-medium text-slate-600">修改前自动备份</div>
          <div className="mt-0.5 truncate text-[10.5px] text-slate-500" title="不自动保存，Ctrl+Z 可一次撤销">
            不自动保存 · Ctrl+Z 可一次撤销
          </div>
        </div>
        <button
          type="button"
          data-testid="open-batch"
          onClick={onOpenBatch}
          title="批量处理文件夹：规范化输出到 _格式化，或只检查并生成 JSON 报告（不覆盖源文件）"
          className="inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900"
        >
          <IconLayers className="h-3.5 w-3.5" />
          批量处理
        </button>
      </section>
    </div>
  );
}
