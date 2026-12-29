import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { callApi } from './api';
import logoUrl from './assets/logo.png';
import BatchPanel from './BatchPanel';
import type {
  ApplyResult,
  BusyAction,
  CheckReport,
  Extraction,
  OpenDoc,
  PlanResult,
  PresetData,
  PresetItem,
  PresetSourceMeta,
  RoleOption,
  ScopeKey,
  UpdateState,
} from './types';
import {
  configureVocab,
  planConfirmCount,
  planNothingToDo,
  scopeLabel,
  summarizeReport,
} from './planGroups';
import {
  IconArrowLeft,
  IconCheck,
  IconRefresh,
  IconSearch,
  IconSettings,
  IconWand,
  IconX,
  Spinner,
} from './icons';
import DoneView from './components/DoneView';
import BackupWorkbench from './components/BackupWorkbench';
import HomeView from './components/HomeView';
import PlanWorkbench from './components/PlanWorkbench';
import PresetWorkbench from './components/PresetWorkbench';
import ReportView from './components/ReportView';
import SettingsPanel from './components/SettingsPanel';
import TemplateModal from './components/TemplateModal';
import UpdatePromptModal from './components/UpdatePromptModal';

type ViewKey = 'home' | 'report' | 'plan' | 'done';
type PlanOrigin = 'home' | 'report' | null;
type WorkspaceModal = 'template' | 'presets' | 'backups' | null;

interface RunMeta {
  presetName: string;
  scope: string;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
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
  const [sidebarOpen, setSidebarOpen] = useState(false);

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
  const [workspaceModal, setWorkspaceModal] = useState<WorkspaceModal>(null);
  const [workspaceCloseTick, setWorkspaceCloseTick] = useState(0);
  const [presetManagerInitialId, setPresetManagerInitialId] = useState<string | undefined>(undefined);
  const [backupRefreshTick, setBackupRefreshTick] = useState(0);
  const [overviewRefreshTick, setOverviewRefreshTick] = useState(0);

  const [busyAction, setBusyAction] = useState<BusyAction>('');
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [batchOpen, setBatchOpen] = useState(false);
  const [updateState, setUpdateState] = useState<UpdateState | null>(null);
  const [updatePromptBusy, setUpdatePromptBusy] = useState(false);
  const [updatePromptError, setUpdatePromptError] = useState('');

  const busy = busyAction !== '';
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
  const sidebarBusyRef = useRef(false);
  const workspaceModalRef = useRef<WorkspaceModal>(null);
  const updateMutationRef = useRef(0);
  const updatePromptVersionRef = useRef('');
  docKeyRef.current = docKey;
  viewRef.current = view;

  const refreshDocs = useCallback(async (manual: boolean) => {
    if (pollInFlight.current) return;
    pollInFlight.current = true;
    if (manual) setRefreshing(true);
    try {
      const res = await callApi('list_documents');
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
    let cancelled = false;
    let timer: number | undefined;

    const init = async () => {
      if (cancelled) return;
      if (!window.pywebview?.api) {
        timer = window.setTimeout(init, 120);
        return;
      }
      try {
        const data = await callApi('get_bootstrap');
        if (cancelled) return;
        configureVocab({
          scope_labels: data.scope_labels,
          field_labels: data.field_labels,
          align_labels: data.align_labels,
        });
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

  const applyUpdateState = useCallback((next: UpdateState) => {
    updateMutationRef.current += 1;
    setUpdateState(next);
  }, []);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    const poll = async () => {
      const mutationAtStart = updateMutationRef.current;
      let next: UpdateState | null = null;
      try {
        const response = await callApi('get_update_state');
        next = response.state ?? null;
      } catch {
        next = null;
      }
      if (cancelled) return;
      if (
        next &&
        mutationAtStart === updateMutationRef.current &&
        next.status === 'ready' &&
        !next.dismissed &&
        !next.pending_on_exit &&
        next.can_install &&
        next.version &&
        next.version !== updatePromptVersionRef.current
      ) {
        updatePromptVersionRef.current = next.version;
        setUpdatePromptError('');
      }
      if (next && mutationAtStart === updateMutationRef.current) {
        setUpdateState(next);
      }
      const delay =
        next && (next.status === 'checking' || next.status === 'downloading') ? 500 : 3000;
      timer = window.setTimeout(() => void poll(), delay);
    };

    void poll();
    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, []);

  const handleUpdatePromptAction = async (action: 'install' | 'exit' | 'dismiss') => {
    if (updatePromptBusy) return;
    setUpdatePromptBusy(true);
    setUpdatePromptError('');
    try {
      const method =
        action === 'install'
          ? 'install_update_now'
          : action === 'exit'
            ? 'install_update_on_exit'
            : 'dismiss_update';
      const response = await callApi(method);
      if (response.state) applyUpdateState(response.state);
      if (action === 'install') {
        setNotice('正在重启并安装更新…');
      } else if (action === 'exit') {
        setNotice(('message' in response ? response.message : '') || '已登记退出时安装，关闭窗口后自动更新');
      }
    } catch (err) {
      setUpdatePromptError(errorMessage(err));
    } finally {
      setUpdatePromptBusy(false);
    }
  };

  const resetResultViews = () => {
    setPlan(null);
    setPlanPresetName('');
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

  const applyPresetChange = (id: string, noticeText?: string) => {
    if (busy) return;
    const hadResult = Boolean(plan || report || applyResult);
    setPresetId(id);
    setScope('all');
    resetResultViews();
    if (noticeText) setNotice(noticeText);
    else if (hadResult) setNotice('预设已切换，请重新生成清单后再应用');
    void callApi('save_last_preset', id).catch(() => undefined);
  };

  const handleSelectPreset = (id: string) => {
    applyPresetChange(id);
  };

  const handleSettingsSelectPreset = (id: string, noticeText?: string) => {
    applyPresetChange(id, noticeText);
  };

  const handleCurrentPresetEdited = (id: string) => {
    if (id !== presetId) return;
    resetResultViews();
    setNotice('当前预设已修改，请重新生成清单');
  };

  const handleBackupsChanged = () => {
    setOverviewRefreshTick((current) => current + 1);
  };

  const openWorkspaceModal = (kind: Exclude<WorkspaceModal, null>, initialPresetId?: string) => {
    if (busy) return;
    if (kind === 'presets') setPresetManagerInitialId(initialPresetId);
    setWorkspaceCloseTick(0);
    if (workspaceModalRef.current === null) {
      workspaceModalRef.current = kind;
      setWorkspaceModal(kind);
      void callApi('set_workspace_expanded', true).catch((err) => {
        setError(errorMessage(err));
      });
    } else {
      workspaceModalRef.current = kind;
      setWorkspaceModal(kind);
    }
  };

  const closeWorkspaceModal = () => {
    workspaceModalRef.current = null;
    setWorkspaceModal(null);
    setExtraction(null);
    void callApi('set_workspace_expanded', false).catch((err) => {
      setError(errorMessage(err));
    });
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
      const res = await callApi(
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
      const res = await callApi(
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
      const res = await callApi(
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
      const res = await callApi(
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
      const res = await callApi(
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
      const res = await callApi(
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
      const res = await callApi(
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
      const res = await callApi(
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
      const picked = await callApi('pick_template');
      if (!picked.path) return;
      const res = await callApi('extract_template', picked.path, 'office_common');
      workspaceModalRef.current = 'template';
      setWorkspaceCloseTick(0);
      setWorkspaceModal('template');
      setExtraction(res.extraction);
      void callApi('set_workspace_expanded', true).catch((err) => {
        setError(errorMessage(err));
      });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyAction('');
    }
  };

  const handleExtractTemplate = async (path: string): Promise<Extraction> => {
    setBusyAction('template');
    setError('');
    try {
      const res = await callApi('extract_template', path, 'office_common');
      return res.extraction;
    } catch (err) {
      setError(errorMessage(err));
      throw err;
    } finally {
      setBusyAction('');
    }
  };

  const handleSaveImportedPreset = async (
    draft: PresetData,
    sourceMeta: PresetSourceMeta | null,
  ): Promise<void> => {
    if (busy) return;
    setBusyAction('template');
    setError('');
    try {
      const res = await callApi('save_imported_preset', draft, sourceMeta);
      setPresets(res.presets || []);
      closeWorkspaceModal();
      setPresetId(res.saved.id);
      setScope('all');
      resetResultViews();
      setNotice(`已保存自定义预设「${res.saved.name}」并选中，可直接用于规范化`);
      void callApi('save_last_preset', res.saved.id).catch(() => undefined);
    } catch (err) {
      setError(errorMessage(err));
      throw err;
    } finally {
      setBusyAction('');
    }
  };

  const handleChangeOnTop = async (next: boolean) => {
    const previous = onTop;
    setOnTop(next);
    try {
      await callApi('set_on_top', next);
    } catch (err) {
      setOnTop(previous);
      setError(errorMessage(err));
    }
  };

  const setSidebarOpenSafe = async (next: boolean) => {
    if (sidebarBusyRef.current) return;
    const previous = sidebarOpen;
    sidebarBusyRef.current = true;
    setSidebarOpen(next);
    try {
      await callApi('set_sidebar_open', next);
    } catch (err) {
      setSidebarOpen(previous);
      setError(errorMessage(err));
    } finally {
      sidebarBusyRef.current = false;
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
        const res = await callApi(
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
        if (workspaceModal) {
          event.preventDefault();
          setWorkspaceCloseTick((current) => current + 1);
          return;
        }
        if (batchOpen) return;
        if (sidebarOpen) {
          event.preventDefault();
          void setSidebarOpenSafe(false);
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
        !workspaceModal &&
        !extraction &&
        !batchOpen &&
        !sidebarOpen &&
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
    <div className="px-4 py-2">
      <div className="flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <img
            src={logoUrl}
            alt="Word 排版助手"
            className="h-7 w-7 shrink-0 rounded-lg"
          />
          <span className="truncate text-[13px] font-semibold tracking-tight text-slate-900">
            Word 排版助手
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <HeaderIconButton
            label={sidebarOpen ? '收起设置' : '打开设置'}
            testId="settings-toggle"
            active={sidebarOpen}
            onClick={() => void setSidebarOpenSafe(!sidebarOpen)}
          >
            <IconSettings className="h-3.5 w-3.5" />
          </HeaderIconButton>
        </div>
      </div>

      <div className="mt-2 flex items-center gap-1.5">
        <select
          data-testid="doc-select"
          aria-label="目标文档"
          value={docKey}
          disabled={busy}
          onChange={(event) => handleSelectDoc(event.target.value)}
          className="control-field h-8 min-w-0 flex-1 px-2.5 text-[11.5px] text-slate-700 outline-none disabled:bg-slate-50 disabled:opacity-60"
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
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-500 transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {refreshing ? <Spinner className="h-3.5 w-3.5" /> : <IconRefresh className="h-3.5 w-3.5" />}
        </button>
      </div>

      <div className="mt-2">
        <label
          htmlFor="preset-select"
          className="mb-1 block px-0.5 text-[10.5px] font-medium text-slate-500"
        >
          下拉选择预设
        </label>
        <div className="flex items-center gap-1.5">
          <select
            id="preset-select"
            data-testid="preset-select"
            aria-label="格式预设"
            value={presetId}
            disabled={busy}
            onChange={(event) => handleSelectPreset(event.target.value)}
            className="control-field h-8 min-w-0 flex-1 px-2.5 text-[11.5px] text-slate-700 outline-none disabled:bg-slate-50 disabled:opacity-60"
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
              className={`inline-flex h-6 shrink-0 items-center rounded-md px-2 text-[10.5px] font-medium ${
                currentPreset.builtin ? 'bg-slate-100 text-slate-600' : 'bg-blue-50 text-blue-700'
              }`}
            >
              {currentPreset.builtin ? '内置' : '自定义'}
            </span>
          )}
        </div>
      </div>
    </div>
  );

  const contextHeader = (
    <div className="flex items-center gap-1.5 px-4 py-2">
      <button
        type="button"
        data-testid="context-back"
        aria-label={backTitle}
        title={backTitle}
        disabled={busy}
        onClick={handleContextBack}
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
      >
        <IconArrowLeft className="h-4 w-4" />
      </button>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[12.5px] font-semibold text-slate-900" title={headerDocName}>
          {headerDocName}
        </div>
        <div className="mt-0.5 truncate text-[10.5px] text-slate-500" title={contextMeta}>
          {contextMeta}
        </div>
      </div>
      <HeaderIconButton
        label={sidebarOpen ? '收起设置' : '打开设置'}
        testId="settings-toggle"
        active={sidebarOpen}
        onClick={() => void setSidebarOpenSafe(!sidebarOpen)}
      >
        <IconSettings className="h-3.5 w-3.5" />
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
        className="inline-flex h-10 min-w-0 flex-1 max-w-[210px] items-center justify-center gap-1.5 rounded-[10px] border border-slate-200 bg-white px-3 text-[12px] font-semibold text-slate-700 shadow-[0_1px_2px_rgba(24,24,27,0.04)] transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-400"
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
        className="inline-flex h-10 min-w-0 flex-1 max-w-[210px] items-center justify-center gap-1.5 rounded-[10px] bg-blue-600 px-3 text-[12px] font-semibold text-white shadow-[0_1px_2px_rgba(37,99,235,0.18)] transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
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
        className="h-10 shrink-0 rounded-[10px] border border-slate-200 bg-white px-3 text-[12px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
      >
        返回
      </button>
      <button
        type="button"
        data-testid="report-export"
        disabled={busy}
        onClick={() => void handleExportReport()}
        className="inline-flex h-10 shrink-0 items-center justify-center gap-1.5 rounded-[10px] border border-slate-200 bg-white px-3 text-[11.5px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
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
        className="ml-auto inline-flex h-10 min-w-0 flex-1 max-w-[240px] items-center justify-center gap-1.5 rounded-[10px] bg-blue-600 px-3 text-[11.5px] font-semibold text-white shadow-[0_1px_2px_rgba(37,99,235,0.18)] transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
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
        className="h-10 shrink-0 rounded-[10px] border border-slate-200 bg-white px-3 text-[12px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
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
        className="ml-auto inline-flex h-10 min-w-0 flex-1 max-w-[310px] items-center justify-center gap-1.5 rounded-[10px] bg-blue-600 px-3 text-[12px] font-semibold text-white shadow-[0_1px_2px_rgba(37,99,235,0.18)] transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
      >
        {busyAction === 'apply' && <Spinner className="h-3.5 w-3.5" />}
        {busyAction === 'apply'
          ? '正在备份并应用…'
          : nothingToDo
            ? '无需修改'
            : `确认应用（${confirmCount} 项）`}
        {!busy && !nothingToDo && (
          <kbd className="ml-0.5 rounded border border-white/25 bg-white/15 px-1 font-mono text-[10.5px] font-normal">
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
        className="inline-flex h-10 w-full max-w-[340px] items-center justify-center gap-1.5 rounded-[10px] bg-blue-600 px-3 text-[12.5px] font-semibold text-white shadow-[0_1px_2px_rgba(37,99,235,0.18)] transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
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
      className="flex h-screen w-screen flex-row overflow-hidden bg-[#f6f6f7] text-xs text-slate-900"
      data-view={view}
      data-sidebar-open={sidebarOpen ? 'true' : 'false'}
    >
      {sidebarOpen && (
        <SettingsPanel
          onClose={() => void setSidebarOpenSafe(false)}
          updateState={updateState}
          onUpdateStateChange={applyUpdateState}
          presets={presets}
          presetId={presetId}
          onSelectPreset={handleSettingsSelectPreset}
          onPresetsChange={setPresets}
          onTop={onTop}
          onChangeOnTop={handleChangeOnTop}
          onImportTemplate={() => void handleImportTemplate()}
          onOpenPresetManager={(initialId) => openWorkspaceModal('presets', initialId)}
          onOpenBackupManager={() => openWorkspaceModal('backups')}
          onRefreshBackups={() => setBackupRefreshTick((current) => current + 1)}
          overviewRefreshTick={overviewRefreshTick}
          importBusy={busyAction === 'template'}
          busy={busy}
          bootstrapVersion={version}
        />
      )}

      <div className="flex min-w-0 flex-1 flex-col h-full">
        <header className="flex-none border-b border-slate-200/80 bg-white">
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
              className="min-h-0 flex-1 overflow-y-auto px-4 py-3"
            >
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
            </main>
          )}

          {view === 'report' && report && (
            <main
              data-testid="content-scroll"
              className="min-h-0 flex-1 overflow-y-auto px-4 py-3"
            >
              <ReportView
                report={report}
                roles={roles}
                overrides={overrides}
                busy={busy}
                onChangeRole={(paraIndex, role) => void handleReportRoleChange(paraIndex, role)}
                onResetOverrides={() => void handleResetReportOverrides()}
              />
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
                onChangeRoles={handleChangeRoles}
                onResetOverrides={handleResetOverrides}
              />
            </main>
          )}

          {view === 'done' && applyResult && (
            <main
              data-testid="content-scroll"
              className="min-h-0 flex-1 overflow-y-auto px-4 py-3"
            >
              <DoneView result={applyResult} docName={headerDocName} runMeta={runMeta} />
            </main>
          )}
        </div>

        <footer className="flex-none border-t border-slate-200/80 bg-white px-4 pb-2.5 pt-2 shadow-[0_-1px_2px_rgba(24,24,27,0.03)]">
          <div className="mx-auto w-full max-w-[680px]">
            {busy && busyLabel && (
              <div
                aria-live="polite"
                className="mb-2 flex items-center gap-1.5 text-[11px] text-blue-700"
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
          </div>
        </footer>
      </div>

      {workspaceModal === 'template' && extraction && (
        <TemplateModal
          extraction={extraction}
          presets={presets}
          roles={roles}
          busy={busy}
          error={error}
          closeRequestTick={workspaceCloseTick}
          onLoadTemplate={handleExtractTemplate}
          onSave={handleSaveImportedPreset}
          onClose={closeWorkspaceModal}
        />
      )}

      {workspaceModal === 'presets' && (
        <PresetWorkbench
          presets={presets}
          currentPresetId={presetId}
          roles={roles}
          busy={busy}
          initialPresetId={presetManagerInitialId}
          closeRequestTick={workspaceCloseTick}
          onClose={closeWorkspaceModal}
          onPresetsChange={setPresets}
          onUsePreset={(id, noticeText) => applyPresetChange(id, noticeText)}
          onCurrentPresetEdited={handleCurrentPresetEdited}
        />
      )}

      {workspaceModal === 'backups' && (
        <BackupWorkbench
          closeRequestTick={workspaceCloseTick}
          refreshTick={backupRefreshTick}
          onClose={closeWorkspaceModal}
          onBackupsChanged={handleBackupsChanged}
        />
      )}

      <BatchPanel
        open={batchOpen}
        onClose={() => setBatchOpen(false)}
        presets={presets}
        initialPresetId={presetId}
      />

      {updateState &&
        updateState.status === 'ready' &&
        !updateState.dismissed &&
        !updateState.pending_on_exit &&
        updateState.can_install &&
        updateState.version === updatePromptVersionRef.current && (
          <UpdatePromptModal
            state={updateState}
            busy={updatePromptBusy}
            error={updatePromptError}
            onAction={(action) => void handleUpdatePromptAction(action)}
            onOpenSettings={() => {
              setUpdatePromptError('');
              updatePromptVersionRef.current = '';
              void setSidebarOpenSafe(true);
            }}
          />
        )}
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
      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border transition disabled:cursor-not-allowed disabled:opacity-40 ${
        active
          ? 'border-blue-100 bg-blue-50 text-blue-700'
          : 'border-transparent text-slate-500 hover:bg-slate-100 hover:text-slate-700'
      }`}
    >
      {children}
    </button>
  );
}

function DocBadges({ doc }: { doc: OpenDoc }) {
  const kindLabel = doc.kind === 'wps' ? 'WPS' : 'Word';
  const statusLabel = !doc.path ? '未保存' : !doc.saved ? '有改动' : '已保存';
  const needsAttention = !doc.path || !doc.saved;
  const statusClass = needsAttention ? 'text-amber-700' : 'text-emerald-700';
  const dotClass = needsAttention ? 'bg-amber-500' : 'bg-emerald-500';
  return (
    <div className="flex shrink-0 items-center gap-1.5">
      <span
        title={doc.kind === 'wps' ? '当前文档来自 WPS' : '当前文档来自 Word'}
        className="inline-flex h-6 items-center rounded-md bg-slate-100 px-1.5 text-[10.5px] font-medium text-slate-500"
      >
        {kindLabel}
      </span>
      <span
        data-testid="doc-status"
        className={`inline-flex h-6 items-center gap-1 text-[10.5px] font-medium ${statusClass}`}
      >
        <span className={`h-1.5 w-1.5 rounded-full ${dotClass}`} aria-hidden="true" />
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
      ? 'border-red-200/80 bg-red-50/80 text-red-700'
      : 'border-emerald-200/80 bg-emerald-50/70 text-emerald-800';
  const closeClass =
    tone === 'error'
      ? 'text-red-400 hover:bg-red-100 hover:text-red-600'
      : 'text-emerald-500 hover:bg-emerald-100 hover:text-emerald-700';
  return (
    <div
      data-testid={tone === 'error' ? 'feedback-error' : 'feedback-notice'}
      className={`mb-2 flex max-h-24 items-start gap-2 overflow-y-auto rounded-xl border px-3 py-2 text-[11px] leading-relaxed ${toneClass}`}
    >
      <span className="selectable min-w-0 flex-1 whitespace-pre-wrap break-words">{text}</span>
      <button
        type="button"
        aria-label="关闭提示"
        onClick={onDismiss}
        className={`sticky top-0 shrink-0 rounded-md p-0.5 transition ${closeClass}`}
      >
        <IconX className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}
