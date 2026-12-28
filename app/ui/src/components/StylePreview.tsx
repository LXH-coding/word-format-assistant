import type { CSSProperties } from 'react';
import type { SpecRecord } from '../formatSummary';
import {
  asNumber,
  firstFontCn,
  formatRoleSummary,
  isRecord,
  sampleTextForRole,
} from '../formatSummary';

interface StylePreviewProps {
  spec: SpecRecord;
  role: string;
  roleLabel?: string;
  sampleText?: string;
  missingFonts?: string[];
  compact?: boolean;
}

export default function StylePreview({
  spec,
  role,
  roleLabel,
  sampleText,
  missingFonts = [],
  compact = false,
}: StylePreviewProps) {
  const summary = formatRoleSummary(spec);
  const cn = firstFontCn(spec.font_cn);
  const en = typeof spec.font_en === 'string' ? spec.font_en.trim() : '';
  const fontFamily = [en, cn]
    .filter(Boolean)
    .map((font) => `"${font.replace(/"/g, '')}"`)
    .concat('sans-serif')
    .join(', ');
  const rawSize = asNumber(spec.size_pt);
  const size = Number.isFinite(rawSize) && rawSize > 0 ? rawSize : 12;
  const previewStyle: CSSProperties = {
    fontFamily,
    fontSize: `${size}pt`,
    fontWeight: spec.bold === true ? 700 : 400,
    textAlign:
      spec.align === 'center' || spec.align === 'right' || spec.align === 'justify'
        ? spec.align
        : 'left',
    textIndent: 0,
  };
  if (isRecord(spec.line_spacing)) {
    const ls = spec.line_spacing;
    if (ls.type === 'multiple' && typeof ls.value === 'number' && ls.value > 0) {
      previewStyle.lineHeight = ls.value;
    } else if (ls.type === 'exact' && typeof ls.pt === 'number' && ls.pt > 0) {
      previewStyle.lineHeight = `${ls.pt}pt`;
    } else if (ls.type === 'single') {
      previewStyle.lineHeight = 1;
    }
  }
  const hanging = asNumber(spec.hanging_chars);
  const firstLine = asNumber(spec.first_line_chars);
  if (Number.isFinite(hanging) && hanging > 0) {
    previewStyle.paddingLeft = `${Math.min(hanging, 8)}em`;
    previewStyle.textIndent = `-${Math.min(hanging, 8)}em`;
  } else if (Number.isFinite(firstLine) && firstLine > 0) {
    previewStyle.textIndent = `${Math.min(firstLine, 8)}em`;
  }
  const beforeLines = asNumber(spec.space_before_lines);
  const afterLines = asNumber(spec.space_after_lines);
  const beforePt = asNumber(spec.space_before_pt);
  const afterPt = asNumber(spec.space_after_pt);
  const before = Number.isFinite(beforePt) ? beforePt : Number.isFinite(beforeLines) ? beforeLines * 12 : 0;
  const after = Number.isFinite(afterPt) ? afterPt : Number.isFinite(afterLines) ? afterLines * 12 : 0;
  previewStyle.marginTop = `${Math.max(0, Math.min(8, before * 0.3))}px`;
  previewStyle.marginBottom = `${Math.max(0, Math.min(8, after * 0.3))}px`;

  const text = (sampleText && sampleText.trim()) || sampleTextForRole(role, roleLabel);

  return (
    <div className="space-y-1.5">
      <div
        data-testid="style-summary"
        className="selectable break-words rounded-lg bg-slate-50 px-2.5 py-1.5 text-[10.5px] leading-relaxed text-slate-600"
      >
        {summary}
      </div>
      {missingFonts.length > 0 && (
        <div
          data-testid="missing-font-warning"
          className="flex items-start gap-1.5 rounded-lg border border-amber-200/80 bg-amber-50 px-2.5 py-1.5 text-[10.5px] leading-relaxed text-amber-800"
        >
          <span>
            本机未安装「{missingFonts.join('、')}」，预览为字体回退效果
          </span>
        </div>
      )}
      <div
        data-testid="style-preview"
        className={`selectable overflow-hidden break-words rounded-xl border border-slate-200/80 bg-white ${
          compact ? 'px-3 py-2' : 'px-3 py-2.5'
        }`}
      >
        <div style={previewStyle} className="break-words text-slate-800">
          {text}
        </div>
      </div>
    </div>
  );
}
