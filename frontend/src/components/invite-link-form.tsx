// Paste a one-time invite link that staff shared and open its join screen.
// Opening the link directly does the same thing; this is for links copied from another device.

import { useRouter } from 'expo-router';
import { useState } from 'react';

import { AppButton, Field, TextField } from '@/components/ui';
import { inviteTokenFromLink } from '@/lib/queue-store';

export function InviteLinkForm({ buttonLabel = 'Open invite' }: { buttonLabel?: string }) {
  const router = useRouter();
  const [link, setLink] = useState('');
  const [error, setError] = useState<string | null>(null);

  const open = () => {
    if (!link.trim()) return setError('Paste the invite link you were sent.');
    const token = inviteTokenFromLink(link);
    if (!token) return setError("That doesn't look like an invite link. Make sure you copied the whole link.");
    setError(null);
    setLink('');
    router.push({ pathname: '/join/[token]', params: { token } });
  };

  return (
    <>
      <Field label="Invite link" required error={error ?? undefined}>
        <TextField
          value={link}
          onChangeText={setLink}
          placeholder="Paste your invite link"
          accessibilityLabel="Invite link"
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          returnKeyType="go"
          onSubmitEditing={open}
          error={error ?? undefined}
        />
      </Field>
      <AppButton label={buttonLabel} variant="primary" onPress={open} />
    </>
  );
}
