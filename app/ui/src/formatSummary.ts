export type SpecRecord = Record<string, unknown>;

export const CN_FONT_NAMES: [number, string][] = [
  [42, '初号'],
  [36, '小初'],
  [26, '一号'],
  [24, '小一'],
  [22, '二号'],
  [18, '小二'],
  [16, '三号'],
  [15, '小三'],
  [14, '四号'],
  [12, '小四'],
  [10.5, '五号'],
  [9, '小五'],
  [7.5, '六号'],
  [6.5, '小六'],
  [5.5, '七号'],
  [5, '八号'],
];

export const COMMON_CN_FONTS = [
  '宋体',
  '仿宋_GB2312',
  '仿宋',
  '楷体_GB2312',
  '楷体',
  '黑体',
  '微软雅黑',
  '方正小标宋简体',
  '等线',
  '新宋体',
];

export const COMMON_EN_FONTS = [
  'Times New Roman',
  'Arial',
  'Calibri',
  'Cambria',
  'Georgia',
  'Segoe UI',
];

export const ALIGN_OPTIONS: { value: string; label: string }[] = [
  { value: 'left', label: '左对齐' },
  { value: 'center', label: '居中' },
  { value: 'right', label: '右对齐' },
  { value: 'justify', label: '两端对齐' },
];

export const ALIGN_LABELS: Record<string, string> = {
  left: '左对齐',
  center: '居中',
  right: '右对齐',
  justify: '两端对齐',
};

export function isRecord(value: unknown): value is SpecRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function asNumber(value: unknown): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : Number.NaN;
}

export function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return '';
  return Number.isInteger(value) ? String(value) : String(Math.round(value * 100) / 100);
}

export function fontSizeLabel(pt: number): string {
  if (!Number.isFinite(pt) || pt <= 0) return '';
  const match = CN_FONT_NAMES.find(([size]) => Math.abs(size - pt) < 0.01);
  const ptText = formatNumber(pt);
  return match ? `${match[1]}(${ptText}pt)` : `${ptText}pt`;
}

export function firstFontCn(value: unknown): string {
  if (typeof value === 'string') return value.trim();
  if (Array.isArray(value)) {
    const first = value.find((item) => typeof item === 'string' && item.trim());
    return typeof first === 'string' ? first.trim() : '';
  }
  return '';
}

export function mmToCm(mm: number): number {
  return Math.round((mm / 10) * 1000) / 1000;
}

export function cmToMm(cm: number): number {
  return Math.round(cm * 10 * 100) / 100;
}

export function formatRoleSummary(spec: SpecRecord): string {
  const tokens: string[] = [];
  const cn = firstFontCn(spec.font_cn);
  const en = typeof spec.font_en === 'string' ? spec.font_en.trim() : '';
  if (cn || en) {
    tokens.push([cn, en].filter(Boolean).join(' / '));
  }
  if (typeof spec.size_pt === 'number' && Number.isFinite(spec.size_pt) && spec.size_pt > 0) {
    tokens.push(fontSizeLabel(spec.size_pt));
  }
  if (spec.bold === true) tokens.push('加粗');
  else if (spec.bold === false) tokens.push('不加粗');
  if (typeof spec.align === 'string' && spec.align) {
    tokens.push(ALIGN_LABELS[spec.align] ?? spec.align);
  }
  if (isRecord(spec.line_spacing)) {
    const ls = spec.line_spacing;
    if (ls.type === 'single') tokens.push('单倍行距');
    else if (ls.type === 'multiple' && typeof ls.value === 'number' && Number.isFinite(ls.value)) {
      tokens.push(`${formatNumber(ls.value)}倍行距`);
    } else if (ls.type === 'exact' && typeof ls.pt === 'number' && Number.isFinite(ls.pt)) {
      tokens.push(`固定值${formatNumber(ls.pt)}磅行距`);
    }
  }
  if (spec.first_line_chars !== undefined) {
    tokens.push(`首行缩进${formatNumber(asNumber(spec.first_line_chars))}字符`);
  }
  if (spec.hanging_chars !== undefined) {
    tokens.push(`悬挂缩进${formatNumber(asNumber(spec.hanging_chars))}字符`);
  }
  if (spec.left_chars !== undefined) {
    tokens.push(`左缩进${formatNumber(asNumber(spec.left_chars))}字符`);
  }
  if (spec.right_chars !== undefined) {
    tokens.push(`右缩进${formatNumber(asNumber(spec.right_chars))}字符`);
  }
  if (spec.left_cm !== undefined) {
    tokens.push(`左缩进${formatNumber(asNumber(spec.left_cm))}cm`);
  }
  if (spec.hanging_cm !== undefined) {
    tokens.push(`悬挂缩进${formatNumber(asNumber(spec.hanging_cm))}cm`);
  }
  const beforeLine = spec.space_before_lines;
  const afterLine = spec.space_after_lines;
  const beforePt = spec.space_before_pt;
  const afterPt = spec.space_after_pt;
  if (
    beforeLine !== undefined ||
    beforePt !== undefined ||
    afterLine !== undefined ||
    afterPt !== undefined
  ) {
    const before =
      beforeLine !== undefined
        ? `${formatNumber(asNumber(beforeLine))}行`
        : beforePt !== undefined
          ? `${formatNumber(asNumber(beforePt))}磅`
          : '';
    const after =
      afterLine !== undefined
        ? `${formatNumber(asNumber(afterLine))}行`
        : afterPt !== undefined
          ? `${formatNumber(asNumber(afterPt))}磅`
          : '';
    const spacing = [before ? `段前${before}` : '', after ? `段后${after}` : '']
      .filter(Boolean)
      .join(' ');
    if (spacing) tokens.push(spacing);
  }
  if (spec.outline_level !== undefined) {
    const level = asNumber(spec.outline_level);
    tokens.push(Number.isInteger(level) && level === 10 ? '大纲级别：正文文本' : `大纲级别：${formatNumber(level)}级`);
  }
  if (spec.page_break_before === true) tokens.push('段前分页');
  return `${tokens.length > 0 ? tokens.join(' · ') : '未指定格式'} · 未列项保持原格式`;
}

export function roleSpecFieldErrors(spec: SpecRecord): Record<string, string> {
  const errors: Record<string, string> = {};
  const checkPositive = (key: string, integer = false) => {
    if (!(key in spec)) return;
    const value = spec[key];
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      errors[key] = '请输入有效数字';
    } else if (integer && !Number.isInteger(value)) {
      errors[key] = '必须是整数';
    } else if (value <= 0) {
      errors[key] = '必须大于 0';
    }
  };
  const checkNonNegative = (key: string) => {
    if (!(key in spec)) return;
    const value = spec[key];
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      errors[key] = '请输入有效数字';
    } else if (value < 0) {
      errors[key] = '不能为负数';
    }
  };
  checkPositive('size_pt');
  if (isRecord(spec.line_spacing)) {
    const ls = spec.line_spacing;
    if (ls.type === 'multiple') {
      const v = ls.value;
      if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) errors.line_spacing = '倍数必须大于 0';
    } else if (ls.type === 'exact') {
      const v = ls.pt;
      if (typeof v !== 'number' || !Number.isFinite(v) || v <= 0) errors.line_spacing = '固定值必须大于 0 磅';
    } else if (ls.type !== 'single') {
      errors.line_spacing = '行距类型无效';
    }
  }
  for (const key of [
    'first_line_chars',
    'hanging_chars',
    'left_chars',
    'right_chars',
    'left_cm',
    'hanging_cm',
    'space_before_pt',
    'space_after_pt',
    'space_before_lines',
    'space_after_lines',
  ]) {
    checkNonNegative(key);
  }
  if ('outline_level' in spec) {
    const ol = spec.outline_level;
    if (typeof ol !== 'number' || !Number.isInteger(ol) || ol < 1 || ol > 10) {
      errors.outline_level = '大纲级别必须是 1–10 的整数';
    }
  }
  if ('font_cn' in spec) {
    const v = spec.font_cn;
    const valid = typeof v === 'string' ? Boolean(v.trim()) : Array.isArray(v) && v.length > 0 && v.every((x) => typeof x === 'string' && x.trim());
    if (!valid) errors.font_cn = '字体名不能为空';
  }
  if ('font_en' in spec) {
    const v = spec.font_en;
    if (typeof v !== 'string' || !v.trim()) errors.font_en = '字体名不能为空';
  }
  if ('bold' in spec && typeof spec.bold !== 'boolean') errors.bold = '必须是布尔值';
  if ('align' in spec && !['left', 'center', 'right', 'justify'].includes(String(spec.align))) {
    errors.align = '对齐方式无效';
  }
  if ('apply_style' in spec && typeof spec.apply_style !== 'boolean') errors.apply_style = '必须是布尔值';
  return errors;
}

export const ROLE_SAMPLE_TEXT: Record<string, string> = {
  title: '文档标题示例文字',
  heading1: '一级标题示例文字',
  heading2: '二级标题示例文字',
  heading3: '三级标题示例文字',
  body: '正文示例文字，用于预览字体、字号与段落行距。',
  abstract_cn_body: '中文摘要示例文字，用于预览字体、字号与段落行距。',
  abstract_en_body: 'English abstract sample text for preview.',
  caption_figure: '图1 图题示例文字',
  caption_table: '表1 表题示例文字',
  table_text: '表格内文字示例',
  reference_item: '[1] 参考文献条目示例文字',
  reference_continuation: '参考文献续行示例文字',
  list_item: '列表项示例文字',
  date: '2026年12月28日',
  attachment: '附件：示例说明',
  signature: '落款单位名称',
};

export function sampleTextForRole(role: string, label?: string): string {
  return ROLE_SAMPLE_TEXT[role] || `${label || '文本'}示例文字`;
}
