import type { PresetItem, ScopeKey } from '../types';
import { SCOPE_OPTIONS } from '../types';
import { presetDescription, scopeLabel } from '../planGroups';
import { IconAlertTriangle, IconRefresh, IconShield, IconX } from '../icons';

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
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="h-3 w-24 animate-pulse rounded bg-slate-200" />
          <div className="mt-2 h-5 w-44 animate-pulse rounded bg-slate-200" />
          <div className="mt-3 grid grid-cols-3 gap-1.5">
            {Array.from({ length: 6 }).map((_, index) => (
              <div key={index} className="h-8 animate-pulse rounded-md bg-slate-100" />
            ))}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <div className="h-3 w-28 animate-pulse rounded bg-slate-200" />
          <div className="mt-3 space-y-2">
            <div className="h-8 animate-pulse rounded bg-slate-100" />
            <div className="h-8 animate-pulse rounded bg-slate-100" />
          </div>
        </div>
        <div className="py-3 text-center text-[11px] text-slate-400">
          正在连接后端桥接与扫描文档…
        </div>
      </div>
    );
  }

  const selectedScope = SCOPE_OPTIONS.find((item) => item.value === scope) ?? SCOPE_OPTIONS[0];

  return (
    <div data-testid="home-view" className="space-y-3">
      {docsCount === 0 && (
        <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800">
          <IconAlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <div className="min-w-0 flex-1">
            <div className="font-medium">未发现已打开的 Word / WPS 文档</div>
            <div className="mt-0.5 text-amber-700">请先在 WPS 或 Word 中打开文档，再刷新文档列表。</div>
          </div>
          <button
            type="button"
            disabled={refreshing}
            onClick={onRefresh}
            className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md border border-amber-300 bg-white px-2 text-[10.5px] font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50"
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
        <div className="selectable flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-2 text-[11px] leading-relaxed text-emerald-800">
          <span className="min-w-0 flex-1 break-all">{notice}</span>
          <button
            type="button"
            aria-label="关闭提示"
            onClick={onDismissNotice}
            className="shrink-0 rounded p-0.5 text-emerald-500 hover:bg-emerald-100 hover:text-emerald-700"
          >
            <IconX className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[10.5px] font-medium text-slate-400">当前预设</div>
            <div className="mt-0.5 truncate text-[13px] font-semibold text-slate-800" title={preset?.name}>
              {preset?.name ?? '未选择预设'}
            </div>
          </div>
          <span
            className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
              preset?.builtin ? 'bg-slate-100 text-slate-600' : 'bg-blue-50 text-blue-700'
            }`}
          >
            {preset?.builtin ? '内置预设' : '自定义预设'}
          </span>
        </div>
        <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{presetDescription(preset)}</p>

        <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2.5">
          <span className="text-[11px] font-medium text-slate-500">作用范围</span>
          <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10.5px] font-medium text-blue-700">
            {scopeLabel(scope)}
          </span>
        </div>
        <div className="mt-1.5 grid grid-cols-3 gap-1.5" role="group" aria-label="作用范围">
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
                className={`h-8 rounded-md border px-1 text-[11px] font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${
                  active
                    ? 'border-blue-500 bg-blue-50 text-blue-700 shadow-[inset_0_0_0_1px_rgba(37,99,235,0.12)]'
                    : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
                }`}
              >
                {scopeButtonLabel(item.value)}
              </button>
            );
          })}
        </div>
        <p className="mt-1.5 text-[10.5px] leading-relaxed text-slate-400">
          {selectedScope.hint}
        </p>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="text-[12px] font-semibold text-slate-800">两种方式，共用同一作用范围</div>
        <div className="mt-2.5 space-y-2.5">
          <div className="flex gap-2.5">
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-blue-50 text-[10px] font-semibold text-blue-700">
              1
            </span>
            <div className="min-w-0">
              <div className="text-[11.5px] font-medium text-slate-700">一键规范化</div>
              <div className="mt-0.5 text-[10.5px] leading-relaxed text-slate-500">
                先生成将改清单；核对角色后，再备份并应用。
              </div>
            </div>
          </div>
          <div className="flex gap-2.5">
            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[10px] font-semibold text-slate-600">
              2
            </span>
            <div className="min-w-0">
              <div className="text-[11.5px] font-medium text-slate-700">先检查一下</div>
              <div className="mt-0.5 text-[10.5px] leading-relaxed text-slate-500">
                只读生成合规报告，不修改文档，可导出 JSON。
              </div>
            </div>
          </div>
        </div>
      </section>

      <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-slate-500">
        <IconShield className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
        <span>修改前自动快照备份，应用前复核段落指纹；不自动保存，Ctrl+Z 可一次撤销。</span>
      </div>

      <div className="flex items-center justify-between gap-2 rounded-lg border border-dashed border-slate-200 px-2.5 py-2">
        <div className="min-w-0">
          <div className="text-[11px] font-medium text-slate-600">更多工具</div>
          <div className="mt-0.5 text-[10px] text-slate-400">输出到 _格式化，不覆盖源文件</div>
        </div>
        <button
          type="button"
          data-testid="open-batch"
          onClick={onOpenBatch}
          title="批量处理文件夹：规范化输出到 _格式化，或只检查并生成 JSON 报告（不覆盖源文件）"
          className="shrink-0 rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-[10.5px] font-medium text-blue-700 transition hover:bg-blue-100"
        >
          批量处理文件夹…
        </button>
      </div>
    </div>
  );
}
