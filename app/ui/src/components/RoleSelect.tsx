import type { RoleOption } from '../types';
import { groupedRoleOptions, roleOptionLabel } from '../planGroups';

interface RoleSelectProps {
  value: string;
  roles: RoleOption[];
  onChange: (role: string) => void;
  disabled?: boolean;
  className?: string;
  ariaLabel?: string;
  testId?: string;
  compact?: boolean;
  includeSkip?: boolean;
  tone?: 'default' | 'amber';
}

export default function RoleSelect({
  value,
  roles,
  onChange,
  disabled = false,
  className = '',
  ariaLabel = '段落角色',
  testId,
  compact = false,
  includeSkip = true,
  tone = 'default',
}: RoleSelectProps) {
  const groups = groupedRoleOptions(roles)
    .map((group) => ({
      ...group,
      options: includeSkip ? group.options : group.options.filter((option) => option.value !== 'skip'),
    }))
    .filter((group) => group.options.length > 0);
  const known = roles.some((role) => role.value === value);

  return (
    <select
      data-testid={testId}
      aria-label={ariaLabel}
      title={ariaLabel}
      value={value}
      disabled={disabled}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => event.stopPropagation()}
      onChange={(event) => onChange(event.target.value)}
      className={`shrink-0 rounded-lg border outline-none transition disabled:cursor-not-allowed disabled:opacity-50 ${
        tone === 'amber'
          ? 'border-amber-300/80 bg-amber-50/60 text-amber-900 focus:border-amber-400 focus:ring-2 focus:ring-amber-500/15'
          : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300 focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15'
      } ${
        compact ? 'h-7 w-[92px] px-2 text-[10.5px]' : 'h-8 w-full px-2.5 text-[11.5px]'
      } ${className}`}
    >
      {!known && <option value={value}>{value || '未映射（沿用预设）'}</option>}
      {groups.map((group) => (
        <optgroup key={group.label} label={group.label}>
          {group.options.map((role) => (
            <option key={role.value} value={role.value}>
              {roleOptionLabel(role)}
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}
