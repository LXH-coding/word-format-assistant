import { useEffect, useMemo, useRef, useState } from 'react';
import { callApi } from '../api';
import type { Extraction, PresetItem, RoleOption } from '../types';
import {
  ALIGN_OPTIONS,
  asNumber,
  cmToMm,
  formatRoleSummary,
  isRecord,
  mmToCm,
  roleSpecFieldErrors,
} from '../formatSummary';
import { cloneJson } from '../utils';
import {
  assembleTemplateRoles,
  computeEditedKeys,
  mergePageHeaderState,
  mergeRoleSpec,
  rebaseRoleCards,
  type RoleCardDraftState,
} from '../templateDraft';
import { IconFileText, IconX, Spinner } from '../icons';
import RoleSpecEditor from './RoleSpecEditor';
import StylePreview from './StylePreview';

const CORE_ROLES = ['title', 'heading1', 'heading2', 'heading3', 'body'];
const PAGE_MARGIN_FIELDS: { key: string; label: string }[] = [
  { key: 'margin_top_mm', label: '上边距' },
  { key: 'margin_bottom_mm', label: '下边距' },
  { key: 'margin_left_mm', label: '左边距' },
  { key: 'margin_right_mm', label: '右边距' },
  { key: 'header_mm', label: '页眉距边界' },
  { key: 'footer_mm', label: '页脚距边界' },
];

type RoleCardState = RoleCardDraftState;

type ConfirmState =
  | { kind: 'close' }
  | { kind: 'load_template'; path: string }
  | { kind: 'assign_role'; styleId: string; role: string; title: string; message: string }
  | null;

interface TemplateState {
  workExtraction: Extraction;
  basePresetId: string;
  defaultRoles: Record<string, Record<string, unknown>>;
  name: string;
  page: Record<string, unknown>;
  pageEditedKeys: string[];
  headerSpec: Record<string, unknown>;
  headerEditedKeys: string[];
  pageNumberEnabled: boolean;
  pageNumberSpec: Record<string, unknown>;
  pageNumberEditedKeys: string[];
  pageNumberEnabledEdited: boolean;
  roleOrder: string[];
  roleStates: Record<string, RoleCardState>;
  addRoleValue: string;
  dirty: boolean;
  advancedNotice: string;
  baseNotice: string;
  confirm: ConfirmState;
  localError: string;
  localBusy: string;
}

interface TemplateModalProps {
  extraction: Extraction;
  presets: PresetItem[];
  roles: RoleOption[];
  busy: boolean;
  error: string;
  closeRequestTick: number;
  onLoadTemplate: (path: string) => Promise<Extraction>;
  onSave: (draft: Record<string, unknown>, sourceMeta: Record<string, unknown>) => Promise<void>;
  onClose: () => void;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function baseName(path: string): string {
  const parts = path.split(/[\\/]/);
  return parts[parts.length - 1] || path;
}

function pickDefaultBase(presets: PresetItem[], forced?: string): string {
  if (forced && presets.some((item) => item.id === forced)) return forced;
  if (presets.some((item) => item.id === 'office_common')) return 'office_common';
  return presets.find((item) => item.builtin)?.id || presets[0]?.id || '';
}

function buildInitialState(extraction: Extraction, presets: PresetItem[], forcedBase?: string): TemplateState {
  const candidates = extraction.style_candidates || [];
  const specs = extraction.role_specs_by_style || {};
  const defaultRoles = (extraction.default_roles || {}) as Record<string, Record<string, unknown>>;
  const best: Record<string, { usage: number; index: number; styleId: string }> = {};
  candidates.forEach((candidate, index) => {
    const role = candidate.suggested_role;
    if (!role || role === 'skip') return;
    const usage = Number(candidate.usage_count || 0);
    const current = best[role];
    if (!current || usage > current.usage) {
      best[role] = { usage, index, styleId: candidate.style_id };
    }
  });
  const sourceByRole: Record<string, string> = {};
  for (const [role, value] of Object.entries(best)) sourceByRole[role] = value.styleId;

  const roleOrder: string[] = [];
  for (const role of CORE_ROLES) roleOrder.push(role);
  for (const candidate of candidates) {
    const role = candidate.suggested_role;
    if (role && role !== 'skip' && role !== 'reference_continuation' && !roleOrder.includes(role)) {
      roleOrder.push(role);
    }
  }
  const roleStates: Record<string, RoleCardState> = {};
  for (const role of roleOrder) {
    const sourceId = sourceByRole[role] || null;
    roleStates[role] = {
      sourceId,
      spec: mergeRoleSpec(
        defaultRoles[role] || {},
        sourceId ? specs[sourceId] || {} : {},
        {},
        [],
      ),
      applyStyle: false,
      touched: false,
      editedKeys: [],
    };
  }
  const draft = extraction.preset_draft || {};
  const page = isRecord(draft.page) ? cloneJson(draft.page) : {};
  const headerSpec = isRecord(draft.header) ? cloneJson(draft.header) : {};
  const hasPageNumber = isRecord(draft.page_number);
  const pageNumberSpec = hasPageNumber
    ? cloneJson(draft.page_number as Record<string, unknown>)
    : { format: '{PAGE}', position: 'center' };
  const rawName =
    typeof draft.name === 'string' && draft.name.trim()
      ? draft.name
      : `${baseName(extraction.source_file).replace(/\.docx$/i, '')} 提取预设`;
  return {
    workExtraction: extraction,
    basePresetId: pickDefaultBase(presets, forcedBase),
    defaultRoles: cloneJson(defaultRoles),
    name: rawName,
    page,
    pageEditedKeys: [],
    headerSpec,
    headerEditedKeys: [],
    pageNumberEnabled: hasPageNumber,
    pageNumberSpec,
    pageNumberEditedKeys: [],
    pageNumberEnabledEdited: false,
    roleOrder,
    roleStates,
    addRoleValue: '',
    dirty: false,
    advancedNotice: '',
    baseNotice: '',
    confirm: null,
    localError: '',
    localBusy: '',
  };
}

export default function TemplateModal({
  extraction,
  presets,
  roles,
  busy,
  error,
  closeRequestTick,
  onLoadTemplate,
  onSave,
  onClose,
}: TemplateModalProps) {
  const [state, setState] = useState<TemplateState>(() => buildInitialState(extraction, presets));
  const mountedRef = useRef(true);
  const working = busy || Boolean(state.localBusy);

  const roleLabels = useMemo(() => {
    const map: Record<string, string> = {};
    for (const role of roles) map[role.value] = role.label;
    return map;
  }, [roles]);
  const labelOf = (role: string) => roleLabels[role] || role;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    setState(buildInitialState(extraction, presets));
    // 仅在 App 换入新提取结果时重置表单。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [extraction]);

  const requestClose = () => {
    if (working) return;
    if (state.dirty) {
      setState((prev) => ({ ...prev, confirm: { kind: 'close' } }));
    } else {
      onClose();
    }
  };

  useEffect(() => {
    if (closeRequestTick === 0) return;
    if (working) return;
    if (state.confirm) {
      setState((prev) => ({ ...prev, confirm: null }));
      return;
    }
    if (state.dirty) {
      setState((prev) => ({ ...prev, confirm: { kind: 'close' } }));
    } else {
      onClose();
    }
    // 仅在 App 发出 Esc 关闭请求时处理，使用当次渲染最新状态。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [closeRequestTick]);

  const loadNewTemplate = async (path: string) => {
    setState((prev) => ({ ...prev, localBusy: 'extract', confirm: null, localError: '' }));
    try {
      const nextExtraction = await onLoadTemplate(path);
      if (!mountedRef.current) return;
      const forcedBase = pickDefaultBase(presets, 'office_common');
      setState(buildInitialState(nextExtraction, presets, forcedBase));
    } catch (err) {
      if (mountedRef.current) {
        setState((prev) => ({ ...prev, localBusy: '', localError: errorMessage(err) }));
      }
    }
  };

  const handleReselect = async () => {
    if (working) return;
    setState((prev) => ({ ...prev, localBusy: 'pick', localError: '' }));
    try {
      const picked = await callApi('pick_template');
      if (!mountedRef.current) return;
      if (!picked.path) {
        setState((prev) => ({ ...prev, localBusy: '' }));
        return;
      }
      if (state.dirty) {
        setState((prev) => ({
          ...prev,
          localBusy: '',
          confirm: { kind: 'load_template', path: picked.path as string },
        }));
      } else {
        await loadNewTemplate(picked.path);
      }
    } catch (err) {
      if (mountedRef.current) {
        setState((prev) => ({ ...prev, localBusy: '', localError: errorMessage(err) }));
      }
    }
  };

  const handleBaseChange = async (baseId: string) => {
    if (!baseId || working || baseId === state.basePresetId) return;
    setState((prev) => ({ ...prev, localBusy: 'rebase', localError: '', baseNotice: '' }));
    try {
      const res = await callApi('rebase_extraction', state.workExtraction, baseId);
      if (!mountedRef.current) return;
      const nextExtraction = res.extraction;
      const nextDefaults = (nextExtraction.default_roles || {}) as Record<string, Record<string, unknown>>;
      const nextSpecs = nextExtraction.role_specs_by_style || {};
      const nextDraft = (nextExtraction.preset_draft || {}) as Record<string, unknown>;
      const baseName = presets.find((item) => item.id === baseId)?.name || baseId;
      setState((prev) => {
        const roleStates = rebaseRoleCards(prev.roleStates, nextDefaults, nextSpecs);
        const pageHeader = mergePageHeaderState(nextDraft, {
          page: prev.page,
          pageEditedKeys: prev.pageEditedKeys,
          headerSpec: prev.headerSpec,
          headerEditedKeys: prev.headerEditedKeys,
          pageNumberEnabled: prev.pageNumberEnabled,
          pageNumberSpec: prev.pageNumberSpec,
          pageNumberEditedKeys: prev.pageNumberEditedKeys,
          pageNumberEnabledEdited: prev.pageNumberEnabledEdited,
        });
        const hasManualEdits =
          Object.values(prev.roleStates).some(
            (card) => card.editedKeys.length > 0 || card.touched,
          ) ||
          prev.pageEditedKeys.length > 0 ||
          prev.headerEditedKeys.length > 0 ||
          prev.pageNumberEditedKeys.length > 0 ||
          prev.pageNumberEnabledEdited;
        return {
          ...prev,
          workExtraction: nextExtraction,
          defaultRoles: cloneJson(nextDefaults),
          basePresetId: baseId,
          roleStates,
          ...pageHeader,
          dirty: true,
          baseNotice: `未覆盖角色格式与未手动修改的页面/页眉/页码项已改为沿用「${baseName}」${
            hasManualEdits ? '，手动微调项已保留' : ''
          }`,
          localBusy: '',
        };
      });
    } catch (err) {
      if (mountedRef.current) {
        setState((prev) => ({ ...prev, localBusy: '', localError: errorMessage(err) }));
      }
    }
  };

  const candidates = state.workExtraction.style_candidates || [];
  const specsByStyle = state.workExtraction.role_specs_by_style || {};
  const roleErrors = Object.values(state.roleStates).some(
    (card) => Object.keys(roleSpecFieldErrors(card.spec)).length > 0,
  );
  const nameError =
    !state.name.trim()
      ? '请填写预设名称'
      : Array.from(state.name.trim()).length > 80
        ? '预设名称最长 80 字'
        : '';
  const pageErrors: Record<string, string> = {};
  if (state.page.paper !== undefined && !['A4', 'A3', 'Letter'].includes(String(state.page.paper))) {
    pageErrors.paper = '纸张无效';
  }
  for (const { key } of PAGE_MARGIN_FIELDS) {
    if (!(key in state.page) || state.page[key] === undefined) continue;
    const value = state.page[key];
    if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
      pageErrors[key] = '必须是不小于 0 的数字';
    }
  }
  const headerErrors: Record<string, string> = {};
  if ('text' in state.headerSpec && typeof state.headerSpec.text !== 'string') {
    headerErrors.text = '页眉文字必须是字符串';
  }
  for (const key of ['font_cn', 'font_en']) {
    if (key in state.headerSpec && (typeof state.headerSpec[key] !== 'string' || !String(state.headerSpec[key]).trim())) {
      headerErrors[key] = '必须是非空字符串';
    }
  }
  if ('size_pt' in state.headerSpec) {
    const v = state.headerSpec.size_pt;
    if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) headerErrors.size_pt = '必须大于 0';
  }
  if ('bold' in state.headerSpec && typeof state.headerSpec.bold !== 'boolean') {
    headerErrors.bold = '必须是布尔值';
  }
  if ('align' in state.headerSpec && !['left', 'center', 'right', 'justify'].includes(String(state.headerSpec.align))) {
    headerErrors.align = '对齐方式无效';
  }
  const pageNumberErrors: Record<string, string> = {};
  if (state.pageNumberEnabled) {
    if ('position' in state.pageNumberSpec && !['left', 'center', 'right', 'outside'].includes(String(state.pageNumberSpec.position))) {
      pageNumberErrors.position = '位置无效';
    }
    if ('font_en' in state.pageNumberSpec && typeof state.pageNumberSpec.font_en !== 'string') {
      pageNumberErrors.font_en = '必须是字符串';
    }
    if ('size_pt' in state.pageNumberSpec) {
      const v = state.pageNumberSpec.size_pt;
      if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) pageNumberErrors.size_pt = '必须大于 0';
    }
    if ('format' in state.pageNumberSpec && typeof state.pageNumberSpec.format !== 'string') {
      pageNumberErrors.format = '必须是字符串';
    }
  }
  const hasErrors =
    Boolean(nameError) ||
    roleErrors ||
    Object.keys(pageErrors).length > 0 ||
    Object.keys(headerErrors).length > 0 ||
    Object.keys(pageNumberErrors).length > 0;
  const sourceCount = state.roleOrder.filter((role) => state.roleStates[role]?.sourceId).length;
  const availableAddRoles = roles.filter(
    (role) =>
      role.value !== 'skip' &&
      role.value !== 'reference_continuation' &&
      !state.roleOrder.includes(role.value),
  );
  const pageNumberDetected = state.workExtraction.template_fields
    ? Boolean(state.workExtraction.template_fields.page_number)
    : isRecord(state.workExtraction.preset_draft?.page_number);

  const setPageField = (key: string, value: unknown) => {
    setState((prev) => {
      const page = { ...prev.page };
      if (value === undefined) delete page[key];
      else page[key] = value;
      const pageEditedKeys = prev.pageEditedKeys.includes(key)
        ? prev.pageEditedKeys
        : [...prev.pageEditedKeys, key];
      return { ...prev, page, pageEditedKeys, dirty: true };
    });
  };
  const setHeaderField = (key: string, value: unknown, defaultVal?: unknown) => {
    setState((prev) => {
      const headerSpec = { ...prev.headerSpec };
      if (value === undefined) delete headerSpec[key];
      else headerSpec[key] = value === '__enable__' ? defaultVal : value;
      const headerEditedKeys = prev.headerEditedKeys.includes(key)
        ? prev.headerEditedKeys
        : [...prev.headerEditedKeys, key];
      return { ...prev, headerSpec, headerEditedKeys, dirty: true };
    });
  };
  const setPageNumberField = (key: string, value: unknown) => {
    setState((prev) => {
      const pageNumberSpec = { ...prev.pageNumberSpec };
      if (value === undefined) delete pageNumberSpec[key];
      else pageNumberSpec[key] = value;
      const pageNumberEditedKeys = prev.pageNumberEditedKeys.includes(key)
        ? prev.pageNumberEditedKeys
        : [...prev.pageNumberEditedKeys, key];
      return { ...prev, pageNumberSpec, pageNumberEditedKeys, dirty: true };
    });
  };

  const updateRoleCard = (role: string, updater: (card: RoleCardState) => RoleCardState) => {
    setState((prev) => {
      const card = prev.roleStates[role];
      if (!card) return prev;
      return {
        ...prev,
        roleStates: { ...prev.roleStates, [role]: updater(card) },
        dirty: true,
        advancedNotice: '',
      };
    });
  };

  const handleSourceChange = (role: string, styleId: string) => {
    setState((prev) => {
      const sourceId = styleId || null;
      const spec = mergeRoleSpec(
        prev.defaultRoles[role] || {},
        sourceId ? prev.workExtraction.role_specs_by_style?.[sourceId] || {} : {},
        {},
        [],
      );
      return {
        ...prev,
        roleStates: {
          ...prev.roleStates,
          [role]: { sourceId, spec, applyStyle: false, touched: false, editedKeys: [] },
        },
        dirty: true,
        advancedNotice: '',
      };
    });
  };

  const executeAssignStyleToRole = (styleId: string, role: string) => {
    setState((prev) => {
      const nextStates = { ...prev.roleStates };
      const nextOrder = [...prev.roleOrder];
      const styleSpec = prev.workExtraction.role_specs_by_style?.[styleId] || {};
      const styleName =
        prev.workExtraction.style_candidates.find((item) => item.style_id === styleId)?.name || styleId;
      const previousSource = role ? nextStates[role]?.sourceId || null : null;
      const previousSourceName =
        previousSource && previousSource !== styleId
          ? prev.workExtraction.style_candidates.find((item) => item.style_id === previousSource)?.name ||
            previousSource
          : '';
      const unboundRoles: string[] = [];
      for (const [otherRole, card] of Object.entries(nextStates)) {
        if (otherRole !== role && card.sourceId === styleId) {
          nextStates[otherRole] = {
            sourceId: null,
            spec: mergeRoleSpec(prev.defaultRoles[otherRole] || {}, {}, {}, []),
            applyStyle: false,
            touched: false,
            editedKeys: [],
          };
          unboundRoles.push(otherRole);
        }
      }
      let advancedNotice = '';
      if (role) {
        if (!nextOrder.includes(role)) nextOrder.push(role);
        nextStates[role] = {
          sourceId: styleId,
          spec: mergeRoleSpec(prev.defaultRoles[role] || {}, styleSpec, {}, []),
          applyStyle: false,
          touched: false,
          editedKeys: [],
        };
        let notice = `已将角色「${labelOf(role)}」的格式来源改为「${styleName}」`;
        if (previousSource && previousSource !== styleId) {
          notice += `（原来源「${previousSourceName}」已替换）`;
        }
        if (unboundRoles.length > 0) {
          notice += `；角色「${labelOf(unboundRoles[0])}」已改回未覆盖（沿用基础预设）`;
        }
        advancedNotice = notice;
      } else {
        advancedNotice =
          unboundRoles.length > 0
            ? `已取消样式「${styleName}」作为角色「${labelOf(unboundRoles[0])}」的来源，该角色已改回未覆盖（沿用基础预设）`
            : `已取消样式「${styleName}」的角色来源绑定`;
      }
      return {
        ...prev,
        roleOrder: nextOrder,
        roleStates: nextStates,
        advancedNotice,
        confirm: null,
        dirty: true,
      };
    });
  };

  const requestAssignStyleToRole = (styleId: string, role: string) => {
    if (working) return;
    if (!role) {
      executeAssignStyleToRole(styleId, '');
      return;
    }
    const targetCard = state.roleStates[role];
    const previousSource = targetCard?.sourceId || null;
    const ownerRole =
      state.roleOrder.find(
        (otherRole) =>
          otherRole !== role && state.roleStates[otherRole]?.sourceId === styleId,
      ) || '';
    if (previousSource === styleId && !ownerRole) return;
    if (!previousSource && !ownerRole) {
      executeAssignStyleToRole(styleId, role);
      return;
    }
    const styleName =
      state.workExtraction.style_candidates.find((item) => item.style_id === styleId)?.name || styleId;
    const previousName =
      previousSource && previousSource !== styleId
        ? state.workExtraction.style_candidates.find((item) => item.style_id === previousSource)?.name ||
          previousSource
        : '';
    const targetLabel = labelOf(role);
    let message: string;
    if (ownerRole && previousName) {
      message = `样式「${styleName}」当前是角色「${labelOf(ownerRole)}」的来源；确认后角色「${labelOf(
        ownerRole,
      )}」将改回未覆盖（沿用基础预设），角色「${targetLabel}」的来源将改为「${styleName}」，角色「${targetLabel}」原来源「${previousName}」将被替换。`;
    } else if (ownerRole) {
      message = `样式「${styleName}」当前是角色「${labelOf(ownerRole)}」的来源；确认后角色「${labelOf(
        ownerRole,
      )}」将改回未覆盖（沿用基础预设），角色「${targetLabel}」的来源将改为「${styleName}」。`;
    } else {
      message = `角色「${targetLabel}」的格式来源将从「${previousName}」替换为「${styleName}」，并同步更新角色卡片。`;
    }
    setState((prev) => ({
      ...prev,
      confirm: {
        kind: 'assign_role',
        styleId,
        role,
        title: '确认修改格式来源',
        message,
      },
    }));
  };

  const buildDraftAndMeta = () => {
    const draft = cloneJson(state.workExtraction.preset_draft) as Record<string, unknown>;
    draft.name = state.name.trim();
    draft.extends = null;
    draft.version = 1;
    draft.page = cloneJson(state.page);
    if (Object.keys(state.headerSpec).length > 0) draft.header = cloneJson(state.headerSpec);
    else delete draft.header;
    if (state.pageNumberEnabled) draft.page_number = cloneJson(state.pageNumberSpec);
    else delete draft.page_number;

    const rolesOut: Record<string, unknown> = cloneJson(state.defaultRoles);
    const assembledRoles = assembleTemplateRoles(
      state.roleOrder,
      state.roleStates,
      state.defaultRoles,
      specsByStyle,
    );
    const styleSources: Record<string, string> = {};
    for (const role of state.roleOrder) {
      const card = state.roleStates[role];
      if (!card) continue;
      if (card.sourceId) styleSources[role] = card.sourceId;
      if (Object.prototype.hasOwnProperty.call(assembledRoles, role)) {
        rolesOut[role] = assembledRoles[role];
      }
    }
    rolesOut.skip = isRecord(rolesOut.skip) ? rolesOut.skip : {};
    draft.roles = rolesOut;
    const sourceMeta = {
      source_file_name: baseName(state.workExtraction.source_file),
      created_from: 'template_import',
      style_sources: styleSources,
    };
    return { draft, sourceMeta };
  };

  const handleSave = async () => {
    if (working || hasErrors) return;
    setState((prev) => ({ ...prev, localBusy: 'save', localError: '' }));
    try {
      const { draft, sourceMeta } = buildDraftAndMeta();
      await onSave(draft, sourceMeta);
    } catch (err) {
      if (mountedRef.current) {
        setState((prev) => ({ ...prev, localError: errorMessage(err) }));
      }
    } finally {
      if (mountedRef.current) setState((prev) => ({ ...prev, localBusy: '' }));
    }
  };

  const displayedError = error || state.localError;
  const pendingTemplatePath =
    state.confirm && state.confirm.kind === 'load_template' ? state.confirm.path : '';
  const pendingAssign =
    state.confirm && state.confirm.kind === 'assign_role' ? state.confirm : null;
  const outlineBadge = (spec: Record<string, unknown>) => {
    const level = asNumber(spec.outline_level);
    if (Number.isInteger(level) && level >= 1 && level <= 9) return `大纲 ${level} 级`;
    return '';
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-3">
      <div
        data-testid="template-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="template-modal-title"
        className="relative flex h-[92vh] max-h-[92vh] w-full max-w-[900px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_24px_64px_rgba(24,24,27,0.22)]"
      >
        <header className="flex flex-none items-start justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <div className="min-w-0">
            <h2 id="template-modal-title" className="text-[14px] font-semibold tracking-tight text-slate-900">
              导入模板为自定义预设
            </h2>
            <div
              className="mt-1 flex items-center gap-1.5 truncate text-[11px] text-slate-500"
              title={state.workExtraction.source_file}
            >
              <IconFileText className="h-3.5 w-3.5 shrink-0 text-slate-400" />
              <span className="truncate">来源：{baseName(state.workExtraction.source_file)}</span>
            </div>
          </div>
          <button
            type="button"
            aria-label="关闭模板导入"
            disabled={working}
            onClick={requestClose}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
          >
            <IconX className="h-4 w-4" />
          </button>
        </header>

        <div data-testid="template-body" className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-[#f8f8f9] px-4 py-4">
          <section className="surface-card space-y-3 p-3">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div>
                <label htmlFor="template-name" className="mb-1.5 block text-[10.5px] font-medium text-slate-600">
                  自定义预设名称
                </label>
                <input
                  id="template-name"
                  data-testid="template-name"
                  value={state.name}
                  disabled={working}
                  onChange={(event) => {
                    const value = event.target.value;
                    setState((prev) => ({ ...prev, name: value, dirty: true }));
                  }}
                  placeholder="例如：本单位公文模板"
                  className="control-field h-8 w-full px-2.5 text-[12px] text-slate-800 outline-none placeholder:text-slate-400 disabled:bg-slate-50"
                />
                {nameError && <div className="mt-1 text-[10px] text-red-600">{nameError}</div>}
              </div>
              <div className="flex flex-col justify-end gap-1">
                <div className="text-[10.5px] font-medium text-slate-600">未覆盖项沿用</div>
                <div className="flex items-center gap-2">
                  <select
                    aria-label="未覆盖项基础预设"
                    data-testid="template-base-preset"
                    disabled={working}
                    value={state.basePresetId}
                    onChange={(event) => void handleBaseChange(event.target.value)}
                    className="control-field h-8 min-w-0 flex-1 px-2.5 text-[11.5px] text-slate-700 outline-none disabled:bg-slate-50"
                  >
                    {presets.map((preset) => (
                      <option key={preset.id} value={preset.id}>
                        {preset.name}
                        {preset.builtin ? '' : '（自定义）'}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={working}
                    onClick={() => void handleReselect()}
                    className="inline-flex h-8 shrink-0 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
                  >
                    {state.localBusy === 'pick' || state.localBusy === 'extract' ? '选择中…' : '重新选择模板'}
                  </button>
                </div>
              </div>
            </div>
            {state.baseNotice && (
              <div className="rounded-lg border border-blue-200/70 bg-blue-50 px-2.5 py-1.5 text-[10.5px] text-blue-700">
                {state.baseNotice}
              </div>
            )}
            <p className="text-[10.5px] leading-relaxed text-slate-500">
              表格样式与图片/引用规则沿用基础预设（保存后可在预设管理中修改）。
            </p>
          </section>

          <section className="surface-card space-y-3 p-3">
            <div className="text-[12px] font-semibold text-slate-800">页面、页眉与页码</div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div>
                <div className="mb-1 text-[10.5px] font-medium text-slate-600">纸张</div>
                <select
                  aria-label="纸张大小"
                  disabled={working}
                  value={typeof state.page.paper === 'string' ? state.page.paper : ''}
                  onChange={(event) => setPageField('paper', event.target.value || undefined)}
                  className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                >
                  <option value="">未指定</option>
                  <option value="A4">A4</option>
                  <option value="A3">A3</option>
                  <option value="Letter">Letter</option>
                </select>
                {pageErrors.paper && <div className="mt-1 text-[10px] text-red-600">{pageErrors.paper}</div>}
              </div>
              {PAGE_MARGIN_FIELDS.map(({ key, label }) => {
                const raw = state.page[key];
                const cm = typeof raw === 'number' ? mmToCm(raw) : Number.NaN;
                return (
                  <div key={key}>
                    <div className="mb-1 text-[10.5px] font-medium text-slate-600">{label} (cm)</div>
                    <input
                      type="number"
                      aria-label={`${label} cm`}
                      disabled={working}
                      min={0}
                      step={0.01}
                      value={Number.isFinite(cm) ? cm : ''}
                      onChange={(event) => {
                        const value = event.target.value;
                        setPageField(key, value === '' ? undefined : cmToMm(Number(value)));
                      }}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                    />
                    {pageErrors[key] && <div className="mt-1 text-[10px] text-red-600">{pageErrors[key]}</div>}
                  </div>
                );
              })}
            </div>

            <div className="rounded-xl border border-slate-200/80 bg-white p-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="text-[11px] font-semibold text-slate-700">页眉</div>
                <span className="text-[10px] text-slate-400">勾选启用/保持原样控制</span>
              </div>
              {Object.keys(state.headerSpec).length === 0 && (
                <div className="mt-1.5 text-[10px] leading-relaxed text-slate-500">
                  模板未识别到页眉，可按需启用字段；仅启用格式时会保留原页眉文字。
                </div>
              )}
              <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                <div>
                  <div className="mb-1 flex items-center justify-between gap-2">
                    <span className="text-[10.5px] font-medium text-slate-600">页眉文字</span>
                    <label className="flex items-center gap-1 text-[9.5px] text-slate-500">
                      <input
                        type="checkbox"
                        disabled={working}
                        checked={'text' in state.headerSpec}
                        onChange={(event) =>
                          setHeaderField('text', event.target.checked ? '' : undefined)
                        }
                        className="h-3 w-3 rounded border-slate-300 accent-slate-500"
                      />
                      启用
                    </label>
                  </div>
                  {'text' in state.headerSpec && (
                    <input
                      type="text"
                      aria-label="页眉文字"
                      disabled={working}
                      value={typeof state.headerSpec.text === 'string' ? state.headerSpec.text : ''}
                      onChange={(event) => setHeaderField('text', event.target.value)}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                    />
                  )}
                  {headerErrors.text && <div className="mt-1 text-[10px] text-red-600">{headerErrors.text}</div>}
                </div>
                {(
                  [
                    ['font_cn', '中文字体', '宋体'],
                    ['font_en', '西文字体', 'Times New Roman'],
                    ['size_pt', '字号 (pt)', 14],
                    ['align', '对齐', 'center'],
                    ['bold', '加粗', true],
                  ] as const
                ).map(([key, label, defaultVal]) => {
                  const active = key in state.headerSpec;
                  return (
                    <div key={key}>
                      <div className="mb-1 flex items-center justify-between gap-2">
                        <span className="text-[10.5px] font-medium text-slate-600">{label}</span>
                        <label className="flex items-center gap-1 text-[9.5px] text-slate-500">
                          <input
                            type="checkbox"
                            disabled={working}
                            checked={active}
                            onChange={(event) =>
                              setHeaderField(
                                key,
                                event.target.checked ? '__enable__' : undefined,
                                defaultVal,
                              )
                            }
                            className="h-3 w-3 rounded border-slate-300 accent-slate-500"
                          />
                          启用
                        </label>
                      </div>
                      {active && key === 'bold' ? (
                        <select
                          aria-label="页眉加粗"
                          disabled={working}
                          value={state.headerSpec.bold === false ? 'false' : 'true'}
                          onChange={(event) => setHeaderField('bold', event.target.value === 'true')}
                          className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                        >
                          <option value="true">加粗</option>
                          <option value="false">不加粗</option>
                        </select>
                      ) : active && key === 'align' ? (
                        <select
                          aria-label="页眉对齐"
                          disabled={working}
                          value={typeof state.headerSpec.align === 'string' ? state.headerSpec.align : 'center'}
                          onChange={(event) => setHeaderField('align', event.target.value)}
                          className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                        >
                          {ALIGN_OPTIONS.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                      ) : active && key === 'size_pt' ? (
                        <input
                          type="number"
                          aria-label="页眉字号"
                          disabled={working}
                          min={0.1}
                          step={0.5}
                          value={asNumber(state.headerSpec.size_pt) || ''}
                          onChange={(event) => {
                            const raw = event.target.value;
                            setHeaderField('size_pt', raw === '' ? Number.NaN : Number(raw));
                          }}
                          className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                        />
                      ) : active ? (
                        <input
                          type="text"
                          aria-label={label}
                          disabled={working}
                          value={typeof state.headerSpec[key] === 'string' ? String(state.headerSpec[key]) : ''}
                          onChange={(event) => setHeaderField(key, event.target.value)}
                          className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                        />
                      ) : null}
                      {headerErrors[key] && <div className="mt-1 text-[10px] text-red-600">{headerErrors[key]}</div>}
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200/80 bg-white p-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="text-[11px] font-semibold text-slate-700">页码</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                      pageNumberDetected
                        ? 'bg-emerald-50 text-emerald-700'
                        : 'bg-slate-100 text-slate-500'
                    }`}
                  >
                    {pageNumberDetected ? '检测到 PAGE 域' : '未检测到 PAGE 域'}
                  </span>
                </div>
                <label className="flex items-center gap-1.5 text-[10.5px] font-medium text-slate-600">
                  <input
                    type="checkbox"
                    disabled={working}
                    checked={state.pageNumberEnabled}
                    onChange={(event) => {
                      const enabled = event.target.checked;
                      setState((prev) => ({
                        ...prev,
                        pageNumberEnabled: enabled,
                        pageNumberEnabledEdited: true,
                        pageNumberSpec:
                          enabled && Object.keys(prev.pageNumberSpec).length === 0
                            ? { format: '{PAGE}', position: 'center' }
                            : prev.pageNumberSpec,
                        dirty: true,
                      }));
                    }}
                    className="h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
                  />
                  启用页码格式检查
                </label>
              </div>
              {state.pageNumberEnabled && (
                <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div>
                    <div className="mb-1 text-[10.5px] font-medium text-slate-600">位置</div>
                    <select
                      aria-label="页码位置"
                      disabled={working}
                      value={typeof state.pageNumberSpec.position === 'string' ? state.pageNumberSpec.position : 'center'}
                      onChange={(event) => setPageNumberField('position', event.target.value)}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                    >
                      <option value="left">左</option>
                      <option value="center">中</option>
                      <option value="right">右</option>
                      <option value="outside">外侧</option>
                    </select>
                    {pageNumberErrors.position && (
                      <div className="mt-1 text-[10px] text-red-600">{pageNumberErrors.position}</div>
                    )}
                  </div>
                  <div>
                    <div className="mb-1 text-[10.5px] font-medium text-slate-600">西文字体</div>
                    <input
                      type="text"
                      aria-label="页码西文字体"
                      disabled={working}
                      value={typeof state.pageNumberSpec.font_en === 'string' ? state.pageNumberSpec.font_en : ''}
                      onChange={(event) => setPageNumberField('font_en', event.target.value || undefined)}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                    />
                    {pageNumberErrors.font_en && (
                      <div className="mt-1 text-[10px] text-red-600">{pageNumberErrors.font_en}</div>
                    )}
                  </div>
                  <div>
                    <div className="mb-1 text-[10.5px] font-medium text-slate-600">字号 (pt)</div>
                    <input
                      type="number"
                      aria-label="页码字号"
                      disabled={working}
                      min={0.1}
                      step={0.5}
                      value={asNumber(state.pageNumberSpec.size_pt) || ''}
                      onChange={(event) => {
                        const raw = event.target.value;
                        setPageNumberField('size_pt', raw === '' ? Number.NaN : Number(raw));
                      }}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                    />
                    {pageNumberErrors.size_pt && (
                      <div className="mt-1 text-[10px] text-red-600">{pageNumberErrors.size_pt}</div>
                    )}
                  </div>
                  <div>
                    <div className="mb-1 text-[10.5px] font-medium text-slate-600">格式</div>
                    <input
                      type="text"
                      aria-label="页码格式"
                      disabled={working}
                      value={typeof state.pageNumberSpec.format === 'string' ? state.pageNumberSpec.format : ''}
                      placeholder="{PAGE}"
                      onChange={(event) => setPageNumberField('format', event.target.value)}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none"
                    />
                    {pageNumberErrors.format && (
                      <div className="mt-1 text-[10px] text-red-600">{pageNumberErrors.format}</div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </section>

          <section className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2 px-1">
              <div className="text-[11.5px] font-semibold text-slate-700">
                角色格式
                <span className="ml-2 rounded-full bg-blue-50 px-2 py-0.5 text-[10.5px] font-medium text-blue-700">
                  已指定格式来源 {sourceCount} 个角色 · 其余沿用基础预设
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                <select
                  aria-label="添加角色"
                  disabled={working || availableAddRoles.length === 0}
                  value={state.addRoleValue}
                  onChange={(event) => setState((prev) => ({ ...prev, addRoleValue: event.target.value }))}
                  className="control-field h-7 max-w-[180px] px-2 text-[10.5px] text-slate-700 outline-none disabled:bg-slate-100 disabled:text-slate-400"
                >
                  <option value="">+ 添加角色</option>
                  {availableAddRoles.map((role) => (
                    <option key={role.value} value={role.value}>
                      {role.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={working || !state.addRoleValue}
                  onClick={() => {
                    const role = state.addRoleValue;
                    if (!role) return;
                    setState((prev) => ({
                      ...prev,
                      addRoleValue: '',
                      roleOrder: prev.roleOrder.includes(role) ? prev.roleOrder : [...prev.roleOrder, role],
                      roleStates: prev.roleStates[role]
                        ? prev.roleStates
                        : {
                            ...prev.roleStates,
                            [role]: {
                              sourceId: null,
                              spec: cloneJson(prev.defaultRoles[role] || {}),
                              applyStyle: false,
                              touched: false,
                              editedKeys: [],
                            },
                          },
                    }));
                  }}
                  className="rounded-lg bg-blue-600 px-2 py-1 text-[10.5px] font-medium text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                >
                  添加
                </button>
              </div>
            </div>

            <div className="columns-1 gap-3 md:columns-2">
              {state.roleOrder.map((role) => {
                const card = state.roleStates[role];
                if (!card) return null;
                const candidate = candidates.find((item) => item.style_id === card.sourceId);
                const usage = Number(candidate?.usage_count || 0);
                const missingFonts = card.sourceId
                  ? state.workExtraction.missing_fonts_by_style?.[card.sourceId] || []
                  : [];
                const outline = outlineBadge(card.spec);
                return (
                  <div
                    key={role}
                    data-testid={`template-role-card-${role}`}
                    className="mb-3 break-inside-avoid rounded-xl border border-slate-200/80 bg-white p-3 shadow-[0_1px_2px_rgba(24,24,27,0.03)]"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <div className="text-[12px] font-semibold text-slate-800">{labelOf(role)}</div>
                      {card.sourceId ? (
                        usage === 0 ? (
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-500">
                            正文未使用 · 备用样式
                          </span>
                        ) : (
                          <span className="rounded-full bg-blue-50 px-2 py-0.5 text-[10px] font-medium text-blue-700">
                            正文 {usage} 段
                          </span>
                        )
                      ) : (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-500">
                          沿用基础预设
                        </span>
                      )}
                      {outline && (
                        <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[10px] font-medium text-indigo-700">
                          {outline}
                        </span>
                      )}
                      {card.spec.page_break_before === true && (
                        <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-amber-700">
                          段前分页
                        </span>
                      )}
                    </div>

                    <div className="mt-2">
                      <label className="mb-1 block text-[10px] font-medium text-slate-500">格式来源</label>
                      <select
                        aria-label={`${labelOf(role)} 格式来源`}
                        disabled={working}
                        value={card.sourceId || ''}
                        onChange={(event) => handleSourceChange(role, event.target.value)}
                        className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                      >
                        <option value="">未覆盖（沿用基础预设）</option>
                        {candidates.map((item) => {
                          const count = Number(item.usage_count || 0);
                          const suffix = count === 0 ? ' · 备用' : `（正文 ${count} 段）`;
                          return (
                            <option key={item.style_id} value={item.style_id}>
                              {item.name}
                              {suffix}
                            </option>
                          );
                        })}
                      </select>
                    </div>

                    <label className="mt-2 flex items-start gap-2 rounded-lg bg-slate-50 px-2 py-1.5 text-[10.5px] text-slate-700">
                      <input
                        type="checkbox"
                        disabled={working}
                        checked={card.applyStyle}
                        onChange={(event) =>
                          updateRoleCard(role, (current) => ({
                            ...current,
                            applyStyle: event.target.checked,
                            touched: true,
                          }))
                        }
                        className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
                      />
                      <span>
                        <span className="font-medium">排版时也套用来源样式名</span>
                        <span className="mt-0.5 block text-[9.5px] leading-relaxed text-slate-500">
                          开启后，排版时会把对应段落的 Word 样式改成该样式名；关闭则只改字体字号段落格式，不改变原文档样式名。
                        </span>
                      </span>
                    </label>

                    <div className="mt-2">
                      <StylePreview
                        spec={card.spec}
                        role={role}
                        roleLabel={labelOf(role)}
                        sampleText={card.sourceId ? candidate?.sample_text || '' : ''}
                        missingFonts={missingFonts}
                        compact
                      />
                    </div>

                    <details className="mt-2 rounded-lg border border-slate-200/80 bg-white px-2.5 py-1.5">
                      <summary className="cursor-pointer select-none text-[10.5px] font-medium text-slate-600">
                        微调格式参数
                      </summary>
                      <div className="mt-2">
                        <RoleSpecEditor
                          role={role}
                          spec={card.spec}
                          disabled={working}
                          onChange={(nextSpec) =>
                            updateRoleCard(role, (current) => ({
                              ...current,
                              spec: nextSpec,
                              editedKeys: computeEditedKeys(
                                current.spec,
                                nextSpec,
                                current.editedKeys,
                              ),
                              touched: true,
                            }))
                          }
                        />
                      </div>
                    </details>
                  </div>
                );
              })}
            </div>
          </section>

          <details className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5 text-[11px] text-slate-600">
            <summary className="flex cursor-pointer select-none items-center gap-2 font-medium text-slate-600">
              <span className="h-1.5 w-1.5 rounded-full bg-blue-500" />
              按 Word 样式核对（高级）
              <span className="text-[10.5px] font-normal text-slate-500 tabular-nums">
                {candidates.length} 个样式
              </span>
            </summary>
            {state.advancedNotice && (
              <div className="mt-2 rounded-lg border border-amber-200/80 bg-amber-50 px-2.5 py-1.5 text-[10.5px] leading-relaxed text-amber-800">
                {state.advancedNotice}
              </div>
            )}
            <div className="mt-2 space-y-1.5">
              {candidates.length === 0 ? (
                <div className="text-[10.5px] text-slate-500">模板中未发现可映射的段落样式。</div>
              ) : (
                candidates.map((candidate) => {
                  const count = Number(candidate.usage_count || 0);
                  const currentRole =
                    state.roleOrder.find(
                      (role) => state.roleStates[role]?.sourceId === candidate.style_id,
                    ) || '';
                  const spec = specsByStyle[candidate.style_id] || {};
                  return (
                    <div
                      key={candidate.style_id}
                      className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-100 bg-slate-50/60 px-2.5 py-2"
                    >
                      <div className="min-w-[170px] flex-1">
                        <div className="text-[11px] font-medium text-slate-700">
                          {candidate.name}
                          <span className="ml-1.5 font-mono text-[9.5px] font-normal text-slate-400">
                            ID: {candidate.style_id}
                          </span>
                        </div>
                        <div className="mt-0.5 text-[10px] text-slate-500">
                          正文 {count} 段{count === 0 ? ' · 备用样式' : ''}
                        </div>
                      </div>
                      <div
                        className="min-w-[180px] flex-1 truncate text-[10px] text-slate-500"
                        title={formatRoleSummary(spec)}
                      >
                        {Object.keys(spec).length > 0 ? formatRoleSummary(spec) : '无显式格式'}
                      </div>
                      <select
                        aria-label={`${candidate.name} 用作格式来源的角色`}
                        disabled={working}
                        value={currentRole}
                        onChange={(event) =>
                          requestAssignStyleToRole(candidate.style_id, event.target.value)
                        }
                        className="control-field h-7 w-[150px] shrink-0 px-2 text-[10.5px] text-slate-700 outline-none disabled:bg-slate-100"
                      >
                        <option value="">不指定</option>
                        {roles
                          .filter((role) => role.value !== 'skip' && role.value !== 'reference_continuation')
                          .map((role) => (
                            <option key={role.value} value={role.value}>
                              {role.label}
                            </option>
                          ))}
                      </select>
                    </div>
                  );
                })
              )}
            </div>
          </details>

          <details className="rounded-xl border border-slate-200/80 bg-white px-3 py-2.5 text-[11px] text-slate-600">
            <summary className="flex cursor-pointer select-none items-center gap-2 font-medium text-slate-600">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              识别详情与未覆盖说明
            </summary>
            <div className="mt-2 space-y-2">
              <div>
                <div className="text-[10.5px] font-medium text-emerald-700">
                  已从模板提取（{(state.workExtraction.extracted || []).length} 项）
                </div>
                {(state.workExtraction.extracted || []).length > 0 ? (
                  <ul className="mt-1 max-h-36 space-y-0.5 overflow-y-auto pl-1 text-[10px] leading-relaxed text-slate-500">
                    {state.workExtraction.extracted.map((item, index) => (
                      <li key={index} className="break-words">
                        · {item}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="mt-1 text-[10px] text-slate-400">暂无提取项。</div>
                )}
              </div>
              <div>
                <div className="text-[10.5px] font-medium text-amber-700">
                  未覆盖 / 沿用基础预设（{(state.workExtraction.missing || []).length} 项）
                </div>
                {(state.workExtraction.missing || []).length > 0 ? (
                  <ul className="mt-1 max-h-36 space-y-0.5 overflow-y-auto pl-1 text-[10px] leading-relaxed text-slate-500">
                    {state.workExtraction.missing.map((item, index) => (
                      <li key={index} className="break-words">
                        · {item}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="mt-1 text-[10px] text-slate-400">模板规则已覆盖当前提取项。</div>
                )}
              </div>
            </div>
          </details>
        </div>

        <footer data-testid="template-footer" className="flex-none border-t border-slate-200/80 bg-white px-4 py-3">
          {displayedError && (
            <div className="selectable mb-2 max-h-24 overflow-y-auto break-words rounded-lg bg-red-50 px-2.5 py-2 text-[11px] leading-relaxed text-red-700">
              {displayedError}
            </div>
          )}
          {hasErrors && !displayedError && (
            <div className="mb-2 rounded-lg bg-red-50 px-2.5 py-1.5 text-[10.5px] text-red-700">
              请先修正标红的字段后再保存
            </div>
          )}
          <div className="flex items-center justify-end gap-2">
            <button
              type="button"
              disabled={working}
              onClick={requestClose}
              className="h-9 rounded-lg border border-slate-200 bg-white px-4 text-[12px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="button"
              data-testid="template-save"
              disabled={working || hasErrors}
              onClick={() => void handleSave()}
              className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 text-[12px] font-semibold text-white shadow-[0_1px_2px_rgba(37,99,235,0.18)] transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
            >
              {working && <Spinner className="h-3.5 w-3.5" />}
              {working ? '保存中…' : '保存为自定义预设'}
            </button>
          </div>
        </footer>

        {state.confirm && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-slate-950/25 p-4">
            <div
              role="alertdialog"
              aria-modal="true"
              className="w-full max-w-[380px] rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_20px_48px_rgba(24,24,27,0.2)]"
            >
              {state.confirm.kind === 'close' ? (
                <>
                  <h3 className="text-[13px] font-semibold text-slate-900">有未保存的修改，确定放弃吗？</h3>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
                    当前模板导入表单的修改尚未保存，放弃后无法恢复。
                  </p>
                  <div className="mt-3 flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setState((prev) => ({ ...prev, confirm: null }))}
                      className="h-8 rounded-lg border border-slate-200 bg-white px-3 text-[11.5px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      继续编辑
                    </button>
                    <button
                      type="button"
                      data-testid="template-discard-confirm"
                      onClick={onClose}
                      className="h-8 rounded-lg bg-red-600 px-3 text-[11.5px] font-semibold text-white hover:bg-red-700"
                    >
                      放弃修改
                    </button>
                  </div>
                </>
              ) : state.confirm.kind === 'load_template' ? (
                <>
                  <h3 className="text-[13px] font-semibold text-slate-900">加载新模板将替换当前未保存修改</h3>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
                    已选择新模板：{baseName(state.confirm.path)}。确认后将重新提取并替换当前表单内容。
                  </p>
                  <div className="mt-3 flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setState((prev) => ({ ...prev, confirm: null }))}
                      className="h-8 rounded-lg border border-slate-200 bg-white px-3 text-[11.5px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      继续编辑
                    </button>
                    <button
                      type="button"
                      data-testid="template-reload-confirm"
                      onClick={() => void loadNewTemplate(pendingTemplatePath)}
                      className="h-8 rounded-lg bg-blue-600 px-3 text-[11.5px] font-semibold text-white hover:bg-blue-700"
                    >
                      加载新模板
                    </button>
                  </div>
                </>
              ) : pendingAssign ? (
                <>
                  <h3 className="text-[13px] font-semibold text-slate-900">{pendingAssign.title}</h3>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">{pendingAssign.message}</p>
                  <div className="mt-3 flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setState((prev) => ({ ...prev, confirm: null }))}
                      className="h-8 rounded-lg border border-slate-200 bg-white px-3 text-[11.5px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      继续编辑
                    </button>
                    <button
                      type="button"
                      data-testid="template-assign-confirm"
                      onClick={() =>
                        executeAssignStyleToRole(pendingAssign.styleId, pendingAssign.role)
                      }
                      className="h-8 rounded-lg bg-blue-600 px-3 text-[11.5px] font-semibold text-white hover:bg-blue-700"
                    >
                      确认修改
                    </button>
                  </div>
                </>
              ) : null}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
