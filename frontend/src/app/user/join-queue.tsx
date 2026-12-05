import { Fragment, useState } from 'react';
import { useRouter } from 'expo-router';
import { Screen, Card, AppButton, StatusBadge, SearchInput } from '@/components/ui';
import { ThemedText } from '@/components/themed-text';
import { UserNav } from '@/components/user-nav';
import { UserVisit } from '@/components/user-visit';
import { InviteLinkForm } from '@/components/invite-link-form';
import { filterServices, messageOf, waitBasisLabel } from '@/lib/queue-store';
import { useUserQueue } from '@/lib/user-queue';
export default function JoinQueueScreen() {
  const { services, queues, joinWaitMinutes, waitInfo, joinQueue, active } = useUserQueue();
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const selected = services.find(s => s.id === selectedId);
  const visible = filterServices(services, query);
  return <Screen title="Join a Queue" subtitle="Choose a service. Wait times are approximate." nav={<UserNav />}>
    {active ? <><UserVisit /><AppButton label="View queue status" onPress={() => router.push('/user/queue-status')} /></> : <>
      <Card>
        <ThemedText type="smallBold">Join with an invite</ThemedText>
        <ThemedText type="small" themeColor="textSecondary">Got a one-time invite link from staff? Open it, or paste it here.</ThemedText>
        <InviteLinkForm />
      </Card>
      <SearchInput value={query} onChangeText={setQuery} placeholder="Search services" />
      {!visible.length && <Card><ThemedText>No services match your search.</ThemedText></Card>}
      {visible.map(service => <Fragment key={service.id}>
      <Card highlighted={service.id === selectedId}>
        <ThemedText type="smallBold">{service.name}</ThemedText>
        <ThemedText type="small" themeColor="textSecondary">{service.description}</ThemedText>
        <StatusBadge isOpen={service.isOpen} />
        <ThemedText>{queues[service.id]?.length ?? 0} people waiting</ThemedText>
        {service.isOpen && <ThemedText>Estimated wait: {joinWaitMinutes[service.id] ?? 0} min</ThemedText>}
        {service.isOpen && <ThemedText type="small" themeColor="textSecondary">{waitBasisLabel(waitInfo[service.id])}</ThemedText>}
        <AppButton label={!service.isOpen ? 'Currently closed' : service.id === selectedId ? 'Selected' : 'Select service'} disabled={!service.isOpen} onPress={() => { setSelectedId(service.id); setError(null); }} />
      </Card>
      {/* Shown right under the selected service, so there's no scrolling to the bottom to join. */}
      {service.id === selectedId && <Card highlighted>
        <ThemedText type="smallBold">Selected: {service.name}</ThemedText>
        {!service.isOpen && <ThemedText>This service has closed. Choose another service.</ThemedText>}
        {error && <ThemedText accessibilityRole="alert">{error}</ThemedText>}
        <AppButton label="Join queue" variant="primary" disabled={!service.isOpen} onPress={async () => {
          setError(null);
          try { await joinQueue(service.id); } catch (e) { setError(messageOf(e, 'Unable to join queue.')); }
        }} />
      </Card>}
    </Fragment>)}
      {selectedId && !selected && <Card><ThemedText>This service is no longer available. Choose another service.</ThemedText></Card>}
    </>}
  </Screen>;
}
