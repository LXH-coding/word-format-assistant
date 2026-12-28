import { useId } from 'react';
import type { ReactNode } from 'react';
import {
  ALIGN_OPTIONS,
  COMMON_CN_FONTS,
  COMMON_EN_FONTS,
  asNumber,
  firstFontCn,
  formatNumber,
  isRecord,
  roleSpecFieldErrors,
} from '../formatSummary';

interface RoleSpecEditorProps {
  role: string;
  spec: Record<string, unknown>;
  onChange: (nextSpec: Record<string, unknown>) => void;
  disabled?: boolean;
  showStyleControls?: boolean;
}

function setKey(spec: Record<string, unknown>, key: string, value: unknown): Record<string, unknown> {
  const next = { ...spec };
  if (value === undefined) delete next[key];
  else next[key] = value;
  return next;
}

function FieldRow({
  label,
  keep,
  onKeepChange,
  disabled,
  error,
  children,
  hint,
}: {
  label: string;
  keep: boolean;
  onKeepChange: (keep: boolean) => void;
  disabled?: boolean;
  error?: string;
  children?: ReactNode;
  hint?: string;
}) {
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-center justify-between gap-2">
        <span className="truncate text-[10.5px] font-medium text-slate-600">{label}</span>
        <label className="flex shrink-0 select-none items-center gap-1 text-[9.5px] text-slate-500">
          <input
            type="checkbox"
            checked={keep}
            disabled={disabled}
            onChange={(event) => onKeepChange(event.target.checked)}
            className="h-3 w-3 rounded border-slate-300 accent-slate-500"
          />
          保持原样
        </label>
      </div>
      {!keep && children}
      {hint && <div className="mt-1 text-[9.5px] leading-relaxed text-slate-400">{hint}</div>}
      {error && <div className="mt-1 text-[10px] leading-relaxed text-red-600">{error}</div>}
    </div>
  );
}

function NumberInput({
  value,
  onChange,
  disabled,
  min,
  step = 0.5,
  ariaLabel,
}: {
  value: unknown;
  onChange: (value: number) => void;
  disabled?: boolean;
  min?: number;
  step?: number;
  ariaLabel: string;
}) {
  const numberValue = asNumber(value);
  return (
    <input
      type="number"
      aria-label={ariaLabel}
      disabled={disabled}
      min={min}
      step={step}
      value={Number.isFinite(numberValue) ? numberValue : ''}
      onChange={(event) => {
        const raw = event.target.value;
        onChange(raw === '' ? Number.NaN : Number(raw));
      }}
      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50 disabled:text-slate-400"
    />
  );
}

function TextInput({
  value,
  onChange,
  disabled,
  placeholder,
  listId,
  ariaLabel,
}: {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;
  listId?: string;
  ariaLabel: string;
}) {
  return (
    <input
      type="text"
      aria-label={ariaLabel}
      disabled={disabled}
      value={value}
      list={listId}
      placeholder={placeholder}
      onChange={(event) => onChange(event.target.value)}
      className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none placeholder:text-slate-400 disabled:bg-slate-50 disabled:text-slate-400"
    />
  );
}

export default function RoleSpecEditor({
  role,
  spec,
  onChange,
  disabled = false,
  showStyleControls = false,
}: RoleSpecEditorProps) {
  const cnListId = useId();
  const enListId = useId();
  const errors = roleSpecFieldErrors(spec);
  const keep = (key: string) => !(key in spec);
  const update = (key: string, value: unknown) => onChange(setKey(spec, key, value));
  const keepChange = (key: string, defaultVal: unknown) => (isKeep: boolean) => {
    if (isKeep) update(key, undefined);
    else update(key, defaultVal);
  };

  const lineSpacing = isRecord(spec.line_spacing) ? spec.line_spacing : null;
  const lineType = lineSpacing ? String(lineSpacing.type || '') : '';
  const applyStyle = spec.apply_style !== false;
  const styleName = typeof spec.style_name === 'string' ? spec.style_name : '';
  const numbering = isRecord(spec.numbering) ? spec.numbering : null;

  return (
    <div className="space-y-2" data-testid={`role-spec-editor-${role}`}>
      <datalist id={cnListId}>
        {COMMON_CN_FONTS.map((font) => (
          <option key={font} value={font} />
        ))}
      </datalist>
      <datalist id={enListId}>
        {COMMON_EN_FONTS.map((font) => (
          <option key={font} value={font} />
        ))}
      </datalist>

      {showStyleControls && (
        <div className="space-y-1.5 rounded-lg border border-slate-200/80 bg-slate-50/80 p-2">
          <label className="flex items-start gap-2 text-[11px] text-slate-700">
            <input
              type="checkbox"
              checked={applyStyle}
              disabled={disabled}
              onChange={(event) => {
                if (event.target.checked) {
                  update('apply_style', true);
                } else {
                  const next = setKey(spec, 'apply_style', false);
                  delete next.style_name;
                  onChange(next);
                }
              }}
              className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 accent-blue-600"
            />
            <span>
              <span className="font-medium">排版时套用样式名</span>
              <span className="mt-0.5 block text-[10px] leading-relaxed text-slate-500">
                开启后，排版时会把对应段落的 Word 样式改成该样式名；关闭则只改字体字号段落格式，不改变原文档样式名。
              </span>
            </span>
          </label>
          <div>
            <div className="mb-1 text-[10.5px] font-medium text-slate-600">样式名（可选）</div>
            <TextInput
              ariaLabel="样式名"
              disabled={disabled}
              value={styleName}
              placeholder="留空使用角色默认样式"
              onChange={(value) => update('style_name', value.trim() ? value : undefined)}
            />
          </div>
        </div>
      )}

      {role === 'reference_item' && (
        <div className="space-y-1 rounded-lg bg-slate-50 px-2.5 py-2 text-[10px] leading-relaxed text-slate-500">
          <div>参考文献续行自动跟随参考文献项的格式，无需单独配置续行角色。</div>
          {numbering && typeof numbering.format === 'string' && (
            <div className="inline-flex items-center rounded-md bg-blue-50 px-2 py-0.5 text-[10.5px] font-medium text-blue-700">
              自动编号格式 <code>{numbering.format}</code>
            </div>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <FieldRow
          label="中文字体"
          keep={keep('font_cn')}
          onKeepChange={keepChange('font_cn', '宋体')}
          disabled={disabled}
          error={errors.font_cn}
        >
          <TextInput
            ariaLabel="中文字体"
            disabled={disabled}
            listId={cnListId}
            value={typeof spec.font_cn === 'string' ? spec.font_cn : firstFontCn(spec.font_cn)}
            onChange={(value) => update('font_cn', value)}
            placeholder="选择或输入字体名"
          />
        </FieldRow>
        <FieldRow
          label="西文字体"
          keep={keep('font_en')}
          onKeepChange={keepChange('font_en', 'Times New Roman')}
          disabled={disabled}
          error={errors.font_en}
        >
          <TextInput
            ariaLabel="西文字体"
            disabled={disabled}
            listId={enListId}
            value={typeof spec.font_en === 'string' ? spec.font_en : ''}
            onChange={(value) => update('font_en', value)}
            placeholder="选择或输入字体名"
          />
        </FieldRow>
        <FieldRow
          label="字号 (pt)"
          keep={keep('size_pt')}
          onKeepChange={keepChange('size_pt', 12)}
          disabled={disabled}
          error={errors.size_pt}
        >
          <NumberInput
            ariaLabel="字号 pt"
            disabled={disabled}
            min={0.1}
            step={0.5}
            value={spec.size_pt}
            onChange={(value) => update('size_pt', value)}
          />
        </FieldRow>
        <FieldRow
          label="加粗"
          keep={keep('bold')}
          onKeepChange={keepChange('bold', true)}
          disabled={disabled}
          error={errors.bold}
        >
          <select
            aria-label="加粗"
            disabled={disabled}
            value={spec.bold === true ? 'true' : 'false'}
            onChange={(event) => update('bold', event.target.value === 'true')}
            className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50 disabled:text-slate-400"
          >
            <option value="true">加粗</option>
            <option value="false">不加粗</option>
          </select>
        </FieldRow>
        <FieldRow
          label="对齐"
          keep={keep('align')}
          onKeepChange={keepChange('align', 'left')}
          disabled={disabled}
          error={errors.align}
        >
          <select
            aria-label="对齐"
            disabled={disabled}
            value={typeof spec.align === 'string' ? spec.align : 'left'}
            onChange={(event) => update('align', event.target.value)}
            className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50 disabled:text-slate-400"
          >
            {ALIGN_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </FieldRow>
        <FieldRow
          label="行距"
          keep={keep('line_spacing')}
          onKeepChange={(isKeep) => {
            if (isKeep) update('line_spacing', undefined);
            else update('line_spacing', { type: 'multiple', value: 1.25 });
          }}
          disabled={disabled}
          error={errors.line_spacing}
        >
          <div className="flex items-center gap-1.5">
            <select
              aria-label="行距类型"
              disabled={disabled}
              value={lineType || 'single'}
              onChange={(event) => {
                const type = event.target.value;
                if (type === 'single') update('line_spacing', { type: 'single' });
                else if (type === 'multiple') update('line_spacing', { type: 'multiple', value: 1.25 });
                else update('line_spacing', { type: 'exact', pt: 20 });
              }}
              className="control-field h-7 min-w-0 flex-1 px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50 disabled:text-slate-400"
            >
              <option value="single">单倍行距</option>
              <option value="multiple">多倍行距</option>
              <option value="exact">固定值</option>
            </select>
            {lineType === 'multiple' && (
              <div className="flex w-[86px] shrink-0 items-center gap-1">
                <NumberInput
                  ariaLabel="行距倍数"
                  disabled={disabled}
                  min={0.1}
                  step={0.05}
                  value={lineSpacing?.value}
                  onChange={(value) => update('line_spacing', { type: 'multiple', value })}
                />
                <span className="text-[10px] text-slate-500">倍</span>
              </div>
            )}
            {lineType === 'exact' && (
              <div className="flex w-[92px] shrink-0 items-center gap-1">
                <NumberInput
                  ariaLabel="行距固定值"
                  disabled={disabled}
                  min={0.1}
                  step={0.5}
                  value={lineSpacing?.pt}
                  onChange={(value) => update('line_spacing', { type: 'exact', pt: value })}
                />
                <span className="text-[10px] text-slate-500">磅</span>
              </div>
            )}
          </div>
        </FieldRow>
        <FieldRow
          label="首行缩进 (字符)"
          keep={keep('first_line_chars')}
          onKeepChange={keepChange('first_line_chars', 0)}
          disabled={disabled}
          error={errors.first_line_chars}
          hint="首行缩进与悬挂缩进互斥；同时设置时悬挂缩进优先。"
        >
          <NumberInput
            ariaLabel="首行缩进字符数"
            disabled={disabled}
            min={0}
            step={0.5}
            value={spec.first_line_chars}
            onChange={(value) => update('first_line_chars', value)}
          />
        </FieldRow>
        <FieldRow
          label="悬挂缩进 (字符)"
          keep={keep('hanging_chars')}
          onKeepChange={keepChange('hanging_chars', 0)}
          disabled={disabled}
          error={errors.hanging_chars}
        >
          <NumberInput
            ariaLabel="悬挂缩进字符数"
            disabled={disabled}
            min={0}
            step={0.5}
            value={spec.hanging_chars}
            onChange={(value) => update('hanging_chars', value)}
          />
        </FieldRow>
        <FieldRow
          label="左缩进 (字符)"
          keep={keep('left_chars')}
          onKeepChange={keepChange('left_chars', 0)}
          disabled={disabled}
          error={errors.left_chars}
        >
          <NumberInput
            ariaLabel="左缩进字符数"
            disabled={disabled}
            min={0}
            step={0.5}
            value={spec.left_chars}
            onChange={(value) => update('left_chars', value)}
          />
        </FieldRow>
        <FieldRow
          label="右缩进 (字符)"
          keep={keep('right_chars')}
          onKeepChange={keepChange('right_chars', 0)}
          disabled={disabled}
          error={errors.right_chars}
        >
          <NumberInput
            ariaLabel="右缩进字符数"
            disabled={disabled}
            min={0}
            step={0.5}
            value={spec.right_chars}
            onChange={(value) => update('right_chars', value)}
          />
        </FieldRow>
        <FieldRow
          label="段前 (磅)"
          keep={keep('space_before_pt')}
          onKeepChange={(isKeep) => {
            if (isKeep) {
              update('space_before_pt', undefined);
            } else {
              const next = setKey(spec, 'space_before_pt', 0);
              delete next.space_before_lines;
              onChange(next);
            }
          }}
          disabled={disabled}
          error={errors.space_before_pt}
          hint={
            spec.space_before_lines !== undefined
              ? `当前识别为行单位段距（段前 ${formatNumber(asNumber(spec.space_before_lines))} 行），直接输入磅数将替换为磅值段距`
              : undefined
          }
        >
          <NumberInput
            ariaLabel="段前磅数"
            disabled={disabled}
            min={0}
            step={0.5}
            value={spec.space_before_pt}
            onChange={(value) => {
              const next = setKey(spec, 'space_before_pt', value);
              delete next.space_before_lines;
              onChange(next);
            }}
          />
        </FieldRow>
        <FieldRow
          label="段后 (磅)"
          keep={keep('space_after_pt')}
          onKeepChange={(isKeep) => {
            if (isKeep) {
              update('space_after_pt', undefined);
            } else {
              const next = setKey(spec, 'space_after_pt', 0);
              delete next.space_after_lines;
              onChange(next);
            }
          }}
          disabled={disabled}
          error={errors.space_after_pt}
          hint={
            spec.space_after_lines !== undefined
              ? `当前识别为行单位段距（段后 ${formatNumber(asNumber(spec.space_after_lines))} 行），直接输入磅数将替换为磅值段距`
              : undefined
          }
        >
          <NumberInput
            ariaLabel="段后磅数"
            disabled={disabled}
            min={0}
            step={0.5}
            value={spec.space_after_pt}
            onChange={(value) => {
              const next = setKey(spec, 'space_after_pt', value);
              delete next.space_after_lines;
              onChange(next);
            }}
          />
        </FieldRow>
        <FieldRow
          label="大纲级别"
          keep={keep('outline_level')}
          onKeepChange={keepChange('outline_level', 1)}
          disabled={disabled}
          error={errors.outline_level}
        >
          <select
            aria-label="大纲级别"
            disabled={disabled}
            value={typeof spec.outline_level === 'number' ? String(spec.outline_level) : '1'}
            onChange={(event) => update('outline_level', Number(event.target.value))}
            className="control-field h-7 w-full px-2 text-[11px] text-slate-700 outline-none disabled:bg-slate-50 disabled:text-slate-400"
          >
            {Array.from({ length: 9 }, (_, index) => index + 1).map((level) => (
              <option key={level} value={level}>
                {level} 级
              </option>
            ))}
            <option value={10}>正文文本</option>
          </select>
        </FieldRow>
      </div>
    </div>
  );
}
