import { useState } from 'react';
import { Platform, Share, StyleSheet, View } from 'react-native';

import { AdminNav } from '@/components/admin-nav';
import { ThemedText } from '@/components/themed-text';
import { AppButton, Card, Field, FilterChips, Screen, SectionLabel, TextField } from '@/components/ui';
import { exportQueueReport, getQueueReport, type QueueReport, type ReportFilters, type Usage } from '@/lib/api/reports';
import { messageOf, useQueueStore } from '@/lib/queue-store';
import { Spacing } from '@/lib/theme';

const EMPTY_FILTERS: ReportFilters = { serviceId: '', startDate: '', endDate: '' };
const PREVIEW_SIZE = 20;
const FILENAME = 'queuesmart-queue-report.csv';

function waitLabel(minutes: number | null) {
  return minutes === null ? '—' : `${minutes.toLocaleString(undefined, { maximumFractionDigits: 2 })} min`;
}

function formatTime(timestamp: string) {
  return new Date(timestamp).toLocaleString(undefined, { timeZone: 'UTC', timeZoneName: 'short' });
}

function visitCount(count: number) {
  return `${count} ${count === 1 ? 'visit' : 'visits'}`;
}

function QueueCounts({ usage }: { usage: Usage }) {
  return (
    <>
      <ThemedText type="small">
        {`${visitCount(usage.totalVisits)} · ${usage.served} served · ${usage.waiting} waiting · ${usage.serving} in service`}
      </ThemedText>
      <ThemedText type="small" themeColor="textSecondary">
        {`${usage.left} left · ${usage.removed} removed · ${usage.cancelled} cancelled · Average wait ${waitLabel(usage.averageWaitMinutes)}`}
      </ThemedText>
    </>
  );
}

export default function ReportsScreen() {
  const { services } = useQueueStore();
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [result, setResult] = useState<{ filters: ReportFilters; report: QueueReport } | null>(null);
  const [busy, setBusy] = useState<'generate' | 'export' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [visitLimit, setVisitLimit] = useState(PREVIEW_SIZE);
  const [customerLimit, setCustomerLimit] = useState(PREVIEW_SIZE);
  const report = result?.report;
  const serviceOptions = new Map(services.map((service) => [service.id, service.name]));
  for (const service of report?.services ?? []) {
    if (!serviceOptions.has(service.serviceId)) serviceOptions.set(service.serviceId, service.name);
  }
  if (filters.serviceId && !serviceOptions.has(filters.serviceId)) {
    serviceOptions.set(filters.serviceId, filters.serviceId);
  }
  const options = [
    { value: '', label: 'All services' },
    ...Array.from(serviceOptions, ([value, label]) => ({ value, label })),
  ];
  const filtersChanged = result && (
    filters.serviceId !== result.filters.serviceId ||
    filters.startDate !== result.filters.startDate ||
    filters.endDate !== result.filters.endDate
  );

  async function generate() {
    setError(null);
    setBusy('generate');
    try {
      const next = await getQueueReport(filters);
      setResult({ filters, report: next });
      setVisitLimit(PREVIEW_SIZE);
      setCustomerLimit(PREVIEW_SIZE);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(null);
    }
  }

  async function exportCsv() {
    if (!result) return;
    setError(null);
    setBusy('export');
    try {
      const csv = await exportQueueReport(result.filters);
      if (Platform.OS !== 'web') {
        await Share.share({ title: FILENAME, message: csv });
        return;
      }
      const url = URL.createObjectURL(new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = FILENAME;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <Screen title="Queue Reports" subtitle="Review participation, service activity, and actual wait times." nav={<AdminNav />}>
      <Card>
        <Field label="Service">
          <FilterChips options={options} value={filters.serviceId} onChange={(serviceId) => setFilters((current) => ({ ...current, serviceId }))} />
        </Field>
        <View style={styles.row}>
          <View style={styles.dateField}>
            <Field label="Joined from">
              <TextField accessibilityLabel="Joined from (UTC)" placeholder="YYYY-MM-DD" value={filters.startDate}
                maxLength={10} onChangeText={(startDate) => setFilters((current) => ({ ...current, startDate }))} />
            </Field>
          </View>
          <View style={styles.dateField}>
            <Field label="Joined through">
              <TextField accessibilityLabel="Joined through (UTC)" placeholder="YYYY-MM-DD" value={filters.endDate}
                maxLength={10} onChangeText={(endDate) => setFilters((current) => ({ ...current, endDate }))} />
            </Field>
          </View>
        </View>
        <ThemedText type="small" themeColor="textSecondary">
          Dates include the entire day in UTC. Leave both blank for all dates.
        </ThemedText>
        <View style={styles.row}>
          <AppButton label={busy === 'generate' ? 'Generating…' : 'Generate report'} variant="primary"
            disabled={busy !== null} onPress={generate} />
          {report && (
            <AppButton
              label={busy === 'export' ? 'Exporting…' : Platform.OS === 'web' ? 'Download CSV' : 'Share CSV text'}
              disabled={busy !== null || !!filtersChanged} onPress={exportCsv} />
          )}
        </View>
        {error && <ThemedText accessibilityRole="alert" themeColor="danger">{error}</ThemedText>}
        {filtersChanged && (
          <ThemedText type="small" themeColor="textSecondary">Generate the report to apply the new filters.</ThemedText>
        )}
      </Card>

      {report && (
        <>
          <SectionLabel>Queue usage</SectionLabel>
          <Card>
            <QueueCounts usage={report.usage} />
            <ThemedText type="small" themeColor="textSecondary">
              Average wait measures time from joining to the start of service for completed visits.
            </ThemedText>
          </Card>
          <SectionLabel>Service activity</SectionLabel>
          <Card>
            {report.services.length === 0 && <ThemedText>No services match this report.</ThemedText>}
            {report.services.map((service) => (
              <View style={styles.item} key={JSON.stringify([service.serviceId, service.name, service.queueStatus])}>
                <ThemedText type="smallBold">{service.name}</ThemedText>
                {service.description && <ThemedText type="small">{service.description}</ThemedText>}
                <ThemedText type="small" themeColor="textSecondary">
                  {service.queueStatus === 'deleted'
                    ? 'Deleted service'
                    : `${service.queueStatus === 'open' ? 'Open' : 'Closed'} · ${service.durationMinutes} min per visit · ${service.priority} priority`}
                </ThemedText>
                <QueueCounts usage={service.usage} />
              </View>
            ))}
          </Card>
          <SectionLabel>{`Registered customers (${report.customers.length})`}</SectionLabel>
          <Card>
            {report.customers.length === 0 && <ThemedText>No registered customers match this report.</ThemedText>}
            {report.customers.slice(0, customerLimit).map((customer) => (
              <View style={styles.item} key={customer.userId}>
                <ThemedText type="smallBold">{customer.name}</ThemedText>
                <ThemedText type="small" themeColor="textSecondary">
                  {`${customer.userId} · ${visitCount(customer.totalVisits)}`}
                </ThemedText>
              </View>
            ))}
            {report.customers.length > customerLimit && (
              <AppButton label="Show more customers" onPress={() => setCustomerLimit((limit) => limit + PREVIEW_SIZE)} />
            )}
          </Card>
          <SectionLabel>Queue participation</SectionLabel>
          <Card>
            {report.visits.length === 0 && <ThemedText>No visits match this report.</ThemedText>}
            {report.visits.slice(0, visitLimit).map((visit) => (
              <View style={styles.item} key={visit.id}>
                <ThemedText type="smallBold">{visit.name}</ThemedText>
                <ThemedText type="small">{`${visit.serviceName} · ${visit.ticket} · ${visit.status}`}</ThemedText>
                {visit.userId && <ThemedText type="small" themeColor="textSecondary">{visit.userId}</ThemedText>}
                <ThemedText type="small" themeColor="textSecondary">
                  {`Joined ${formatTime(visit.joinedAt)}`}
                  {visit.startedAt && ` · Started ${formatTime(visit.startedAt)}`}
                  {visit.endedAt && ` · Ended ${formatTime(visit.endedAt)}`}
                </ThemedText>
              </View>
            ))}
            {report.visits.length > visitLimit && (
              <AppButton label="Show more visits" onPress={() => setVisitLimit((limit) => limit + PREVIEW_SIZE)} />
            )}
          </Card>
        </>
      )}
    </Screen>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: Spacing.two },
  dateField: { flexGrow: 1, flexBasis: 160 },
  item: { gap: Spacing.one, paddingVertical: Spacing.one },
});
