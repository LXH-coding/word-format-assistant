import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { callApi } from './api';
import BatchPanel from './BatchPanel';
import UpdateBar from './UpdateBar';
import type {
  ApplyResult,
  BootstrapData,
  BusyAction,
  CheckReport,
  Extraction,
  OpenDoc,
  PlanResult,
  PresetItem,
  RoleOption,
  ScopeKey,
} from './types';
import {
  planConfirmCount,
  planNothingToDo,
  scopeLabel,
  summarizeReport,
} from './planGroups';
import {
  IconArrowLeft,
  IconCheck,
  IconCollapse,
  IconExpand,
  IconImport,
  IconPin,
  IconRefresh,
  IconSearch,
  IconWand,
  IconX,
  Spinner,
} from './icons';
import DoneView from './components/DoneView';
import HomeView from './components/HomeView';
import PlanWorkbench from './components/PlanWorkbench';
import ReportView from './components/ReportView';
import TemplateModal from './components/TemplateModal';

type ViewKey = 'home' | 'report' | 'plan' | 'done';
type PlanOrigin = 'home' | 'report' | null;

interface RunMeta {
  presetName: string;
  scope: string;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function baseName(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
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
  const [viewportWide, setViewportWide] = useState(false);

  const [scope, setScope] = useState<ScopeKey>('all');
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<PlanResult | null>(null);
  const [planPresetName, setPlanPresetName] = useState('');
  const [planOrigin, setPlanOrigin] = useState<PlanOrigin>(null);
  const [planSessionId, setPlanSessionId] = useState(0);
  const [report, setReport] = useState<CheckReport | null>(null);
  const [applyResult, setApplyResult] = useState<ApplyResult | null>(null);
  const [runMeta, setRunMeta] = useState<RunMeta | null>(null);

  const [extraction, setExtraction] = useState<Extraction | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [templateName, setTemplateName] = useState('');

  const [busyAction, setBusyAction] = useState<BusyAction>('');
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [batchOpen, setBatchOpen] = useState(false);

  const busy = busyAction !== '';
  const wideMode = expanded || viewportWide;
  const view: ViewKey = applyResult ? 'done' : plan ? 'plan' : report ? 'report' : 'home';
  const currentDoc = useMemo(() => docs.find((doc) => doc.key === docKey), [docs, docKey]);
  const currentPreset = useMemo(
    () => presets.find((preset) => preset.id === presetId),
    [presets, presetId],
  );
  const reportSummary = useMemo(() => (report ? summarizeReport(report) : null), [report]);
  const nothingToDo = plan ? planNothingToDo(plan) : true;
  const confirmCount = plan ? planConfirmCount(plan) : 0;

  const pollInFlight = useRef(false);
  const docKeyRef = useRef('');
  const viewRef = useRef<ViewKey>('home');
  docKeyRef.current = docKey;
  viewRef.current = view;

  const refreshDocs = useCallback(async (manual: boolean) => {
    if (pollInFlight.current) return;
    pollInFlight.current = true;
    if (manual) setRefreshing(true);
    try {
      const res = await callApi<{ docs: OpenDoc[] }>('list_documents');
      const nextDocs = res.docs || [];
      setDocs(nextDocs);
      const currentKey = docKeyRef.current;
      if (!currentKey) {
        const nextKey = nextDocs[0]?.key ?? '';
        docKeyRef.current = nextKey;
        setDocKey(nextKey);
      } else if (!nextDocs.some((doc) => doc.key === currentKey) && viewRef.current === 'home') {
        const nextKey = nextDocs[0]?.key ?? '';
        docKeyRef.current = nextKey;
        setDocKey(nextKey);
      }
      if (manual) {
        setError('');
        setNotice('');
      }
    } catch (err) {
      if (manual) setError(errorMessage(err));
    } finally {
      pollInFlight.current = false;
      if (manual) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    const onResize = () => setViewportWide(window.innerWidth >= 600);
    setViewportWide(window.innerWidth >= 600);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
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
          lastPreset && data.presets.some((preset) => preset.id === lastPreset)
            ? lastPreset
            : data.presets[0]?.id || '';
        setPresetId(chosenPreset);
        setOnTop(settings.on_top !== undefined ? Boolean(settings.on_top) : true);
        const initialKey = data.docs[0]?.key ?? '';
        setDocKey(initialKey);
        docKeyRef.current = initialKey;
        const initialWide = window.innerWidth > 520;
        setExpanded(initialWide);
        setViewportWide(window.innerWidth >= 600);
        setReady(true);
      } catch (err) {
        if (!cancelled) {
          setError(errorMessage(err));
          setReady(true);
        }
      }
    };

    void init();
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

  const resetResultViews = () => {
    setPlan(null);
    setReport(null);
    setApplyResult(null);
    setPlanOrigin(null);
    setRunMeta(null);
    setOverrides({});
    setError('');
    setNotice('');
  };

  const handleSelectDoc = (key: string) => {
    if (busy) return;
    docKeyRef.current = key;
    setDocKey(key);
    resetResultViews();
  };

  const handleSelectPreset = (id: string) => {
    if (busy) return;
    setPresetId(id);
    setScope('all');
    resetResultViews();
    void callApi('save_last_preset', id).catch(() => undefined);
  };

  const handleScopeChange = (nextScope: ScopeKey) => {
    if (busy) return;
    setScope(nextScope);
    setNotice('');
  };

  const startPlan = async (
    targetScope: ScopeKey,
    customOverrides: Record<string, string>,
    origin: 'home' | 'report',
  ) => {
    if (busy) return;
    if (!docKey || !presetId) {
      setError('请先在 WPS 或 Word 中打开文档，并选择格式预设');
      return;
    }
    setBusyAction('plan');
    setError('');
    setNotice('');
    const nextOverrides = origin === 'home' ? {} : customOverrides;
    try {
      const res = await callApi<{ plan: PlanResult; preset_name: string }>(
        'get_plan',
        docKey,
        presetId,
        targetScope,
        nextOverrides,
      );
      setScope(targetScope);
      setOverrides(nextOverrides);
      setPlan(res.plan);
      setPlanPresetName(res.preset_name);
      setPlanOrigin(origin);
      if (origin === 'home') setReport(null);
      setApplyResult(null);
      setRunMeta(null);
      setPlanSessionId((current) => current + 1);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyAction('');
    }
  };

  const handleChangeRoles = async (updates: Record<string, string>): Promise<boolean> => {
    if (!plan || busy) return false;
    const previousOverrides = overrides;
    const nextOverrides = { ...overrides, ...updates };
    setOverrides(nextOverrides);
    setBusyAction('override');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ plan: PlanResult; preset_name: string }>(
        'get_plan',
        docKey,
        presetId,
        plan.scope,
        nextOverrides,
      );
      setPlan(res.plan);
      setPlanPresetName(res.preset_name);
      return true;
    } catch (err) {
      setOverrides(previousOverrides);
      setError(errorMessage(err));
      return false;
    } finally {
      setBusyAction('');
    }
  };

  const handleResetOverrides = async (): Promise<boolean> => {
    if (!plan || busy) return false;
    const previousOverrides = overrides;
    setOverrides({});
    setBusyAction('override');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ plan: PlanResult; preset_name: string }>(
        'get_plan',
        docKey,
        presetId,
        plan.scope,
        {},
      );
      setPlan(res.plan);
      setPlanPresetName(res.preset_name);
      return true;
    } catch (err) {
      setOverrides(previousOverrides);
      setError(errorMessage(err));
      return false;
    } finally {
      setBusyAction('');
    }
  };

  const handleApply = async () => {
    if (!plan || busy || planNothingToDo(plan)) return;
    const meta: RunMeta = {
      presetName: planPresetName || currentPreset?.name || '格式预设',
      scope: plan.scope,
    };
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
      setRunMeta(meta);
      setApplyResult(res.result);
      setPlan(null);
      setReport(null);
      setPlanOrigin(null);
      setOverrides({});
      void refreshDocs(false);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyAction('');
    }
  };

  const handleCheck = async () => {
    if (busy) return;
    if (!docKey || !presetId) {
      setError('请先在 WPS 或 Word 中打开文档，并选择格式预设');
      return;
    }
    setBusyAction('check');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ report: CheckReport }>(
        'run_check',
        docKey,
        presetId,
        scope,
        {},
      );
      setOverrides({});
      setReport(res.report);
      setPlan(null);
      setPlanOrigin(null);
      setApplyResult(null);
      setRunMeta(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyAction('');
    }
  };

  const handleReportRoleChange = async (paraIndex: number, role: string) => {
    if (!report || busy) return;
    const previousOverrides = overrides;
    const nextOverrides = { ...overrides, [String(paraIndex)]: role };
    setOverrides(nextOverrides);
    setBusyAction('override');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ report: CheckReport }>(
        'run_check',
        docKey,
        presetId,
        report.scope || scope,
        nextOverrides,
      );
      setReport(res.report);
    } catch (err) {
      setOverrides(previousOverrides);
      setError(errorMessage(err));
    } finally {
      setBusyAction('');
    }
  };

  const handleResetReportOverrides = async () => {
    if (!report || busy) return;
    const previousOverrides = overrides;
    setOverrides({});
    setBusyAction('override');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ report: CheckReport }>(
        'run_check',
        docKey,
        presetId,
        report.scope || scope,
        {},
      );
      setReport(res.report);
    } catch (err) {
      setOverrides(previousOverrides);
      setError(errorMessage(err));
    } finally {
      setBusyAction('');
    }
  };

  const handleExportReport = async () => {
    if (!report || busy) return;
    setBusyAction('export');
    setError('');
    setNotice('');
    try {
      const res = await callApi<{ cancelled?: boolean; path?: string }>(
        'export_report_dialog',
        report,
      );
      if (res.path) setNotice(`检查报告已导出：${res.path}`);
    } catch (err) {
      setError(errorMessage(err));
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
      const picked = await callApi<{ path?: string }>('pick_template');
      if (!picked.path) return;
      const res = await callApi<{ extraction: Extraction }>(
        'extract_template',
        picked.path,
        presetId || null,
      );
      const ext = res.extraction;
      const initialMapping: Record<string, string> = {};
      for (const candidate of ext.style_candidates || []) {
        initialMapping[candidate.style_id] = candidate.suggested_role || '';
      }
      setExtraction(ext);
      setMapping(initialMapping);
      setTemplateName(ext.preset_draft?.name || `${baseName(picked.path)} 预设`);
    } catch (err) {
      setError(errorMessage(err));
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
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyAction('');
    }
  };

  const closeModal = () => {
    if (busy) return;
    setExtraction(null);
    setError('');
  };

  const toggleOnTop = async () => {
    const next = !onTop;
    setOnTop(next);
    try {
      await callApi('set_on_top', next);
    } catch (err) {
      setOnTop(!next);
      setError(errorMessage(err));
    }
  };

  const toggleExpanded = async () => {
    const previousExpanded = expanded;
    const next = !wideMode;
    setExpanded(next);
    if (!next) setViewportWide(false);
    try {
      await callApi('set_expanded', next);
    } catch (err) {
      setExpanded(previousExpanded);
      setViewportWide(window.innerWidth >= 600);
      setError(errorMessage(err));
    }
  };

  const handleCancelPlan = async () => {
    if (!plan || busy) return;
    const backToReport = planOrigin === 'report' && report !== null;
    const targetScope = (plan.scope as ScopeKey) || scope;
    const currentOverrides = overrides;
    setPlan(null);
    setPlanOrigin(null);
    setError('');
    setNotice('');
    if (backToReport) {
      setBusyAction('override');
      try {
        const res = await callApi<{ report: CheckReport }>(
          'run_check',
          docKey,
          presetId,
          targetScope,
          currentOverrides,
        );
        setReport(res.report);
      } catch (err) {
        setError(errorMessage(err));
      } finally {
        setBusyAction('');
      }
    } else {
      setOverrides({});
      setReport(null);
      setRunMeta(null);
    }
  };

  const handleCloseReport = () => {
    if (busy) return;
    setReport(null);
    setOverrides({});
    setError('');
    setNotice('');
  };

  const handleContinue = () => {
    if (busy) return;
    setApplyResult(null);
    setPlan(null);
    setReport(null);
    setPlanOrigin(null);
    setRunMeta(null);
    setOverrides({});
    setScope('all');
    setError('');
    setNotice('');
    void refreshDocs(false);
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target instanceof Element ? event.target : null;
      const inEditable = Boolean(
        target?.closest('input, textarea, select, [contenteditable="true"]'),
      );
      const inControl = Boolean(
        target?.closest('button, a, [role="button"], [role="tab"]'),
      );
      if (event.key === 'Escape') {
        if (batchOpen) return;
        if (extraction) {
          if (!busy) {
            event.preventDefault();
            closeModal();
          }
          return;
        }
        if (busy) return;
        if (view === 'plan') {
          event.preventDefault();
          void handleCancelPlan();
        } else if (view === 'report') {
          event.preventDefault();
          handleCloseReport();
        } else if (view === 'done') {
          event.preventDefault();
          handleContinue();
        }
        return;
      }
      if (
        event.key === 'Enter' &&
        view === 'plan' &&
        !extraction &&
        !batchOpen &&
        !busy &&
        !inEditable &&
        !inControl &&
        !nothingToDo
      ) {
        event.preventDefault();
        void handleApply();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  });

  let busyLabel = '';
  if (busyAction === 'plan') {
    busyLabel = view === 'report' ? '正在生成修复预览…' : '正在生成将改清单…';
  } else if (busyAction === 'check') {
    busyLabel = '正在只读检查文档…';
  } else if (busyAction === 'apply') {
    busyLabel = '正在备份并应用修改…';
  } else if (busyAction === 'override') {
    busyLabel = '正在按新角色刷新清单…';
  } else if (busyAction === 'export') {
    busyLabel = '正在导出报告…';
  } else if (busyAction === 'template') {
    busyLabel = '正在处理模板…';
  }

  const headerDocName = currentDoc?.name || report?.doc_name || '当前文档';
  const contextMeta =
    view === 'plan'
      ? `${planPresetName || currentPreset?.name || '格式预设'} · ${scopeLabel(plan?.scope ?? scope)}`
      : view === 'report'
        ? `${currentPreset?.name || '格式预设'} · ${scopeLabel(report?.scope ?? scope)}`
        : view === 'done'
          ? `${runMeta?.presetName || '格式预设'} · ${scopeLabel(runMeta?.scope ?? scope)}`
          : '';
  const backTitle =
    view === 'plan'
      ? planOrigin === 'report'
        ? '返回检查报告 (Esc)'
        : '取消并返回任务台 (Esc)'
      : view === 'report'
        ? '返回任务台 (Esc)'
        : '完成并返回任务台 (Esc)';

  const handleContextBack = () => {
    if (busy) return;
    if (view === 'plan') void handleCancelPlan();
    else if (view === 'report') handleCloseReport();
    else if (view === 'done') handleContinue();
  };

  const homeHeader = (
    <div className="px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-blue-600 text-white shadow-sm">
            <IconWand className="h-3.5 w-3.5" />
          </span>
          <span className="truncate text-[12.5px] font-semibold tracking-tight text-slate-900">
            Word 排版助手
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <HeaderIconButton
            label={onTop ? '取消窗口置顶' : '窗口置顶'}
            testId="toggle-on-top"
            active={onTop}
            onClick={() => void toggleOnTop()}
          >
            <IconPin className="h-3.5 w-3.5" />
          </HeaderIconButton>
          <HeaderIconButton
            label={wideMode ? '收起为窄面板 (380px)' : '展开为双栏工作台 (720px)'}
            testId="toggle-expand"
            active={wideMode}
            onClick={() => void toggleExpanded()}
          >
            {wideMode ? <IconCollapse className="h-3.5 w-3.5" /> : <IconExpand className="h-3.5 w-3.5" />}
          </HeaderIconButton>
        </div>
      </div>

      <div className="mt-1.5 flex items-center gap-1.5">
        <select
          data-testid="doc-select"
          aria-label="目标文档"
          value={docKey}
          disabled={busy}
          onChange={(event) => handleSelectDoc(event.target.value)}
          className="h-8 min-w-0 flex-1 rounded-md border border-slate-200 bg-slate-50/70 px-2 text-[11.5px] text-slate-700 outline-none transition focus:border-blue-500 focus:bg-white focus:ring-2 focus:ring-blue-500/15 disabled:opacity-60"
        >
          {docs.length === 0 && <option value="">未发现已打开的文档</option>}
          {docs.map((doc) => (
            <option key={doc.key} value={doc.key}>
              {doc.name}
              {doc.kind === 'wps' ? ' · WPS' : ' · Word'}
              {!doc.path ? ' · 未保存' : !doc.saved ? ' · 有改动' : ''}
            </option>
          ))}
        </select>
        {currentDoc && <DocBadges doc={currentDoc} />}
        <button
          type="button"
          data-testid="refresh-docs"
          aria-label="刷新文档列表"
          title="刷新文档列表"
          disabled={busy || refreshing}
          onClick={() => void refreshDocs(true)}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-500 transition hover:bg-slate-50 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {refreshing ? <Spinner className="h-3.5 w-3.5" /> : <IconRefresh className="h-3.5 w-3.5" />}
        </button>
      </div>

      <div className="mt-1.5 flex items-center gap-1.5">
        <select
          data-testid="preset-select"
          aria-label="格式预设"
          value={presetId}
          disabled={busy}
          onChange={(event) => handleSelectPreset(event.target.value)}
          className="h-8 min-w-0 flex-1 rounded-md border border-slate-200 bg-slate-50/70 px-2 text-[11.5px] text-slate-700 outline-none transition focus:border-blue-500 focus:bg-white focus:ring-2 focus:ring-blue-500/15 disabled:opacity-60"
        >
          {presets.length === 0 && <option value="">未发现可用预设</option>}
          {presets.map((preset) => (
            <option key={preset.id} value={preset.id}>
              {preset.name}
              {preset.builtin ? '' : '（自定义）'}
            </option>
          ))}
        </select>
        {currentPreset && (
          <span
            className={`inline-flex h-6 shrink-0 items-center rounded-md px-1.5 text-[9.5px] font-medium ${
              currentPreset.builtin ? 'bg-slate-100 text-slate-600' : 'bg-blue-50 text-blue-700'
            }`}
          >
            {currentPreset.builtin ? '内置' : '自定义'}
          </span>
        )}
        <button
          type="button"
          data-testid="import-template"
          disabled={busy}
          onClick={() => void handleImportTemplate()}
          title="从 .docx 模板提取并保存自定义预设"
          className="inline-flex h-8 shrink-0 items-center gap-1 rounded-md border border-slate-200 bg-white px-2 text-[10.5px] font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busyAction === 'template' && !extraction ? (
            <Spinner className="h-3 w-3" />
          ) : (
            <IconImport className="h-3.5 w-3.5" />
          )}
          导入模板
        </button>
      </div>
    </div>
  );

  const contextHeader = (
    <div className="flex items-center gap-1.5 px-2.5 py-2">
      <button
        type="button"
        data-testid="context-back"
        aria-label={backTitle}
        title={backTitle}
        disabled={busy}
        onClick={handleContextBack}
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
      >
        <IconArrowLeft className="h-4 w-4" />
      </button>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[12px] font-semibold text-slate-800" title={headerDocName}>
          {headerDocName}
        </div>
        <div className="mt-0.5 truncate text-[10px] text-slate-500" title={contextMeta}>
          {contextMeta}
        </div>
      </div>
      <HeaderIconButton
        label={onTop ? '取消窗口置顶' : '窗口置顶'}
        testId="toggle-on-top"
        active={onTop}
        onClick={() => void toggleOnTop()}
      >
        <IconPin className="h-3.5 w-3.5" />
      </HeaderIconButton>
      <HeaderIconButton
        label={wideMode ? '收起为窄面板 (380px)' : '展开为双栏工作台 (720px)'}
        testId="toggle-expand"
        active={wideMode}
        onClick={() => void toggleExpanded()}
      >
        {wideMode ? <IconCollapse className="h-3.5 w-3.5" /> : <IconExpand className="h-3.5 w-3.5" />}
      </HeaderIconButton>
    </div>
  );

  const homeFooter = (
    <div className="flex items-center justify-center gap-2" data-testid="footer-actions">
      <button
        type="button"
        data-testid="check-btn"
        disabled={busy || !docKey || !presetId}
        onClick={() => void handleCheck()}
        title={
          !docKey
            ? '请先打开文档并刷新'
            : !presetId
              ? '请先选择格式预设'
              : '只读检查当前作用范围，不修改文档'
        }
        className="inline-flex h-9 min-w-0 flex-1 max-w-[210px] items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-[12px] font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-400"
      >
        {busyAction === 'check' ? (
          <Spinner className="h-3.5 w-3.5" />
        ) : (
          <IconSearch className="h-3.5 w-3.5" />
        )}
        {busyAction === 'check' ? '检查中…' : '先检查一下'}
      </button>
      <button
        type="button"
        data-testid="normalize-btn"
        disabled={busy || !docKey || !presetId}
        onClick={() => void startPlan(scope, {}, 'home')}
        title={
          !docKey
            ? '请先打开文档并刷新'
            : !presetId
              ? '请先选择格式预设'
              : `按「${scopeLabel(scope)}」范围生成将改清单`
        }
        className="inline-flex h-9 min-w-0 flex-1 max-w-[210px] items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 text-[12px] font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
      >
        {busyAction === 'plan' ? (
          <Spinner className="h-3.5 w-3.5" />
        ) : (
          <IconWand className="h-3.5 w-3.5" />
        )}
        {busyAction === 'plan' ? '生成清单中…' : '一键规范化'}
      </button>
    </div>
  );

  const reportFooter = (
    <div className="flex items-center gap-2" data-testid="footer-actions">
      <button
        type="button"
        data-testid="report-back"
        disabled={busy}
        onClick={handleCloseReport}
        className="h-9 shrink-0 rounded-lg border border-slate-300 bg-white px-3 text-[11.5px] font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
      >
        返回
      </button>
      <button
        type="button"
        data-testid="report-export"
        disabled={busy}
        onClick={() => void handleExportReport()}
        className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-[11.5px] font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {busyAction === 'export' && <Spinner className="h-3.5 w-3.5" />}
        {busyAction === 'export' ? '导出中…' : '导出 JSON'}
      </button>
      <button
        type="button"
        data-testid="report-fix"
        disabled={busy || !reportSummary || reportSummary.primaryAction === 'none'}
        onClick={() => {
          if (report) void startPlan((report.scope as ScopeKey) || scope, overrides, 'report');
        }}
        title={
          reportSummary?.primaryAction === 'none'
            ? '当前范围没有需要修复的内容'
            : '进入将改清单预览并确认'
        }
        className="ml-auto inline-flex h-9 min-w-0 flex-1 max-w-[240px] items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 text-[11.5px] font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
      >
        {busyAction === 'plan' && <Spinner className="h-3.5 w-3.5" />}
        {busyAction === 'plan' ? '生成预览中…' : reportSummary?.primaryLabel ?? '无需修复'}
      </button>
    </div>
  );

  const planFooter = (
    <div className="flex items-center gap-2" data-testid="footer-actions">
      <button
        type="button"
        data-testid="plan-back"
        disabled={busy}
        onClick={() => void handleCancelPlan()}
        title={planOrigin === 'report' ? '返回检查报告 (Esc)' : '取消并返回任务台 (Esc)'}
        className="h-9 shrink-0 rounded-lg border border-slate-300 bg-white px-3 text-[11.5px] font-medium text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
      >
        {planOrigin === 'report' ? '返回报告' : '取消'}
      </button>
      <button
        type="button"
        data-testid="confirm-apply"
        disabled={busy || nothingToDo}
        onClick={() => void handleApply()}
        title={
          nothingToDo
            ? '当前范围内没有需要修改的内容'
            : '备份后应用修改（快捷键 Enter）'
        }
        className="ml-auto inline-flex h-9 min-w-0 flex-1 max-w-[310px] items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 text-[11.5px] font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
      >
        {busyAction === 'apply' && <Spinner className="h-3.5 w-3.5" />}
        {busyAction === 'apply'
          ? '正在备份并应用…'
          : nothingToDo
            ? '无需修改'
            : `确认应用（${confirmCount} 项）`}
        {!busy && !nothingToDo && (
          <kbd className="ml-0.5 rounded border border-white/25 bg-white/15 px-1 font-mono text-[9.5px] font-normal">
            ↵
          </kbd>
        )}
      </button>
    </div>
  );

  const doneFooter = (
    <div className="flex items-center justify-center" data-testid="footer-actions">
      <button
        type="button"
        data-testid="done-continue"
        disabled={busy}
        onClick={handleContinue}
        className="inline-flex h-9 w-full max-w-[340px] items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-3 text-[12px] font-semibold text-white shadow-sm transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
      >
        <IconCheck className="h-4 w-4" />
        完成，继续处理其他文档
      </button>
    </div>
  );

  const footerActions =
    view === 'plan'
      ? planFooter
      : view === 'report'
        ? reportFooter
        : view === 'done'
          ? doneFooter
          : homeFooter;
  const showFooterNotice = Boolean(notice) && !error && view !== 'home';

  return (
    <div
      className="flex h-screen w-screen flex-col overflow-hidden bg-slate-50 text-xs text-slate-800"
      data-view={view}
      data-expanded={wideMode ? 'true' : 'false'}
    >
      <header className="flex-none border-b border-slate-200 bg-white">
        {view === 'home' ? homeHeader : contextHeader}
      </header>

      <div className="relative flex min-h-0 flex-1 flex-col">
        {busy && (
          <div className="pointer-events-none absolute inset-x-0 top-0 z-30 h-0.5 overflow-hidden bg-blue-100">
            <div className="h-full w-1/3 animate-progress bg-blue-600" />
          </div>
        )}

        {view === 'home' && (
          <main
            data-testid="content-scroll"
            className="min-h-0 flex-1 overflow-y-auto px-3 py-3"
          >
            <div className={wideMode ? 'mx-auto w-full max-w-[620px]' : ''}>
              <HomeView
                ready={ready}
                docsCount={docs.length}
                preset={currentPreset}
                scope={scope}
                onScopeChange={handleScopeChange}
                busy={busy}
                refreshing={refreshing}
                onRefresh={() => void refreshDocs(true)}
                notice={notice}
                onDismissNotice={() => setNotice('')}
                onOpenBatch={() => setBatchOpen(true)}
              />
            </div>
          </main>
        )}

        {view === 'report' && report && (
          <main
            data-testid="content-scroll"
            className="min-h-0 flex-1 overflow-y-auto px-3 py-3"
          >
            <div className={wideMode ? 'mx-auto w-full max-w-[620px]' : ''}>
              <ReportView
                report={report}
                roles={roles}
                overrides={overrides}
                busy={busy}
                onChangeRole={(paraIndex, role) => void handleReportRoleChange(paraIndex, role)}
                onResetOverrides={() => void handleResetReportOverrides()}
              />
            </div>
          </main>
        )}

        {view === 'plan' && plan && (
          <main className="min-h-0 flex-1 overflow-hidden">
            <PlanWorkbench
              key={planSessionId}
              plan={plan}
              roles={roles}
              overrides={overrides}
              busy={busy}
              wideMode={wideMode}
              onChangeRoles={handleChangeRoles}
              onResetOverrides={handleResetOverrides}
            />
          </main>
        )}

        {view === 'done' && applyResult && (
          <main
            data-testid="content-scroll"
            className="min-h-0 flex-1 overflow-y-auto px-3 py-3"
          >
            <div className={wideMode ? 'mx-auto w-full max-w-[620px]' : ''}>
              <DoneView result={applyResult} docName={headerDocName} runMeta={runMeta} />
            </div>
          </main>
        )}
      </div>

      <footer className="flex-none border-t border-slate-200 bg-white px-3 pb-2.5 pt-2 shadow-[0_-4px_12px_rgba(15,23,42,0.03)]">
        <div className="mx-auto w-full max-w-[680px]">
          {busy && busyLabel && (
            <div
              aria-live="polite"
              className="mb-1.5 flex items-center gap-1.5 text-[10.5px] text-blue-700"
            >
              <Spinner className="h-3 w-3" />
              <span>{busyLabel}</span>
            </div>
          )}
          {error && <FeedbackStrip tone="error" text={error} onDismiss={() => setError('')} />}
          {showFooterNotice && (
            <FeedbackStrip tone="notice" text={notice} onDismiss={() => setNotice('')} />
          )}
          {footerActions}
          <div className="mt-1.5 flex items-center justify-between gap-2 text-[9.5px] leading-4 text-slate-400">
            <UpdateBar version={version || '0.1.0'} />
            <span className="shrink-0">修改不自动保存 · 自动快照备份</span>
          </div>
        </div>
      </footer>

      {extraction && (
        <TemplateModal
          extraction={extraction}
          mapping={mapping}
          templateName={templateName}
          roles={roles}
          sourceName={baseName(extraction.source_file)}
          busy={busy}
          error={error}
          onNameChange={setTemplateName}
          onMappingChange={setMapping}
          onSave={() => void handleSaveTemplate()}
          onClose={closeModal}
        />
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

function HeaderIconButton({
  label,
  testId,
  active = false,
  disabled = false,
  onClick,
  children,
}: {
  label: string;
  testId?: string;
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md border transition disabled:cursor-not-allowed disabled:opacity-40 ${
        active
          ? 'border-blue-200 bg-blue-50 text-blue-700'
          : 'border-transparent text-slate-500 hover:border-slate-200 hover:bg-slate-50 hover:text-slate-700'
      }`}
    >
      {children}
    </button>
  );
}

function DocBadges({ doc }: { doc: OpenDoc }) {
  const kindLabel = doc.kind === 'wps' ? 'WPS' : 'Word';
  const kindClass =
    doc.kind === 'wps'
      ? 'border-orange-200 bg-orange-50 text-orange-700'
      : 'border-blue-200 bg-blue-50 text-blue-700';
  const statusLabel = !doc.path ? '未保存' : !doc.saved ? '有改动' : '已保存';
  const statusClass = !doc.path || !doc.saved
    ? 'border-amber-200 bg-amber-50 text-amber-700'
    : 'border-emerald-200 bg-emerald-50 text-emerald-700';
  return (
    <div className="flex shrink-0 items-center gap-1">
      <span
        className={`inline-flex h-6 items-center rounded-md border px-1.5 text-[9.5px] font-semibold ${kindClass}`}
      >
        {kindLabel}
      </span>
      <span
        data-testid="doc-status"
        className={`inline-flex h-6 items-center rounded-md border px-1.5 text-[9.5px] font-medium ${statusClass}`}
      >
        {statusLabel}
      </span>
    </div>
  );
}

function FeedbackStrip({
  tone,
  text,
  onDismiss,
}: {
  tone: 'error' | 'notice';
  text: string;
  onDismiss: () => void;
}) {
  const toneClass =
    tone === 'error'
      ? 'border-red-200 bg-red-50 text-red-700'
      : 'border-emerald-200 bg-emerald-50 text-emerald-700';
  const closeClass =
    tone === 'error'
      ? 'text-red-400 hover:bg-red-100 hover:text-red-600'
      : 'text-emerald-500 hover:bg-emerald-100 hover:text-emerald-700';
  return (
    <div
      data-testid={tone === 'error' ? 'feedback-error' : 'feedback-notice'}
      className={`mb-1.5 flex max-h-[72px] items-start gap-2 overflow-y-auto rounded-md border px-2 py-1.5 text-[11px] leading-relaxed ${toneClass}`}
    >
      <span className="selectable min-w-0 flex-1 whitespace-pre-wrap break-words">{text}</span>
      <button
        type="button"
        aria-label="关闭提示"
        onClick={onDismiss}
        className={`sticky top-0 shrink-0 rounded p-0.5 transition ${closeClass}`}
      >
        <IconX className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
