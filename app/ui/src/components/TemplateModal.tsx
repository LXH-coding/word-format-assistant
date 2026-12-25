import type { Extraction, RoleOption } from '../types';
import { IconFileText, IconX, Spinner } from '../icons';
import RoleSelect from './RoleSelect';

interface TemplateModalProps {
  extraction: Extraction;
  mapping: Record<string, string>;
  templateName: string;
  roles: RoleOption[];
  sourceName: string;
  busy: boolean;
  error: string;
  onNameChange: (value: string) => void;
  onMappingChange: (mapping: Record<string, string>) => void;
  onSave: () => void;
  onClose: () => void;
}

export default function TemplateModal({
  extraction,
  mapping,
  templateName,
  roles,
  sourceName,
  busy,
  error,
  onNameChange,
  onMappingChange,
  onSave,
  onClose,
}: TemplateModalProps) {
  const candidates = extraction.style_candidates ?? [];
  const extracted = extraction.extracted ?? [];
  const missing = extraction.missing ?? [];

  const resetMapping = () => {
    const next: Record<string, string> = {};
    for (const candidate of candidates) {
      next[candidate.style_id] = candidate.suggested_role || '';
    }
    onMappingChange(next);
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-3">
      <div
        data-testid="template-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="template-modal-title"
        className="flex max-h-[92vh] w-full max-w-[620px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_24px_64px_rgba(24,24,27,0.2)]"
      >
        <header className="flex flex-none items-start justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="min-w-0">
            <h2
              id="template-modal-title"
              className="text-[14px] font-semibold tracking-tight text-slate-900"
            >
              导入模板为自定义预设
            </h2>
            <div
              className="mt-1 flex items-center gap-1.5 truncate text-[11px] text-slate-500"
              title={extraction.source_file}
            >
              <IconFileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              <span className="truncate">来源：{sourceName}</span>
            </div>
          </div>
          <button
            type="button"
            aria-label="关闭模板导入"
            disabled={busy}
            onClick={onClose}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
          >
            <IconX className="h-4 w-4" />
          </button>
        </header>

        <div
          data-testid="template-body"
          className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-[#f8f8f9] px-4 py-4"
        >
          <section className="surface-card space-y-4 p-3">
            <div>
              <label
                htmlFor="template-name"
                className="mb-1.5 block text-[11px] font-medium text-slate-600"
              >
                自定义预设名称
              </label>
              <input
                id="template-name"
                data-testid="template-name"
                value={templateName}
                disabled={busy}
                onChange={(event) => onNameChange(event.target.value)}
                placeholder="例如：本单位公文模板"
                className="control-field h-9 w-full px-2.5 text-[12px] text-slate-800 outline-none placeholder:text-slate-400 disabled:bg-slate-50"
              />
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 text-[11px] font-medium text-slate-600">
                  样式 → 角色映射
                  <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10.5px] text-slate-500 tabular-nums">
                    {candidates.length}
                  </span>
                </span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={resetMapping}
                  className="shrink-0 text-[10.5px] font-medium text-blue-600 hover:underline disabled:opacity-50"
                >
                  恢复建议映射
                </button>
              </div>
              <div
                data-testid="mapping-list"
                className="overflow-hidden rounded-xl border border-slate-200/80 bg-white"
              >
                {candidates.length === 0 ? (
                  <div className="px-3 py-5 text-center text-[11px] text-slate-500">
                    模板中未发现可映射的段落样式，将沿用基础预设参数。
                  </div>
                ) : (
                  candidates.map((candidate) => (
                    <div
                      key={candidate.style_id}
                      data-testid="mapping-row"
                      className="flex items-center gap-2.5 border-b border-slate-100 px-3 py-2.5 transition last:border-b-0 hover:bg-slate-50/70"
                    >
                      <div className="min-w-0 flex-1">
                        <div
                          className="truncate text-[11.5px] font-medium text-slate-700"
                          title={`${candidate.name} (${candidate.style_id})`}
                        >
                          {candidate.name}
                        </div>
                        <div className="mt-0.5 truncate text-[10.5px] text-slate-500">
                          {candidate.style_id}
                          {candidate.has_format ? '' : ' · 无显式格式'}
                        </div>
                      </div>
                      <div className="w-[136px] shrink-0 sm:w-[156px]">
                        <RoleSelect
                          value={mapping[candidate.style_id] ?? ''}
                          roles={roles}
                          disabled={busy}
                          includeSkip={false}
                          onChange={(role) =>
                            onMappingChange({ ...mapping, [candidate.style_id]: role })
                          }
                          ariaLabel={`${candidate.name} 映射角色`}
                          testId="mapping-role-select"
                        />
                      </div>
                    </div>
                  ))
                )}
              </div>
              <p className="mt-2 text-[10.5px] leading-relaxed text-slate-500">
                未映射的角色将沿用当前基础预设；内置样式只套用显式格式，不绑定模板本地样式名。
              </p>
            </div>
          </section>

          <details className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5 text-[11px] text-slate-600">
            <summary className="flex cursor-pointer select-none items-center gap-2 font-medium text-slate-600">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              已提取
              <span className="text-[10.5px] font-normal text-slate-500 tabular-nums">
                {extracted.length} 项
              </span>
            </summary>
            {extracted.length > 0 ? (
              <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto pl-1 text-[10.5px] leading-relaxed text-slate-500">
                {extracted.map((item, index) => (
                  <li key={index} className="break-words">
                    · {item}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="mt-2 text-[10.5px] text-slate-500">暂无提取项。</div>
            )}
          </details>

          <details className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5 text-[11px] text-slate-600">
            <summary className="flex cursor-pointer select-none items-center gap-2 font-medium text-slate-600">
              <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
              未覆盖 / 沿用默认
              <span className="text-[10.5px] font-normal text-slate-500 tabular-nums">
                {missing.length} 项
              </span>
            </summary>
            {missing.length > 0 ? (
              <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto pl-1 text-[10.5px] leading-relaxed text-slate-500">
                {missing.map((item, index) => (
                  <li key={index} className="break-words">
                    · {item}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="mt-2 text-[10.5px] text-slate-500">模板规则已覆盖当前提取项。</div>
            )}
          </details>
        </div>

        <footer
          data-testid="template-footer"
          className="flex-none border-t border-slate-200/80 bg-white px-4 py-3"
        >
          {error && (
            <div className="selectable mb-2 max-h-20 overflow-y-auto break-words rounded-lg bg-red-50 px-2.5 py-2 text-[11px] leading-relaxed text-red-700">
              {error}
            </div>
          )}
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className="h-9 rounded-lg border border-slate-200 bg-white px-4 text-[12px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="button"
              data-testid="template-save"
              disabled={busy || !templateName.trim()}
              onClick={onSave}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 text-[12px] font-semibold text-white shadow-[0_1px_2px_rgba(37,99,235,0.18)] transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {busy && <Spinner className="h-3.5 w-3.5" />}
              {busy ? '保存中…' : '保存为自定义预设'}
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
