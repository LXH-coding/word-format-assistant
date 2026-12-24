import { useEffect, useState } from 'react';
import { callApi } from './api';
import type { PresetItem, ScopeKey } from './types';
import { SCOPE_OPTIONS } from './types';

type BatchMode = 'apply' | 'check';
type BatchStatusValue = 'running' | 'done' | 'cancelled' | 'error';

interface BatchCheckDetail {
  para_index: number;
  role: string;
  role_label: string;
  text_preview: string;
  diffs: string[];
}

interface BatchCheck {
  doc_name: string;
  scope: string;
  summary: {
    para_total: number;
    noncompliant_paras: number;
    already_ok: number;
    uncertain_paras: number;
    tables_total: number;
    noncompliant_tables: number;
  };
  noncompliant: BatchCheckDetail[];
  uncertain: { para_index: number; role_label: string; text_preview: string; reason: string }[];
  table_diffs: string[];
  extra_changes: string[];
  warnings: string[];
}

interface BatchFileResult {
  file: string;
  relative_path: string;
  source_path: string;
  output_path?: string | null;
  status: 'done' | 'skipped' | 'failed' | string;
  reason?: string;
  error?: string;
  modified_paras?: number;
  modified_tables?: number;
  warnings?: string[];
  check?: BatchCheck;
}

interface BatchResult {
  status: string;
  mode: BatchMode;
  scope: ScopeKey;
  source_dir: string;
  out_dir: string;
  report_path?: string | null;
  total: number;
  processed: number;
  success: number;
  skipped: number;
  failed: number;
  cancelled: number;
  summary?: {
    total: number;
    processed: number;
    success: number;
    skipped: number;
    failed: number;
    cancelled: number;
    ignored?: Record<string, number>;
  };
  ignored?: Record<string, number>;
  ignored_items?: { file: string; reason: string }[];
  results: BatchFileResult[];
  warnings: string[];
  message: string;
}

interface BatchStatusResponse {
  ok: boolean;
  batch_id: string;
  status: BatchStatusValue;
  mode: BatchMode;
  scope: ScopeKey;
  preset_name: string;
  source_dir: string;
  out_dir: string;
  processed: number;
  total: number;
  current_file: string;
  success: number;
  skipped: number;
  failed: number;
  cancelled: number;
  cancel_requested: boolean;
  report_path: string;
  result: BatchResult | null;
  error: string;
}

interface BatchPanelProps {
  open: boolean;
  onClose: () => void;
  presets: PresetItem[];
  initialPresetId: string;
}

const IGNORED_LABELS: Record<string, string> = {
  temporary: '~$ 临时文件',
  doc: '.doc 旧格式',
  docm: '.docm 含宏文档',
  other_non_docx: '其他非 .docx 文件',
};

function statusText(status: BatchStatusValue | ''): string {
  if (status === 'running') return '处理中';
  if (status === 'done') return '已完成';
  if (status === 'cancelled') return '已取消';
  if (status === 'error') return '失败';
  return '';
}

function statusBadgeClass(status: string): string {
  if (status === 'done') return 'bg-emerald-100 text-emerald-700';
  if (status === 'skipped') return 'bg-amber-100 text-amber-800';
  if (status === 'failed') return 'bg-red-100 text-red-700';
  return 'bg-slate-100 text-slate-600';
}

export default function BatchPanel({ open, onClose, presets, initialPresetId }: BatchPanelProps) {
  const [folder, setFolder] = useState('');
  const [presetId, setPresetId] = useState('');
  const [mode, setMode] = useState<BatchMode>('apply');
  const [scope, setScope] = useState<ScopeKey>('all');
  const [starting, setStarting] = useState(false);
  const [batchId, setBatchId] = useState('');
  const [status, setStatus] = useState<BatchStatusResponse | null>(null);
  const [cancelRequested, setCancelRequested] = useState(false);
  const [error, setError] = useState('');

  const running = starting || Boolean(batchId) || status?.status === 'running';
  const result = status?.result ?? null;
  const progressTotal = status?.total ?? 0;
  const progressDone = status?.processed ?? 0;
  const percent = progressTotal > 0 ? Math.min(100, Math.round((progressDone / progressTotal) * 100)) : 0;
  const outputRoot = folder.trim()
    ? `${folder.trim().replace(/[\\/]+$/, '')}\\_格式化`
    : '（选择源文件夹后显示）';

  useEffect(() => {
    if (!open) return;
    setPresetId((current) => {
      if (current && presets.some((p) => p.id === current)) return current;
      if (initialPresetId && presets.some((p) => p.id === initialPresetId)) return initialPresetId;
      return presets[0]?.id ?? current;
    });
  }, [open, initialPresetId, presets]);

  useEffect(() => {
    if (!batchId) return;
    let stopped = false;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const data = await callApi<BatchStatusResponse>('get_batch_status', batchId);
        if (stopped) return;
        setStatus(data);
        if (data.status === 'running') {
          timer = window.setTimeout(() => void poll(), 350);
        } else {
          setBatchId('');
        }
      } catch (e) {
        if (stopped) return;
        setError(e instanceof Error ? e.message : String(e));
        setBatchId('');
      }
    };
    void poll();
    return () => {
      stopped = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [batchId]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      event.stopPropagation();
      handleClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  });

  if (!open) return null;

  const handlePickFolder = async () => {
    if (running) return;
    setError('');
    try {
      const res = await callApi<{ path: string }>('pick_folder');
      if (res.path) {
        setFolder(res.path);
        setStatus(null);
        setCancelRequested(false);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleStart = async () => {
    if (running) return;
    if (!folder.trim()) {
      setError('请先选择要批量处理的源文件夹');
      return;
    }
    if (!presetId) {
      setError('请选择格式预设');
      return;
    }
    setStarting(true);
    setError('');
    setStatus(null);
    setCancelRequested(false);
    try {
      const res = await callApi<{ batch_id: string; source_dir: string; out_dir: string }>(
        'start_batch',
        folder,
        presetId,
        mode,
        scope,
      );
      setStatus({
        ok: true,
        batch_id: res.batch_id,
        status: 'running',
        mode,
        scope,
        preset_name: presets.find((p) => p.id === presetId)?.name ?? presetId,
        source_dir: res.source_dir,
        out_dir: res.out_dir,
        processed: 0,
        total: 0,
        current_file: '',
        success: 0,
        skipped: 0,
        failed: 0,
        cancelled: 0,
        cancel_requested: false,
        report_path: '',
        result: null,
        error: '',
      });
      setBatchId(res.batch_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setStarting(false);
    }
  };

  const handleCancel = async () => {
    if (!batchId || cancelRequested) return;
    setCancelRequested(true);
    try {
      await callApi('cancel_batch', batchId);
    } catch (e) {
      setCancelRequested(false);
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleClose = () => {
    if (running) return;
    onClose();
  };

  const finalResult = result;
  const ignored = finalResult?.ignored ?? {};
  const ignoredEntries = Object.entries(ignored).filter(([, count]) => count > 0);
  const resultFiles = finalResult?.results ?? [];
  const reportPath = status?.report_path || finalResult?.report_path || '';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-2"
      data-testid="batch-panel"
    >
      <div className="flex max-h-[94vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <div>
            <div className="text-sm font-semibold text-slate-800">批量处理文件夹</div>
            <div className="mt-0.5 text-[11px] text-slate-500">
              纯 OOXML 直改，不启动 Word / WPS；源文件始终只读
            </div>
          </div>
          <button
            className="rounded px-2 py-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 disabled:cursor-not-allowed disabled:opacity-40"
            onClick={handleClose}
            disabled={running}
            title={running ? '请等待完成或先取消批处理' : '关闭'}
          >
            ✕
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3">
          <section className="space-y-2 rounded-lg border border-slate-200 p-3">
            <div className="font-medium text-slate-700">源文件夹</div>
            <div className="flex gap-2">
              <input
                className="min-w-0 flex-1 rounded border border-slate-300 bg-slate-50 px-2 py-1.5 text-xs text-slate-700 focus:border-blue-500 focus:outline-none"
                value={folder}
                onChange={(e) => {
                  setFolder(e.target.value);
                  setStatus(null);
                  setCancelRequested(false);
                  setError('');
                }}
                disabled={running}
                placeholder="粘贴文件夹路径，或点击右侧选择…"
                title={folder}
              />
              <button
                className="shrink-0 rounded-md border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-100 disabled:cursor-not-allowed disabled:opacity-50"
                onClick={() => void handlePickFolder()}
                disabled={running}
              >
                选择文件夹…
              </button>
            </div>

            <div className="grid gap-2 sm:grid-cols-2">
              <label className="space-y-1">
                <span className="block text-[11px] text-slate-500">格式预设</span>
                <select
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs focus:border-blue-500 focus:outline-none disabled:bg-slate-100"
                  value={presetId}
                  onChange={(e) => setPresetId(e.target.value)}
                  disabled={running}
                >
                  {presets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="space-y-1">
                <span className="block text-[11px] text-slate-500">范围</span>
                <select
                  className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs focus:border-blue-500 focus:outline-none disabled:bg-slate-100"
                  value={scope}
                  onChange={(e) => setScope(e.target.value as ScopeKey)}
                  disabled={running}
                >
                  {SCOPE_OPTIONS.map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label} · {s.hint}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <button
                className={`rounded-lg border p-2 text-left transition ${
                  mode === 'apply'
                    ? 'border-blue-400 bg-blue-50 text-blue-900 ring-1 ring-blue-200'
                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                } disabled:cursor-not-allowed disabled:opacity-60`}
                onClick={() => setMode('apply')}
                disabled={running}
              >
                <div className="font-medium">规范化并输出副本</div>
                <div className="mt-0.5 text-[11px] opacity-75">输出到 _格式化，保留子目录</div>
              </button>
              <button
                className={`rounded-lg border p-2 text-left transition ${
                  mode === 'check'
                    ? 'border-blue-400 bg-blue-50 text-blue-900 ring-1 ring-blue-200'
                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                } disabled:cursor-not-allowed disabled:opacity-60`}
                onClick={() => setMode('check')}
                disabled={running}
              >
                <div className="font-medium">只检查并输出报告</div>
                <div className="mt-0.5 text-[11px] opacity-75">只写 检查报告.json，不生成 docx</div>
              </button>
            </div>

            <div className="rounded-md border border-slate-200 bg-slate-50 p-2 text-[11px] text-slate-600">
              <div className="break-all">
                <span className="text-slate-500">源目录：</span>
                {folder || '（未选择）'}
              </div>
              <div className="mt-0.5 break-all">
                <span className="text-slate-500">输出目录：</span>
                {finalResult?.out_dir || outputRoot}
              </div>
              <div className="mt-1 text-slate-500">
                绝不覆盖源文件；递归跳过 _格式化、~$ 临时文件、.doc 与 .docm；正在 Word/WPS
                中打开的文档会记入跳过。
              </div>
            </div>
          </section>

          {error && (
            <div className="selectable rounded-md border border-red-200 bg-red-50 px-2.5 py-2 text-red-700">
              {error}
            </div>
          )}

          <div className="flex items-center gap-2">
            <button
              className="flex-1 rounded-md bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              onClick={() => void handleStart()}
              disabled={running || !folder.trim() || !presetId}
            >
              {starting ? '正在启动…' : mode === 'apply' ? '开始批量规范化' : '开始批量检查'}
            </button>
            {running && batchId && (
              <button
                className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800 hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50"
                onClick={() => void handleCancel()}
                disabled={cancelRequested}
              >
                {cancelRequested ? '正在取消…' : '取消批处理'}
              </button>
            )}
            {!running && status && (
              <button
                className="rounded-md border border-slate-300 bg-white px-3 py-2 text-xs text-slate-700 hover:bg-slate-50"
                onClick={handleClose}
              >
                关闭
              </button>
            )}
          </div>

          {status && (
            <section className="space-y-2 rounded-lg border border-slate-200 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="font-medium text-slate-800">
                  {statusText(status.status)}
                  {status.status === 'running' && cancelRequested ? '（等待当前文件结束）' : ''}
                </div>
                <div className="text-[11px] text-slate-500">
                  {progressDone}/{progressTotal || '…'}
                </div>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-slate-200">
                <div
                  className={`h-full rounded-full bg-blue-600 transition-all ${
                    status.status === 'running' && progressTotal === 0 ? 'w-1/4 animate-pulse' : ''
                  }`}
                  style={progressTotal > 0 ? { width: `${percent}%` } : undefined}
                />
              </div>
              <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-emerald-700">
                  成功 {status.success}
                </span>
                <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-800">
                  跳过 {status.skipped}
                </span>
                <span className="rounded bg-red-100 px-1.5 py-0.5 text-red-700">失败 {status.failed}</span>
                {status.status === 'cancelled' && (
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                    未处理 {status.cancelled}
                  </span>
                )}
              </div>
              {status.status === 'running' && (
                <div className="break-all text-[11px] text-slate-500">
                  {status.current_file
                    ? `当前文件：${status.current_file}`
                    : progressTotal === 0
                      ? '正在扫描 .docx 文件…'
                      : '正在切换文件…'}
                </div>
              )}
              {status.status === 'error' && status.error && (
                <div className="selectable rounded border border-red-200 bg-red-50 p-2 text-red-700">
                  {status.error}
                </div>
              )}
            </section>
          )}

          {finalResult && (
            <section className="space-y-2 rounded-lg border border-slate-200 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="font-semibold text-slate-800">处理结果</div>
                <div className="text-[11px] text-slate-500">{finalResult.message}</div>
              </div>

              <div className="rounded-md bg-slate-50 p-2 text-[11px] text-slate-600">
                <div className="break-all">
                  <span className="text-slate-500">输出目录：</span>
                  {finalResult.out_dir}
                </div>
                {reportPath && (
                  <div className="selectable mt-0.5 break-all">
                    <span className="text-slate-500">检查报告：</span>
                    {reportPath}
                  </div>
                )}
                {ignoredEntries.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {ignoredEntries.map(([key, count]) => (
                      <span key={key} className="rounded bg-white px-1.5 py-0.5 text-slate-600">
                        跳过 {IGNORED_LABELS[key] ?? key} {count} 个
                      </span>
                    ))}
                  </div>
                )}
              </div>

              {resultFiles.length > 0 && (
                <details className="rounded-md border border-slate-200" open>
                  <summary className="cursor-pointer select-none px-2.5 py-2 text-xs font-medium text-slate-700">
                    文件明细（{resultFiles.length}）
                  </summary>
                  <div className="max-h-72 space-y-1.5 overflow-y-auto border-t border-slate-100 p-2">
                    {resultFiles.map((item) => {
                      const check = item.check;
                      const warningList = item.warnings ?? [];
                      const reason = item.reason || item.error || '';
                      return (
                        <details key={item.relative_path || item.file} className="rounded border border-slate-200 bg-white">
                          <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-2 py-1.5">
                            <span className="min-w-0 flex-1 truncate text-[11px] text-slate-700" title={item.relative_path || item.file}>
                              {item.relative_path || item.file}
                            </span>
                            <span className="flex shrink-0 items-center gap-1">
                              {check && (
                                <span className="text-[10px] text-slate-500">
                                  不合规 {check.summary.noncompliant_paras} 段 / 表格 {check.summary.noncompliant_tables}
                                </span>
                              )}
                              {!check && item.status === 'done' && (
                                <span className="text-[10px] text-slate-500">
                                  段落 {item.modified_paras ?? 0} / 表格 {item.modified_tables ?? 0}
                                </span>
                              )}
                              {warningList.length > 0 && (
                                <span className="text-[10px] text-amber-600">警告 {warningList.length}</span>
                              )}
                              <span className={`rounded px-1.5 py-0.5 text-[10px] ${statusBadgeClass(item.status)}`}>
                                {item.status === 'done' ? '完成' : item.status === 'skipped' ? '跳过' : '失败'}
                              </span>
                            </span>
                          </summary>
                          <div className="space-y-1.5 border-t border-slate-100 px-2 py-2 text-[11px] text-slate-600">
                            {reason && (
                              <div className={item.status === 'failed' ? 'text-red-700' : 'text-amber-800'}>
                                {item.status === 'failed' ? '失败原因：' : '跳过原因：'}
                                {reason}
                              </div>
                            )}
                            {item.output_path && (
                              <div className="selectable break-all text-slate-500">输出：{item.output_path}</div>
                            )}
                            {check && (
                              <>
                                <div className="text-slate-500">
                                  段落总数 {check.summary.para_total}，已合规 {check.summary.already_ok}，待确认{' '}
                                  {check.summary.uncertain_paras}
                                </div>
                                {check.noncompliant.length > 0 && (
                                  <div>
                                    <div className="font-medium text-slate-700">不合规摘要：</div>
                                    <ul className="mt-0.5 space-y-0.5">
                                      {check.noncompliant.slice(0, 12).map((detail) => (
                                        <li key={detail.para_index}>
                                          · #{detail.para_index} {detail.role_label}：{detail.diffs.join('；')}
                                        </li>
                                      ))}
                                    </ul>
                                    {check.noncompliant.length > 12 && (
                                      <div className="mt-0.5 text-slate-400">
                                        其余 {check.noncompliant.length - 12} 项见检查报告 JSON
                                      </div>
                                    )}
                                  </div>
                                )}
                                {check.table_diffs.length > 0 && (
                                  <div>
                                    <div className="font-medium text-slate-700">表格差异：</div>
                                    <ul className="mt-0.5 space-y-0.5">
                                      {check.table_diffs.map((d, idx) => (
                                        <li key={idx}>· {d}</li>
                                      ))}
                                    </ul>
                                  </div>
                                )}
                                {check.extra_changes.length > 0 && (
                                  <div>
                                    <div className="font-medium text-slate-700">页面 / 页眉页脚差异：</div>
                                    <ul className="mt-0.5 space-y-0.5">
                                      {check.extra_changes.map((d, idx) => (
                                        <li key={idx}>· {d}</li>
                                      ))}
                                    </ul>
                                  </div>
                                )}
                                {check.uncertain.length > 0 && (
                                  <div className="text-amber-700">待确认角色：{check.uncertain.length} 段</div>
                                )}
                              </>
                            )}
                            {warningList.length > 0 && (
                              <div className="rounded bg-amber-50 p-1.5 text-amber-800">
                                <div className="font-medium">警告：</div>
                                <ul className="mt-0.5 space-y-0.5">
                                  {warningList.map((w, idx) => (
                                    <li key={idx}>· {w}</li>
                                  ))}
                                </ul>
                              </div>
                            )}
                          </div>
                        </details>
                      );
                    })}
                  </div>
                </details>
              )}

              {finalResult.ignored_items && finalResult.ignored_items.length > 0 && (
                <details className="rounded-md border border-slate-200">
                  <summary className="cursor-pointer select-none px-2.5 py-2 text-xs font-medium text-slate-700">
                    未处理的非 .docx / 临时文件（{finalResult.ignored_items.length}）
                  </summary>
                  <ul className="max-h-32 space-y-0.5 overflow-y-auto border-t border-slate-100 p-2 text-[11px] text-slate-600">
                    {finalResult.ignored_items.map((item, idx) => (
                      <li key={idx} className="break-all">
                        · {item.file}：{item.reason}
                      </li>
                    ))}
                  </ul>
                </details>
              )}

              {finalResult.warnings.length > 0 && (
                <details className="rounded-md border border-amber-200 bg-amber-50/60">
                  <summary className="cursor-pointer select-none px-2.5 py-2 text-xs font-medium text-amber-800">
                    全部警告（{finalResult.warnings.length}）
                  </summary>
                  <ul className="max-h-32 space-y-0.5 overflow-y-auto border-t border-amber-100 p-2 text-[11px] text-amber-800">
                    {finalResult.warnings.map((w, idx) => (
                      <li key={idx}>· {w}</li>
                    ))}
                  </ul>
                </details>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
