export function inr(amount: number): string {
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(amount);
}

export function shortDate(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-IN', {
    day: 'numeric',
    month: 'short',
    hour: 'numeric',
    minute: '2-digit',
  }).format(date);
}

export function statusClass(status: string): string {
  if (['delivered', 'confirmed', 'approved'].includes(status)) return 'green';
  if (['cancelled', 'rejected', 'failed'].includes(status)) return 'red';
  if (['pending_confirmation', 'draft', 'pending'].includes(status)) return 'amber';
  return '';
}
