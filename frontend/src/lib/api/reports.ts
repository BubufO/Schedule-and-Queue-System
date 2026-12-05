import { apiFetch, apiFetchText } from '@/lib/api/client';
import type { Priority } from '@/lib/types';

export type ReportFilters = {
  serviceId: string;
  startDate: string;
  endDate: string;
};

export type Usage = {
  totalVisits: number;
  waiting: number;
  serving: number;
  served: number;
  left: number;
  removed: number;
  cancelled: number;
  averageWaitMinutes: number | null;
};

export type QueueReport = {
  usage: Usage;
  customers: { userId: string; name: string; totalVisits: number }[];
  services: {
    serviceId: string;
    name: string;
    description: string | null;
    durationMinutes: number | null;
    priority: Priority | null;
    queueStatus: 'open' | 'closed' | 'deleted';
    usage: Usage;
  }[];
  visits: {
    id: string;
    userId: string | null;
    name: string;
    serviceId: string;
    serviceName: string;
    ticket: string;
    status: 'waiting' | 'serving' | 'served' | 'left' | 'removed' | 'cancelled';
    joinedAt: string;
    startedAt: string | null;
    endedAt: string | null;
    waitMinutes: number | null;
  }[];
};

function reportPath(filters: ReportFilters, extension = '') {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value.trim()) params.set(key, value.trim());
  }
  const query = params.toString();
  return `/reports/queue-activity${extension}${query ? `?${query}` : ''}`;
}

export function getQueueReport(filters: ReportFilters) {
  return apiFetch<QueueReport>('GET', reportPath(filters));
}

export function exportQueueReport(filters: ReportFilters) {
  return apiFetchText(reportPath(filters, '.csv'));
}
