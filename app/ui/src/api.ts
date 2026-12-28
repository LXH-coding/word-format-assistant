import type {
  ApplyResult,
  BackupDeleteFailed,
  BackupItem,
  BackupSummary,
  BatchStatusResponse,
  BootstrapData,
  CheckReport,
  DataDirKind,
  Extraction,
  OpenDoc,
  PlanResult,
  PresetData,
  PresetItem,
  PresetSourceMeta,
  ScopeKey,
  SettingsOverview,
  UpdateState,
} from './types';

/** 与 app/main.py::Api 一一对应的界面桥接契约（方法名 → 参数元组 / 响应体）。 */
export interface ApiContract {
  get_bootstrap: { args: []; result: BootstrapData };
  list_documents: { args: []; result: { docs: OpenDoc[] } };
  get_plan: {
    args: [docKey: string, presetId: string, scope: string, overrides: Record<string, string>];
    result: { plan: PlanResult; preset_name: string };
  };
  run_check: {
    args: [docKey: string, presetId: string, scope: string, overrides: Record<string, string>];
    result: { report: CheckReport };
  };
  apply_format: {
    args: [
      docKey: string,
      presetId: string,
      scope: string,
      overrides: Record<string, string>,
      planResult: PlanResult,
      docName: string,
    ];
    result: { result: ApplyResult };
  };
  export_report_dialog: {
    args: [report: CheckReport];
    result: { cancelled?: boolean; path?: string };
  };
  pick_template: { args: []; result: { path?: string } };
  pick_folder: { args: []; result: { path?: string } };
  start_batch: {
    args: [folder: string, presetId: string, mode: 'apply' | 'check', scope: ScopeKey];
    result: { batch_id: string; status: string; source_dir: string; out_dir: string };
  };
  get_batch_status: { args: [batchId: string]; result: BatchStatusResponse };
  cancel_batch: { args: [batchId: string]; result: { cancelled: boolean; status: string } };
  extract_template: {
    args: [path: string, basePresetId: string | null];
    result: { extraction: Extraction };
  };
  rebase_extraction: {
    args: [extraction: Extraction, basePresetId: string];
    result: { extraction: Extraction };
  };
  preview_mapping: {
    args: [extraction: Extraction, mapping: Record<string, string>, name: string];
    result: { preset: Record<string, unknown> };
  };
  save_custom_preset: {
    args: [extraction: Extraction, mapping: Record<string, string>, name: string];
    result: { saved: PresetItem; presets: PresetItem[] };
  };
  save_imported_preset: {
    args: [draft: PresetData, sourceMeta: PresetSourceMeta | null];
    result: { saved: PresetItem; presets: PresetItem[] };
  };
  get_preset_detail: {
    args: [presetId: string];
    result: { preset: PresetData; path: string; builtin: boolean };
  };
  update_custom_preset: {
    args: [presetId: string, draft: PresetData];
    result: { preset: PresetData; presets: PresetItem[]; path?: string };
  };
  import_preset_file: {
    args: [];
    result: { cancelled?: boolean; saved?: PresetItem; presets?: PresetItem[] };
  };
  export_custom_preset: {
    args: [presetId: string];
    result: { cancelled?: boolean; path?: string };
  };
  set_sidebar_open: { args: [openFlag: boolean]; result: { sidebar_open?: boolean } };
  set_workspace_expanded: { args: [expanded: boolean]; result: { workspace_expanded?: boolean } };
  set_on_top: { args: [onTop: boolean]; result: Record<string, never> };
  save_last_preset: { args: [presetId: string]; result: Record<string, never> };
  get_settings_overview: { args: []; result: SettingsOverview };
  set_auto_check_update: { args: [enabled: boolean]; result: { auto_check_update: boolean } };
  delete_custom_preset: { args: [presetId: string]; result: { presets: PresetItem[] } };
  open_data_dir: { args: [kind: DataDirKind]; result: { path: string } };
  list_backups: { args: []; result: { backups: BackupItem[]; summary: BackupSummary } };
  delete_backups: {
    args: [ids: string[]];
    result: {
      deleted: number;
      failed: BackupDeleteFailed[];
      backups: BackupItem[];
      summary: BackupSummary;
    };
  };
  reveal_backup: { args: [backupId: string]; result: { path?: string } };
  open_backup: { args: [backupId: string]; result: { path?: string } };
  reveal_source_doc: { args: [backupId: string]; result: { path?: string } };
  get_update_state: { args: []; result: { state: UpdateState } };
  check_update: { args: []; result: { state: UpdateState } };
  install_update_now: { args: []; result: { state: UpdateState; closing?: boolean } };
  install_update_on_exit: {
    args: [];
    result: { state: UpdateState; message: string; pending_on_exit?: boolean };
  };
  dismiss_update: { args: []; result: { state: UpdateState } };
}

export type ApiMethod = keyof ApiContract;
export type ApiResult<M extends ApiMethod> = ApiContract[M]['result'];

function rawCall<T>(method: string, args: unknown[]): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const api = window.pywebview?.api as Record<string, (...a: unknown[]) => Promise<T>> | undefined;
    if (!api || typeof api[method] !== 'function') {
      reject(new Error('界面桥接尚未就绪，请稍候重试'));
      return;
    }
    Promise.resolve(api[method](...args)).then(resolve).catch((err: unknown) => {
      reject(err instanceof Error ? err : new Error(String(err)));
    });
  });
}

export async function callApi<M extends ApiMethod>(
  method: M,
  ...args: ApiContract[M]['args']
): Promise<ApiResult<M>> {
  const res = (await rawCall<ApiResult<M>>(method, args)) as { ok?: boolean; error?: string } & ApiResult<M>;
  if (res && typeof res === 'object' && res.ok === false) {
    throw new Error(res.error || '操作失败');
  }
  return res;
}
