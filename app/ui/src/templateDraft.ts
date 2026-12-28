export type SpecRecord = Record<string, unknown>;

export interface RoleCardDraftState {
  sourceId: string | null;
  spec: SpecRecord;
  applyStyle: boolean;
  touched: boolean;
  editedKeys: string[];
}

export interface BaseFieldDraft {
  page: SpecRecord;
  pageEditedKeys: string[];
  headerSpec: SpecRecord;
  headerEditedKeys: string[];
  pageNumberEnabled: boolean;
  pageNumberSpec: SpecRecord;
  pageNumberEditedKeys: string[];
  pageNumberEnabledEdited: boolean;
}

export interface BaseFieldOverlayResult {
  page: SpecRecord;
  headerSpec: SpecRecord;
  pageNumberEnabled: boolean;
  pageNumberSpec: SpecRecord;
}

export function cloneSpec<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    return a.every((item, index) => deepEqual(item, b[index]));
  }
  const aRecord = a as SpecRecord;
  const bRecord = b as SpecRecord;
  const aKeys = Object.keys(aRecord);
  const bKeys = Object.keys(bRecord);
  if (aKeys.length !== bKeys.length) return false;
  return aKeys.every(
    (key) => Object.prototype.hasOwnProperty.call(bRecord, key) && deepEqual(aRecord[key], bRecord[key]),
  );
}

export function computeEditedKeys(
  prevSpec: SpecRecord | undefined,
  nextSpec: SpecRecord | undefined,
  existingKeys: string[] | undefined,
): string[] {
  const edited = new Set(existingKeys || []);
  const prev = prevSpec || {};
  const next = nextSpec || {};
  const keys = new Set([...Object.keys(prev), ...Object.keys(next)]);
  for (const key of keys) {
    const inPrev = Object.prototype.hasOwnProperty.call(prev, key);
    const inNext = Object.prototype.hasOwnProperty.call(next, key);
    if (!inPrev || !inNext || !deepEqual(prev[key], next[key])) edited.add(key);
  }
  return Array.from(edited);
}

export function overlayEditedFields(
  baseSpec: SpecRecord | undefined,
  editedSpec: SpecRecord | undefined,
  editedKeys: string[] | undefined,
): SpecRecord {
  const result = cloneSpec(baseSpec || {});
  const edited = editedSpec || {};
  for (const key of editedKeys || []) {
    if (Object.prototype.hasOwnProperty.call(edited, key)) {
      result[key] = cloneSpec(edited[key]);
    } else {
      delete result[key];
    }
  }
  return result;
}

export function mergeRoleSpec(
  defaultSpec: SpecRecord | undefined,
  styleSpec: SpecRecord | undefined,
  editedSpec: SpecRecord | undefined,
  editedKeys: string[] | undefined,
): SpecRecord {
  const result = cloneSpec(defaultSpec || {});
  const editedKeyList = editedKeys || [];
  const editedSet = new Set(editedKeyList);
  const style = styleSpec || {};
  for (const [key, value] of Object.entries(style)) {
    if (!editedSet.has(key)) result[key] = cloneSpec(value);
  }
  for (const key of editedKeyList) {
    if (Object.prototype.hasOwnProperty.call(editedSpec || {}, key)) {
      result[key] = cloneSpec((editedSpec as SpecRecord)[key]);
    } else {
      delete result[key];
    }
  }
  return result;
}

function roleHasExplicitChange(card: RoleCardDraftState): boolean {
  return Boolean(card.sourceId) || card.editedKeys.length > 0 || card.touched;
}

export function buildFinalRoleSpec(
  card: RoleCardDraftState,
  role: string,
  defaultRoles: Record<string, SpecRecord>,
  specsByStyle: Record<string, SpecRecord>,
): SpecRecord {
  const defaultSpec = defaultRoles[role] || {};
  if (!roleHasExplicitChange(card)) return cloneSpec(defaultSpec);
  const styleSpec = card.sourceId ? specsByStyle[card.sourceId] || {} : {};
  const spec = mergeRoleSpec(defaultSpec, styleSpec, card.spec, card.editedKeys);
  if (card.applyStyle) {
    spec.apply_style = true;
    if (typeof styleSpec.style_name === 'string' && styleSpec.style_name) {
      spec.style_name = styleSpec.style_name;
    }
  } else {
    spec.apply_style = false;
    delete spec.style_name;
  }
  return spec;
}

export function assembleTemplateRoles(
  roleOrder: string[],
  roleStates: Record<string, RoleCardDraftState>,
  defaultRoles: Record<string, SpecRecord>,
  specsByStyle: Record<string, SpecRecord>,
): Record<string, SpecRecord> {
  const output: Record<string, SpecRecord> = {};
  for (const role of roleOrder) {
    const card = roleStates[role];
    if (!card) continue;
    output[role] = buildFinalRoleSpec(card, role, defaultRoles, specsByStyle);
  }
  return output;
}

export function rebaseRoleCards(
  roleStates: Record<string, RoleCardDraftState>,
  nextDefaults: Record<string, SpecRecord>,
  specsByStyle: Record<string, SpecRecord>,
): Record<string, RoleCardDraftState> {
  const nextStates: Record<string, RoleCardDraftState> = {};
  for (const [role, card] of Object.entries(roleStates)) {
    const styleSpec = card.sourceId ? specsByStyle[card.sourceId] || {} : {};
    nextStates[role] = {
      ...card,
      spec: mergeRoleSpec(nextDefaults[role] || {}, styleSpec, card.spec, card.editedKeys),
    };
  }
  return nextStates;
}

export function mergePageHeaderState(
  nextDraft: SpecRecord,
  current: BaseFieldDraft,
): BaseFieldOverlayResult {
  const nextPage =
    typeof nextDraft.page === 'object' && nextDraft.page !== null && !Array.isArray(nextDraft.page)
      ? (nextDraft.page as SpecRecord)
      : {};
  const page = overlayEditedFields(nextPage, current.page, current.pageEditedKeys);

  const nextHeader =
    typeof nextDraft.header === 'object' && nextDraft.header !== null && !Array.isArray(nextDraft.header)
      ? (nextDraft.header as SpecRecord)
      : {};
  const headerSpec = overlayEditedFields(nextHeader, current.headerSpec, current.headerEditedKeys);

  const nextPageNumber =
    typeof nextDraft.page_number === 'object' &&
    nextDraft.page_number !== null &&
    !Array.isArray(nextDraft.page_number)
      ? (nextDraft.page_number as SpecRecord)
      : null;
  const pageNumberEnabled = current.pageNumberEnabledEdited
    ? current.pageNumberEnabled
    : Boolean(nextPageNumber);
  const pageNumberSpec = overlayEditedFields(
    nextPageNumber || { format: '{PAGE}', position: 'center' },
    current.pageNumberSpec,
    current.pageNumberEditedKeys,
  );
  return { page, headerSpec, pageNumberEnabled, pageNumberSpec };
}
