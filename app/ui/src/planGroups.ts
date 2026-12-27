import type { CheckReport, PlanItem, PlanResult, PresetItem, RoleOption } from './types';
import fallbackVocab from './vocabFallback.json';

export type PlanFilter = 'uncertain' | 'change' | 'all' | 'done';
export type GroupId = 'uncertain' | 'extra' | 'heading' | 'body' | 'captions' | 'table_text' | 'other' | 'done';
export type GroupTone = 'amber' | 'blue' | 'slate' | 'emerald';

export interface PlanGroup {
  id: GroupId;
  label: string;
  tone: GroupTone;
  items: PlanItem[];
  extraChanges: string[];
  totalCount: number;
  changeCount: number;
  hiddenBlankCount: number;
  defaultCollapsed: boolean;
}

export interface PlanGrouping {
  groups: PlanGroup[];
  counts: Record<PlanFilter, number>;
  hiddenBlankCount: number;
  applyCount: number;
  totalApplyCount: number;
  nothingToDo: boolean;
}

export interface ReportRoleSummary {
  role: string;
  roleLabel: string;
  count: number;
  issues: { label: string; count: number }[];
  items: CheckReport['noncompliant'];
}

export interface ReportSummaryView {
  roleGroups: ReportRoleSummary[];
  issueGroups: { label: string; count: number }[];
  uncertainRoleLabels: string[];
  fixableCount: number;
  isClean: boolean;
  primaryAction: 'fix' | 'preview' | 'none';
  primaryLabel: string;
}

export interface RoleOptionGroup {
  label: string;
  options: RoleOption[];
}

const ROLE_CATEGORY: Record<string, GroupId> = {
  title: 'heading',
  cover_cn_info: 'heading',
  cover_en_title: 'heading',
  cover_en_info: 'heading',
  heading1: 'heading',
  heading2: 'heading',
  heading3: 'heading',
  body: 'body',
  abstract_cn_body: 'body',
  abstract_en_body: 'body',
  keywords_cn: 'body',
  keywords_en: 'body',
  toc_item: 'body',
  list_item: 'body',
  attachment: 'body',
  date: 'body',
  signature: 'body',
  caption_figure: 'captions',
  caption_table: 'captions',
  source_note: 'captions',
  reference_item: 'captions',
  reference_continuation: 'captions',
  table_text: 'table_text',
};

const CATEGORY_DEFS: {
  id: GroupId;
  label: string;
  tone: GroupTone;
  defaultCollapsed?: boolean;
}[] = [
  { id: 'heading', label: '标题与层级', tone: 'blue' },
  { id: 'body', label: '正文、摘要与目录', tone: 'slate' },
  { id: 'captions', label: '题注与参考文献', tone: 'slate' },
  { id: 'table_text', label: '表格文字', tone: 'slate', defaultCollapsed: true },
  { id: 'other', label: '其他段落', tone: 'slate' },
];

// 兜底词表由 tests/test_main_settings_api.py 断言与后端 plan.py 词表一致；
// 正常路径始终由 bootstrap 下发的词表覆盖。
let SCOPE_LABELS: Record<string, string> = { ...fallbackVocab.scope_labels };
let FIELD_LABELS: Record<string, string> = { ...fallbackVocab.field_labels };
let ALIGN_LABELS: Record<string, string> = { ...fallbackVocab.align_labels };

export interface VocabLabels {
  scope_labels?: Record<string, string>;
  field_labels?: Record<string, string>;
  align_labels?: Record<string, string>;
}

/** 词表由 Python 侧经 get_bootstrap 下发；缺失字段回退到兜底词表，前端只保留分组与展示顺序。 */
export function configureVocab(labels: VocabLabels): void {
  SCOPE_LABELS = { ...fallbackVocab.scope_labels, ...(labels.scope_labels ?? {}) };
  FIELD_LABELS = { ...fallbackVocab.field_labels, ...(labels.field_labels ?? {}) };
  ALIGN_LABELS = { ...fallbackVocab.align_labels, ...(labels.align_labels ?? {}) };
}

const COMMON_ROLE_ORDER = [
  'body',
  'title',
  'heading1',
  'heading2',
  'heading3',
  'abstract_cn_body',
  'abstract_en_body',
  'toc_item',
  'list_item',
];
const SPECIAL_ROLE_ORDER = [
  'caption_figure',
  'caption_table',
  'reference_item',
  'reference_continuation',
  'keywords_cn',
  'keywords_en',
  'source_note',
  'cover_cn_info',
  'cover_en_title',
  'cover_en_info',
  'date',
  'attachment',
  'signature',
  'table_text',
];

export function scopeLabel(scope: string): string {
  return SCOPE_LABELS[scope] ?? scope;
}

export function presetDescription(preset: PresetItem | undefined): string {
  if (!preset) return '请选择格式预设';
  const key = `${preset.id} ${preset.name}`.toLowerCase();
  if (key.includes('gongwen') || key.includes('公文')) return '党政机关公文 · GB/T 9704 风格';
  if (key.includes('thesis') || key.includes('论文')) return '学位论文 · 11 类形式审查规范（摘要/正文分离）';
  if (key.includes('office') || key.includes('办公')) return '通用办公 · 报告、合同与日常文档';
  return preset.builtin ? '内置格式预设' : '自定义预设 · 从模板提取并保存';
}

export function defaultPlanFilter(plan: PlanResult): PlanFilter {
  const extraCount = plan.extra_changes?.length ?? 0;
  const tableCount = plan.summary.tables_to_change ?? 0;
  if (plan.summary.to_change > 0 || extraCount > 0 || tableCount > 0) return 'change';
  if (plan.summary.uncertain > 0) return 'uncertain';
  return 'all';
}

export function planConfirmCount(plan: PlanResult): number {
  return (
    (plan.summary.to_change ?? 0) +
    (plan.summary.tables_to_change ?? 0) +
    (plan.extra_changes?.length ?? 0)
  );
}

export function planNothingToDo(plan: PlanResult): boolean {
  return planConfirmCount(plan) === 0;
}

function categoryForRole(role: string): GroupId {
  return ROLE_CATEGORY[role] ?? 'other';
}

function isBlank(item: PlanItem): boolean {
  return item.text_preview.trim() === '';
}

function visibleItems(items: PlanItem[], showBlank: boolean): PlanItem[] {
  return showBlank ? items : items.filter((item) => !isBlank(item));
}

function makeItemGroup(
  id: GroupId,
  label: string,
  tone: GroupTone,
  rawItems: PlanItem[],
  categoryItems: PlanItem[],
  defaultCollapsed: boolean,
  showBlank: boolean,
): PlanGroup {
  return {
    id,
    label,
    tone,
    items: visibleItems(rawItems, showBlank),
    extraChanges: [],
    totalCount: categoryItems.length,
    changeCount: categoryItems.filter((item) => item.action === 'apply').length,
    hiddenBlankCount: showBlank ? 0 : rawItems.filter(isBlank).length,
    defaultCollapsed,
  };
}

export function buildPlanGroups(plan: PlanResult, filter: PlanFilter, showBlank: boolean): PlanGrouping {
  const items = plan.items ?? [];
  const uncertainItems = items.filter((item) => item.uncertain);
  const nonUncertainItems = items.filter((item) => !item.uncertain);
  const changeItems = nonUncertainItems.filter((item) => item.action === 'apply');
  const doneItems = nonUncertainItems.filter((item) => item.action !== 'apply');
  const extraChanges = plan.extra_changes ?? [];
  const groups: PlanGroup[] = [];

  if (filter === 'uncertain') {
    if (uncertainItems.length > 0) {
      groups.push(
        makeItemGroup(
          'uncertain',
          '待确认角色',
          'amber',
          uncertainItems,
          uncertainItems,
          false,
          showBlank,
        ),
      );
    }
  } else if (filter === 'done') {
    if (doneItems.length > 0) {
      groups.push(
        makeItemGroup('done', '已合规 / 已跳过', 'emerald', doneItems, doneItems, false, showBlank),
      );
    }
  } else {
    if (uncertainItems.length > 0) {
      groups.push(
        makeItemGroup(
          'uncertain',
          '待确认角色',
          'amber',
          uncertainItems,
          uncertainItems,
          false,
          showBlank,
        ),
      );
    }

    if (extraChanges.length > 0) {
      groups.push({
        id: 'extra',
        label: '页面与页眉页脚',
        tone: 'blue',
        items: [],
        extraChanges,
        totalCount: extraChanges.length,
        changeCount: extraChanges.length,
        hiddenBlankCount: 0,
        defaultCollapsed: false,
      });
    }

    for (const def of CATEGORY_DEFS) {
      const rawItems = changeItems.filter((item) => categoryForRole(item.role) === def.id);
      if (rawItems.length === 0) continue;
      const categoryItems = nonUncertainItems.filter((item) => categoryForRole(item.role) === def.id);
      groups.push(
        makeItemGroup(
          def.id,
          def.label,
          def.tone,
          rawItems,
          categoryItems,
          def.defaultCollapsed ?? false,
          showBlank,
        ),
      );
    }

    if (filter === 'all' && doneItems.length > 0) {
      groups.push(
        makeItemGroup('done', '已合规 / 已跳过', 'emerald', doneItems, doneItems, true, showBlank),
      );
    }
  }

  const counts: Record<PlanFilter, number> = {
    uncertain: uncertainItems.length,
    change: items.filter((item) => item.action === 'apply').length,
    all: items.length,
    done: doneItems.length,
  };

  return {
    groups,
    counts,
    hiddenBlankCount: groups.reduce((sum, group) => sum + group.hiddenBlankCount, 0),
    applyCount: plan.summary.to_change ?? 0,
    totalApplyCount: planConfirmCount(plan),
    nothingToDo: planNothingToDo(plan),
  };
}

export function planRowStatus(item: PlanItem): string {
  if (item.uncertain) return `待确认 · ${item.reason}`;
  if (item.action === 'apply') return `将调 ${item.diffs.length} 项`;
  if (item.action === 'already_ok') return '已合规';
  return '已跳过';
}

export function actionText(action: string): string {
  if (action === 'apply') return '将修改';
  if (action === 'already_ok') return '已合规';
  if (action === 'skip') return '已跳过';
  return action;
}

export function formatFieldLabel(key: string): string {
  return FIELD_LABELS[key] ?? key;
}

export function formatSpecValue(key: string, value: unknown): string {
  if (value === null || value === undefined) return '未知';
  if (typeof value === 'string' && value.trim() === '') return '（空）';
  if (key === 'bold') {
    if (typeof value === 'boolean') return value ? '加粗' : '不加粗';
    return String(value);
  }
  if (key === 'page_break_before') {
    return value ? '开启' : '关闭';
  }
  if (key === 'align') return ALIGN_LABELS[String(value)] ?? String(value);
  if (key === 'line_spacing' && typeof value === 'object' && !Array.isArray(value)) {
    const spacing = value as Record<string, unknown>;
    if (spacing.type === 'exact') return `固定值 ${String(spacing.pt)} 磅`;
    if (spacing.type === 'multiple') return `${String(spacing.value)} 倍行距`;
    return '单倍行距';
  }
  if (key === 'outline_level') {
    const level = Number(value);
    if (!Number.isNaN(level)) return level === 10 ? '正文文本' : `${level} 级`;
  }
  if (Array.isArray(value)) return value.map((entry) => String(entry)).join(' / ');
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

export interface ComparisonRow {
  key: string;
  label: string;
  current: string;
  target: string;
  changed: boolean;
}

export function comparisonRows(item: PlanItem): ComparisonRow[] {
  const target = item.target ?? {};
  const changedLabels = new Set((item.diffs ?? []).map(diffLabel));
  return Object.keys(target).map((key) => {
    const label = formatFieldLabel(key);
    const current = formatSpecValue(key, item.current?.[key]);
    const targetValue = formatSpecValue(key, target[key]);
    return {
      key,
      label,
      current,
      target: targetValue,
      changed: changedLabels.has(label) || current !== targetValue,
    };
  });
}

export function groupedRoleOptions(roles: RoleOption[]): RoleOptionGroup[] {
  const byValue = new Map(roles.map((role) => [role.value, role]));
  const groups: RoleOptionGroup[] = [];
  const common = COMMON_ROLE_ORDER.map((value) => byValue.get(value)).filter(
    (role): role is RoleOption => Boolean(role),
  );
  if (common.length > 0) groups.push({ label: '常用角色', options: common });

  const special = SPECIAL_ROLE_ORDER.map((value) => byValue.get(value)).filter(
    (role): role is RoleOption => Boolean(role),
  );
  if (special.length > 0) groups.push({ label: '论文与特殊角色', options: special });

  const skip = byValue.get('skip');
  if (skip) groups.push({ label: '不处理', options: [skip] });

  const known = new Set([...COMMON_ROLE_ORDER, ...SPECIAL_ROLE_ORDER, 'skip']);
  const rest = roles.filter((role) => !known.has(role.value));
  if (rest.length > 0) groups.push({ label: '其他角色', options: rest });
  return groups;
}

export function roleOptionLabel(role: RoleOption): string {
  return role.value === 'skip' ? '跳过此段' : role.label;
}

export function roleLabelFor(roles: RoleOption[], value: string): string {
  const role = roles.find((item) => item.value === value);
  return role ? roleOptionLabel(role) : value;
}

export function textPrefixPattern(text: string): string {
  const value = text.trim();
  if (/^\d+[.、]/.test(value)) return 'number';
  if (/^[一二三四五六七八九十百]+、/.test(value)) return 'cn-number';
  if (/^[（(][一二三四五六七八九十百]+[）)]/.test(value)) return 'cn-paren';
  if (/^[（(]\d+[）)]/.test(value)) return 'paren-number';
  if (/^[•●○▪◆·]/.test(value)) return 'bullet';
  return '';
}

export function similarUncertainItems(items: PlanItem[], target: PlanItem): PlanItem[] {
  const pattern = textPrefixPattern(target.text_preview);
  return items.filter((item) => {
    if (!item.uncertain) return false;
    if (item.para_index === target.para_index) return true;
    if (item.role === target.role) return true;
    return pattern !== '' && textPrefixPattern(item.text_preview) === pattern;
  });
}

export function diffLabel(diff: string): string {
  const index = diff.search(/[:：]/);
  return index > 0 ? diff.slice(0, index).trim() : diff.trim();
}

export function summarizeReport(report: CheckReport): ReportSummaryView {
  const roleMap = new Map<string, CheckReport['noncompliant']>();
  const issueCounts = new Map<string, number>();

  for (const item of report.noncompliant) {
    const current = roleMap.get(item.role) ?? [];
    current.push(item);
    roleMap.set(item.role, current);
    const labelsInItem = new Set<string>();
    for (const diff of item.diffs ?? []) {
      const label = diffLabel(diff);
      if (label) labelsInItem.add(label);
    }
    for (const label of labelsInItem) {
      issueCounts.set(label, (issueCounts.get(label) ?? 0) + 1);
    }
  }

  const roleGroups: ReportRoleSummary[] = Array.from(roleMap.entries())
    .map(([role, items]) => {
      const localCounts = new Map<string, number>();
      for (const item of items) {
        for (const diff of item.diffs ?? []) {
          const label = diffLabel(diff);
          if (!label) continue;
          localCounts.set(label, (localCounts.get(label) ?? 0) + 1);
        }
      }
      return {
        role,
        roleLabel: items[0]?.role_label || role,
        count: items.length,
        issues: Array.from(localCounts.entries())
          .map(([label, count]) => ({ label, count }))
          .sort((left, right) => right.count - left.count || left.label.localeCompare(right.label)),
        items,
      };
    })
    .sort((left, right) => right.count - left.count || left.roleLabel.localeCompare(right.roleLabel, 'zh-CN'));

  const issueGroups = Array.from(issueCounts.entries())
    .map(([label, count]) => ({ label, count }))
    .sort((left, right) => right.count - left.count || left.label.localeCompare(right.label));

  const uncertainRoleLabels = Array.from(new Set(report.uncertain.map((item) => item.role_label)));
  const fixableCount =
    (report.summary.noncompliant_paras ?? 0) +
    (report.summary.noncompliant_tables ?? 0) +
    (report.extra_changes?.length ?? 0);
  const uncertainCount = report.summary.uncertain_paras ?? 0;
  const isClean = fixableCount === 0 && uncertainCount === 0;

  let primaryAction: ReportSummaryView['primaryAction'] = 'none';
  let primaryLabel = '无需修复';
  if (fixableCount > 0) {
    primaryAction = 'fix';
    primaryLabel = `修复 ${fixableCount} 处不合规`;
  } else if (uncertainCount > 0) {
    primaryAction = 'preview';
    primaryLabel = '生成修复预览';
  }

  return {
    roleGroups,
    issueGroups,
    uncertainRoleLabels,
    fixableCount,
    isClean,
    primaryAction,
    primaryLabel,
  };
}
