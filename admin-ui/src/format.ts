const numberFormat = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 2 });
const dateFormat = new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeStyle: 'short' });

export const count = (value: number) => numberFormat.format(value);
export const date = (value: string | null) => value ? dateFormat.format(new Date(value)) : '—';

export function bytes(value: number): string {
  if (value >= 1024 ** 3) return `${count(value / 1024 ** 3)} GiB`;
  if (value >= 1024 ** 2) return `${count(value / 1024 ** 2)} MiB`;
  if (value >= 1024) return `${count(value / 1024)} KiB`;
  return `${count(value)} B`;
}
