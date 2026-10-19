/** Explicit Singapore scenario input: never infer a browser timezone or default time. */
export function singaporeDepartureIso(value: string): string {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?$/.test(value)) throw new Error("An explicit departure time is required.");
  const normalized = value.length === 16 ? `${value}:00` : value;
  const date = new Date(`${normalized}+08:00`);
  if (!Number.isFinite(date.getTime()) || new Date(date.getTime() + 8 * 3600000).toISOString().slice(0, 19) !== normalized) throw new Error("Invalid Singapore departure time.");
  return date.toISOString();
}

export function singaporeInputTime(value: string): string {
  if (!/(?:Z|[+-]\d{2}:\d{2})$/.test(value)) throw new Error("Stored departure time must include its timezone.");
  return new Date(new Date(value).getTime() + 8 * 3600000).toISOString().slice(0, 19);
}
