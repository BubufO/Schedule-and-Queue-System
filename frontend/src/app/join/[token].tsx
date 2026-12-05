// Opened from a one-time invite link that staff shared. Shows what the invite is for and joins
// only when the visitor confirms, so link previews and email scanners can't use it up.
//
// Signed-in clients join as their account. Anyone else enters a name and joins as a guest;
// their visit is then tracked here (the entry id goes into the URL so a reload keeps it).

import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { AppButton, Badge, Card, Field, Screen, StatusBadge, TextField } from '@/components/ui';
import { useAuth } from '@/lib/auth-store';
import { messageOf, useQueueStore } from '@/lib/queue-store';
import { Spacing } from '@/lib/theme';
import type { InvitePreview } from '@/lib/types';
import { useTheme } from '@/lib/use-theme';

type Load = { state: 'loading' } | { state: 'ready'; invite: InvitePreview } | { state: 'error'; message: string };

export default function JoinWithInviteScreen() {
  const { token, entry, service } = useLocalSearchParams<{ token: string; entry?: string; service?: string }>();

  // A guest who already joined: track the visit instead of re-reading the (now used) invite.
  if (entry && service) {
    return (
      <Screen title="Your queue visit">
        <GuestVisit serviceId={service} entryId={entry} />
      </Screen>
    );
  }
  return <InviteConfirm token={token} />;
}

function formatExpiry(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' });
}

function InviteConfirm({ token }: { token: string }) {
  const router = useRouter();
  const theme = useTheme();
  const { session } = useAuth();
  const { getInvite, redeemInvite } = useQueueStore();
  const [load, setLoad] = useState<Load>({ state: 'loading' });
  const [name, setName] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    setLoad({ state: 'loading' });
    getInvite(token)
      .then((invite) => {
        if (!current) return;
        setLoad({ state: 'ready', invite });
      })
      .catch((e) => current && setLoad({ state: 'error', message: messageOf(e, "This invite can't be used.") }));
    return () => {
      current = false;
    };
    // getInvite is recreated on every store render; the token is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  if (load.state === 'loading') {
    return (
      <Screen title="Queue invite">
        <ThemedText themeColor="textSecondary">Checking your invite…</ThemedText>
      </Screen>
    );
  }

  if (load.state === 'error') {
    return (
      <Screen title="Queue invite">
        <Card>
          <ThemedText accessibilityRole="alert">{load.message}</ThemedText>
          <AppButton label="Go to home" onPress={() => router.replace('/')} />
        </Card>
      </Screen>
    );
  }

  const { invite } = load;
  const account = session?.account;
  const nameError = submitted && !name.trim() ? 'Enter a name so staff can call you.' : undefined;

  const join = async () => {
    setSubmitted(true);
    setFailure(null);
    if (pending || (!account && !name.trim())) return;
    setPending(true);
    try {
      const joined = await redeemInvite(token, account ? undefined : name.trim());
      if (account) {
        router.replace('/user/queue-status');
      } else {
        router.setParams({ entry: joined.id, service: invite.serviceId });
      }
    } catch (e) {
      setFailure(messageOf(e, 'Unable to join the queue.'));
    } finally {
      setPending(false);
    }
  };

  return (
    <Screen title="You're invited" subtitle="Join the queue now and we'll hold your place in line.">
      <Card highlighted>
        <View style={styles.row}>
          <ThemedText type="smallBold" style={styles.serviceName}>
            {invite.serviceName}
          </ThemedText>
          <StatusBadge isOpen={invite.isOpen} />
        </View>
        {invite.isOpen ? (
          <ThemedText>About {invite.estimatedWaitMinutes} min wait if you join now</ThemedText>
        ) : (
          <ThemedText type="small" style={{ color: theme.warning }}>
            This queue is closed right now. Your link keeps working until it expires, so try again
            once it reopens.
          </ThemedText>
        )}
        <ThemedText type="small" themeColor="textSecondary">
          One-time link · expires {formatExpiry(invite.expiresAt)}
        </ThemedText>
      </Card>

      {failure ? (
        <Card style={{ backgroundColor: theme.dangerBackground }}>
          <ThemedText type="small" accessibilityRole="alert" style={{ color: theme.danger }}>
            {failure}
          </ThemedText>
        </Card>
      ) : null}

      {account?.role === 'admin' ? (
        <Card>
          <ThemedText>
            Administrator accounts can't join queues. Sign out to use this link as a guest.
          </ThemedText>
        </Card>
      ) : account ? (
        <Card>
          <ThemedText type="small" themeColor="textSecondary">
            Signed in as {account.username}
          </ThemedText>
          <AppButton
            label={pending ? 'Joining…' : `Join as ${account.displayName}`}
            variant="primary"
            disabled={pending || !invite.isOpen}
            onPress={join}
          />
        </Card>
      ) : (
        <Card>
          <Field label="Your name" required error={nameError}>
            <TextField
              value={name}
              onChangeText={setName}
              placeholder="e.g. Sam"
              accessibilityLabel="Your name"
              autoComplete="name"
              maxLength={60}
              returnKeyType="go"
              onSubmitEditing={join}
              error={nameError}
            />
          </Field>
          <AppButton
            label={pending ? 'Joining…' : 'Join queue'}
            variant="primary"
            disabled={pending || !invite.isOpen}
            onPress={join}
          />
          <Pressable
            accessibilityRole="link"
            onPress={() => router.push({ pathname: '/login', params: { next: `/join/${token}` } })}>
            <ThemedText type="small" themeColor="textSecondary">
              Have an account?{' '}
              <ThemedText type="smallBold" style={{ color: theme.accent }}>
                Sign in to join as yourself →
              </ThemedText>
            </ThemedText>
          </Pressable>
        </Card>
      )}
    </Screen>
  );
}

// A guest's visit, kept up to date by the queue store's polling.
function GuestVisit({ serviceId, entryId }: { serviceId: string; entryId: string }) {
  const router = useRouter();
  const theme = useTheme();
  const { services, queues, nowServing, loaded, leaveAsGuest } = useQueueStore();
  const [failure, setFailure] = useState<string | null>(null);

  const service = services.find((s) => s.id === serviceId);
  const queue = queues[serviceId] ?? [];
  const index = queue.findIndex((e) => e.id === entryId);
  const serving = nowServing[serviceId]?.entry.id === entryId ? nowServing[serviceId]?.entry : undefined;
  const entry = serving ?? queue[index];

  return (
    <Card highlighted>
      <View style={styles.row}>
        <ThemedText type="smallBold" style={styles.serviceName}>
          {service?.name ?? 'Queue visit'}
        </ThemedText>
        <Badge label="Guest" tone="accent" />
      </View>
      {!loaded ? (
        <ThemedText themeColor="textSecondary">Loading your place in line…</ThemedText>
      ) : !entry ? (
        <ThemedText themeColor="textSecondary">Your visit has ended.</ThemedText>
      ) : (
        <>
          <ThemedText style={styles.ticket}>Ticket {entry.ticket}</ThemedText>
          <ThemedText accessibilityLiveRegion="polite">
            {serving
              ? "It's your turn. Please report to staff."
              : `Position ${entry.position ?? index + 1} · about ${entry.estimatedWaitMinutes ?? 0} min`}
          </ThemedText>
          <ThemedText type="small" themeColor="textSecondary">
            Keep this page open; it updates as the line moves.
          </ThemedText>
        </>
      )}
      {failure ? (
        <ThemedText type="small" accessibilityRole="alert" style={{ color: theme.danger }}>
          {failure}
        </ThemedText>
      ) : null}
      {entry && !serving ? (
        <AppButton
          label="Leave queue"
          variant="danger"
          onPress={async () => {
            setFailure(null);
            try {
              await leaveAsGuest(serviceId, entryId);
            } catch (e) {
              setFailure(messageOf(e, 'Unable to leave the queue.'));
            }
          }}
        />
      ) : null}
      {loaded && !entry ? <AppButton label="Go to home" onPress={() => router.replace('/')} /> : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: Spacing.two,
  },
  serviceName: {
    fontSize: 17,
  },
  ticket: {
    fontSize: 22,
    fontWeight: 700,
  },
});
