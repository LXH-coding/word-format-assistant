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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-3">
      <div
        data-testid="template-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="template-modal-title"
        className="flex max-h-[92vh] w-full max-w-[660px] flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl"
      >
        <header className="flex flex-none items-start justify-between gap-3 border-b border-slate-200 px-4 py-3">
          <div className="min-w-0">
            <h2 id="template-modal-title" className="text-[13.5px] font-semibold text-slate-900">
              导入模板为自定义预设
            </h2>
            <div
              className="mt-0.5 flex items-center gap-1 truncate text-[10.5px] text-slate-500"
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
            className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-slate-400 transition hover:bg-slate-100 hover:text-slate-600 disabled:opacity-40"
          >
            <IconX className="h-4 w-4" />
          </button>
        </header>

        <div
          data-testid="template-body"
          className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-3"
        >
          <div>
            <label
              htmlFor="template-name"
              className="mb-1 block text-[11px] font-medium text-slate-600"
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
              className="h-8 w-full rounded-md border border-slate-300 bg-white px-2.5 text-[11.5px] text-slate-800 outline-none transition placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15 disabled:bg-slate-50"
            />
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium text-slate-600">
                样式 → 角色映射（{candidates.length} 个段落样式）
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
              className="overflow-hidden rounded-lg border border-slate-200"
            >
              {candidates.length === 0 ? (
                <div className="px-3 py-4 text-center text-[11px] text-slate-400">
                  模板中未发现可映射的段落样式，将沿用基础预设参数。
                </div>
              ) : (
                candidates.map((candidate) => (
                  <div
                    key={candidate.style_id}
                    data-testid="mapping-row"
                    className="flex items-center gap-2 border-b border-slate-100 px-2.5 py-2 last:border-b-0 odd:bg-slate-50/40"
                  >
                    <div className="min-w-0 flex-1">
                      <div
                        className="truncate text-[11.5px] font-medium text-slate-700"
                        title={`${candidate.name} (${candidate.style_id})`}
                      >
                        {candidate.name}
                      </div>
                      <div className="mt-0.5 truncate text-[10px] text-slate-400">
                        {candidate.style_id}
                        {candidate.has_format ? '' : ' · 无显式格式'}
                      </div>
                    </div>
                    <div className="w-[132px] shrink-0 sm:w-[160px]">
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
            <p className="mt-1.5 text-[10px] leading-relaxed text-slate-400">
              未映射的角色将沿用当前所选基础预设的参数；内置样式只套用显式格式，不强行绑定模板本地样式名。
            </p>
          </div>

          <details className="rounded-lg border border-emerald-100 bg-emerald-50/40 px-2.5 py-2 text-[11px] text-emerald-800">
            <summary className="cursor-pointer select-none font-medium">
              已提取（{extracted.length}）
            </summary>
            {extracted.length > 0 ? (
              <ul className="mt-1.5 max-h-40 space-y-1 overflow-y-auto pl-1 leading-relaxed">
                {extracted.map((item, index) => (
                  <li key={index} className="break-words">· {item}</li>
                ))}
              </ul>
            ) : (
              <div className="mt-1.5 text-[10.5px] text-emerald-700/70">暂无提取项。</div>
            )}
          </details>

          <details className="rounded-lg border border-amber-100 bg-amber-50/40 px-2.5 py-2 text-[11px] text-amber-800">
            <summary className="cursor-pointer select-none font-medium">
              未覆盖 / 沿用默认（{missing.length}）
            </summary>
            {missing.length > 0 ? (
              <ul className="mt-1.5 max-h-40 space-y-1 overflow-y-auto pl-1 leading-relaxed">
                {missing.map((item, index) => (
                  <li key={index} className="break-words">· {item}</li>
                ))}
              </ul>
            ) : (
              <div className="mt-1.5 text-[10.5px] text-amber-700/70">模板规则已覆盖当前提取项。</div>
            )}
          </details>
        </div>

        <footer
          data-testid="template-footer"
          className="flex-none border-t border-slate-200 bg-slate-50 px-4 py-3"
        >
          {error && (
            <div className="selectable mb-2 max-h-20 overflow-y-auto break-words rounded-md border border-red-200 bg-red-50 px-2.5 py-1.5 text-[11px] leading-relaxed text-red-700">
              {error}
            </div>
          )}
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className="h-8 rounded-md border border-slate-300 bg-white px-3.5 text-[11.5px] font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="button"
              data-testid="template-save"
              disabled={busy || !templateName.trim()}
              onClick={onSave}
              className="inline-flex h-8 items-center gap-1.5 rounded-md bg-blue-600 px-3.5 text-[11.5px] font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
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
