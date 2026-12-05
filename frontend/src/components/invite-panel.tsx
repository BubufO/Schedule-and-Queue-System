// Admin: create one-time links to join this service's queue and copy them to share.
// The backend keeps only a hash of each link's secret, so a link is shown only right after it
// is created; staff can always create another.

import * as Clipboard from 'expo-clipboard';
import { useEffect, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { AppButton, Card, TextField } from '@/components/ui';
import { inviteUrl } from '@/lib/invite-url';
import { messageOf, useQueueStore } from '@/lib/queue-store';
import { Spacing } from '@/lib/theme';
import type { CreatedInvite, Service } from '@/lib/types';
import { useTheme } from '@/lib/use-theme';

// How long "Copied!" shows on a button after copying.
const CopiedFeedbackMs = 2000;

function formatExpiry(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' });
}

export function InvitePanel({ service }: { service: Service }) {
  const theme = useTheme();
  const { createInvite } = useQueueStore();
  const [links, setLinks] = useState<CreatedInvite[]>([]);
  const [creating, setCreating] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const copiedTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Links belong to the service they were created for.
  useEffect(() => {
    setLinks([]);
    setFailure(null);
  }, [service.id]);

  useEffect(() => () => {
    if (copiedTimer.current) clearTimeout(copiedTimer.current);
  }, []);

  const create = async () => {
    setFailure(null);
    setCreating(true);
    try {
      const invite = await createInvite(service.id);
      setLinks((current) => [invite, ...current]);
    } catch (e) {
      setFailure(messageOf(e, 'Unable to create a link.'));
    } finally {
      setCreating(false);
    }
  };

  const copy = async (invite: CreatedInvite) => {
    setFailure(null);
    try {
      await Clipboard.setStringAsync(inviteUrl(invite.token));
      setCopiedId(invite.id);
      if (copiedTimer.current) clearTimeout(copiedTimer.current);
      copiedTimer.current = setTimeout(() => setCopiedId(null), CopiedFeedbackMs);
    } catch {
      setFailure("Couldn't copy automatically. Select the link and copy it.");
    }
  };

  return (
    <Card>
      <View style={styles.header}>
        <View style={styles.headerText}>
          <ThemedText type="smallBold">One-time join links</ThemedText>
          <ThemedText type="small" themeColor="textSecondary">
            Create a link to {service.name} and share it. It works once, for whoever opens it,
            and expires in 24 hours.
          </ThemedText>
        </View>
        <AppButton
          size="sm"
          variant="primary"
          label={creating ? 'Creating…' : 'Create link'}
          disabled={creating || !service.isOpen}
          onPress={create}
        />
      </View>

      {!service.isOpen ? (
        <ThemedText type="small" style={{ color: theme.warning }}>
          Open the queue to create links.
        </ThemedText>
      ) : null}

      {links.map((invite) => {
        const url = inviteUrl(invite.token);
        return (
          <View key={invite.id} style={[styles.link, { borderColor: theme.backgroundSelected }]}>
            <TextField
              value={url}
              editable={false}
              selectTextOnFocus
              accessibilityLabel="Invite link"
              style={styles.linkField}
            />
            <View style={styles.linkFooter}>
              <ThemedText type="small" themeColor="textSecondary">
                Works once · expires {formatExpiry(invite.expiresAt)}
              </ThemedText>
              <AppButton
                size="sm"
                label={copiedId === invite.id ? 'Copied!' : 'Copy link'}
                accessibilityLabel="Copy invite link"
                onPress={() => copy(invite)}
              />
            </View>
          </View>
        );
      })}

      {links.length ? (
        <ThemedText type="small" themeColor="textSecondary">
          Links are only shown here, so copy them before leaving this page. You can always create a
          new one.
        </ThemedText>
      ) : null}

      {failure ? (
        <ThemedText type="small" accessibilityRole="alert" style={{ color: theme.danger }}>
          {failure}
        </ThemedText>
      ) : null}
    </Card>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: Spacing.two,
  },
  headerText: {
    flexShrink: 1,
    flexBasis: 260,
    flexGrow: 1,
    gap: Spacing.half,
  },
  link: {
    gap: Spacing.one,
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingTop: Spacing.two,
  },
  linkField: {
    fontSize: 13,
  },
  linkFooter: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: Spacing.two,
  },
});
