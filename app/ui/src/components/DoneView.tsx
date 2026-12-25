import { useEffect, useRef, useState } from 'react';
import type { ApplyResult } from '../types';
import { scopeLabel } from '../planGroups';
import { IconCheckCircle, IconCopy, IconShield } from '../icons';

interface DoneViewProps {
  result: ApplyResult;
  docName: string;
  runMeta: { presetName: string; scope: string } | null;
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // WebView 下剪贴板权限可能不可用，继续尝试选区回退。
  }
  try {
    const area = document.createElement('textarea');
    area.value = text;
    area.style.position = 'fixed';
    area.style.left = '-9999px';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    return ok;
  } catch {
    return false;
  }
}

export default function DoneView({ result, docName, runMeta }: DoneViewProps) {
  const [copyState, setCopyState] = useState<'idle' | 'ok' | 'fail'>('idle');
  const timerRef = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    },
    [],
  );

  const handleCopy = async () => {
    const ok = await copyText(result.backup_path);
    setCopyState(ok ? 'ok' : 'fail');
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setCopyState('idle'), 2200);
  };

  return (
    <div data-testid="done-view" className="space-y-3">
      <section className="surface-card overflow-hidden">
        <div className="flex items-start gap-3 px-3 pb-3 pt-3.5">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-emerald-50 text-emerald-600">
            <IconCheckCircle className="h-[19px] w-[19px]" />
          </span>
          <div className="min-w-0 flex-1">
            <h2 className="text-[16px] font-semibold tracking-tight text-slate-900">规范化完成</h2>
            <p className="selectable mt-1 text-[11.5px] leading-relaxed text-slate-600">
              {result.message}
            </p>
            <div className="mt-1.5 space-y-0.5 text-[10.5px] leading-relaxed text-slate-500">
              <div className="truncate" title={docName || '当前文档'}>
                {docName || '当前文档'}
              </div>
              {runMeta && (
                <div
                  className="truncate"
                  title={`${runMeta.presetName} · ${scopeLabel(runMeta.scope)}`}
                >
                  {runMeta.presetName} · {scopeLabel(runMeta.scope)}
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="grid grid-cols-3 gap-px border-t border-slate-100 bg-slate-100">
          <div className="min-w-0 bg-white px-3 py-2">
            <div className="text-[18px] font-semibold leading-6 text-slate-900 tabular-nums">
              {result.modified_paras}
            </div>
            <div className="mt-0.5 text-[10.5px] text-slate-500">修改段落</div>
          </div>
          <div className="min-w-0 bg-white px-3 py-2">
            <div className="text-[18px] font-semibold leading-6 text-slate-900 tabular-nums">
              {result.modified_tables}
            </div>
            <div className="mt-0.5 text-[10.5px] text-slate-500">调整表格</div>
          </div>
          <div className="min-w-0 bg-white px-3 py-2">
            <div
              className={`text-[18px] font-semibold leading-6 tabular-nums ${
                result.warnings.length > 0 ? 'text-amber-600' : 'text-slate-900'
              }`}
            >
              {result.warnings.length}
            </div>
            <div className="mt-0.5 text-[10.5px] text-slate-500">注意事项</div>
          </div>
        </div>
      </section>

      <section className="surface-card flex items-start gap-2.5 px-3 py-2.5">
        <IconShield className="mt-0.5 h-4 w-4 shrink-0 text-blue-600" />
        <div className="min-w-0">
          <div className="text-[12px] font-semibold text-slate-900">
            请按{' '}
            <kbd className="rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-slate-700">
              Ctrl+S
            </kbd>{' '}
            保存
          </div>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-500">
            程序不会自动保存。若结果不符预期，可在 Word / WPS 中按{' '}
              <kbd className="rounded border border-slate-200 bg-white px-1 py-0.5 font-mono text-[10.5px] text-slate-600">
              Ctrl+Z
            </kbd>{' '}
            一次撤销本次全部修改。
          </p>
        </div>
      </section>

      <section className="surface-card px-3 py-3">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <h3 className="text-[12px] font-semibold text-slate-800">修改前快照备份</h3>
            <p className="mt-0.5 text-[10.5px] text-slate-500">备份失败时程序会中止修改。</p>
          </div>
          <button
            type="button"
            data-testid="copy-backup"
            onClick={() => void handleCopy()}
            className={`inline-flex h-8 shrink-0 items-center gap-1 rounded-lg border px-2.5 text-[10.5px] font-medium transition ${
              copyState === 'ok'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : copyState === 'fail'
                  ? 'border-amber-200 bg-amber-50 text-amber-700'
                  : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
            }`}
          >
            <IconCopy className="h-3.5 w-3.5" />
            {copyState === 'ok' ? '已复制' : copyState === 'fail' ? '复制失败' : '复制路径'}
          </button>
        </div>
        <div className="selectable mt-2.5 break-all rounded-lg bg-slate-50 px-2.5 py-2 font-mono text-[10.5px] leading-relaxed text-slate-600">
          {result.backup_path}
        </div>
      </section>

      {result.warnings.length > 0 ? (
        <details className="surface-card px-3 py-2.5 text-[11px] text-slate-600">
          <summary className="cursor-pointer select-none font-medium text-slate-700">
            注意事项
            <span className="ml-1.5 text-slate-500 tabular-nums">（{result.warnings.length}）</span>
          </summary>
          <ul className="mt-1.5 space-y-1 pl-1 leading-relaxed text-slate-500">
            {result.warnings.map((warning, index) => (
              <li key={index} className="selectable break-words">
                · {warning}
              </li>
            ))}
          </ul>
        </details>
      ) : (
        <div className="px-0.5 text-[10.5px] text-slate-500">本次应用无额外警告。</div>
      )}
    </div>
  );
}
