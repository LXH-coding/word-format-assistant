import { useMemo, useState } from 'react';
import type { CheckReport, RoleOption } from '../types';
import { scopeLabel, summarizeReport } from '../planGroups';
import { IconAlertTriangle, IconCheckCircle, IconChevronRight } from '../icons';
import RoleSelect from './RoleSelect';

interface ReportViewProps {
  report: CheckReport;
  roles: RoleOption[];
  overrides: Record<string, string>;
  busy: boolean;
  onChangeRole: (paraIndex: number, role: string) => void;
  onResetOverrides: () => void;
}

const ROLE_PAGE_SIZE = 6;
const ISSUE_PREVIEW_LIMIT = 8;
const UNCERTAIN_PREVIEW_LIMIT = 5;

export default function ReportView({
  report,
  roles,
  overrides,
  busy,
  onChangeRole,
  onResetOverrides,
}: ReportViewProps) {
  const summary = useMemo(() => summarizeReport(report), [report]);
  const [expandedRoles, setExpandedRoles] = useState<Record<string, boolean>>({});
  const [roleLimits, setRoleLimits] = useState<Record<string, number>>({});
  const [expandedItems, setExpandedItems] = useState<Record<number, boolean>>({});
  const [showAllUncertain, setShowAllUncertain] = useState(false);
  const [showAllIssues, setShowAllIssues] = useState(false);
  const overrideCount = Object.keys(overrides).length;
  const s = report.summary;
  const extraChanges = report.extra_changes ?? [];

  const headline = summary.isClean
    ? '当前范围格式合规'
    : summary.fixableCount > 0
      ? `发现 ${summary.fixableCount} 处需要处理`
      : `有 ${s.uncertain_paras} 段角色待确认`;
  const subline = summary.isClean
    ? '只读检查未发现格式差异，文档保持原样。'
    : '只读检查，不修改文档；可先处理待确认角色，再生成修复预览。';
  const complianceRate = s.para_total > 0 ? Math.round((s.already_ok / s.para_total) * 100) : 100;
  const complianceTone = complianceRate >= 80 ? 'emerald' : 'slate';
  const visibleIssues = showAllIssues
    ? summary.issueGroups
    : summary.issueGroups.slice(0, ISSUE_PREVIEW_LIMIT);
  const visibleUncertain = showAllUncertain
    ? report.uncertain
    : report.uncertain.slice(0, UNCERTAIN_PREVIEW_LIMIT);
  const hasStructuralDiff = extraChanges.length > 0 || s.noncompliant_tables > 0;

  return (
    <div data-testid="report-view" className="space-y-3">
      <section className="surface-card overflow-hidden">
        <div className="px-3 pb-3 pt-3">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="text-[10.5px] font-medium tracking-wide text-slate-500">
                只读检查报告
              </div>
              <div className="mt-1 flex items-center gap-2">
                {summary.isClean ? (
                  <IconCheckCircle className="h-[18px] w-[18px] shrink-0 text-emerald-600" />
                ) : (
                  <IconAlertTriangle className="h-[18px] w-[18px] shrink-0 text-amber-500" />
                )}
                <h2
                  className="min-w-0 truncate text-[15.5px] font-semibold tracking-tight text-slate-900"
                  title={headline}
                >
                  {headline}
                </h2>
              </div>
            </div>
            <span className="shrink-0 rounded-md bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-600">
              {scopeLabel(report.scope)}
            </span>
          </div>
          <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">{subline}</p>
          <div className="mt-2 flex items-center justify-between gap-2 text-[10.5px] text-slate-500">
            <span className="truncate" title={report.doc_name}>
              {report.doc_name || '当前文档'}
            </span>
            <span className="shrink-0 tabular-nums">{report.generated_at}</span>
          </div>
        </div>

        <div
          className="grid grid-cols-3 gap-px overflow-hidden border-t border-slate-100 bg-slate-100"
          data-testid="report-metrics"
        >
          <MetricCell label="总段落" value={s.para_total} tone="slate" />
          <MetricCell
            label="不合规段"
            value={s.noncompliant_paras}
            tone={s.noncompliant_paras > 0 ? 'red' : 'emerald'}
          />
          <MetricCell
            label="待确认角色"
            value={summary.uncertainRoleLabels.length}
            sub={`${s.uncertain_paras} 段`}
            tone={s.uncertain_paras > 0 ? 'amber' : 'slate'}
          />
          <MetricCell
            label="表格差异"
            value={`${s.noncompliant_tables}/${s.tables_total}`}
            sub="不合规 / 总数"
            tone={s.noncompliant_tables > 0 ? 'amber' : 'emerald'}
          />
          <MetricCell
            label="页面/页眉页脚"
            value={extraChanges.length}
            sub="项差异"
            tone={extraChanges.length > 0 ? 'amber' : 'emerald'}
          />
          <MetricCell
            label="段落合规率"
            value={`${complianceRate}%`}
            tone={complianceTone}
          />
        </div>
      </section>

      {overrideCount > 0 && (
        <div
          data-testid="report-override-count"
          className="flex items-center justify-between gap-2 rounded-xl bg-blue-50 px-3 py-2 text-[11px] text-blue-800"
        >
          <span className="min-w-0">已手动调整 {overrideCount} 段角色，将带入修复预览</span>
          <button
            type="button"
            disabled={busy}
            onClick={onResetOverrides}
            className="shrink-0 font-medium text-blue-700 hover:underline disabled:opacity-50"
          >
            重置
          </button>
        </div>
      )}

      {report.warnings.length > 0 && (
        <details className="surface-card px-3 py-2 text-[11px] text-slate-600">
          <summary className="cursor-pointer select-none font-medium text-slate-600">
            字体与规则提示
            <span className="ml-1.5 text-slate-500 tabular-nums">（{report.warnings.length}）</span>
          </summary>
          <ul className="mt-1.5 space-y-1 pl-1 leading-relaxed text-slate-500">
            {report.warnings.map((warning, index) => (
              <li key={index} className="flex gap-1.5">
                <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-amber-400" />
                <span className="min-w-0 break-words">{warning}</span>
              </li>
            ))}
          </ul>
        </details>
      )}

      {report.thesis_audit && (
        <details
          data-testid="thesis-audit-card"
          open={report.thesis_audit.summary.attention > 0}
          className="rounded-xl border border-blue-100 bg-white p-3 shadow-[0_1px_2px_rgba(15,23,42,0.03)]"
        >
          <summary className="flex cursor-pointer list-none items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="whitespace-nowrap text-[12px] font-semibold text-slate-800">11 类形式审查核对</div>
              <div className="mt-0.5 text-[10px] text-slate-400">文经法哲艺类 · 只读提示</div>
            </div>
            <div className="flex shrink-0 items-center gap-1 text-[10px]">
              <span className="whitespace-nowrap rounded bg-emerald-50 px-1.5 py-0.5 font-medium text-emerald-700">
                符合 {report.thesis_audit.summary.ok}
              </span>
              <span className="whitespace-nowrap rounded bg-amber-50 px-1.5 py-0.5 font-medium text-amber-700">
                待核 {report.thesis_audit.summary.attention}
              </span>
              <span className="whitespace-nowrap rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600">
                未见 {report.thesis_audit.summary.missing}
              </span>
            </div>
          </summary>
          <div className="mt-2.5 space-y-1.5" data-testid="thesis-audit-items">
            {report.thesis_audit.items.map((item) => {
              const tone =
                item.status === 'ok'
                  ? 'border-emerald-200 bg-emerald-50/40 text-emerald-700'
                  : item.status === 'attention'
                    ? 'border-amber-200 bg-amber-50/50 text-amber-700'
                    : 'border-slate-200 bg-slate-50 text-slate-500';
              return (
                <details key={item.id} data-testid={`thesis-audit-item-${item.id}`} className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5">
                  <summary className="flex cursor-pointer items-center justify-between gap-2 text-[11px] font-medium text-slate-700">
                    <span>
                      {item.id}. {item.label}
                    </span>
                    <span className={`rounded border px-1.5 py-0.5 text-[9.5px] font-medium ${tone}`}>
                      {item.status === 'ok' ? '指标通过' : item.status === 'attention' ? `${item.issues.length} 项需处理` : '未定位到区块'}
                    </span>
                  </summary>
                  <div className="mt-1.5 space-y-1 text-[10.5px] leading-relaxed">
                    {item.issues.map((msg, idx) => (
                      <p key={`issue-${idx}`} className="text-amber-700">· {msg}</p>
                    ))}
                    {item.notes.map((msg, idx) => (
                      <p key={`note-${idx}`} className="text-slate-600">· {msg}</p>
                    ))}
                  </div>
                </details>
              );
            })}
          </div>
          <p className="mt-2 text-[10px] leading-relaxed text-slate-400">{report.thesis_audit.disclaimer}</p>
        </details>
      )}

      {summary.issueGroups.length > 0 && (
        <section className="surface-card p-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[12px] font-semibold text-slate-800">按问题类型汇总</h3>
            <span className="text-[10.5px] text-slate-500 tabular-nums">
              {summary.issueGroups.length} 类问题
            </span>
          </div>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {visibleIssues.map((issue) => (
              <span
                key={issue.label}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2 py-1 text-[10.5px] text-slate-600"
              >
                <span>{issue.label}</span>
                <span className="font-semibold text-slate-900 tabular-nums">{issue.count}</span>
                <span className="text-slate-500">段</span>
              </span>
            ))}
          </div>
          {summary.issueGroups.length > ISSUE_PREVIEW_LIMIT && (
            <button
              type="button"
              onClick={() => setShowAllIssues((value) => !value)}
              className="mt-2 text-[10.5px] font-medium text-blue-600 hover:underline"
            >
              {showAllIssues
                ? '收起问题类型'
                : `展开其余 ${summary.issueGroups.length - ISSUE_PREVIEW_LIMIT} 类问题`}
            </button>
          )}
        </section>
      )}

      {summary.roleGroups.length > 0 && (
        <section>
          <div className="mb-1.5 flex items-center justify-between px-0.5">
            <h3 className="text-[12px] font-semibold text-slate-800">按角色分组摘要</h3>
            <span className="text-[10.5px] text-slate-500">点击展开明细</span>
          </div>
          <div className="surface-card overflow-hidden">
            {summary.roleGroups.map((group) => {
              const expanded = Boolean(expandedRoles[group.role]);
              const limit = roleLimits[group.role] ?? ROLE_PAGE_SIZE;
              const visibleItems = group.items.slice(0, limit);
              return (
                <div key={group.role} className="border-b border-slate-100 last:border-b-0">
                  <button
                    type="button"
                    data-testid={`report-role-${group.role}`}
                    aria-expanded={expanded}
                    onClick={() =>
                      setExpandedRoles((current) => ({ ...current, [group.role]: !expanded }))
                    }
                    className="flex w-full items-start gap-2 px-3 py-2.5 text-left transition hover:bg-slate-50"
                  >
                    <IconChevronRight
                      className={`mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${
                        expanded ? 'rotate-90' : ''
                      }`}
                    />
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center justify-between gap-2">
                        <span className="truncate text-[12px] font-semibold text-slate-800">
                          {group.roleLabel}
                        </span>
                        <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-600 tabular-nums">
                          {group.count} 段
                        </span>
                      </span>
                      {group.issues.length > 0 && (
                        <span className="mt-1 flex flex-wrap gap-1">
                          {group.issues.slice(0, 3).map((issue) => (
                            <span
                              key={issue.label}
                              className="rounded-md bg-slate-50 px-1.5 py-0.5 text-[10.5px] text-slate-500"
                            >
                              {issue.label}{' '}
                              <span className="tabular-nums">{issue.count}</span>
                            </span>
                          ))}
                          {group.issues.length > 3 && (
                            <span className="px-1 py-0.5 text-[10.5px] text-slate-500">
                              +{group.issues.length - 3} 类
                            </span>
                          )}
                        </span>
                      )}
                    </span>
                  </button>

                  {expanded && (
                    <div className="border-t border-slate-100 bg-slate-50/60 px-2 py-1">
                      {visibleItems.map((item) => {
                        const itemExpanded = Boolean(expandedItems[item.para_index]);
                        return (
                          <div
                            key={item.para_index}
                            className="border-b border-slate-200/60 last:border-b-0"
                          >
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedItems((current) => ({
                                  ...current,
                                  [item.para_index]: !itemExpanded,
                                }))
                              }
                              className="flex w-full items-center gap-2 py-1.5 text-left text-[11px] transition hover:text-blue-700"
                            >
                              <span className="w-7 shrink-0 font-mono text-[10.5px] text-slate-500 tabular-nums">
                                #{item.para_index}
                              </span>
                              <span
                                className={`min-w-0 flex-1 truncate ${
                                  item.text_preview.trim() ? 'text-slate-600' : 'text-slate-500'
                                }`}
                                title={item.text_preview}
                              >
                                {item.text_preview.trim() ? item.text_preview : '空白段'}
                              </span>
                              {item.uncertain && (
                                <span className="shrink-0 rounded-md bg-amber-100/80 px-1.5 py-0.5 text-[10.5px] font-medium text-amber-800">
                                  待确认
                                </span>
                              )}
                              <span className="shrink-0 text-[10.5px] text-slate-500 tabular-nums">
                                {item.diffs.length} 项
                              </span>
                              <IconChevronRight
                                className={`h-3 w-3 shrink-0 text-slate-400 transition-transform ${
                                  itemExpanded ? 'rotate-90' : ''
                                }`}
                              />
                            </button>
                            {itemExpanded && (
                              <ul className="selectable space-y-0.5 pb-2 pl-9 pr-2 text-[10.5px] leading-relaxed text-slate-600">
                                {item.diffs.map((diff, index) => (
                                  <li key={index}>· {diff}</li>
                                ))}
                              </ul>
                            )}
                          </div>
                        );
                      })}
                      {group.items.length > limit && (
                        <button
                          type="button"
                          onClick={() =>
                            setRoleLimits((current) => ({
                              ...current,
                              [group.role]: limit + 8,
                            }))
                          }
                          className="my-1 w-full rounded-lg py-1.5 text-[10.5px] font-medium text-blue-600 transition hover:bg-blue-50"
                        >
                          显示更多（剩余 {group.items.length - limit} 条）
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      <section>
        <div className="mb-1.5 flex items-center justify-between px-0.5">
          <h3 className="text-[12px] font-semibold text-slate-800">角色待确认</h3>
          <span
            className={`rounded-full px-2 py-0.5 text-[10.5px] font-medium tabular-nums ${
              report.uncertain.length > 0
                ? 'bg-amber-100/80 text-amber-800'
                : 'bg-emerald-50 text-emerald-700'
            }`}
          >
            {report.uncertain.length} 段
          </span>
        </div>
        {report.uncertain.length === 0 ? (
          <div className="surface-card flex items-center gap-2 px-3 py-2.5 text-[11px] text-slate-500">
            <IconCheckCircle className="h-4 w-4 shrink-0 text-emerald-600" />
            没有待确认角色，所有段落角色均已明确。
          </div>
        ) : (
          <div className="surface-card overflow-hidden">
            {visibleUncertain.map((item) => (
              <div
                key={item.para_index}
                data-testid="report-uncertain-row"
                data-para-index={item.para_index}
                className="border-b border-slate-100 px-3 py-2 last:border-b-0"
              >
                <div className="flex items-center gap-2">
                  <span className="w-7 shrink-0 font-mono text-[10.5px] text-slate-500 tabular-nums">
                    #{item.para_index}
                  </span>
                  <span
                    className="min-w-0 flex-1 truncate text-[11.5px] text-slate-700"
                    title={item.text_preview}
                  >
                    {item.text_preview.trim() ? item.text_preview : '空白段'}
                  </span>
                  <RoleSelect
                    value={item.role}
                    roles={roles}
                    compact
                    disabled={busy}
                    onChange={(role) => onChangeRole(item.para_index, role)}
                    ariaLabel={`调整第 ${item.para_index} 段角色`}
                    testId="report-role-select"
                  />
                </div>
                <div
                  className="mt-1 flex items-center gap-1.5 pl-9 text-[10.5px] text-slate-500"
                  title={item.reason}
                >
                  <span className="h-1 w-1 shrink-0 rounded-full bg-amber-500" />
                  <span className="truncate">待确认：{item.reason}</span>
                </div>
              </div>
            ))}
            {report.uncertain.length > UNCERTAIN_PREVIEW_LIMIT && (
              <button
                type="button"
                onClick={() => setShowAllUncertain((value) => !value)}
                className="w-full border-t border-slate-100 py-2 text-[10.5px] font-medium text-blue-600 transition hover:bg-blue-50"
              >
                {showAllUncertain
                  ? '收起待确认项'
                  : `展开全部（剩余 ${report.uncertain.length - UNCERTAIN_PREVIEW_LIMIT} 段）`}
              </button>
            )}
          </div>
        )}
      </section>

      {hasStructuralDiff && (
        <section className="surface-card p-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-[12px] font-semibold text-slate-800">页面、页眉页脚与表格差异</h3>
            <span className="text-[10.5px] text-slate-500 tabular-nums">
              {extraChanges.length + (s.noncompliant_tables > 0 ? 1 : 0)} 项
            </span>
          </div>
          <ul className="mt-2 space-y-1.5 text-[11px] leading-relaxed text-slate-600">
            {extraChanges.map((change, index) => (
              <li key={index} className="flex items-start gap-2">
                <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-slate-300" />
                <span className="selectable min-w-0 break-words">{change}</span>
              </li>
            ))}
            {s.noncompliant_tables > 0 && (
              <li className="flex items-start gap-2">
                <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-slate-300" />
                <span className="selectable">
                  表格结构：{s.noncompliant_tables} / {s.tables_total} 张将按预设调整框线、表头重复等
                </span>
              </li>
            )}
          </ul>
        </section>
      )}
    </div>
  );
}

function MetricCell({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: number | string;
  sub?: string;
  tone: 'slate' | 'red' | 'amber' | 'emerald';
}) {
  const valueClass = {
    slate: 'text-slate-900',
    red: 'text-red-600',
    amber: 'text-amber-600',
    emerald: 'text-emerald-600',
  }[tone];
  return (
    <div className="min-w-0 bg-white px-3 py-2">
      <div className={`truncate text-[17px] font-semibold leading-6 tabular-nums ${valueClass}`}>
        {value}
      </div>
      <div className="mt-0.5 truncate text-[10.5px] text-slate-500" title={label}>
        {label}
      </div>
      {sub && (
        <div className="mt-0.5 truncate text-[10.5px] text-slate-500 tabular-nums">{sub}</div>
      )}
    </div>
  );
}
