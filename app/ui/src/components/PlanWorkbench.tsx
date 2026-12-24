import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { PlanItem, PlanResult, RoleOption } from '../types';
import {
  actionText,
  buildPlanGroups,
  defaultPlanFilter,
  planRowStatus,
  similarUncertainItems,
  type GroupTone,
  type PlanFilter,
  type PlanGroup,
  type PlanGrouping,
} from '../planGroups';
import {
  IconArrowLeft,
  IconCheckCircle,
  IconChevronRight,
  IconShield,
  IconTable,
} from '../icons';
import FormatCompare from './FormatCompare';
import RoleSelect from './RoleSelect';

interface PlanWorkbenchProps {
  plan: PlanResult;
  roles: RoleOption[];
  overrides: Record<string, string>;
  busy: boolean;
  wideMode: boolean;
  onChangeRoles: (updates: Record<string, string>) => Promise<boolean>;
  onResetOverrides: () => Promise<boolean>;
}

const GROUP_PAGE_SIZE = 30;
const GROUP_MORE_SIZE = 30;
const UNCERTAIN_OVERVIEW_LIMIT = 8;

const TONE_CLASSES: Record<
  GroupTone,
  { header: string; dot: string; text: string; badge: string }
> = {
  amber: {
    header: 'bg-amber-50/75 hover:bg-amber-50',
    dot: 'bg-amber-500',
    text: 'text-amber-900',
    badge: 'bg-amber-100 text-amber-800',
  },
  blue: {
    header: 'bg-blue-50/45 hover:bg-blue-50/80',
    dot: 'bg-blue-500',
    text: 'text-slate-800',
    badge: 'bg-blue-100 text-blue-700',
  },
  emerald: {
    header: 'bg-emerald-50/45 hover:bg-emerald-50/80',
    dot: 'bg-emerald-500',
    text: 'text-slate-700',
    badge: 'bg-emerald-100 text-emerald-700',
  },
  slate: {
    header: 'bg-slate-50/80 hover:bg-slate-50',
    dot: 'bg-slate-400',
    text: 'text-slate-800',
    badge: 'bg-slate-100 text-slate-600',
  },
};

export default function PlanWorkbench({
  plan,
  roles,
  overrides,
  busy,
  wideMode,
  onChangeRoles,
  onResetOverrides,
}: PlanWorkbenchProps) {
  const [filter, setFilter] = useState<PlanFilter>(() => defaultPlanFilter(plan));
  const [showBlank, setShowBlank] = useState(false);
  const [collapsedGroups, setCollapsedGroups] = useState<Record<string, boolean>>({});
  const [visibleLimits, setVisibleLimits] = useState<Record<string, number>>({});
  const [selectedParaIndex, setSelectedParaIndex] = useState<number | null>(null);
  const [expandedParaIndex, setExpandedParaIndex] = useState<number | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pendingScrollRef = useRef<number | null>(null);
  const autoSelectedRef = useRef(false);

  const grouping = useMemo(
    () => buildPlanGroups(plan, filter, showBlank),
    [plan, filter, showBlank],
  );
  const overrideCount = Object.keys(overrides).length;
  const fontWarnings = plan.font_warnings ?? [];
  const tablesToChange = plan.summary.tables_to_change ?? 0;
  const tablesTotal = plan.summary.tables_total ?? 0;
  const extraChanges = plan.extra_changes ?? [];
  const uncertainItems = useMemo(() => plan.items.filter((item) => item.uncertain), [plan.items]);
  const selectedItem =
    selectedParaIndex === null
      ? null
      : plan.items.find((item) => item.para_index === selectedParaIndex) ?? null;

  useLayoutEffect(() => {
    const target = pendingScrollRef.current;
    if (target === null) return;
    pendingScrollRef.current = null;
    const element = scrollRef.current;
    if (!element) return;
    const restore = () => {
      const max = Math.max(0, element.scrollHeight - element.clientHeight);
      element.scrollTop = Math.min(target, max);
    };
    restore();
    const frame = window.requestAnimationFrame(restore);
    return () => window.cancelAnimationFrame(frame);
  }, [plan]);

  useEffect(() => {
    if (!wideMode) {
      autoSelectedRef.current = false;
      return;
    }
    if (autoSelectedRef.current || selectedParaIndex !== null) return;
    autoSelectedRef.current = true;
    const first = uncertainItems[0] ?? plan.items.find((item) => item.action === 'apply');
    if (first) setSelectedParaIndex(first.para_index);
  }, [wideMode, selectedParaIndex, plan.items, uncertainItems]);

  const applyUpdates = async (updates: Record<string, string>) => {
    pendingScrollRef.current = scrollRef.current?.scrollTop ?? 0;
    const ok = await onChangeRoles(updates);
    if (!ok) pendingScrollRef.current = null;
  };

  const resetOverrides = async () => {
    pendingScrollRef.current = scrollRef.current?.scrollTop ?? 0;
    const ok = await onResetOverrides();
    if (!ok) pendingScrollRef.current = null;
  };

  const changeFilter = (next: PlanFilter) => {
    if (next === filter) return;
    setFilter(next);
    setVisibleLimits({});
    window.requestAnimationFrame(() => {
      if (scrollRef.current) scrollRef.current.scrollTop = 0;
    });
  };

  const isCollapsed = (group: PlanGroup) =>
    collapsedGroups[group.id] ?? group.defaultCollapsed;

  const toggleGroup = (group: PlanGroup) => {
    const next = !isCollapsed(group);
    setCollapsedGroups((current) => ({ ...current, [group.id]: next }));
  };

  const showMore = (groupId: string) => {
    setVisibleLimits((current) => ({
      ...current,
      [groupId]: (current[groupId] ?? GROUP_PAGE_SIZE) + GROUP_MORE_SIZE,
    }));
  };

  const tabs: { key: PlanFilter; label: string; count: number }[] = [
    { key: 'uncertain', label: '待确认', count: grouping.counts.uncertain },
    { key: 'change', label: '将修改', count: grouping.counts.change },
    { key: 'all', label: '全部', count: grouping.counts.all },
    { key: 'done', label: '已合规/跳过', count: grouping.counts.done },
  ];

  const controls = (
    <div>
      <section className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 shadow-[0_1px_2px_rgba(15,23,42,0.03)]">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-baseline gap-1.5">
            <span className="shrink-0 text-[13px] font-semibold text-slate-800">将改清单</span>
            <span className="truncate text-[11px] text-slate-500">
              将调 {plan.summary.to_change} 段
            </span>
          </div>
          {grouping.counts.uncertain > 0 && (
            <button
              type="button"
              onClick={() => changeFilter('uncertain')}
              className="shrink-0 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 transition hover:bg-amber-200"
              title="查看待确认角色"
            >
              待确认 {grouping.counts.uncertain}
            </button>
          )}
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[10.5px] text-slate-500">
          <span>已合规 {plan.summary.already_ok}</span>
          <span>跳过 {plan.summary.skipped}</span>
          {tablesTotal > 0 && (
            <span>
              表格 {tablesToChange}/{tablesTotal}
            </span>
          )}
          {extraChanges.length > 0 && <span>页面/页眉页脚 {extraChanges.length}</span>}
        </div>
        <div className="mt-1.5 flex items-center gap-1.5 border-t border-slate-100 pt-1.5 text-[10px] text-slate-500">
          <IconShield className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          <span className="truncate">先备份再改 · 不自动保存 · 可一次撤销</span>
        </div>
        {overrideCount > 0 && (
          <div
            data-testid="override-count"
            className="mt-1.5 flex items-center justify-between gap-2 border-t border-slate-100 pt-1.5 text-[10.5px] text-blue-700"
          >
            <span>已手动调整 {overrideCount} 段</span>
            <button
              type="button"
              data-testid="override-reset"
              disabled={busy}
              onClick={() => void resetOverrides()}
              className="font-medium text-blue-600 hover:underline disabled:opacity-50"
            >
              重置
            </button>
          </div>
        )}
      </section>

      <div
        role="tablist"
        aria-label="清单过滤"
        className="mt-2 grid grid-cols-4 gap-0.5 rounded-lg bg-slate-200/60 p-0.5"
      >
        {tabs.map((tab) => {
          const active = filter === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={active}
              data-testid={`filter-${tab.key}`}
              data-active={active ? 'true' : 'false'}
              onClick={() => changeFilter(tab.key)}
              className={`h-7 min-w-0 whitespace-nowrap rounded-md px-1 text-[10.5px] font-medium transition ${
                active
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-500 hover:text-slate-700'
              }`}
            >
              {tab.label}{' '}
              <span className={active ? 'text-blue-600' : 'text-slate-400'}>{tab.count}</span>
            </button>
          );
        })}
      </div>

      <div className="mt-1.5 flex items-center justify-between gap-2 text-[10px] text-slate-500">
        <span data-testid="blank-hint" className="min-w-0 truncate">
          {grouping.hiddenBlankCount > 0
            ? `已隐藏 ${grouping.hiddenBlankCount} 个空白段`
            : showBlank
              ? '空白段已显示'
              : '空白段默认隐藏'}
        </span>
        <button
          type="button"
          data-testid="blank-toggle"
          onClick={() => setShowBlank((value) => !value)}
          className="shrink-0 font-medium text-blue-600 hover:underline"
        >
          {showBlank ? '隐藏空白段' : '显示空白段'}
        </button>
      </div>

      {fontWarnings.length > 0 && (
        <details className="mt-2 rounded-md border border-amber-200 bg-amber-50/70 px-2 py-1 text-[10.5px] text-amber-800">
          <summary className="cursor-pointer select-none font-medium">
            字体提示（{fontWarnings.length}）
          </summary>
          <ul className="mt-1 space-y-0.5 leading-relaxed">
            {fontWarnings.map((warning, index) => (
              <li key={index}>· {warning}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );

  const renderExtraGroup = (group: PlanGroup) => (
    <div className="border-t border-slate-100">
      {group.extraChanges.map((change, index) => (
        <div
          key={index}
          className="flex items-start gap-2 border-b border-slate-100 px-2.5 py-1.5 text-[11px] leading-relaxed text-slate-600 last:border-b-0"
        >
          <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-blue-500" />
          <span className="selectable min-w-0 break-words">{change}</span>
        </div>
      ))}
      {tablesToChange > 0 && (
        <div className="flex items-start gap-2 px-2.5 py-1.5 text-[11px] leading-relaxed text-slate-600">
          <IconTable className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
          <span>
            表格结构：{tablesToChange} / {tablesTotal} 张将调整框线、表头重复等
          </span>
        </div>
      )}
    </div>
  );

  const renderGroup = (group: PlanGroup) => {
    const collapsed = isCollapsed(group);
    const tone = TONE_CLASSES[group.tone];
    const limit = visibleLimits[group.id] ?? GROUP_PAGE_SIZE;
    const visibleItems = group.items.slice(0, limit);
    const countLabel =
      group.id === 'extra'
        ? `${group.extraChanges.length} 项`
        : group.id === 'done'
          ? `${group.totalCount} 段`
          : `将调 ${group.changeCount} / ${group.totalCount} 段`;

    return (
      <section
        key={group.id}
        className={`rounded-lg border bg-white ${
          group.tone === 'amber' ? 'border-amber-200' : 'border-slate-200'
        }`}
      >
        <button
          type="button"
          data-testid={`group-header-${group.id}`}
          data-group={group.id}
          data-collapsed={collapsed ? 'true' : 'false'}
          aria-expanded={!collapsed}
          onClick={() => toggleGroup(group)}
          className={`flex w-full items-start gap-2 rounded-lg px-2.5 py-2 text-left transition ${tone.header}`}
        >
          <IconChevronRight
            className={`mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${
              collapsed ? '' : 'rotate-90'
            }`}
          />
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5">
              <span className={`shrink-0 text-[12px] font-semibold ${tone.text}`}>{group.label}</span>
              <span className="min-w-0 truncate text-[10.5px] text-slate-500">{countLabel}</span>
            </span>
            {group.id === 'table_text' && group.hiddenBlankCount > 0 && (
              <span className="mt-0.5 block text-[10px] text-slate-400">
                空白单元格段落默认隐藏，不影响应用数量
              </span>
            )}
          </span>
          {group.tone === 'amber' && (
            <span
              className={`shrink-0 rounded-full px-1.5 py-0.5 text-[9.5px] font-semibold ${tone.badge}`}
            >
              需确认
            </span>
          )}
        </button>

        {!collapsed && (
          <div className="border-t border-slate-100">
            {group.id === 'extra' ? (
              renderExtraGroup(group)
            ) : group.items.length === 0 ? (
              <div className="px-3 py-2 text-[11px] text-slate-400">
                {group.hiddenBlankCount > 0 ? (
                  <>
                    已隐藏 {group.hiddenBlankCount} 个空白段。
                    <button
                      type="button"
                      onClick={() => setShowBlank(true)}
                      className="ml-1 font-medium text-blue-600 hover:underline"
                    >
                      显示空白段
                    </button>
                  </>
                ) : (
                  '当前分组没有可显示的段落。'
                )}
              </div>
            ) : (
              <>
                {visibleItems.map((item) => (
                  <PlanRow
                    key={item.para_index}
                    item={item}
                    roles={roles}
                    busy={busy}
                    wideMode={wideMode}
                    selected={selectedParaIndex === item.para_index}
                    expanded={!wideMode && expandedParaIndex === item.para_index}
                    similar={similarUncertainItems(plan.items, item)}
                    onSelect={() => setSelectedParaIndex(item.para_index)}
                    onToggle={() => {
                      setSelectedParaIndex(item.para_index);
                      setExpandedParaIndex((current) =>
                        current === item.para_index ? null : item.para_index,
                      );
                    }}
                    onChangeRole={(role) =>
                      void applyUpdates({ [String(item.para_index)]: role })
                    }
                    onBatchApply={(updates) => void applyUpdates(updates)}
                  />
                ))}
                {group.items.length > limit && (
                  <button
                    type="button"
                    data-testid={`show-more-${group.id}`}
                    onClick={() => showMore(group.id)}
                    className="w-full border-t border-slate-100 py-2 text-[10.5px] font-medium text-blue-600 transition hover:bg-blue-50"
                  >
                    显示更多（剩余 {group.items.length - limit} 条）
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </section>
    );
  };

  const renderGroups = () => {
    if (grouping.groups.length === 0) {
      return <PlanEmptyState filter={filter} grouping={grouping} onSwitch={changeFilter} />;
    }
    return <div className="space-y-2">{grouping.groups.map(renderGroup)}</div>;
  };

  const renderOverview = () => (
    <div className="space-y-3 p-3">
      <div>
        <div className="text-[13px] font-semibold text-slate-800">本次变更摘要</div>
        <p className="mt-1 text-[10.5px] leading-relaxed text-slate-500">
          在左侧选择段落，查看完整格式对照与角色操作。
        </p>
      </div>

      <div className="grid grid-cols-2 gap-1.5">
        <OverviewMetric label="将调段落" value={plan.summary.to_change} tone="blue" />
        <OverviewMetric
          label="待确认角色"
          value={plan.summary.uncertain}
          tone={plan.summary.uncertain > 0 ? 'amber' : 'slate'}
        />
        <OverviewMetric
          label="表格调整"
          value={tablesTotal > 0 ? `${tablesToChange}/${tablesTotal}` : '0'}
          tone={tablesToChange > 0 ? 'blue' : 'slate'}
        />
        <OverviewMetric
          label="页面/页眉页脚"
          value={extraChanges.length}
          tone={extraChanges.length > 0 ? 'blue' : 'slate'}
        />
      </div>

      <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-[10.5px] leading-relaxed text-slate-500">
        <IconShield className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
        <span>应用前自动快照备份并复核段落指纹；不自动保存，Ctrl+Z 可一次撤销全部修改。</span>
      </div>

      <section>
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <h4 className="text-[11.5px] font-semibold text-slate-700">待确认集中处理</h4>
          <span className="text-[10px] text-slate-400">{uncertainItems.length} 段</span>
        </div>
        {uncertainItems.length === 0 ? (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 px-2.5 py-2 text-[10.5px] leading-relaxed text-emerald-700">
            没有待确认角色，核对左侧清单后可直接确认应用。
          </div>
        ) : (
          <div className="overflow-hidden rounded-lg border border-amber-200 bg-white">
            {uncertainItems.slice(0, UNCERTAIN_OVERVIEW_LIMIT).map((item) => (
              <button
                key={item.para_index}
                type="button"
                onClick={() => setSelectedParaIndex(item.para_index)}
                className={`flex w-full items-center gap-1.5 border-b border-amber-100 px-2 py-1.5 text-left text-[10.5px] last:border-b-0 hover:bg-amber-50 ${
                  selectedParaIndex === item.para_index ? 'bg-amber-50' : 'bg-amber-50/30'
                }`}
              >
                <span className="w-7 shrink-0 font-mono text-[10px] text-slate-400">
                  #{item.para_index}
                </span>
                <span className="min-w-0 flex-1 truncate text-slate-700" title={item.text_preview}>
                  {item.text_preview || '空白段'}
                </span>
                <span className="shrink-0 rounded bg-amber-100 px-1 py-0.5 text-[9.5px] font-medium text-amber-800">
                  {item.role_label}
                </span>
              </button>
            ))}
            {uncertainItems.length > UNCERTAIN_OVERVIEW_LIMIT && (
              <button
                type="button"
                onClick={() => changeFilter('uncertain')}
                className="w-full py-1.5 text-[10px] font-medium text-amber-800 hover:bg-amber-50"
              >
                查看全部 {uncertainItems.length} 段待确认
              </button>
            )}
          </div>
        )}
      </section>

      {extraChanges.length > 0 && (
        <section>
          <h4 className="mb-1.5 text-[11.5px] font-semibold text-slate-700">页面与页眉页脚</h4>
          <div className="rounded-lg border border-slate-200 bg-white px-2.5 py-2">
            <ul className="space-y-1 text-[10.5px] leading-relaxed text-slate-600">
              {extraChanges.slice(0, 5).map((change, index) => (
                <li key={index} className="flex items-start gap-1.5">
                  <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-blue-500" />
                  <span className="selectable min-w-0 break-words">{change}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
      )}

      <div className="text-[10px] leading-relaxed text-slate-400">
        快捷键：<kbd className="rounded border border-slate-200 bg-white px-1">Enter</kbd> 确认应用 ·{' '}
        <kbd className="rounded border border-slate-200 bg-white px-1">Esc</kbd> 返回
      </div>
    </div>
  );

  const renderDetail = (item: PlanItem) => {
    const blank = item.text_preview.trim() === '';
    const similar = similarUncertainItems(plan.items, item);
    const showBatch = similar.length > 1 || (!item.uncertain && similar.length > 0);
    const manual = Object.prototype.hasOwnProperty.call(overrides, String(item.para_index));

    return (
      <div className="space-y-3 p-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setSelectedParaIndex(null)}
              className="inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[10.5px] text-slate-500 transition hover:bg-white hover:text-slate-700"
              title="返回本次变更摘要"
            >
              <IconArrowLeft className="h-3.5 w-3.5" />
              摘要
            </button>
            <span className="truncate text-[12.5px] font-semibold text-slate-800">
              #{item.para_index} 段落详情
            </span>
          </div>
          <span
            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
              item.uncertain
                ? 'bg-amber-100 text-amber-800'
                : item.action === 'apply'
                  ? 'bg-blue-100 text-blue-700'
                  : item.action === 'already_ok'
                    ? 'bg-emerald-100 text-emerald-700'
                    : 'bg-slate-200 text-slate-600'
            }`}
          >
            {item.uncertain ? '待确认' : actionText(item.action)}
          </span>
        </div>

        <section className="rounded-lg border border-slate-200 bg-white px-2.5 py-2">
          <div className="text-[10px] font-medium text-slate-400">段落预览（前 40 字）</div>
          <div
            className={`selectable mt-1 whitespace-pre-wrap break-words text-[11.5px] leading-relaxed ${
              blank ? 'italic text-slate-400' : 'text-slate-800'
            }`}
          >
            {blank ? '空白段（无可显示文本）' : item.text_preview}
          </div>
          <div
            className={`mt-2 rounded-md px-2 py-1.5 text-[10.5px] leading-relaxed ${
              item.uncertain
                ? 'bg-amber-50 text-amber-800'
                : 'border border-slate-100 bg-slate-50 text-slate-500'
            }`}
          >
            <span className="font-medium">识别原因：</span>
            {item.reason}
          </div>
        </section>

        <section className="rounded-lg border border-slate-200 bg-white px-2.5 py-2">
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <label className="text-[11px] font-medium text-slate-600" htmlFor="detail-role-select">
              段落角色
            </label>
            {manual && (
              <span className="rounded-full bg-blue-50 px-1.5 py-0.5 text-[9.5px] font-medium text-blue-700">
                已手动调整
              </span>
            )}
          </div>
          <RoleSelect
            value={item.role}
            roles={roles}
            disabled={busy}
            onChange={(role) => void applyUpdates({ [String(item.para_index)]: role })}
            tone={item.uncertain ? 'amber' : 'default'}
            ariaLabel={`调整第 ${item.para_index} 段角色`}
            testId="detail-role-select"
          />
          <p className="mt-1.5 text-[10px] leading-relaxed text-slate-400">
            修改后自动刷新清单，保持当前过滤、分组与滚动位置。
          </p>
        </section>

        {showBatch && (
          <BatchRoleControl
            target={item}
            similar={similar}
            roles={roles}
            busy={busy}
            onApply={(updates) => void applyUpdates(updates)}
          />
        )}

        <section>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <h4 className="text-[11.5px] font-semibold text-slate-700">当前格式 vs 目标格式</h4>
            <span className="shrink-0 text-[10px] text-slate-400">
              {actionText(item.action)}
              {item.diffs.length > 0 ? ` · ${item.diffs.length} 项差异` : ''}
            </span>
          </div>
          <FormatCompare item={item} />
        </section>

        {item.action === 'already_ok' && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 px-2.5 py-2 text-[10.5px] text-emerald-700">
            此段在当前范围已合规，不会修改。
          </div>
        )}
        {item.action === 'skip' && (
          <div className="rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-[10.5px] text-slate-500">
            此段在当前范围或角色下跳过，不会修改。
          </div>
        )}
        {item.action === 'apply' && (
          <div className="rounded-lg border border-blue-100 bg-blue-50/60 px-2.5 py-2 text-[10.5px] text-blue-700">
            确认后将修改 {item.diffs.length} 项格式；应用前会复核段落指纹。
          </div>
        )}
      </div>
    );
  };

  if (wideMode) {
    return (
      <div
        data-testid="plan-workbench"
        data-layout="split"
        className="grid h-full min-h-0 grid-cols-[57%_43%]"
      >
        <section className="flex min-h-0 min-w-0 flex-col border-r border-slate-200 bg-slate-50">
          <div className="flex-none border-b border-slate-200 bg-white px-3 py-2.5">{controls}</div>
          <div
            ref={scrollRef}
            data-testid="content-scroll"
            className="min-h-0 flex-1 overflow-y-auto px-3 py-2.5"
          >
            {renderGroups()}
          </div>
        </section>
        <aside
          data-testid="detail-pane"
          className="min-h-0 min-w-0 overflow-y-auto bg-slate-50/70"
        >
          {selectedItem ? renderDetail(selectedItem) : renderOverview()}
        </aside>
      </div>
    );
  }

  return (
    <div data-testid="plan-workbench" data-layout="single" className="flex h-full min-h-0 flex-col">
      <div
        ref={scrollRef}
        data-testid="content-scroll"
        className="min-h-0 flex-1 overflow-y-auto px-3 py-2.5"
      >
        {controls}
        <div className="mt-2">{renderGroups()}</div>
      </div>
    </div>
  );
}

interface PlanRowProps {
  item: PlanItem;
  roles: RoleOption[];
  busy: boolean;
  wideMode: boolean;
  selected: boolean;
  expanded: boolean;
  similar: PlanItem[];
  onSelect: () => void;
  onToggle: () => void;
  onChangeRole: (role: string) => void;
  onBatchApply: (updates: Record<string, string>) => void;
}

function PlanRow({
  item,
  roles,
  busy,
  wideMode,
  selected,
  expanded,
  similar,
  onSelect,
  onToggle,
  onChangeRole,
  onBatchApply,
}: PlanRowProps) {
  const blank = item.text_preview.trim() === '';
  const showBatch = similar.length > 1 || (!item.uncertain && similar.length > 0);
  const handleActivate = () => {
    if (wideMode) onSelect();
    else onToggle();
  };

  return (
    <div
      data-testid="plan-row"
      data-para-index={item.para_index}
      data-role={item.role}
      data-action={item.action}
      data-uncertain={item.uncertain ? 'true' : 'false'}
      data-blank={blank ? 'true' : 'false'}
      className={`border-t border-slate-100 transition first:border-t-0 ${
        item.uncertain ? 'bg-amber-50/35' : 'bg-white'
      } ${selected ? 'shadow-[inset_2px_0_0_#2563eb]' : ''}`}
    >
      <div
        role="button"
        tabIndex={0}
        aria-expanded={wideMode ? selected : expanded}
        onClick={handleActivate}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return;
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            handleActivate();
          }
        }}
        className={`flex h-10 cursor-pointer items-center gap-1.5 px-2 outline-none transition hover:bg-slate-50/80 ${
          selected && wideMode ? 'bg-blue-50/40' : ''
        }`}
      >
        <span className="w-7 shrink-0 font-mono text-[10px] text-slate-400">
          #{item.para_index}
        </span>
        <div className="min-w-0 flex-1">
          <div
            className={`truncate text-[11.5px] leading-4 ${
              blank
                ? 'italic text-slate-400'
                : item.action === 'apply'
                  ? 'text-slate-800'
                  : 'text-slate-500'
            }`}
            title={item.text_preview}
          >
            {blank ? '空白段' : item.text_preview}
          </div>
          <div className="mt-0.5 flex min-w-0 items-center gap-1 text-[9.5px] leading-3 text-slate-400">
            <span className={`truncate ${item.uncertain ? 'font-medium text-amber-700' : ''}`}>
              {planRowStatus(item)}
            </span>
          </div>
        </div>
        <RoleSelect
          value={item.role}
          roles={roles}
          compact
          disabled={busy}
          onChange={onChangeRole}
          tone={item.uncertain ? 'amber' : 'default'}
          ariaLabel={`调整第 ${item.para_index} 段角色`}
          testId="role-select"
        />
        {!wideMode && (
          <IconChevronRight
            className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${
              expanded ? 'rotate-90' : ''
            }`}
          />
        )}
      </div>

      {!wideMode && expanded && (
        <div data-testid="row-detail" className="border-t border-slate-100 bg-slate-50/70 px-2.5 py-2">
          <div className="text-[10px] font-medium text-slate-400">段落预览（前 40 字）</div>
          <div
            className={`selectable mt-0.5 whitespace-pre-wrap break-words text-[11.5px] leading-relaxed ${
              blank ? 'italic text-slate-400' : 'text-slate-800'
            }`}
          >
            {blank ? '空白段（无可显示文本）' : item.text_preview}
          </div>
          <div
            className={`mt-1.5 rounded-md px-2 py-1.5 text-[10.5px] leading-relaxed ${
              item.uncertain
                ? 'bg-amber-50 text-amber-800'
                : 'border border-slate-200 bg-white text-slate-500'
            }`}
          >
            <span className="font-medium">识别原因：</span>
            {item.reason}
          </div>
          <div className="mt-2">
            <div className="mb-1 flex items-center justify-between gap-2 text-[10.5px] text-slate-500">
              <span className="font-medium">当前格式 → 目标格式</span>
              <span className="shrink-0">
                {actionText(item.action)}
                {item.diffs.length > 0 ? ` · ${item.diffs.length} 项差异` : ''}
              </span>
            </div>
            <FormatCompare item={item} />
          </div>
          {showBatch && (
            <BatchRoleControl
              target={item}
              similar={similar}
              roles={roles}
              busy={busy}
              onApply={onBatchApply}
            />
          )}
        </div>
      )}
    </div>
  );
}

function BatchRoleControl({
  target,
  similar,
  roles,
  busy,
  onApply,
}: {
  target: PlanItem;
  similar: PlanItem[];
  roles: RoleOption[];
  busy: boolean;
  onApply: (updates: Record<string, string>) => void;
}) {
  const defaultRole = target.role === 'skip' ? 'body' : target.role;
  const [batchRole, setBatchRole] = useState(defaultRole);

  useEffect(() => {
    setBatchRole(defaultRole);
  }, [target.para_index, target.role, defaultRole]);

  const handleApply = () => {
    const updates: Record<string, string> = {};
    for (const item of similar) updates[String(item.para_index)] = batchRole;
    onApply(updates);
  };

  return (
    <div className="mt-2 rounded-md border border-amber-200 bg-amber-50/65 p-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-semibold text-amber-900">同类段落一起改</span>
        <span className="shrink-0 text-[10px] text-amber-700">共 {similar.length} 段</span>
      </div>
      <p className="mt-0.5 text-[10px] leading-relaxed text-amber-700">
        {target.uncertain
          ? '按相同猜测角色或相同编号前缀合并处理'
          : '应用到同角色或同编号前缀的待确认段落'}
      </p>
      <div className="mt-1.5 flex items-center gap-1.5">
        <RoleSelect
          value={batchRole}
          roles={roles}
          disabled={busy}
          onChange={setBatchRole}
          ariaLabel="同类段落目标角色"
          testId={`batch-role-select-${target.para_index}`}
          className="min-w-0 flex-1"
        />
        <button
          type="button"
          data-testid={`batch-apply-${target.para_index}`}
          disabled={busy}
          onClick={handleApply}
          className="h-8 shrink-0 rounded-md bg-amber-600 px-2.5 text-[11px] font-medium text-white transition hover:bg-amber-700 disabled:cursor-not-allowed disabled:bg-slate-300"
        >
          应用到 {similar.length} 段
        </button>
      </div>
    </div>
  );
}

function PlanEmptyState({
  filter,
  grouping,
  onSwitch,
}: {
  filter: PlanFilter;
  grouping: PlanGrouping;
  onSwitch: (filter: PlanFilter) => void;
}) {
  if (filter === 'uncertain') {
    return (
      <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 px-3 py-5 text-center">
        <IconCheckCircle className="mx-auto h-5 w-5 text-emerald-600" />
        <div className="mt-1.5 text-[12px] font-semibold text-emerald-800">没有待确认角色</div>
        <div className="mt-0.5 text-[10.5px] text-emerald-700">所有段落角色均已明确。</div>
        {grouping.counts.change > 0 && (
          <button
            type="button"
            onClick={() => onSwitch('change')}
            className="mt-2 rounded-md border border-emerald-300 bg-white px-2.5 py-1 text-[10.5px] font-medium text-emerald-700 hover:bg-emerald-50"
          >
            查看将修改
          </button>
        )}
      </div>
    );
  }
  if (filter === 'done') {
    return (
      <div className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-5 text-center text-[11px] text-slate-500">
        <div className="font-medium text-slate-600">没有已合规或已跳过的段落</div>
        <button
          type="button"
          onClick={() => onSwitch('all')}
          className="mt-2 text-[10.5px] font-medium text-blue-600 hover:underline"
        >
          查看全部段落
        </button>
      </div>
    );
  }
  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-5 text-center text-[11px] text-slate-500">
      <div className="font-medium text-slate-600">
        {filter === 'change' ? '当前没有将修改的段落' : '文档中没有可检查的段落'}
      </div>
      {grouping.totalApplyCount > 0 && filter === 'change' && (
        <div className="mt-0.5 text-[10px] text-slate-400">页面/表格调整仍会包含在确认项中。</div>
      )}
      {filter !== 'all' && (
        <button
          type="button"
          onClick={() => onSwitch('all')}
          className="mt-2 text-[10.5px] font-medium text-blue-600 hover:underline"
        >
          查看全部
        </button>
      )}
    </div>
  );
}

function OverviewMetric({
  label,
  value,
  tone,
}: {
  label: string;
  value: number | string;
  tone: 'blue' | 'amber' | 'slate';
}) {
  const toneClass = {
    blue: 'bg-blue-50 text-blue-700',
    amber: 'bg-amber-50 text-amber-700',
    slate: 'bg-white text-slate-700',
  }[tone];
  return (
    <div className={`rounded-lg border border-slate-200 px-2.5 py-2 ${toneClass}`}>
      <div className="text-[15px] font-semibold leading-5">{value}</div>
      <div className="mt-0.5 text-[10px] text-slate-500">{label}</div>
    </div>
  );
}
