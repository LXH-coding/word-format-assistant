import { useEffect, useState } from 'react';
import { callApi } from './api';
import type { PresetItem, ScopeKey } from './types';
import { SCOPE_OPTIONS } from './types';
import { IconX, Spinner } from './icons';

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
  if (status === 'done') return 'bg-emerald-50 text-emerald-700';
  if (status === 'skipped') return 'bg-amber-50 text-amber-700';
  if (status === 'failed') return 'bg-red-50 text-red-700';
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
  const percent =
    progressTotal > 0 ? Math.min(100, Math.round((progressDone / progressTotal) * 100)) : 0;
  const outputRoot = folder.trim()
    ? `${folder.trim().replace(/[\\/]+$/, '')}\\_格式化`
    : '选择源文件夹后显示';
  const selectedScopeHint =
    SCOPE_OPTIONS.find((option) => option.value === scope)?.hint ?? SCOPE_OPTIONS[0].hint;

  const handleClose = () => {
    if (running) return;
    onClose();
  };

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
      if (!running) onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, running, onClose]);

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

  const finalResult = result;
  const ignored = finalResult?.ignored ?? {};
  const ignoredEntries = Object.entries(ignored).filter(([, count]) => count > 0);
  const resultFiles = finalResult?.results ?? [];
  const reportPath = status?.report_path || finalResult?.report_path || '';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-3"
      data-testid="batch-panel"
    >
      <div className="flex max-h-[92vh] w-full max-w-[620px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_24px_64px_rgba(24,24,27,0.2)]">
        <header className="flex flex-none items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="min-w-0">
            <h2 className="text-[14px] font-semibold tracking-tight text-slate-900">
              批量处理文件夹
            </h2>
            <p className="mt-0.5 text-[11px] text-slate-500">
              纯 OOXML 直改，不启动 Word / WPS；源文件只读
            </p>
          </div>
          <button
            type="button"
            aria-label="关闭批量处理"
            title={running ? '请等待完成或先取消批处理' : '关闭'}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
            onClick={handleClose}
            disabled={running}
          >
            <IconX className="h-4 w-4" />
          </button>
        </header>

        <div
          data-testid="batch-body"
          className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-[#f8f8f9] px-4 py-4"
        >
          <section className="surface-card space-y-3 p-3">
            <div>
              <label
                htmlFor="batch-folder"
                className="mb-1.5 block text-[11.5px] font-medium text-slate-600"
              >
                源文件夹
              </label>
              <div className="flex gap-2">
                <input
                  id="batch-folder"
                  className="control-field h-9 min-w-0 flex-1 px-2.5 text-[11.5px] text-slate-700 outline-none placeholder:text-slate-400 disabled:bg-slate-50"
                  value={folder}
                  onChange={(e) => {
                    setFolder(e.target.value);
                    setStatus(null);
                    setCancelRequested(false);
                    setError('');
                  }}
                  disabled={running}
                  placeholder="粘贴路径，或点击右侧选择…"
                  title={folder}
                />
                <button
                  type="button"
                  className="h-9 shrink-0 rounded-lg border border-slate-200 bg-white px-3 text-[11px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                  onClick={() => void handlePickFolder()}
                  disabled={running}
                >
                  选择文件夹…
                </button>
              </div>
            </div>

            <div className="space-y-2.5">
              <label className="block">
                <span className="mb-1 block text-[11px] text-slate-500">格式预设</span>
                <select
                  className="control-field h-9 w-full px-2.5 text-[11.5px] text-slate-700 outline-none disabled:bg-slate-50"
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
              <label className="block">
                <span className="mb-1 block text-[11px] text-slate-500">范围</span>
                <select
                  className="control-field h-9 w-full px-2.5 text-[11.5px] text-slate-700 outline-none disabled:bg-slate-50"
                  value={scope}
                  onChange={(e) => setScope(e.target.value as ScopeKey)}
                  disabled={running}
                >
                  {SCOPE_OPTIONS.map((s) => (
                    <option key={s.value} value={s.value}>
                      {s.label}
                    </option>
                  ))}
                </select>
                <p className="mt-1 text-[10.5px] leading-relaxed text-slate-500">{selectedScopeHint}</p>
              </label>
            </div>

            <div>
              <div className="mb-1.5 text-[11px] text-slate-500">处理方式</div>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  className={`rounded-xl border px-2.5 py-2.5 text-left transition ${
                    mode === 'apply'
                      ? 'border-blue-500 bg-blue-50 text-blue-950'
                      : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
                  } disabled:cursor-not-allowed disabled:opacity-60`}
                  onClick={() => setMode('apply')}
                  disabled={running}
                >
                  <div className="text-[11.5px] font-medium">规范化输出</div>
                  <div className="mt-0.5 text-[10.5px] leading-relaxed opacity-75">
                    写入 _格式化 副本
                  </div>
                </button>
                <button
                  type="button"
                  className={`rounded-xl border px-2.5 py-2.5 text-left transition ${
                    mode === 'check'
                      ? 'border-blue-500 bg-blue-50 text-blue-950'
                      : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
                  } disabled:cursor-not-allowed disabled:opacity-60`}
                  onClick={() => setMode('check')}
                  disabled={running}
                >
                  <div className="text-[11.5px] font-medium">只读检查</div>
                  <div className="mt-0.5 text-[10.5px] leading-relaxed opacity-75">
                    仅输出检查报告 JSON
                  </div>
                </button>
              </div>
            </div>

            <div className="space-y-1 rounded-lg bg-slate-50 px-3 py-2.5 text-[10.5px] leading-relaxed text-slate-500">
              <div className="break-all">
                <span className="text-slate-400">源目录：</span>
                {folder || '未选择'}
              </div>
              <div className="break-all">
                <span className="text-slate-400">输出目录：</span>
                {finalResult?.out_dir || outputRoot}
              </div>
              <div className="pt-0.5 text-slate-500">
                不覆盖源文件 · 跳过 _格式化 / ~$ / .doc / .docm · 占用文件记入跳过
              </div>
            </div>
          </section>

          {status && (
            <section className="surface-card space-y-2.5 p-3">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[12px] font-semibold text-slate-800">
                  {statusText(status.status)}
                  {status.status === 'running' && cancelRequested ? '（等待当前文件结束）' : ''}
                </div>
                <div className="text-[10.5px] text-slate-500 tabular-nums">
                  {progressDone}/{progressTotal || '…'}
                </div>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-slate-100">
                <div
                  className={`h-full rounded-full bg-blue-600 transition-all ${
                    status.status === 'running' && progressTotal === 0
                      ? 'w-1/4 animate-pulse'
                      : ''
                  }`}
                  style={progressTotal > 0 ? { width: `${percent}%` } : undefined}
                />
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px] text-slate-600">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  成功 <span className="font-medium text-slate-800 tabular-nums">{status.success}</span>
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                  跳过 <span className="font-medium text-slate-800 tabular-nums">{status.skipped}</span>
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-1.5 w-1.5 rounded-full bg-red-500" />
                  失败 <span className="font-medium text-slate-800 tabular-nums">{status.failed}</span>
                </span>
                {status.status === 'cancelled' && (
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-1.5 w-1.5 rounded-full bg-slate-400" />
                    未处理{' '}
                    <span className="font-medium text-slate-800 tabular-nums">
                      {status.cancelled}
                    </span>
                  </span>
                )}
              </div>
              {status.status === 'running' && (
                <div className="break-all text-[10.5px] text-slate-500">
                  {status.current_file
                    ? `当前文件：${status.current_file}`
                    : progressTotal === 0
                      ? '正在扫描 .docx 文件…'
                      : '正在切换文件…'}
                </div>
              )}
              {status.status === 'error' && status.error && (
                <div className="selectable break-words rounded-lg bg-red-50 p-2.5 text-[10.5px] text-red-700">
                  {status.error}
                </div>
              )}
            </section>
          )}

          {finalResult && (
            <>
              <section className="surface-card space-y-3 p-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="text-[12px] font-semibold text-slate-800">处理结果</div>
                  <div className="text-right text-[10.5px] leading-relaxed text-slate-500">
                    {finalResult.message}
                  </div>
                </div>

                <div className="space-y-1 rounded-lg bg-slate-50 px-3 py-2.5 text-[10.5px] leading-relaxed text-slate-500">
                  <div className="break-all">
                    <span className="text-slate-400">输出目录：</span>
                    {finalResult.out_dir}
                  </div>
                  {reportPath && (
                    <div className="selectable break-all">
                      <span className="text-slate-400">检查报告：</span>
                      {reportPath}
                    </div>
                  )}
                  {ignoredEntries.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {ignoredEntries.map(([key, count]) => (
                        <span
                          key={key}
                          className="rounded-md bg-white px-2 py-0.5 text-slate-600"
                        >
                          跳过 {IGNORED_LABELS[key] ?? key}{' '}
                          <span className="tabular-nums">{count}</span> 个
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </section>

              {resultFiles.length > 0 && (
                <section className="surface-card space-y-2.5 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-[12px] font-semibold text-slate-800">文件明细</h3>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] text-slate-500 tabular-nums">
                      {resultFiles.length} 个
                    </span>
                  </div>
                  <div className="space-y-1.5">
                    {resultFiles.map((item) => {
                      const check = item.check;
                      const warningList = item.warnings ?? [];
                      const reason = item.reason || item.error || '';
                      return (
                        <details
                          key={item.relative_path || item.file}
                          className="overflow-hidden rounded-lg border border-slate-200/80 bg-white"
                        >
                          <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-2.5 py-2">
                            <span
                              className="min-w-0 flex-1 truncate text-[11px] text-slate-700"
                              title={item.relative_path || item.file}
                            >
                              {item.relative_path || item.file}
                            </span>
                            <span className="flex shrink-0 items-center gap-2">
                              {check && (
                                <span className="text-[10.5px] text-slate-500 tabular-nums">
                                  不合规 {check.summary.noncompliant_paras} 段 / 表格{' '}
                                  {check.summary.noncompliant_tables}
                                </span>
                              )}
                              {!check && item.status === 'done' && (
                                <span className="text-[10.5px] text-slate-500 tabular-nums">
                                  段落 {item.modified_paras ?? 0} / 表格 {item.modified_tables ?? 0}
                                </span>
                              )}
                              {warningList.length > 0 && (
                                <span className="text-[10.5px] text-amber-600 tabular-nums">
                                  警告 {warningList.length}
                                </span>
                              )}
                              <span
                                className={`rounded-md px-1.5 py-0.5 text-[10.5px] font-medium ${statusBadgeClass(
                                  item.status,
                                )}`}
                              >
                                {item.status === 'done'
                                  ? '完成'
                                  : item.status === 'skipped'
                                    ? '跳过'
                                    : '失败'}
                              </span>
                            </span>
                          </summary>
                          <div className="space-y-1.5 border-t border-slate-100 px-2.5 py-2.5 text-[10.5px] leading-relaxed text-slate-600">
                            {reason && (
                              <div
                                className={
                                  item.status === 'failed' ? 'text-red-700' : 'text-amber-800'
                                }
                              >
                                {item.status === 'failed' ? '失败原因：' : '跳过原因：'}
                                {reason}
                              </div>
                            )}
                            {item.output_path && (
                              <div className="selectable break-all text-slate-500">
                                输出：{item.output_path}
                              </div>
                            )}
                            {check && (
                              <>
                                <div className="text-slate-500 tabular-nums">
                                  段落总数 {check.summary.para_total}，已合规{' '}
                                  {check.summary.already_ok}，待确认{' '}
                                  {check.summary.uncertain_paras}
                                </div>
                                {check.noncompliant.length > 0 && (
                                  <div>
                                    <div className="font-medium text-slate-700">不合规摘要：</div>
                                    <ul className="mt-1 space-y-0.5">
                                      {check.noncompliant.slice(0, 12).map((detail) => (
                                        <li key={detail.para_index}>
                                          · #{detail.para_index} {detail.role_label}：
                                          {detail.diffs.join('；')}
                                        </li>
                                      ))}
                                    </ul>
                                    {check.noncompliant.length > 12 && (
                                      <div className="mt-1 text-slate-400">
                                        其余 {check.noncompliant.length - 12} 项见检查报告 JSON
                                      </div>
                                    )}
                                  </div>
                                )}
                                {check.table_diffs.length > 0 && (
                                  <div>
                                    <div className="font-medium text-slate-700">表格差异：</div>
                                    <ul className="mt-1 space-y-0.5">
                                      {check.table_diffs.map((d, idx) => (
                                        <li key={idx}>· {d}</li>
                                      ))}
                                    </ul>
                                  </div>
                                )}
                                {check.extra_changes.length > 0 && (
                                  <div>
                                    <div className="font-medium text-slate-700">
                                      页面 / 页眉页脚差异：
                                    </div>
                                    <ul className="mt-1 space-y-0.5">
                                      {check.extra_changes.map((d, idx) => (
                                        <li key={idx}>· {d}</li>
                                      ))}
                                    </ul>
                                  </div>
                                )}
                                {check.uncertain.length > 0 && (
                                  <div className="text-amber-700">
                                    待确认角色：{check.uncertain.length} 段
                                  </div>
                                )}
                              </>
                            )}
                            {warningList.length > 0 && (
                              <div className="rounded-lg bg-amber-50 px-2.5 py-2 text-amber-800">
                                <div className="font-medium">警告：</div>
                                <ul className="mt-1 space-y-0.5">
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
                </section>
              )}

              {finalResult.ignored_items && finalResult.ignored_items.length > 0 && (
                <details className="surface-card px-3 py-2.5 text-[11px] text-slate-600">
                  <summary className="cursor-pointer select-none font-medium text-slate-600">
                    未处理的文件
                    <span className="ml-1.5 text-slate-400 tabular-nums">
                      ({finalResult.ignored_items.length})
                    </span>
                  </summary>
                  <ul className="mt-2 space-y-1 text-[10.5px] leading-relaxed text-slate-500">
                    {finalResult.ignored_items.map((item, idx) => (
                      <li key={idx} className="break-all">
                        · {item.file}：{item.reason}
                      </li>
                    ))}
                  </ul>
                </details>
              )}

              {finalResult.warnings.length > 0 && (
                <details className="surface-card px-3 py-2.5 text-[11px] text-slate-600">
                  <summary className="flex cursor-pointer select-none items-center gap-2 font-medium text-slate-600">
                    <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                    全部警告
                    <span className="text-[10.5px] font-normal text-slate-500 tabular-nums">
                      {finalResult.warnings.length} 项
                    </span>
                  </summary>
                  <ul className="mt-2 space-y-1 text-[10.5px] leading-relaxed text-slate-500">
                    {finalResult.warnings.map((w, idx) => (
                      <li key={idx}>· {w}</li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}
        </div>

        <footer
          data-testid="batch-footer"
          className="flex-none border-t border-slate-200/80 bg-white px-4 py-3"
        >
          {error && (
            <div className="selectable mb-2 max-h-20 overflow-y-auto break-words rounded-lg bg-red-50 px-2.5 py-2 text-[11px] leading-relaxed text-red-700">
              {error}
            </div>
          )}
          <div className="flex items-center gap-2">
            {!running && (
              <button
                type="button"
                className="h-9 shrink-0 rounded-lg border border-slate-200 bg-white px-4 text-[12px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50"
                onClick={handleClose}
              >
                关闭
              </button>
            )}
            {running && batchId && (
              <button
                type="button"
                className="h-9 shrink-0 rounded-lg border border-amber-200 bg-amber-50 px-3 text-[11.5px] font-medium text-amber-800 transition hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-50"
                onClick={() => void handleCancel()}
                disabled={cancelRequested}
              >
                {cancelRequested ? '正在取消…' : '取消批处理'}
              </button>
            )}
            <button
              type="button"
              title={
                !folder.trim()
                  ? '请先选择源文件夹'
                  : !presetId
                    ? '请选择格式预设'
                    : running
                      ? '正在处理中'
                      : '开始处理'
              }
              className="ml-auto inline-flex h-9 min-w-0 flex-1 max-w-[280px] items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 text-[12px] font-semibold text-white shadow-[0_1px_2px_rgba(37,99,235,0.18)] transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              onClick={() => void handleStart()}
              disabled={running || !folder.trim() || !presetId}
            >
              {(starting || running) && <Spinner className="h-3.5 w-3.5" />}
              {starting
                ? '正在启动…'
                : running
                  ? '正在处理…'
                  : mode === 'apply'
                    ? '开始批量规范化'
                    : '开始批量检查'}
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
