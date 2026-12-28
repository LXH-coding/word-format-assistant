import { useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { PresetData, RoleOption } from '../types';
import {
  ALIGN_OPTIONS,
  asNumber,
  cmToMm,
  isRecord,
  mmToCm,
  roleSpecFieldErrors,
} from '../formatSummary';
import { cloneJson, copyText } from '../utils';
import RoleSpecEditor from './RoleSpecEditor';
import StylePreview from './StylePreview';

const COMMON_ROLES = [
  'title',
  'heading1',
  'heading2',
  'heading3',
  'body',
  'caption_figure',
  'caption_table',
  'table_text',
  'reference_item',
  'list_item',
  'date',
  'attachment',
  'signature',
];

const SPECIAL_ROLES = [
  'cover_cn_info',
  'cover_en_title',
  'cover_en_info',
  'abstract_cn_body',
  'abstract_en_body',
  'keywords_cn',
  'keywords_en',
  'toc_item',
  'source_note',
];

const HEADER_VISIBLE_KEYS = ['text', 'font_cn', 'font_en', 'size_pt', 'bold', 'align'];
const PAGE_MARGIN_FIELDS: { key: string; label: string }[] = [
  { key: 'margin_top_mm', label: '上边距' },
  { key: 'margin_bottom_mm', label: '下边距' },
  { key: 'margin_left_mm', label: '左边距' },
  { key: 'margin_right_mm', label: '右边距' },
  { key: 'header_mm', label: '页眉距边界' },
  { key: 'footer_mm', label: '页脚距边界' },
];

export function validatePresetDraft(draft: PresetData): Record<string, string> {
  const errors: Record<string, string> = {};
  if (typeof draft.name !== 'string' || !draft.name.trim()) {
    errors.name = '预设名称不能为空';
  } else if (Array.from(draft.name.trim()).length > 80) {
    errors.name = '预设名称最长 80 字';
  }
  if (draft.roles !== undefined) {
    if (!isRecord(draft.roles)) {
      errors.roles = 'roles 必须是字典';
    } else {
      for (const [role, spec] of Object.entries(draft.roles)) {
        if (!isRecord(spec)) {
          errors[`roles.${role}`] = '角色配置必须是字典';
          continue;
        }
        for (const [key, message] of Object.entries(roleSpecFieldErrors(spec))) {
          errors[`roles.${role}.${key}`] = message;
        }
      }
    }
  }
  if (draft.page !== undefined) {
    if (!isRecord(draft.page)) {
      errors.page = 'page 必须是字典';
    } else {
      const page = draft.page;
      if (page.paper !== undefined && !['A4', 'A3', 'Letter'].includes(String(page.paper))) {
        errors['page.paper'] = '纸张必须为 A4 / A3 / Letter';
      }
      for (const { key } of PAGE_MARGIN_FIELDS) {
        if (!(key in page) || page[key] === undefined) continue;
        const value = page[key];
        if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) {
          errors[`page.${key}`] = '必须是不小于 0 的数字';
        }
      }
    }
  }
  if (draft.header !== undefined && draft.header !== null) {
    if (!isRecord(draft.header)) {
      errors.header = 'header 必须是字典';
    } else {
      const header = draft.header;
      if ('text' in header && typeof header.text !== 'string') errors['header.text'] = '页眉文字必须是字符串';
      for (const key of ['font_cn', 'font_en']) {
        if (key in header && (typeof header[key] !== 'string' || !String(header[key]).trim())) {
          errors[`header.${key}`] = '必须是非空字符串';
        }
      }
      if ('size_pt' in header) {
        const v = header.size_pt;
        if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) errors['header.size_pt'] = '必须大于 0';
      }
      if ('bold' in header && typeof header.bold !== 'boolean') errors['header.bold'] = '必须是布尔值';
      if ('align' in header && !['left', 'center', 'right', 'justify'].includes(String(header.align))) {
        errors['header.align'] = '对齐方式无效';
      }
      if (!HEADER_VISIBLE_KEYS.some((key) => key in header)) {
        errors['header.empty'] = '请至少勾选一项页眉设置，或关闭「页眉」开关';
      }
    }
  }
  if (draft.page_number !== undefined && draft.page_number !== null) {
    if (!isRecord(draft.page_number)) {
      errors.page_number = 'page_number 必须是字典';
    } else {
      const pn = draft.page_number;
      if ('format' in pn && typeof pn.format !== 'string') errors['page_number.format'] = '必须是字符串';
      if ('position' in pn && !['left', 'center', 'right', 'outside'].includes(String(pn.position))) {
        errors['page_number.position'] = '位置无效';
      }
      if ('font_en' in pn && typeof pn.font_en !== 'string') errors['page_number.font_en'] = '必须是字符串';
      if ('size_pt' in pn) {
        const v = pn.size_pt;
        if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) errors['page_number.size_pt'] = '必须大于 0';
      }
    }
  }
  if (draft.table !== undefined && draft.table !== null) {
    if (!isRecord(draft.table)) {
      errors.table = 'table 必须是字典';
    } else {
      const table = draft.table;
      if ('style' in table && !['three_line', 'grid', 'none'].includes(String(table.style))) {
        errors['table.style'] = '表格样式无效';
      }
      for (const key of ['top_pt', 'bottom_pt', 'header_line_pt']) {
        if (!(key in table)) continue;
        const v = table[key];
        if (typeof v !== 'number' || !Number.isFinite(v) || v < 0) errors[`table.${key}`] = '必须是不小于 0 的数字';
      }
      if ('header_rows' in table) {
        const v = table.header_rows;
        if (typeof v !== 'number' || !Number.isInteger(v) || v < 1) errors['table.header_rows'] = '必须是大于等于 1 的整数';
      }
      if ('repeat_header' in table && typeof table.repeat_header !== 'boolean') {
        errors['table.repeat_header'] = '必须是布尔值';
      }
      if ('align' in table && !['left', 'center', 'right', 'justify'].includes(String(table.align))) {
        errors['table.align'] = '对齐方式无效';
      }
    }
  }
  if (draft.figure !== undefined && draft.figure !== null) {
    if (!isRecord(draft.figure)) errors.figure = 'figure 必须是字典';
    else {
      for (const key of ['centered', 'keep_with_caption']) {
        if (key in draft.figure && typeof draft.figure[key] !== 'boolean') {
          errors[`figure.${key}`] = '必须是布尔值';
        }
      }
    }
  }
  if (draft.citations !== undefined && draft.citations !== null) {
    if (!isRecord(draft.citations)) errors.citations = 'citations 必须是字典';
    else {
      if ('superscript' in draft.citations && typeof draft.citations.superscript !== 'boolean') {
        errors['citations.superscript'] = '必须是布尔值';
      }
      if ('roles' in draft.citations) {
        const roles = draft.citations.roles;
        if (!Array.isArray(roles) || !roles.every((role) => typeof role === 'string')) {
          errors['citations.roles'] = '必须是角色名列表';
        } else if (roles.includes('skip')) {
          errors['citations.roles'] = '不能包含 skip 角色';
        }
      }
    }
  }
  return errors;
}

function SwitchBox({
  label,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (next: boolean) => void;
}) {
  return (
    <label className="flex items-center justify-between gap-2 rounded-lg border border-slate-200/80 bg-white px-2.5 py-1.5 text-[11px] text-slate-700">
      <span className="font-medium">{label}</span>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
        className="h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
      />
    </label>
  );
}

function FieldShell({
  label,
  error,
  children,
  keepToggle,
}: {
  label: string;
  error?: string;
  children: ReactNode;
  keepToggle?: ReactNode;
}) {
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-center justify-between gap-2">
        <span className="text-[10.5px] font-medium text-slate-600">{label}</span>
        {keepToggle}
      </div>
      {children}
      {error && <div className="mt-1 text-[10px] leading-relaxed text-red-600">{error}</div>}
    </div>
  );
}

function NumberField({
  value,
  onChange,
  disabled,
  min,
  step = 0.5,
  unit,
  error,
  ariaLabel,
}: {
  value: unknown;
  onChange: (value: number | undefined) => void;
  disabled?: boolean;
  min?: number;
  step?: number;
  unit?: string;
  error?: string;
  ariaLabel: string;
}) {
  const num = asNumber(value);
  return (
    <div>
      <div className="flex items-center gap-1.5">
        <input
          type="number"
          aria-label={ariaLabel}
          disabled={disabled}
          min={min}
          step={step}
          value={Number.isFinite(num) ? num : ''}
          onChange={(event) => {
            const raw = event.target.value;
            onChange(raw === '' ? undefined : Number(raw));
          }}
          className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50 disabled:text-slate-400"
        />
        {unit && <span className="shrink-0 text-[10px] text-slate-500">{unit}</span>}
      </div>
      {error && <div className="mt-1 text-[10px] leading-relaxed text-red-600">{error}</div>}
    </div>
  );
}

function TextField({
  value,
  onChange,
  disabled,
  placeholder,
  error,
  ariaLabel,
}: {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;
  error?: string;
  ariaLabel: string;
}) {
  return (
    <div>
      <input
        type="text"
        aria-label={ariaLabel}
        disabled={disabled}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
        className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none placeholder:text-slate-400 disabled:bg-slate-50 disabled:text-slate-400"
      />
      {error && <div className="mt-1 text-[10px] leading-relaxed text-red-600">{error}</div>}
    </div>
  );
}

interface PresetEditorProps {
  draft: PresetData;
  onChange: (next: PresetData) => void;
  readOnly: boolean;
  roles: RoleOption[];
  presetId: string;
  fileStem?: string;
  path?: string;
}

export default function PresetEditor({
  draft,
  onChange,
  readOnly,
  roles,
  presetId,
  fileStem,
  path,
}: PresetEditorProps) {
  const [activeTab, setActiveTab] = useState<'basic' | 'roles' | 'page' | 'table'>('basic');
  const [selectedRole, setSelectedRole] = useState('');
  const [selectedAddRole, setSelectedAddRole] = useState('');
  const [copyState, setCopyState] = useState<'idle' | 'ok' | 'fail'>('idle');

  const roleLabels = useMemo(() => {
    const map: Record<string, string> = {};
    for (const role of roles) map[role.value] = role.label;
    return map;
  }, [roles]);
  const labelOf = (role: string) => roleLabels[role] || role;

  const roleSpecs = isRecord(draft.roles) ? draft.roles : {};
  const configuredRoles = useMemo(
    () =>
      Object.keys(roleSpecs).filter(
        (role) => role !== 'skip' && role !== 'reference_continuation' && isRecord(roleSpecs[role]),
      ),
    [roleSpecs],
  );
  const configuredCommon = COMMON_ROLES.filter((role) => configuredRoles.includes(role));
  const configuredSpecial = SPECIAL_ROLES.filter((role) => configuredRoles.includes(role));
  const extraConfigured = configuredRoles.filter(
    (role) => !COMMON_ROLES.includes(role) && !SPECIAL_ROLES.includes(role),
  );
  const unconfiguredRoles = [...COMMON_ROLES, ...SPECIAL_ROLES].filter(
    (role) => !configuredRoles.includes(role),
  );

  useEffect(() => {
    if (!selectedRole || !configuredRoles.includes(selectedRole)) {
      setSelectedRole(configuredCommon[0] || configuredSpecial[0] || extraConfigured[0] || configuredRoles[0] || '');
    }
  }, [configuredRoles, configuredCommon, configuredSpecial, extraConfigured, selectedRole]);

  const errors = validatePresetDraft(draft);

  const updateField = (key: string, value: unknown) => {
    const next = { ...draft };
    if (value === undefined) delete next[key];
    else next[key] = value;
    onChange(next);
  };
  const updateObjectField = (objectKey: string, field: string, value: unknown) => {
    const base = isRecord(draft[objectKey]) ? { ...(draft[objectKey] as Record<string, unknown>) } : {};
    if (value === undefined) delete base[field];
    else base[field] = value;
    onChange({ ...draft, [objectKey]: base });
  };

  const nameValue = typeof draft.name === 'string' ? draft.name : '';
  const sourceMeta = isRecord(draft.source_meta) ? draft.source_meta : null;

  const page = isRecord(draft.page) ? draft.page : {};
  const header = isRecord(draft.header) ? draft.header : {};
  const hasHeader = draft.header !== undefined && draft.header !== null;
  const pageNumber = isRecord(draft.page_number) ? draft.page_number : {};
  const hasPageNumber = draft.page_number !== undefined && draft.page_number !== null;
  const table = isRecord(draft.table) ? draft.table : {};
  const hasTable = draft.table !== undefined && draft.table !== null;
  const figure = isRecord(draft.figure) ? draft.figure : {};
  const hasFigure = draft.figure !== undefined && draft.figure !== null;
  const citations = isRecord(draft.citations) ? draft.citations : {};
  const hasCitations = draft.citations !== undefined && draft.citations !== null;
  const selectedRoleSpec = selectedRole && isRecord(roleSpecs[selectedRole]) ? roleSpecs[selectedRole] : {};
  const citationRoles = Array.isArray(citations.roles)
    ? citations.roles.filter((item): item is string => typeof item === 'string')
    : [];

  const headerFieldKeep = (key: string) => !(key in header);
  const setHeaderKeep = (key: string, defaultVal: unknown, keep: boolean) => {
    updateObjectField('header', key, keep ? undefined : defaultVal);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-testid="preset-editor">
      <div className="flex flex-none items-center gap-1 border-b border-slate-100 px-4 py-2">
        {(
          [
            ['basic', '基本信息'],
            ['roles', '角色格式'],
            ['page', '页面与页眉页脚'],
            ['table', '表格、图片与引用'],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            data-testid={`preset-tab-${key}`}
            onClick={() => setActiveTab(key)}
            className={`rounded-lg px-2.5 py-1.5 text-[11px] font-medium transition ${
              activeTab === key
                ? 'bg-blue-50 text-blue-700'
                : 'text-slate-500 hover:bg-slate-100 hover:text-slate-700'
            }`}
          >
            {label}
          </button>
        ))}
        {readOnly && (
          <span className="ml-auto rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] text-slate-500">
            内置只读
          </span>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-[#f8f8f9] p-4">
        {activeTab === 'basic' && (
          <section className="surface-card space-y-3 p-3">
            <FieldShell label="预设名称（必填，最长 80 字）" error={errors.name}>
              <input
                type="text"
                aria-label="预设名称"
                disabled={readOnly}
                value={nameValue}
                onChange={(event) => updateField('name', event.target.value)}
                className="control-field h-8 w-full px-2.5 text-[12px] text-slate-800 outline-none disabled:bg-slate-50 disabled:text-slate-500"
              />
            </FieldShell>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <div className="rounded-lg bg-slate-50 px-2.5 py-2">
                <div className="text-[10px] text-slate-500">内部 ID</div>
                <div className="selectable mt-0.5 break-all text-[11px] font-medium text-slate-700">
                  {readOnly ? '保存后自动生成' : fileStem || presetId}
                </div>
              </div>
              {path && !readOnly && (
                <div className="rounded-lg bg-slate-50 px-2.5 py-2">
                  <div className="mb-1 text-[10px] text-slate-500">预设文件路径</div>
                  <div className="selectable flex items-start gap-1.5">
                    <span className="min-w-0 flex-1 break-all text-[10.5px] leading-relaxed text-slate-600">
                      {path}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        void copyText(path).then((ok) => {
                          setCopyState(ok ? 'ok' : 'fail');
                          window.setTimeout(() => setCopyState('idle'), 1800);
                        });
                      }}
                      className="shrink-0 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-[10px] text-slate-600 hover:bg-slate-50"
                    >
                      {copyState === 'ok' ? '已复制' : copyState === 'fail' ? '复制失败' : '复制路径'}
                    </button>
                  </div>
                </div>
              )}
            </div>
            {sourceMeta && typeof sourceMeta.source_file_name === 'string' && (
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 px-2.5 py-2 text-[10.5px] leading-relaxed text-slate-600">
                <div className="font-medium text-slate-700">来源模板：{sourceMeta.source_file_name}</div>
                {isRecord(sourceMeta.style_sources) && Object.keys(sourceMeta.style_sources).length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {Object.entries(sourceMeta.style_sources).map(([role, styleId]) => (
                      <span key={role} className="rounded-md bg-white px-1.5 py-0.5 text-[10px] text-slate-500">
                        {labelOf(role)} → 样式 ID {String(styleId)}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        )}

        {activeTab === 'roles' && (
          <section className="surface-card space-y-3 p-3">
            <div>
              <div className="mb-1.5 text-[11px] font-semibold text-slate-700">常用角色</div>
              {configuredCommon.length === 0 ? (
                <div className="rounded-lg border border-dashed border-slate-200 px-2.5 py-2 text-[10.5px] text-slate-500">
                  尚未配置常用角色
                </div>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {configuredCommon.map((role) => (
                    <button
                      key={role}
                      type="button"
                      data-testid={`preset-role-chip-${role}`}
                      onClick={() => setSelectedRole(role)}
                      className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                        selectedRole === role
                          ? 'border-blue-200 bg-blue-50 text-blue-700'
                          : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                      }`}
                    >
                      {labelOf(role)}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <details className="rounded-lg border border-slate-200/80 bg-white px-3 py-2" open={configuredSpecial.length > 0 ? false : undefined}>
              <summary className="cursor-pointer select-none text-[11px] font-semibold text-slate-700">
                论文与专项角色
                <span className="ml-1 text-[10px] font-normal text-slate-400">
                  {configuredSpecial.length} 个已配置
                </span>
              </summary>
              {configuredSpecial.length === 0 ? (
                <div className="mt-2 text-[10.5px] text-slate-500">尚未配置论文专项角色，可通过下方「添加角色配置」加入。</div>
              ) : (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {configuredSpecial.map((role) => (
                    <button
                      key={role}
                      type="button"
                      data-testid={`preset-role-chip-${role}`}
                      onClick={() => setSelectedRole(role)}
                      className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                        selectedRole === role
                          ? 'border-blue-200 bg-blue-50 text-blue-700'
                          : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                      }`}
                    >
                      {labelOf(role)}
                    </button>
                  ))}
                </div>
              )}
            </details>

            {extraConfigured.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {extraConfigured.map((role) => (
                  <button
                    key={role}
                    type="button"
                    onClick={() => setSelectedRole(role)}
                    className={`rounded-lg border px-2 py-1 text-[11px] font-medium ${
                      selectedRole === role
                        ? 'border-blue-200 bg-blue-50 text-blue-700'
                        : 'border-slate-200 bg-white text-slate-600'
                    }`}
                  >
                    {labelOf(role)}
                  </button>
                ))}
              </div>
            )}

            {Object.prototype.hasOwnProperty.call(roleSpecs, 'reference_continuation') && (
              <div className="rounded-lg bg-slate-50 px-2.5 py-1.5 text-[10px] text-slate-500">
                已保留原 YAML 中的「参考文献续行」配置（排版时续行自动跟随参考文献项格式，不单独编辑）。
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 px-2.5 py-2">
              <span className="text-[10.5px] font-medium text-slate-600">+ 添加角色配置</span>
              <select
                aria-label="要添加的角色"
                disabled={readOnly || unconfiguredRoles.length === 0}
                value={selectedAddRole}
                onChange={(event) => setSelectedAddRole(event.target.value)}
                className="control-field h-7 min-w-[160px] px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-100 disabled:text-slate-400"
              >
                <option value="">{unconfiguredRoles.length === 0 ? '所有角色均已配置' : '选择未配置角色'}</option>
                {unconfiguredRoles.map((role) => (
                  <option key={role} value={role}>
                    {labelOf(role)}
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={readOnly || !selectedAddRole}
                onClick={() => {
                  if (!selectedAddRole) return;
                  const role = selectedAddRole;
                  const bodySpec = isRecord(roleSpecs.body) ? cloneJson(roleSpecs.body) : {};
                  onChange({ ...draft, roles: { ...roleSpecs, [role]: bodySpec } });
                  setSelectedRole(role);
                  setSelectedAddRole('');
                }}
                className="rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-medium text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                添加
              </button>
            </div>

            {selectedRole && isRecord(roleSpecs[selectedRole]) ? (
              <div className="space-y-2.5 rounded-xl border border-slate-200/80 bg-white p-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[12px] font-semibold text-slate-800">{labelOf(selectedRole)}</div>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-500">
                    {COMMON_ROLES.includes(selectedRole) ? '常用角色' : '专项角色'}
                  </span>
                </div>
                <StylePreview
                  spec={selectedRoleSpec}
                  role={selectedRole}
                  roleLabel={labelOf(selectedRole)}
                  compact
                />
                <RoleSpecEditor
                  role={selectedRole}
                  spec={selectedRoleSpec}
                  disabled={readOnly}
                  showStyleControls
                  onChange={(nextSpec) => {
                    onChange({ ...draft, roles: { ...roleSpecs, [selectedRole]: nextSpec } });
                  }}
                />
              </div>
            ) : (
              <div className="rounded-lg border border-dashed border-slate-200 px-3 py-4 text-center text-[10.5px] text-slate-500">
                请选择或添加一个角色进行编辑
              </div>
            )}
          </section>
        )}

        {activeTab === 'page' && (
          <div className="space-y-3">
            <section className="surface-card space-y-3 p-3">
              <div className="text-[11px] font-semibold text-slate-700">页面</div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <FieldShell label="纸张" error={errors['page.paper'] || errors.page}>
                  <select
                    aria-label="纸张"
                    disabled={readOnly}
                    value={typeof page.paper === 'string' ? page.paper : ''}
                    onChange={(event) => updateObjectField('page', 'paper', event.target.value || undefined)}
                    className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50 disabled:text-slate-400"
                  >
                    <option value="">未指定（保持原样）</option>
                    <option value="A4">A4</option>
                    <option value="A3">A3</option>
                    <option value="Letter">Letter</option>
                  </select>
                </FieldShell>
                {PAGE_MARGIN_FIELDS.map(({ key, label }) => (
                  <FieldShell key={key} label={label} error={errors[`page.${key}`]}>
                    <NumberField
                      ariaLabel={`${label} cm`}
                      disabled={readOnly}
                      min={0}
                      step={0.01}
                      unit="cm"
                      value={page[key] === undefined ? undefined : mmToCm(asNumber(page[key]))}
                      onChange={(cm) =>
                        updateObjectField('page', key, cm === undefined ? undefined : cmToMm(cm))
                      }
                    />
                  </FieldShell>
                ))}
              </div>
            </section>

            <section className="surface-card space-y-3 p-3">
              <SwitchBox
                label="页眉"
                checked={hasHeader}
                disabled={readOnly}
                onChange={(enabled) => {
                  if (enabled) updateField('header', isRecord(draft.header) ? draft.header : {});
                  else updateField('header', undefined);
                }}
              />
              {hasHeader && (
                <div className="space-y-2.5">
                  <div className="rounded-lg bg-slate-50 px-2.5 py-2 text-[10px] leading-relaxed text-slate-500">
                    不勾选「修改页眉文字」= 保留文档原页眉内容，只统一勾选的格式。
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <FieldShell
                      label="页眉文字"
                      error={errors['header.text']}
                      keepToggle={
                        <label className="flex items-center gap-1 text-[9.5px] text-slate-500">
                          <input
                            type="checkbox"
                            disabled={readOnly}
                            checked={'text' in header}
                            onChange={(event) => updateObjectField('header', 'text', event.target.checked ? '' : undefined)}
                            className="h-3 w-3 rounded border-slate-300 accent-slate-500"
                          />
                          修改页眉文字
                        </label>
                      }
                    >
                      {'text' in header ? (
                        <TextField
                          ariaLabel="页眉文字"
                          disabled={readOnly}
                          value={typeof header.text === 'string' ? header.text : ''}
                          onChange={(value) => updateObjectField('header', 'text', value)}
                          error={errors['header.text']}
                        />
                      ) : (
                        <div className="rounded-lg border border-dashed border-slate-200 px-2 py-1 text-[10px] text-slate-400">
                          保留文档原页眉内容
                        </div>
                      )}
                    </FieldShell>
                    {(
                      [
                        ['font_cn', '中文字体', '宋体'],
                        ['font_en', '西文字体', 'Times New Roman'],
                      ] as const
                    ).map(([key, label, defaultVal]) => (
                      <FieldShell
                        key={key}
                        label={label}
                        error={errors[`header.${key}`]}
                        keepToggle={
                          <label className="flex items-center gap-1 text-[9.5px] text-slate-500">
                            <input
                              type="checkbox"
                              disabled={readOnly}
                              checked={headerFieldKeep(key)}
                              onChange={(event) => setHeaderKeep(key, defaultVal, event.target.checked)}
                              className="h-3 w-3 rounded border-slate-300 accent-slate-500"
                            />
                            保持原样
                          </label>
                        }
                      >
                        {!headerFieldKeep(key) && (
                          <TextField
                            ariaLabel={label}
                            disabled={readOnly}
                            value={typeof header[key] === 'string' ? String(header[key]) : ''}
                            onChange={(value) => updateObjectField('header', key, value)}
                            error={errors[`header.${key}`]}
                          />
                        )}
                      </FieldShell>
                    ))}
                    <FieldShell
                      label="字号 (pt)"
                      error={errors['header.size_pt']}
                      keepToggle={
                        <label className="flex items-center gap-1 text-[9.5px] text-slate-500">
                          <input
                            type="checkbox"
                            disabled={readOnly}
                            checked={headerFieldKeep('size_pt')}
                            onChange={(event) => setHeaderKeep('size_pt', 14, event.target.checked)}
                            className="h-3 w-3 rounded border-slate-300 accent-slate-500"
                          />
                          保持原样
                        </label>
                      }
                    >
                      {!headerFieldKeep('size_pt') && (
                        <NumberField
                          ariaLabel="页眉字号"
                          disabled={readOnly}
                          min={0.1}
                          step={0.5}
                          value={header.size_pt}
                          onChange={(value) => updateObjectField('header', 'size_pt', value)}
                          error={errors['header.size_pt']}
                        />
                      )}
                    </FieldShell>
                    <FieldShell
                      label="加粗"
                      error={errors['header.bold']}
                      keepToggle={
                        <label className="flex items-center gap-1 text-[9.5px] text-slate-500">
                          <input
                            type="checkbox"
                            disabled={readOnly}
                            checked={headerFieldKeep('bold')}
                            onChange={(event) => setHeaderKeep('bold', true, event.target.checked)}
                            className="h-3 w-3 rounded border-slate-300 accent-slate-500"
                          />
                          保持原样
                        </label>
                      }
                    >
                      {!headerFieldKeep('bold') && (
                        <select
                          aria-label="页眉加粗"
                          disabled={readOnly}
                          value={header.bold === false ? 'false' : 'true'}
                          onChange={(event) => updateObjectField('header', 'bold', event.target.value === 'true')}
                          className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                        >
                          <option value="true">加粗</option>
                          <option value="false">不加粗</option>
                        </select>
                      )}
                    </FieldShell>
                    <FieldShell
                      label="对齐"
                      error={errors['header.align']}
                      keepToggle={
                        <label className="flex items-center gap-1 text-[9.5px] text-slate-500">
                          <input
                            type="checkbox"
                            disabled={readOnly}
                            checked={headerFieldKeep('align')}
                            onChange={(event) => setHeaderKeep('align', 'center', event.target.checked)}
                            className="h-3 w-3 rounded border-slate-300 accent-slate-500"
                          />
                          保持原样
                        </label>
                      }
                    >
                      {!headerFieldKeep('align') && (
                        <select
                          aria-label="页眉对齐"
                          disabled={readOnly}
                          value={typeof header.align === 'string' ? header.align : 'center'}
                          onChange={(event) => updateObjectField('header', 'align', event.target.value)}
                          className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                        >
                          {ALIGN_OPTIONS.map((option) => (
                            <option key={option.value} value={option.value}>
                              {option.label}
                            </option>
                          ))}
                        </select>
                      )}
                    </FieldShell>
                  </div>
                  {errors['header.empty'] && (
                    <div className="rounded-lg bg-red-50 px-2.5 py-1.5 text-[10.5px] leading-relaxed text-red-700">
                      {errors['header.empty']}
                    </div>
                  )}
                </div>
              )}
            </section>

            <section className="surface-card space-y-3 p-3">
              <SwitchBox
                label="页码"
                checked={hasPageNumber}
                disabled={readOnly}
                onChange={(enabled) => {
                  if (enabled) {
                    updateField('page_number', isRecord(draft.page_number) ? draft.page_number : { format: '{PAGE}', position: 'center' });
                  } else updateField('page_number', undefined);
                }}
              />
              {hasPageNumber && (
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <FieldShell label="位置" error={errors['page_number.position']}>
                    <select
                      aria-label="页码位置"
                      disabled={readOnly}
                      value={typeof pageNumber.position === 'string' ? pageNumber.position : 'center'}
                      onChange={(event) => updateObjectField('page_number', 'position', event.target.value)}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                    >
                      <option value="left">左</option>
                      <option value="center">中</option>
                      <option value="right">右</option>
                      <option value="outside">外侧</option>
                    </select>
                  </FieldShell>
                  <FieldShell label="西文字体" error={errors['page_number.font_en']}>
                    <TextField
                      ariaLabel="页码西文字体"
                      disabled={readOnly}
                      value={typeof pageNumber.font_en === 'string' ? pageNumber.font_en : ''}
                      placeholder="例如 Times New Roman"
                      onChange={(value) => updateObjectField('page_number', 'font_en', value || undefined)}
                      error={errors['page_number.font_en']}
                    />
                  </FieldShell>
                  <FieldShell label="字号 (pt)" error={errors['page_number.size_pt']}>
                    <NumberField
                      ariaLabel="页码字号"
                      disabled={readOnly}
                      min={0.1}
                      step={0.5}
                      value={pageNumber.size_pt}
                      onChange={(value) => updateObjectField('page_number', 'size_pt', value)}
                      error={errors['page_number.size_pt']}
                    />
                  </FieldShell>
                  <FieldShell label="格式" error={errors['page_number.format']}>
                    <TextField
                      ariaLabel="页码格式"
                      disabled={readOnly}
                      value={typeof pageNumber.format === 'string' ? pageNumber.format : ''}
                      placeholder="{PAGE}"
                      onChange={(value) => updateObjectField('page_number', 'format', value)}
                      error={errors['page_number.format']}
                    />
                  </FieldShell>
                </div>
              )}
            </section>
          </div>
        )}

        {activeTab === 'table' && (
          <div className="space-y-3">
            <section className="surface-card space-y-3 p-3">
              <SwitchBox
                label="表格规范化"
                checked={hasTable}
                disabled={readOnly}
                onChange={(enabled) => {
                  if (enabled) {
                    updateField(
                      'table',
                      isRecord(draft.table)
                        ? draft.table
                        : {
                            style: 'three_line',
                            top_pt: 1.5,
                            bottom_pt: 1.5,
                            header_line_pt: 0.75,
                            header_rows: 1,
                            repeat_header: true,
                            align: 'center',
                          },
                    );
                  } else updateField('table', undefined);
                }}
              />
              {hasTable && (
                <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                  <FieldShell label="表格样式" error={errors['table.style']}>
                    <select
                      aria-label="表格样式"
                      disabled={readOnly}
                      value={typeof table.style === 'string' ? table.style : 'none'}
                      onChange={(event) => updateObjectField('table', 'style', event.target.value)}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                    >
                      <option value="three_line">三线表</option>
                      <option value="grid">全框线</option>
                      <option value="none">不处理框线</option>
                    </select>
                  </FieldShell>
                  <FieldShell label="对齐" error={errors['table.align']}>
                    <select
                      aria-label="表格对齐"
                      disabled={readOnly}
                      value={typeof table.align === 'string' ? table.align : 'center'}
                      onChange={(event) => updateObjectField('table', 'align', event.target.value)}
                      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50"
                    >
                      {ALIGN_OPTIONS.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </FieldShell>
                  {(
                    [
                      ['top_pt', '顶线宽度 (pt)'],
                      ['bottom_pt', '底线宽度 (pt)'],
                      ['header_line_pt', '表头下框线 (pt)'],
                    ] as const
                  ).map(([key, label]) => (
                    <FieldShell key={key} label={label} error={errors[`table.${key}`]}>
                      <NumberField
                        ariaLabel={label}
                        disabled={readOnly}
                        min={0}
                        step={0.25}
                        value={table[key]}
                        onChange={(value) => updateObjectField('table', key, value)}
                        error={errors[`table.${key}`]}
                      />
                    </FieldShell>
                  ))}
                  <FieldShell label="表头行数" error={errors['table.header_rows']}>
                    <NumberField
                      ariaLabel="表头行数"
                      disabled={readOnly}
                      min={1}
                      step={1}
                      value={table.header_rows}
                      onChange={(value) => updateObjectField('table', 'header_rows', value)}
                      error={errors['table.header_rows']}
                    />
                  </FieldShell>
                  <FieldShell label="重复表头" error={errors['table.repeat_header']}>
                    <label className="flex h-7 items-center gap-2 text-[11px] text-slate-700">
                      <input
                        type="checkbox"
                        disabled={readOnly}
                        checked={table.repeat_header === true}
                        onChange={(event) => updateObjectField('table', 'repeat_header', event.target.checked)}
                        className="h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
                      />
                      跨页时重复表头行
                    </label>
                  </FieldShell>
                </div>
              )}
              <div className="rounded-lg bg-slate-50 px-2.5 py-1.5 text-[10px] leading-relaxed text-slate-500">
                未暴露的表格字段（宽度、题注位置、行高等）在保存时原样保留。
              </div>
            </section>

            <section className="surface-card space-y-3 p-3">
              <SwitchBox
                label="图片规则"
                checked={hasFigure}
                disabled={readOnly}
                onChange={(enabled) => {
                  if (enabled) {
                    updateField('figure', isRecord(draft.figure) ? draft.figure : { centered: true, keep_with_caption: true });
                  } else updateField('figure', undefined);
                }}
              />
              {hasFigure && (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  <label className="flex items-center gap-2 text-[11px] text-slate-700">
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={figure.centered === true}
                      onChange={(event) => updateObjectField('figure', 'centered', event.target.checked)}
                      className="h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
                    />
                    图片居中
                  </label>
                  <label className="flex items-center gap-2 text-[11px] text-slate-700">
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={figure.keep_with_caption === true}
                      onChange={(event) => updateObjectField('figure', 'keep_with_caption', event.target.checked)}
                      className="h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
                    />
                    图片与题注同页
                  </label>
                </div>
              )}
            </section>

            <section className="surface-card space-y-3 p-3">
              <SwitchBox
                label="引用规则"
                checked={hasCitations}
                disabled={readOnly}
                onChange={(enabled) => {
                  if (enabled) {
                    updateField(
                      'citations',
                      isRecord(draft.citations) ? draft.citations : { superscript: true, roles: [] },
                    );
                  } else updateField('citations', undefined);
                }}
              />
              {hasCitations && (
                <div className="space-y-2.5">
                  <label className="flex items-center gap-2 text-[11px] text-slate-700">
                    <input
                      type="checkbox"
                      disabled={readOnly}
                      checked={citations.superscript === true}
                      onChange={(event) => updateObjectField('citations', 'superscript', event.target.checked)}
                      className="h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
                    />
                    正文引用 [n] 自动上标
                  </label>
                  <details className="rounded-lg border border-slate-200/80 bg-white px-3 py-2">
                    <summary className="cursor-pointer select-none text-[10.5px] font-medium text-slate-600">
                      高级：引用上标作用角色（{citationRoles.length} 个）
                    </summary>
                    <div className="mt-2 grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                      {roles
                        .filter((role) => role.value !== 'skip')
                        .map((role) => {
                          const checked = citationRoles.includes(role.value);
                          return (
                            <label key={role.value} className="flex items-center gap-1.5 text-[10.5px] text-slate-600">
                              <input
                                type="checkbox"
                                disabled={readOnly}
                                checked={checked}
                                onChange={(event) => {
                                  const selected = new Set(citationRoles);
                                  if (event.target.checked) selected.add(role.value);
                                  else selected.delete(role.value);
                                  const ordered = roles
                                    .map((item) => item.value)
                                    .filter((item) => item !== 'skip' && selected.has(item));
                                  updateObjectField('citations', 'roles', ordered);
                                }}
                                className="h-3 w-3 rounded border-slate-300 accent-blue-600"
                              />
                              {role.label}
                            </label>
                          );
                        })}
                    </div>
                  </details>
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
