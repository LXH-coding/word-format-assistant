import type { PlanItem } from '../types';
import { comparisonRows } from '../planGroups';

export default function FormatCompare({ item }: { item: PlanItem }) {
  const rows = comparisonRows(item);

  if (rows.length === 0) {
    return (
      <div className="rounded-lg bg-white px-2.5 py-2 text-[11px] text-slate-500">
        当前范围不调整此段格式。
      </div>
    );
  }

  return (
    <div className="selectable overflow-hidden rounded-lg border border-slate-200/80 bg-white">
      <table className="w-full table-fixed border-collapse text-left text-[10.5px]">
        <thead>
          <tr className="border-b border-slate-200/80 bg-slate-50 text-[10.5px] font-medium text-slate-500">
            <th className="w-[30%] px-2.5 py-1.5 font-medium">项目</th>
            <th className="w-[35%] px-2.5 py-1.5 font-medium">当前</th>
            <th className="w-[35%] px-2.5 py-1.5 font-medium">目标</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.key}
              className={`border-b border-slate-100 last:border-b-0 ${
                row.changed ? 'bg-blue-50/30' : ''
              }`}
            >
              <td className="break-words px-2.5 py-1.5 align-top text-slate-500">{row.label}</td>
              <td
                className={`break-words px-2.5 py-1.5 align-top ${
                  row.changed ? 'text-slate-600' : 'text-slate-500'
                }`}
              >
                {row.current}
              </td>
              <td
                className={`break-words px-2.5 py-1.5 align-top ${
                  row.changed ? 'font-medium text-blue-700' : 'text-slate-500'
                }`}
              >
                {row.target}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
