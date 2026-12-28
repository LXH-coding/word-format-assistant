import { useEffect, useMemo, useRef, useState } from 'react';
import { callApi } from '../api';
import type { PresetData, PresetItem, RoleOption } from '../types';
import { cloneJson } from '../utils';
import { IconX, Spinner } from '../icons';
import PresetEditor, { validatePresetDraft } from './PresetEditor';

type ConfirmState =
  | { kind: 'discard'; action: () => void }
  | { kind: 'delete'; preset: PresetItem }
  | null;

interface PresetWorkbenchProps {
  presets: PresetItem[];
  currentPresetId: string;
  roles: RoleOption[];
  busy: boolean;
  initialPresetId?: string;
  closeRequestTick: number;
  onClose: () => void;
  onPresetsChange: (presets: PresetItem[]) => void;
  onUsePreset: (id: string, notice?: string) => void;
  onCurrentPresetEdited: (id: string) => void;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function pickInitialPreset(presets: PresetItem[], initialPresetId?: string, currentPresetId?: string): string {
  const ids = presets.map((item) => item.id);
  if (initialPresetId && ids.includes(initialPresetId)) return initialPresetId;
  if (currentPresetId && ids.includes(currentPresetId)) return currentPresetId;
  const custom = presets.find((item) => !item.builtin);
  if (custom) return custom.id;
  return presets[0]?.id || '';
}

export default function PresetWorkbench({
  presets,
  currentPresetId,
  roles,
  busy,
  initialPresetId,
  closeRequestTick,
  onClose,
  onPresetsChange,
  onUsePreset,
  onCurrentPresetEdited,
}: PresetWorkbenchProps) {
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState(() =>
    pickInitialPreset(presets, initialPresetId, currentPresetId),
  );
  const [detailPath, setDetailPath] = useState('');
  const [detailBuiltin, setDetailBuiltin] = useState(false);
  const [draft, setDraft] = useState<PresetData | null>(null);
  const [baselineJson, setBaselineJson] = useState('');
  const [detailLoading, setDetailLoading] = useState(false);
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [editorKey, setEditorKey] = useState(0);
  const requestSeq = useRef(0);
  const mountedRef = useRef(true);

  const working = busy || Boolean(pending);
  const dirty = Boolean(draft && JSON.stringify(draft) !== baselineJson);
  const validationErrors = useMemo(() => (draft ? validatePresetDraft(draft) : {}), [draft]);
  const hasValidationErrors = Object.keys(validationErrors).length > 0;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const loadDetail = async (id: string) => {
    if (!id) {
      setSelectedId('');
      setDraft(null);
      setBaselineJson('');
      setDetailPath('');
      setDetailBuiltin(false);
      return;
    }
    const seq = ++requestSeq.current;
    setDetailLoading(true);
    setError('');
    try {
      const res = await callApi('get_preset_detail', id);
      if (!mountedRef.current || seq !== requestSeq.current) return;
      const preset = cloneJson(res.preset);
      setSelectedId(id);
      setDraft(preset);
      setBaselineJson(JSON.stringify(preset));
      setDetailPath(res.path || '');
      setDetailBuiltin(Boolean(res.builtin));
      setEditorKey((current) => current + 1);
    } catch (err) {
      if (!mountedRef.current || seq !== requestSeq.current) return;
      setError(errorMessage(err));
      setDraft(null);
      setBaselineJson('');
    } finally {
      if (mountedRef.current && seq === requestSeq.current) setDetailLoading(false);
    }
  };

  useEffect(() => {
    const initial = pickInitialPreset(presets, initialPresetId, currentPresetId);
    if (initial) void loadDetail(initial);
    // 仅在挂载时加载初始预设，后续切换由点击/操作显式触发。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const requestDiscard = (action: () => void) => {
    if (dirty) setConfirm({ kind: 'discard', action });
    else action();
  };

  const attemptClose = () => {
    if (working) return;
    if (dirty) setConfirm({ kind: 'discard', action: onClose });
    else onClose();
  };

  useEffect(() => {
    if (closeRequestTick === 0) return;
    if (confirm) {
      setConfirm(null);
      return;
    }
    attemptClose();
    // 只在 App 发出关闭请求时处理，使用当次渲染最新状态。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [closeRequestTick]);

  const duplicatePreset = (item: PresetItem) => {
    if (working) return;
    requestDiscard(() => {
      void (async () => {
        setPending('duplicate');
        setError('');
        setNotice('');
        try {
          let sourcePreset: PresetData;
          if (item.id === selectedId && draft && !dirty) {
            sourcePreset = cloneJson(draft);
          } else {
            const detail = await callApi('get_preset_detail', item.id);
            sourcePreset = cloneJson(detail.preset);
          }
          const rawName =
            typeof sourcePreset.name === 'string' && sourcePreset.name.trim()
              ? sourcePreset.name.trim()
              : item.name;
          sourcePreset.name = `${rawName.length > 77 ? rawName.slice(0, 77) : rawName} 副本`;
          const res = await callApi('save_imported_preset', sourcePreset, null);
          if (!mountedRef.current) return;
          onPresetsChange(res.presets || []);
          await loadDetail(res.saved.id);
          if (mountedRef.current) {
            setNotice(`已另存为「${res.saved.name}」，点击「使用」可切换为当前预设`);
          }
        } catch (err) {
          if (mountedRef.current) setError(errorMessage(err));
        } finally {
          if (mountedRef.current) setPending('');
        }
      })();
    });
  };

  const handleSave = async () => {
    if (!draft || detailBuiltin || working || hasValidationErrors) return;
    setPending('save');
    setError('');
    setNotice('');
    try {
      const res = await callApi('update_custom_preset', selectedId, draft);
      if (!mountedRef.current) return;
      const saved = cloneJson(res.preset);
      onPresetsChange(res.presets || []);
      setDraft(saved);
      setBaselineJson(JSON.stringify(saved));
      if (res.path) setDetailPath(res.path);
      if (selectedId === currentPresetId) {
        onCurrentPresetEdited(selectedId);
        setNotice('当前预设已修改，请重新生成清单');
      } else {
        setNotice('已保存修改');
      }
    } catch (err) {
      if (mountedRef.current) setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setPending('');
    }
  };

  const handleImportYaml = () => {
    if (working) return;
    requestDiscard(() => {
      void (async () => {
        setPending('import');
        setError('');
        setNotice('');
        try {
          const res = await callApi('import_preset_file');
          if (!mountedRef.current || res.cancelled) return;
          const nextPresets = res.presets || [];
          onPresetsChange(nextPresets);
          if (res.saved) {
            await loadDetail(res.saved.id);
            if (mountedRef.current) {
              setNotice(`已导入为自定义预设「${res.saved.name}」，点击「使用」可切换`);
            }
          }
        } catch (err) {
          if (mountedRef.current) setError(errorMessage(err));
        } finally {
          if (mountedRef.current) setPending('');
        }
      })();
    });
  };

  const handleExport = async (item: PresetItem) => {
    if (working) return;
    setPending('export');
    setError('');
    setNotice('');
    try {
      const res = await callApi('export_custom_preset', item.id);
      if (!mountedRef.current) return;
      if (res.path) setNotice(`已导出预设 YAML：${res.path}`);
    } catch (err) {
      if (mountedRef.current) setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setPending('');
    }
  };

  const executeDelete = (item: PresetItem) => {
    if (working) return;
    setPending('delete');
    setError('');
    setNotice('');
    void (async () => {
      try {
        const res = await callApi('delete_custom_preset', item.id);
        if (!mountedRef.current) return;
        const nextPresets = res.presets || [];
        onPresetsChange(nextPresets);
        let fallbackId = '';
        if (item.id === currentPresetId) {
          fallbackId =
            nextPresets.find((preset) => preset.id === 'office_common')?.id ||
            nextPresets[0]?.id ||
            '';
          const fallbackName =
            nextPresets.find((preset) => preset.id === fallbackId)?.name || fallbackId;
          onUsePreset(
            fallbackId,
            fallbackId
              ? `当前预设已删除，已切换为「${fallbackName}」`
              : '当前预设已删除',
          );
        }
        const nextSelected =
          (fallbackId && nextPresets.some((preset) => preset.id === fallbackId) && fallbackId) ||
          (selectedId !== item.id && nextPresets.some((preset) => preset.id === selectedId)
            ? selectedId
            : nextPresets.find((preset) => preset.id !== item.id)?.id || '');
        await loadDetail(nextSelected);
        if (mountedRef.current) setNotice(`已删除自定义预设「${item.name}」`);
      } catch (err) {
        if (mountedRef.current) setError(errorMessage(err));
      } finally {
        if (mountedRef.current) setPending('');
      }
    })();
  };

  const handleOpenDir = async () => {
    if (working) return;
    setPending('open');
    setError('');
    try {
      await callApi('open_data_dir', 'presets');
    } catch (err) {
      if (mountedRef.current) setError(errorMessage(err));
    } finally {
      if (mountedRef.current) setPending('');
    }
  };

  const nameCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const preset of presets) {
      counts.set(preset.name, (counts.get(preset.name) || 0) + 1);
    }
    return counts;
  }, [presets]);

  const shortTag = (preset: PresetItem) => {
    const raw = preset.file_stem || preset.id.replace(/^customfile__/, '');
    return raw.slice(-4);
  };

  const filtered = presets.filter((preset) => {
    const term = search.trim().toLowerCase();
    if (!term) return true;
    return (
      preset.name.toLowerCase().includes(term) ||
      preset.id.toLowerCase().includes(term) ||
      (preset.file_stem || '').toLowerCase().includes(term)
    );
  });
  const customPresets = filtered.filter((preset) => !preset.builtin);
  const builtinPresets = filtered.filter((preset) => preset.builtin);
  const selectedItem = presets.find((preset) => preset.id === selectedId);
  const fileStem = selectedItem?.file_stem || selectedItem?.id;

  const renderListGroup = (title: string, items: PresetItem[], readonlyGroup: boolean) => (
    <div className="space-y-1.5">
      <div className="px-1 text-[10.5px] font-semibold tracking-wide text-slate-500">
        {title}
        <span className="ml-1 font-normal text-slate-400">{items.length}</span>
      </div>
      {items.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50/60 px-2.5 py-3 text-center text-[10.5px] text-slate-400">
          {search.trim() ? '无匹配预设' : readonlyGroup ? '暂无内置预设' : '暂无自定义预设'}
        </div>
      ) : (
        items.map((item) => {
          const current = item.id === currentPresetId;
          const selected = item.id === selectedId;
          const duplicateName = (nameCounts.get(item.name) || 0) > 1;
          return (
            <div
              key={item.id}
              data-testid={`preset-item-${item.id}`}
              onClick={() => {
                if (working || detailLoading || item.id === selectedId) return;
                requestDiscard(() => void loadDetail(item.id));
              }}
              className={`cursor-pointer rounded-xl border px-2.5 py-2 transition ${
                selected
                  ? 'border-blue-200 bg-blue-50/70'
                  : 'border-slate-200/80 bg-white hover:border-slate-300 hover:bg-slate-50/70'
              }`}
            >
              <div className="flex items-start gap-1.5">
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[11.5px] font-medium text-slate-800" title={item.name}>
                    {item.name}
                    {duplicateName && (
                      <span className="ml-1 rounded bg-slate-100 px-1 py-0.5 font-mono text-[9px] text-slate-500">
                        #{shortTag(item)}
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 truncate font-mono text-[9.5px] text-slate-400" title={item.id}>
                    {item.id}
                  </div>
                </div>
                {current && (
                  <span className="shrink-0 rounded-full bg-blue-100 px-1.5 py-0.5 text-[9.5px] font-medium text-blue-700">
                    当前使用
                  </span>
                )}
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-1">
                {!current && (
                  <button
                    type="button"
                    disabled={working}
                    onClick={(event) => {
                      event.stopPropagation();
                      if (working) return;
                      onUsePreset(item.id);
                      setNotice(`已切换当前预设为「${item.name}」`);
                    }}
                    className="rounded-md px-1.5 py-0.5 text-[10px] font-medium text-blue-600 transition hover:bg-blue-50 disabled:opacity-40"
                  >
                    使用
                  </button>
                )}
                <button
                  type="button"
                  disabled={working}
                  onClick={(event) => {
                    event.stopPropagation();
                    duplicatePreset(item);
                  }}
                  className="rounded-md px-1.5 py-0.5 text-[10px] text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
                >
                  {item.builtin ? '另存为自定义预设' : '另存副本'}
                </button>
                <button
                  type="button"
                  disabled={working}
                  onClick={(event) => {
                    event.stopPropagation();
                    void handleExport(item);
                  }}
                  className="rounded-md px-1.5 py-0.5 text-[10px] text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
                >
                  导出
                </button>
                {!item.builtin && (
                  <button
                    type="button"
                    disabled={working}
                    onClick={(event) => {
                      event.stopPropagation();
                      setConfirm({ kind: 'delete', preset: item });
                    }}
                    className="rounded-md px-1.5 py-0.5 text-[10px] text-red-500 transition hover:bg-red-50 hover:text-red-700 disabled:opacity-40"
                  >
                    删除
                  </button>
                )}
              </div>
            </div>
          );
        })
      )}
    </div>
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-3">
      <div
        data-testid="preset-workbench"
        role="dialog"
        aria-modal="true"
        aria-labelledby="preset-workbench-title"
        className="relative flex h-[92vh] max-h-[92vh] w-full max-w-[900px] flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_24px_64px_rgba(24,24,27,0.22)]"
      >
        <header className="flex flex-none items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
          <h2 id="preset-workbench-title" className="text-[14px] font-semibold tracking-tight text-slate-900">
            预设管理
          </h2>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              data-testid="preset-import-yaml"
              disabled={working}
              onClick={handleImportYaml}
              className="inline-flex h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-medium text-slate-700 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              导入 YAML
            </button>
            <button
              type="button"
              disabled={working}
              onClick={() => void handleOpenDir()}
              className="inline-flex h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-[11px] font-medium text-slate-600 transition hover:border-slate-300 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              在文件夹中打开
            </button>
            <button
              type="button"
              aria-label="关闭预设管理"
              disabled={working}
              onClick={attemptClose}
              className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40"
            >
              <IconX className="h-4 w-4" />
            </button>
          </div>
        </header>

        {(error || notice) && (
          <div className="flex-none space-y-1.5 px-4 py-2">
            {error && (
              <div
                data-testid="preset-workbench-error"
                className="flex items-start gap-2 rounded-lg bg-red-50 px-2.5 py-2 text-[10.5px] leading-relaxed text-red-700"
              >
                <span className="min-w-0 flex-1 break-words">{error}</span>
                <button type="button" aria-label="关闭错误提示" onClick={() => setError('')}>
                  <IconX className="h-3 w-3" />
                </button>
              </div>
            )}
            {notice && (
              <div
                data-testid="preset-workbench-notice"
                className="flex items-start gap-2 rounded-lg border border-emerald-200/70 bg-emerald-50/80 px-2.5 py-2 text-[10.5px] leading-relaxed text-emerald-800"
              >
                <span className="selectable min-w-0 flex-1 break-words">{notice}</span>
                <button type="button" aria-label="关闭提示" onClick={() => setNotice('')}>
                  <IconX className="h-3 w-3" />
                </button>
              </div>
            )}
          </div>
        )}

        <div className="flex min-h-0 flex-1 overflow-hidden">
          <aside className="flex w-[280px] shrink-0 flex-col border-r border-slate-200/80 bg-[#f6f6f7]">
            <div className="flex-none p-3 pb-2">
              <div className="relative">
                <input
                  type="search"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="搜索预设名称或 ID"
                  className="control-field h-8 w-full px-2.5 text-[11px] text-slate-700 outline-none placeholder:text-slate-400"
                />
              </div>
            </div>
            <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 pb-3">
              {renderListGroup('自定义预设', customPresets, false)}
              {renderListGroup('内置预设（只读）', builtinPresets, true)}
            </div>
          </aside>

          <section className="flex min-w-0 flex-1 flex-col bg-white">
            <div className="flex min-h-0 flex-1 flex-col">
              {detailLoading ? (
                <div className="flex flex-1 items-center justify-center gap-2 text-[11px] text-slate-500">
                  <Spinner className="h-3.5 w-3.5" />
                  正在读取预设配置…
                </div>
              ) : draft ? (
                <>
                  <div className="flex flex-none items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
                    <div className="min-w-0">
                      <div className="truncate text-[12px] font-semibold text-slate-800">
                        {typeof draft.name === 'string' ? draft.name : selectedItem?.name || '未命名预设'}
                      </div>
                      <div className="mt-0.5 text-[10px] text-slate-500">
                        {detailBuiltin ? '内置预设（只读）' : '自定义预设'}
                        {dirty ? ' · 有未保存修改' : ''}
                      </div>
                    </div>
                    {detailBuiltin && (
                      <button
                        type="button"
                        data-testid="preset-save-as"
                        disabled={working}
                        onClick={() => selectedItem && duplicatePreset(selectedItem)}
                        className="shrink-0 rounded-lg bg-blue-600 px-3 py-1.5 text-[11px] font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                      >
                        另存为自定义预设
                      </button>
                    )}
                  </div>
                  {detailBuiltin && (
                    <div className="flex-none border-b border-amber-100 bg-amber-50/80 px-4 py-2 text-[10.5px] leading-relaxed text-amber-800">
                      内置预设不可直接修改，点击「另存为自定义预设」后可编辑。
                    </div>
                  )}
                  <PresetEditor
                    key={editorKey}
                    draft={draft}
                    onChange={(next) => {
                      setDraft(next);
                      setNotice('');
                    }}
                    readOnly={detailBuiltin}
                    roles={roles}
                    presetId={selectedId}
                    fileStem={fileStem}
                    path={detailPath}
                  />
                </>
              ) : (
                <div className="flex flex-1 items-center justify-center text-[11px] text-slate-500">
                  请选择左侧预设查看详情
                </div>
              )}
            </div>

            {draft && !detailBuiltin && (
              <div className="flex flex-none items-center justify-between gap-2 border-t border-slate-200/80 bg-white px-4 py-2.5">
                <div className="min-w-0 text-[10.5px] leading-relaxed text-slate-500">
                  {hasValidationErrors ? (
                    <span className="text-red-600">请先修正表单中标红的错误后再保存</span>
                  ) : dirty ? (
                    '修改尚未保存'
                  ) : (
                    '当前没有未保存修改'
                  )}
                </div>
                <button
                  type="button"
                  data-testid="preset-save"
                  disabled={working || !dirty || hasValidationErrors}
                  onClick={() => void handleSave()}
                  className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 text-[11.5px] font-semibold text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                >
                  {pending === 'save' && <Spinner className="h-3 w-3" />}
                  保存修改
                </button>
              </div>
            )}
          </section>
        </div>

        {confirm && (
          <div className="absolute inset-0 z-10 flex items-center justify-center bg-slate-950/25 p-4">
            <div
              role="alertdialog"
              aria-modal="true"
              className="w-full max-w-[360px] rounded-2xl border border-slate-200 bg-white p-4 shadow-[0_20px_48px_rgba(24,24,27,0.2)]"
            >
              {confirm.kind === 'discard' ? (
                <>
                  <h3 className="text-[13px] font-semibold text-slate-900">有未保存的修改，确定放弃吗？</h3>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
                    当前预设的修改尚未保存，放弃后无法恢复。
                  </p>
                  <div className="mt-3 flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setConfirm(null)}
                      className="h-8 rounded-lg border border-slate-200 bg-white px-3 text-[11.5px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      继续编辑
                    </button>
                    <button
                      type="button"
                      data-testid="preset-discard-confirm"
                      onClick={() => {
                        const action = confirm.action;
                        setConfirm(null);
                        action();
                      }}
                      className="h-8 rounded-lg bg-red-600 px-3 text-[11.5px] font-semibold text-white hover:bg-red-700"
                    >
                      放弃修改
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <h3 className="text-[13px] font-semibold text-slate-900">
                    删除自定义预设「{confirm.preset.name}」？
                  </h3>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
                    删除后该预设 YAML 文件将从自定义预设目录移除，无法恢复。内置预设不受影响。
                  </p>
                  <div className="mt-3 flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setConfirm(null)}
                      className="h-8 rounded-lg border border-slate-200 bg-white px-3 text-[11.5px] font-medium text-slate-700 hover:bg-slate-50"
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      data-testid="preset-delete-confirm"
                      disabled={working}
                      onClick={() => {
                        const item = confirm.preset;
                        setConfirm(null);
                        executeDelete(item);
                      }}
                      className="h-8 rounded-lg bg-red-600 px-3 text-[11.5px] font-semibold text-white hover:bg-red-700 disabled:opacity-50"
                    >
                      确认删除
                    </button>
                  </div>
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
