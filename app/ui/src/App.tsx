import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { callApi } from './api';
import BatchPanel from './BatchPanel';
import UpdateBar from './UpdateBar';
import type {
  ApplyResult,
  BootstrapData,
  CheckReport,
  Extraction,
  OpenDoc,
  PlanResult,
  PresetItem,
  RoleOption,
  ScopeKey,
} from './types';
import { SCOPE_OPTIONS } from './types';

type BusyAction = '' | 'plan' | 'apply' | 'check' | 'template' | 'export' | 'override';

function scopeLabel(scope: string): string {
  return SCOPE_OPTIONS.find((s) => s.value === scope)?.label ?? scope;
}

function baseName(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function DocBadges({ doc }: { doc: OpenDoc | undefined }) {
  if (!doc) return null;
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
      <span
        className={`rounded px-1.5 py-0.5 font-medium ${
          doc.kind === 'wps' ? 'bg-orange-100 text-orange-700' : 'bg-blue-100 text-blue-700'
        }`}
      >
        {doc.kind === 'wps' ? 'WPS 文字' : 'MS Word'}
      </span>
      {!doc.path && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-800">未保存新文档</span>}
      {doc.path && !doc.saved && (
        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-800">有未保存更改</span>
      )}
      {doc.path && doc.saved && <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-emerald-700">已保存</span>}
      {doc.full_name && <span className="max-w-full truncate text-slate-400" title={doc.full_name}>{doc.full_name}</span>}
    </div>
  );
}

interface PlanViewProps {
  plan: PlanResult;
  presetName: string;
  roles: RoleOption[];
  busy: boolean;
  onChangeRole: (paraIndex: number, role: string) => void;
  onConfirm: () => void;
  onCancel: () => void;
}

function PlanView({ plan, presetName, roles, busy, onChangeRole, onConfirm, onCancel }: PlanViewProps) {
  const uncertainItems = plan.items.filter((it) => it.uncertain);
  const applyItems = plan.items.filter((it) => it.action === 'apply' && !it.uncertain);
  const restItems = plan.items.filter((it) => it.action !== 'apply' && !it.uncertain);
  const extra = plan.extra_changes ?? [];
  const fontWarnings = plan.font_warnings ?? [];
  const tablesToChange = plan.summary.tables_to_change ?? 0;
  const nothingToDo = plan.summary.to_change === 0 && extra.length === 0 && tablesToChange === 0;

  const renderRoleSelect = (paraIndex: number, role: string) => (
    <select
      className="rounded border border-slate-300 bg-white px-1 py-0.5 text-[11px] text-slate-700 focus:border-blue-500 focus:outline-none"
      value={role}
      disabled={busy}
      onChange={(e) => onChangeRole(paraIndex, e.target.value)}
      title="手动纠正该段角色后自动刷新清单"
    >
      {roles.map((r) => (
        <option key={r.value} value={r.value}>
          {r.label}
        </option>
      ))}
    </select>
  );

  const renderItem = (item: PlanResult['items'][number], amber: boolean) => (
    <div
      key={item.para_index}
      className={`rounded border px-2 py-1.5 ${
        amber ? 'border-amber-300 bg-amber-50' : 'border-slate-200 bg-white'
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="shrink-0 font-mono text-[11px] text-slate-500">#{item.para_index}</span>
        {renderRoleSelect(item.para_index, item.role)}
      </div>
      <div className="mt-1 break-all text-slate-700" title={item.text_preview}>
        {item.text_preview || '（空白段）'}
      </div>
      {amber && <div className="mt-0.5 text-[11px] text-amber-700">待确认：{item.reason}</div>}
      {item.diffs.length > 0 && (
        <ul className="mt-1 space-y-0.5 text-[11px] text-slate-600">
          {item.diffs.map((d, idx) => (
            <li key={idx}>· {d}</li>
          ))}
        </ul>
      )}
    </div>
  );

  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-blue-200 bg-blue-50/60 p-2.5">
        <div className="flex items-center justify-between">
          <div className="font-semibold text-blue-900">将改清单 · {presetName}</div>
          <span className="rounded bg-white px-1.5 py-0.5 text-[11px] text-blue-700">{scopeLabel(plan.scope)}</span>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5 text-[11px]">
          <span className="rounded bg-blue-100 px-1.5 py-0.5 text-blue-800">待改 {plan.summary.to_change} 段</span>
          <span className="rounded bg-white px-1.5 py-0.5 text-slate-600">已合规 {plan.summary.already_ok}</span>
          <span className="rounded bg-white px-1.5 py-0.5 text-slate-600">跳过 {plan.summary.skipped}</span>
          {plan.summary.uncertain > 0 && (
            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-amber-800">待确认 {plan.summary.uncertain}</span>
          )}
          {(plan.summary.tables_total ?? 0) > 0 && (
            <span className="rounded bg-white px-1.5 py-0.5 text-slate-600">
              表格 {tablesToChange}/{plan.summary.tables_total} 张待调
            </span>
          )}
        </div>
      </div>

      {fontWarnings.length > 0 && (
        <div className="rounded border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-800">
          <div className="font-medium">字体提示：</div>
          <ul className="mt-0.5 space-y-0.5">
            {fontWarnings.map((w, i) => (
              <li key={i}>· {w}</li>
            ))}
          </ul>
        </div>
      )}

      {extra.length > 0 && (
        <div className="rounded border border-slate-200 bg-white p-2">
          <div className="mb-1 font-medium text-slate-700">页面 / 页眉页脚变更（{extra.length}）</div>
          <ul className="space-y-0.5 text-[11px] text-slate-600">
            {extra.map((c, i) => (
              <li key={i}>· {c}</li>
            ))}
          </ul>
        </div>
      )}

      {uncertainItems.length > 0 && (
        <div>
          <div className="mb-1.5 font-medium text-amber-800">待确认角色（{uncertainItems.length}）— 可下拉纠正</div>
          <div className="space-y-1.5">{uncertainItems.map((it) => renderItem(it, true))}</div>
        </div>
      )}

      <div>
        <div className="mb-1.5 font-medium text-slate-700">段落修改明细（{applyItems.length}）</div>
        {applyItems.length === 0 ? (
          <div className="rounded border border-dashed border-slate-300 p-2 text-center text-[11px] text-slate-500">
            {extra.length > 0 || tablesToChange > 0 ? '段落格式已合规，仅调整上方附加项/表格' : '当前范围内段落格式已合规'}
          </div>
        ) : (
          <div className="space-y-1.5">{applyItems.map((it) => renderItem(it, false))}</div>
        )}
      </div>

      {restItems.length > 0 && (
        <details className="rounded border border-slate-200 bg-white px-2 py-1.5">
          <summary className="cursor-pointer text-[11px] text-slate-500">
            已合规 / 跳过段落（{restItems.length}）点击展开
          </summary>
          <ul className="mt-1.5 space-y-1 text-[11px] text-slate-500">
            {restItems.map((it) => (
              <li key={it.para_index} className="flex items-center justify-between gap-2">
                <span className="truncate">
                  #{it.para_index} [{it.role_label}] {it.text_preview || '（空）'}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}

      <div className="rounded bg-slate-100 px-2 py-1.5 text-[11px] leading-relaxed text-slate-600">
        应用前自动生成内存快照备份；程序不自动保存，改完请按 Ctrl+S（Ctrl+Z 可整步撤销）。
      </div>

      <div className="flex items-center gap-2">
        <button
          className="flex-1 rounded-md bg-blue-600 px-3 py-2 font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          disabled={busy || nothingToDo}
          onClick={onConfirm}
          title={nothingToDo ? '当前没有需要修改的内容' : '备份后应用上述修改'}
        >
          {busy ? '处理中…' : '确认应用'}
        </button>
        <button
          className="rounded-md border border-slate-300 bg-white px-4 py-2 text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          disabled={busy}
          onClick={onCancel}
        >
          取消
        </button>
      </div>
    </div>
  );
}

interface ReportViewProps {
  report: CheckReport;
  busy: boolean;
  onExport: () => void;
  onClose: () => void;
  onGoApply: () => void;
}

function ReportView({ report, busy, onExport, onClose, onGoApply }: ReportViewProps) {
  const s = report.summary;
  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-slate-200 bg-white p-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="truncate font-semibold text-slate-800" title={report.doc_name}>
            检查报告 · {report.doc_name}
          </div>
          <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
            {scopeLabel(report.scope)}
          </span>
        </div>
        <div className="mt-1 text-[11px] text-slate-400">{report.generated_at}</div>
        <div className="mt-2 grid grid-cols-3 gap-1.5 text-center text-[11px]">
          <div className="rounded bg-slate-50 p-1.5">
            <div className="text-base font-semibold text-slate-800">{s.para_total}</div>
            <div className="text-slate-500">总段落</div>
          </div>
          <div className="rounded bg-red-50 p-1.5">
            <div className="text-base font-semibold text-red-600">{s.noncompliant_paras}</div>
            <div className="text-red-600/80">不合规段</div>
          </div>
          <div className="rounded bg-emerald-50 p-1.5">
            <div className="text-base font-semibold text-emerald-600">{s.already_ok}</div>
            <div className="text-emerald-600/80">已合规</div>
          </div>
          <div className="rounded bg-amber-50 p-1.5">
            <div className="text-sm font-semibold text-amber-700">{s.uncertain_paras}</div>
            <div className="text-amber-700/80">待确认角色</div>
          </div>
          <div className="rounded bg-slate-50 p-1.5 col-span-2">
            <div className="text-sm font-semibold text-slate-800">
              {s.noncompliant_tables} / {s.tables_total}
            </div>
            <div className="text-slate-500">不合规表格 / 总表格</div>
          </div>
        </div>
      </div>

      {report.warnings.length > 0 && (
        <div className="rounded border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-800">
          {report.warnings.map((w, i) => (
            <div key={i}>· {w}</div>
          ))}
        </div>
      )}

      {report.extra_changes.length > 0 && (
        <div className="rounded border border-slate-200 bg-white p-2">
          <div className="mb-1 font-medium text-slate-700">页面 / 页眉页脚差异</div>
          <ul className="space-y-0.5 text-[11px] text-slate-600">
            {report.extra_changes.map((c, i) => (
              <li key={i}>· {c}</li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <div className="mb-1.5 font-medium text-slate-700">不合规段落（{report.noncompliant.length}）</div>
        {report.noncompliant.length === 0 ? (
          <div className="rounded border border-dashed border-emerald-300 bg-emerald-50/50 p-2 text-center text-[11px] text-emerald-700">
            当前检查范围内段落格式全部合规
          </div>
        ) : (
          <div className="space-y-1.5">
            {report.noncompliant.map((it) => (
              <div key={it.para_index} className="rounded border border-slate-200 bg-white px-2 py-1.5">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-mono text-slate-500">#{it.para_index}</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700">{it.role_label}</span>
                </div>
                <div className="mt-1 break-all text-slate-800" title={it.text_preview}>
                  {it.text_preview || '（空白段）'}
                </div>
                <ul className="mt-1 space-y-0.5 text-[11px] text-red-600">
                  {it.diffs.map((d, idx) => (
                    <li key={idx}>· {d}</li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
      </div>

      {report.uncertain.length > 0 && (
        <details className="rounded border border-amber-200 bg-amber-50 px-2 py-1.5">
          <summary className="cursor-pointer font-medium text-amber-800">
            角色待确认段落（{report.uncertain.length}）点击展开
          </summary>
          <div className="mt-1.5 space-y-1.5">
            {report.uncertain.map((it) => (
              <div key={it.para_index} className="rounded bg-white/80 p-1.5 text-[11px]">
                <div className="text-amber-800">
                  #{it.para_index} [{it.role_label}] {it.reason}
                </div>
                <div className="mt-0.5 truncate text-slate-600" title={it.text_preview}>
                  {it.text_preview}
                </div>
              </div>
            ))}
          </div>
        </details>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <button
          className="rounded-md bg-blue-600 px-3 py-2 font-medium text-white hover:bg-blue-700 disabled:bg-slate-300"
          disabled={busy}
          onClick={onGoApply}
        >
          按此范围规范化
        </button>
        <button
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          disabled={busy}
          onClick={onExport}
        >
          导出 JSON
        </button>
        <button
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-600 hover:bg-slate-50 disabled:opacity-50"
          disabled={busy}
          onClick={onClose}
        >
          返回
        </button>
      </div>
    </div>
  );
}

export default function App() {
  const [ready, setReady] = useState(false);
  const [version, setVersion] = useState('');
  const [docs, setDocs] = useState<OpenDoc[]>([]);
  const [docKey, setDocKey] = useState('');
  const [presets, setPresets] = useState<PresetItem[]>([]);
  const [presetId, setPresetId] = useState('');
  const [roles, setRoles] = useState<RoleOption[]>([]);
  const [onTop, setOnTop] = useState(true);
  const [expanded, setExpanded] = useState(false);

  const [scope, setScope] = useState<ScopeKey>('all');
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<PlanResult | null>(null);
  const [planPresetName, setPlanPresetName] = useState('');
  const [report, setReport] = useState<CheckReport | null>(null);
  const [applyResult, setApplyResult] = useState<ApplyResult | null>(null);

  const [extraction, setExtraction] = useState<Extraction | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [templateName, setTemplateName] = useState('');

  const [menuOpen, setMenuOpen] = useState(false);
  const [busyAction, setBusyAction] = useState<BusyAction>('');
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [batchOpen, setBatchOpen] = useState(false);

  const busy = busyAction !== '';
  const menuRef = useRef<HTMLDivElement>(null);
  const pollInFlight = useRef(false);
  const docKeyRef = useRef('');
  docKeyRef.current = docKey;

  const currentDoc = useMemo(() => docs.find((d) => d.key === docKey), [docs, docKey]);

  const refreshDocs = useCallback(async (manual: boolean) => {
    if (pollInFlight.current) return;
    pollInFlight.current = true;
    if (manual) setRefreshing(true);
    try {
      const res = await callApi<{ docs: OpenDoc[] }>('list_documents');
      const nextDocs = res.docs || [];
      setDocs(nextDocs);
      const cur = docKeyRef.current;
      if (!cur || !nextDocs.some((d) => d.key === cur)) {
        setDocKey(nextDocs[0]?.key ?? '');
      }
      if (manual) {
        setError('');
        setNotice(nextDocs.length ? `已刷新，发现 ${nextDocs.length} 篇打开的文档` : '未发现已打开的 Word/WPS 文档');
      }
    } catch (e) {
      if (manual) setError(e instanceof Error ? e.message : String(e));
    } finally {
      pollInFlight.current = false;
      if (manual) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    const init = async () => {
      if (cancelled) return;
      if (!window.pywebview?.api) {
        timer = window.setTimeout(init, 120);
        return;
      }
      try {
        const data = await callApi<BootstrapData>('get_bootstrap');
        if (cancelled) return;
        setVersion(data.version || '');
        setPresets(data.presets || []);
        setRoles(data.roles || []);
        setDocs(data.docs || []);
        const settings = data.settings || {};
        const lastPreset = typeof settings.last_preset === 'string' ? settings.last_preset : '';
        const chosenPreset =
          (lastPreset && data.presets.some((p) => p.id === lastPreset) && lastPreset) ||
          data.presets[0]?.id ||
          '';
        setPresetId(chosenPreset);
        setOnTop(settings.on_top !== undefined ? Boolean(settings.on_top) : true);
        const initialKey = data.docs[0]?.key ?? '';
        setDocKey(initialKey);
        docKeyRef.current = initialKey;
        setExpanded(window.innerWidth > 520);
        setReady(true);
      } catch (e) {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : String(e));
          setReady(true);
        }
      }
    };

    init();
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    if (!ready) return;
    const id = window.setInterval(() => {
      void refreshDocs(false);
    }, 5000);
    return () => window.clearInterval(id);
  }, [ready, refreshDocs]);

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    window.addEventListener('mousedown', onDown);
    return () => window.removeEventListener('mousedown', onDown);
  }, [menuOpen]);

  const resetResultViews = () => {
    setPlan(null);
    setReport(null);
    setApplyResult(null);
    setOverrides({});
    setError('');
    setNotice('');
  };

  const handleSelectDoc = (key: string) => {
    docKeyRef.current = key;
    setDocKey(key);
    resetResultViews();
  };

  const handleSelectPreset = (id: string) => {
    setPresetId(id);
    setScope('all');
    resetResultViews();
    void callApi('save_last_preset', id).catch(() => undefined);
  };

  const startPlan = async (targetScope: ScopeKey, customOverrides?: Record<string, string>) => {
    setMenuOpen(false);
    if (!docKey) {
      setError('请先在 WPS 或 Word 中打开文档，然后点击「刷新」');
      return;
    }
    setScope(targetScope);
    setBusyAction('plan');
    setError('');
    setNotice('');
    try {
      const nextOverrides = customOverrides ?? {};
      const res = await callApi<{ plan: PlanResult; preset_name: string }>(
        'get_plan',
        docKey,
        presetId,
        targetScope,
        nextOverrides,
      );
      setOverrides(nextOverrides);
      setPlan(res.plan);
      setPlanPresetName(res.preset_name);
      setReport(null);
      setApplyResult(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction('');
    }
  };

  const handleChangeRole = async (paraIndex: number, role: string) => {
    if (!plan || busy) return;
    const nextOverrides = { ...overrides, [String(paraIndex)]: role };
    setOverrides(nextOverrides);
    setBusyAction('override');
    setError('');
    try {
      const res = await callApi<{ plan: PlanResult; preset_name: string }>(
        'get_plan',
        docKey,
        presetId,
        (plan.scope as ScopeKey) || scope,
        nextOverrides,
      );
      setPlan(res.plan);
      setPlanPresetName(res.preset_name);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction('');
    }
  };

  const handleApply = async () => {
    if (!plan || busy) return;
    setBusyAction('apply');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ result: ApplyResult }>(
        'apply_format',
        docKey,
        presetId,
        plan.scope,
        overrides,
        plan,
        currentDoc?.name || '文档',
      );
      setApplyResult(res.result);
      setPlan(null);
      setReport(null);
      setScope('all');
      void refreshDocs(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction('');
    }
  };

  const handleCheck = async () => {
    if (!docKey) {
      setError('请先在 WPS 或 Word 中打开文档，然后点击「刷新」');
      return;
    }
    setBusyAction('check');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ report: CheckReport }>('run_check', docKey, presetId, scope, overrides);
      setReport(res.report);
      setPlan(null);
      setApplyResult(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction('');
    }
  };

  const handleExportReport = async () => {
    if (!report || busy) return;
    setBusyAction('export');
    setError('');
    try {
      const res = await callApi<{ cancelled?: boolean; path?: string }>('export_report_dialog', report);
      if (res.path) setNotice(`检查报告已导出：${res.path}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction('');
    }
  };

  const handleImportTemplate = async () => {
    if (busy) return;
    setBusyAction('template');
    setError('');
    setNotice('');
    try {
      const picked = await callApi<{ path: string }>('pick_template');
      if (!picked.path) return;
      const res = await callApi<{ extraction: Extraction }>('extract_template', picked.path, presetId || null);
      const ext = res.extraction;
      const initialMapping: Record<string, string> = {};
      for (const c of ext.style_candidates || []) {
        initialMapping[c.style_id] = c.suggested_role || '';
      }
      setExtraction(ext);
      setMapping(initialMapping);
      setTemplateName(ext.preset_draft?.name || `${baseName(picked.path)} 预设`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction('');
    }
  };

  const handleSaveTemplate = async () => {
    if (!extraction || busy) return;
    if (!templateName.trim()) {
      setError('请填写预设名称');
      return;
    }
    setBusyAction('template');
    setError('');
    try {
      const res = await callApi<{ saved: PresetItem; presets: PresetItem[] }>(
        'save_custom_preset',
        extraction,
        mapping,
        templateName.trim(),
      );
      setPresets(res.presets || []);
      setPresetId(res.saved.id);
      setExtraction(null);
      resetResultViews();
      setScope('all');
      setNotice(`已保存自定义预设「${res.saved.name}」并选中，可直接用于规范化`);
      void callApi('save_last_preset', res.saved.id).catch(() => undefined);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyAction('');
    }
  };

  const toggleOnTop = async () => {
    const next = !onTop;
    setOnTop(next);
    try {
      await callApi('set_on_top', next);
    } catch (e) {
      setOnTop(!next);
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const toggleExpanded = async () => {
    const next = !expanded;
    setExpanded(next);
    try {
      await callApi('set_expanded', next);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const closeModal = () => {
    if (busy) return;
    setExtraction(null);
  };

  const singleScopes = SCOPE_OPTIONS.filter((s) => s.value !== 'all');
  const docCount = docs.length;

  return (
    <div className="flex h-screen w-screen flex-col bg-slate-50 text-xs text-slate-800">
      <header className="border-b border-slate-200 bg-white px-3 py-2">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 font-semibold text-slate-800">
            <span className="inline-block h-3.5 w-1 rounded bg-blue-600" />
            Word 排版助手
          </div>
          <div className="flex items-center gap-1.5">
            <button
              className={`rounded border px-1.5 py-0.5 text-[11px] ${
                onTop
                  ? 'border-blue-200 bg-blue-50 text-blue-700'
                  : 'border-slate-200 bg-white text-slate-500 hover:bg-slate-50'
              }`}
              onClick={toggleOnTop}
              title="切换窗口是否始终置顶"
            >
              {onTop ? '已置顶' : '置顶'}
            </button>
            <button
              className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
              onClick={toggleExpanded}
              title={expanded ? '收起为窄面板' : '展开为大面板'}
            >
              {expanded ? '收起' : '展开'}
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 space-y-3 overflow-y-auto p-3">
        <section className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="flex items-center justify-between text-[11px] text-slate-500">
            <span>目标文档（附加已打开的文档）</span>
            <button
              className="text-blue-600 hover:underline disabled:text-slate-300"
              disabled={refreshing}
              onClick={() => void refreshDocs(true)}
            >
              {refreshing ? '扫描中…' : '刷新'}
            </button>
          </div>
          <select
            className="mt-1.5 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
            value={docKey}
            onChange={(e) => handleSelectDoc(e.target.value)}
          >
            {docCount === 0 && <option value="">未发现已打开的文档，请先在 Word/WPS 中打开</option>}
            {docs.map((d) => (
              <option key={d.key} value={d.key}>
                {d.name}
                {d.kind === 'wps' ? '（WPS）' : '（Word）'}
                {!d.path ? ' · 未保存新文档' : !d.saved ? ' · 有未保存更改' : ''}
              </option>
            ))}
          </select>
          <DocBadges doc={currentDoc} />
        </section>

        <section className="rounded-lg border border-slate-200 bg-white p-2.5">
          <div className="mb-1.5 flex items-center justify-between text-[11px] text-slate-500">
            <span>格式预设</span>
            <button
              className="text-blue-600 hover:underline disabled:text-slate-300"
              disabled={busy}
              onClick={() => void handleImportTemplate()}
            >
              {busyAction === 'template' && !extraction ? '处理中…' : '导入模板…'}
            </button>
          </div>
          <select
            className="w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
            value={presetId}
            onChange={(e) => handleSelectPreset(e.target.value)}
            disabled={busy}
          >
            {presets.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
                {p.builtin ? '' : '（自定义）'}
              </option>
            ))}
          </select>

          <div className="mt-2.5 space-y-2">
            <div className="flex gap-2">
              <button
                className="flex-1 rounded-md bg-blue-600 px-3 py-2 text-xs font-semibold text-white shadow-sm hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                disabled={busy || !docKey}
                onClick={() => void startPlan('all')}
              >
                {busyAction === 'plan' ? '生成清单中…' : '一键规范化'}
              </button>
              <div className="relative" ref={menuRef}>
                <button
                  className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-2 text-xs font-medium text-blue-700 hover:bg-blue-100 disabled:cursor-not-allowed disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-400"
                  disabled={busy || !docKey}
                  onClick={() => setMenuOpen((v) => !v)}
                >
                  只做某项 ▾
                </button>
                {menuOpen && (
                  <div className="absolute right-0 z-20 mt-1 w-56 rounded-lg border border-slate-200 bg-white p-1 shadow-lg">
                    {singleScopes.map((s) => (
                      <button
                        key={s.value}
                        className="w-full rounded px-2 py-1.5 text-left hover:bg-blue-50"
                        onClick={() => void startPlan(s.value)}
                      >
                        <div className="font-medium text-slate-800">{s.label}</div>
                        <div className="text-[11px] text-slate-500">{s.hint}</div>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>

            <div className="flex gap-2">
              <button
                className="flex-1 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                disabled={busy || !docKey}
                onClick={() => void handleCheck()}
                title={scope === 'all' ? '只读检查全部格式，不修改文档' : `只读检查「${scopeLabel(scope)}」范围，不修改文档`}
              >
                {busyAction === 'check' ? '检查中…' : scope === 'all' ? '检查' : `检查（${scopeLabel(scope)}）`}
              </button>
              <button
                className="flex-1 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                disabled={busy}
                onClick={() => setBatchOpen(true)}
                title="批量处理文件夹：规范化输出到 _格式化，或只检查并生成 JSON 报告（不覆盖源文件）"
              >
                批量处理文件夹…
              </button>
            </div>
            {scope !== 'all' && (
              <div className="flex items-center justify-between text-[11px] text-slate-500">
                <span>当前检查/上次单项范围：{scopeLabel(scope)}</span>
                <button className="text-blue-600 hover:underline" onClick={() => setScope('all')}>
                  恢复全部格式
                </button>
              </div>
            )}
          </div>
        </section>

        {error && (
          <div className="selectable rounded-lg border border-red-200 bg-red-50 p-2.5 text-red-700">
            <div className="flex items-start justify-between gap-2">
              <span className="leading-relaxed">{error}</span>
              <button className="shrink-0 text-red-400 hover:text-red-600" onClick={() => setError('')}>
                ✕
              </button>
            </div>
          </div>
        )}

        {notice && (
          <div className="selectable rounded-lg border border-emerald-200 bg-emerald-50 p-2.5 text-emerald-700">
            <div className="flex items-start justify-between gap-2">
              <span className="break-all leading-relaxed">{notice}</span>
              <button className="shrink-0 text-emerald-400 hover:text-emerald-600" onClick={() => setNotice('')}>
                ✕
              </button>
            </div>
          </div>
        )}

        {applyResult && (
          <div className="selectable rounded-lg border border-emerald-200 bg-emerald-50/70 p-2.5 text-emerald-900">
            <div className="font-semibold">规范化完成</div>
            <p className="mt-1 leading-relaxed">{applyResult.message}</p>
            <div className="mt-1.5 text-[11px] text-emerald-700">
              <div className="font-medium">内存快照备份位置：</div>
              <div className="mt-0.5 break-all">{applyResult.backup_path}</div>
            </div>
            {applyResult.warnings.length > 0 && (
              <div className="mt-2 rounded bg-amber-50 p-1.5 text-[11px] text-amber-800">
                <div className="font-medium">注意事项：</div>
                {applyResult.warnings.map((w, i) => (
                  <div key={i}>· {w}</div>
                ))}
              </div>
            )}
            <button
              className="mt-2 text-[11px] text-emerald-700 underline"
              onClick={() => setApplyResult(null)}
            >
              收起此结果
            </button>
          </div>
        )}

        {plan && (
          <PlanView
            plan={plan}
            presetName={planPresetName}
            roles={roles}
            busy={busy}
            onChangeRole={(idx, r) => void handleChangeRole(idx, r)}
            onConfirm={() => void handleApply()}
            onCancel={() => {
              setPlan(null);
              setOverrides({});
            }}
          />
        )}

        {report && !plan && (
          <ReportView
            report={report}
            busy={busy}
            onExport={() => void handleExportReport()}
            onClose={() => setReport(null)}
            onGoApply={() => void startPlan((report.scope as ScopeKey) || 'all', overrides)}
          />
        )}

        {!ready && (
          <div className="py-8 text-center text-slate-400">正在连接后端桥接与扫描文档…</div>
        )}
      </main>

      <footer className="flex items-center justify-between gap-2 border-t border-slate-200 bg-white px-3 py-1.5 text-[11px] text-slate-500">
        <UpdateBar version={version || '0.1.0'} />
        <span className="shrink-0">{busy ? '处理中，请稍候…' : '已就绪 · 修改不自动保存'}</span>
      </footer>

      {extraction && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-3">
          <div className="flex max-h-[92vh] w-full max-w-[660px] flex-col overflow-hidden rounded-xl bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
              <div>
                <div className="text-sm font-semibold text-slate-800">确认模板提取规则</div>
                <div className="mt-0.5 text-[11px] text-slate-500" title={extraction.source_file}>
                  来源：{baseName(extraction.source_file)}
                </div>
              </div>
              <button
                className="rounded px-2 py-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                onClick={closeModal}
                disabled={busy}
              >
                ✕
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto px-4 py-3">
              <div>
                <label className="mb-1 block font-medium text-slate-700">自定义预设名称</label>
                <input
                  className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs focus:border-blue-500 focus:outline-none"
                  value={templateName}
                  onChange={(e) => setTemplateName(e.target.value)}
                  placeholder="例如：本单位公文模板"
                />
              </div>

              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <span className="font-medium text-slate-700">
                    样式 → 角色映射（{extraction.style_candidates?.length ?? 0} 个段落样式）
                  </span>
                  <button
                    className="text-[11px] text-blue-600 hover:underline"
                    onClick={() => {
                      const next: Record<string, string> = {};
                      for (const c of extraction.style_candidates || []) next[c.style_id] = c.suggested_role || '';
                      setMapping(next);
                    }}
                  >
                    恢复建议映射
                  </button>
                </div>
                <div className="overflow-hidden rounded border border-slate-200">
                  {(extraction.style_candidates || []).map((c) => (
                    <div
                      key={c.style_id}
                      className="flex items-center justify-between gap-2 border-b border-slate-100 px-2.5 py-1.5 last:border-b-0 odd:bg-slate-50/60"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="truncate font-medium text-slate-700" title={`${c.name} (${c.style_id})`}>
                          {c.name}
                        </div>
                        <div className="text-[11px] text-slate-400">
                          {c.style_id}
                          {c.has_format ? '' : ' · 无显式格式'}
                        </div>
                      </div>
                      <select
                        className="w-32 shrink-0 rounded border border-slate-300 bg-white px-1.5 py-1 text-xs focus:border-blue-500 focus:outline-none"
                        value={mapping[c.style_id] ?? ''}
                        onChange={(e) => setMapping((m) => ({ ...m, [c.style_id]: e.target.value }))}
                      >
                        <option value="">不映射（沿用基础预设）</option>
                        {roles
                          .filter((r) => r.value !== 'skip')
                          .map((r) => (
                            <option key={r.value} value={r.value}>
                              {r.label}
                            </option>
                          ))}
                      </select>
                    </div>
                  ))}
                </div>
                <p className="mt-1 text-[11px] text-slate-400">
                  未映射的角色将沿用当前所选基础预设的参数；内置样式只套用内置样式与显式格式，不强行绑定模板本地样式名。
                </p>
              </div>

              <div>
                <div className="mb-1 font-medium text-emerald-700">已提取（{extraction.extracted?.length ?? 0}）</div>
                <ul className="max-h-32 space-y-0.5 overflow-y-auto rounded border border-emerald-100 bg-emerald-50/50 p-2 text-[11px] text-slate-600">
                  {(extraction.extracted || []).map((t, i) => (
                    <li key={i}>· {t}</li>
                  ))}
                </ul>
              </div>

              <div>
                <div className="mb-1 font-medium text-amber-700">未覆盖 / 沿用默认（{extraction.missing?.length ?? 0}）</div>
                <ul className="max-h-32 space-y-0.5 overflow-y-auto rounded border border-amber-100 bg-amber-50/50 p-2 text-[11px] text-amber-800">
                  {(extraction.missing || []).map((t, i) => (
                    <li key={i}>· {t}</li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-4 py-3">
              <button
                className="rounded-md border border-slate-300 bg-white px-4 py-1.5 text-xs text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                onClick={closeModal}
                disabled={busy}
              >
                取消
              </button>
              <button
                className="rounded-md bg-blue-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-blue-700 disabled:bg-slate-300"
                onClick={() => void handleSaveTemplate()}
                disabled={busy || !templateName.trim()}
              >
                {busyAction === 'template' ? '保存中…' : '保存为自定义预设'}
              </button>
            </div>
          </div>
        </div>
      )}

      <BatchPanel
        open={batchOpen}
        onClose={() => setBatchOpen(false)}
        presets={presets}
        initialPresetId={presetId}
      />
    </div>
  );
}
