export interface OpenDoc {
  key: string;
  name: string;
  full_name: string;
  path: string;
  saved: boolean;
  kind: 'wps' | 'word' | string;
  app_path: string;
  hwnd: number;
  z_order: number;
}

export interface PresetItem {
  id: string;
  name: string;
  builtin: boolean;
  file_stem?: string;
}

export type PresetData = Record<string, unknown>;

export interface PresetSourceMeta {
  source_file_name?: string;
  created_from?: string;
  style_sources?: Record<string, string>;
  [key: string]: unknown;
}

export interface RoleOption {
  value: string;
  label: string;
}

export interface PlanItem {
  para_index: number;
  text_preview: string;
  role: string;
  role_label: string;
  uncertain: boolean;
  reason: string;
  current: Record<string, unknown>;
  target: Record<string, unknown>;
  diffs: string[];
  action: 'apply' | 'skip' | 'already_ok' | string;
  fingerprint: [number, string];
}

export interface PlanSummary {
  para_total: number;
  to_change: number;
  already_ok: number;
  skipped: number;
  uncertain: number;
  scope: string;
  tables_total?: number;
  tables_to_change?: number;
}

export interface PlanResult {
  scope: string;
  para_count: number;
  fingerprints: [number, string][];
  items: PlanItem[];
  summary: PlanSummary;
  extra_changes?: string[];
  font_warnings?: string[];
}

export interface CheckReport {
  doc_name: string;
  kind: string;
  scope: string;
  generated_at: string;
  summary: {
    para_total: number;
    noncompliant_paras: number;
    already_ok: number;
    uncertain_paras: number;
    tables_total: number;
    noncompliant_tables: number;
  };
  noncompliant: {
    para_index: number;
    role: string;
    role_label: string;
    text_preview: string;
    diffs: string[];
    uncertain: boolean;
  }[];
  uncertain: {
    para_index: number;
    role: string;
    role_label: string;
    text_preview: string;
    reason: string;
  }[];
  extra_changes: string[];
  warnings: string[];
  thesis_audit?: ThesisAuditReport;
}

export interface ThesisAuditItem {
  id: number;
  label: string;
  status: 'ok' | 'attention' | 'missing' | string;
  issues: string[];
  notes: string[];
}

export interface ThesisAuditReport {
  title: string;
  summary: { ok: number; attention: number; missing: number };
  items: ThesisAuditItem[];
  disclaimer: string;
}

export interface StyleCandidate {
  style_id: string;
  name: string;
  suggested_role: string;
  has_format: boolean;
  usage_count?: number;
  sample_text?: string;
}

export interface ExtractionTemplateFields {
  page?: Record<string, unknown>;
  header?: Record<string, unknown> | null;
  page_number?: Record<string, unknown> | null;
}

export interface Extraction {
  source_file: string;
  preset_draft: Record<string, unknown> & { name: string };
  preset_yaml: string;
  style_candidates: StyleCandidate[];
  role_specs_by_style: Record<string, Record<string, unknown>>;
  default_roles: Record<string, Record<string, unknown>>;
  extracted: string[];
  missing: string[];
  style_notes?: Record<string, string[]>;
  missing_fonts_by_style?: Record<string, string[]>;
  template_fields?: ExtractionTemplateFields;
}

export interface ApplyResult {
  modified_paras: number;
  modified_tables: number;
  warnings: string[];
  backup_path: string;
  message: string;
}

export interface BootstrapData {
  version: string;
  presets: PresetItem[];
  docs: OpenDoc[];
  settings: Record<string, unknown>;
  roles: RoleOption[];
  scope_labels: Record<string, string>;
  field_labels: Record<string, string>;
  align_labels: Record<string, string>;
}

export interface BackupItem {
  id: string;
  doc_name: string;
  file_name: string;
  file_path: string;
  ext: string;
  created_at: string;
  sort_ts: number;
  size_bytes: number;
  source_path: string | null;
  source_exists: boolean;
  has_meta: boolean;
}

export interface BackupSummary {
  count: number;
  total_bytes: number;
  path: string;
}

export interface BackupDeleteFailed {
  id: string;
  name: string;
  reason: string;
}

export interface SettingsOverview {
  settings: {
    on_top: boolean;
    auto_check_update: boolean;
  };
  backup: {
    count: number;
    total_bytes: number;
    path: string;
  };
  paths: {
    presets_dir: string;
    backups_dir: string;
    logs_dir: string;
  };
  version: string;
  publisher: string;
  repo_url: string;
  frozen: boolean;
}

export interface UpdateState {
  status: 'idle' | 'checking' | 'downloading' | 'ready' | 'up_to_date' | 'error' | string;
  current_version: string;
  version: string;
  notes: string;
  published_at: string;
  path: string;
  filename: string;
  size: number;
  sha256: string;
  error: string;
  message: string;
  last_checked: number;
  dismissed: boolean;
  can_install: boolean;
  pending_on_exit: boolean;
  frozen: boolean;
}

export type ScopeKey = 'all' | 'font' | 'paragraph' | 'heading' | 'header_footer' | 'table';

export type DataDirKind = 'presets' | 'backups' | 'logs';

export interface BatchCheckDetail {
  para_index: number;
  role: string;
  role_label: string;
  text_preview: string;
  diffs: string[];
}

export interface BatchCheck {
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

export interface BatchFileResult {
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

export interface BatchResult {
  status: string;
  mode: 'apply' | 'check';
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

export interface BatchStatusResponse {
  ok: boolean;
  batch_id: string;
  status: 'running' | 'done' | 'cancelled' | 'error';
  mode: 'apply' | 'check';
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

export type BusyAction = '' | 'plan' | 'apply' | 'check' | 'template' | 'export' | 'override';

export const SCOPE_OPTIONS: { value: ScopeKey; label: string; hint: string }[] = [
  { value: 'all', label: '全部格式', hint: '字体、段落、标题层级、页眉页脚与表格' },
  { value: 'font', label: '只做字体', hint: '仅调整中/西文字体、字号与加粗' },
  { value: 'paragraph', label: '只做段落', hint: '仅调整对齐、行距、缩进与段间距' },
  { value: 'heading', label: '标题层级', hint: '仅调整大纲级别（导航窗格层级）' },
  { value: 'header_footer', label: '页眉页脚', hint: '仅处理页眉文字与页脚页码' },
  { value: 'table', label: '只做表格', hint: '仅调整表格框线、表头重复与表内文字' },
];

declare global {
  interface Window {
    pywebview?: {
      api: Record<string, (...args: unknown[]) => Promise<unknown>>;
    };
  }
}
