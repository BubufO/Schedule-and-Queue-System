// /join without a token: ask for the invite link.

import { InviteLinkForm } from '@/components/invite-link-form';
import { Card, Screen } from '@/components/ui';

export default function JoinWithoutToken() {
  return (
    <Screen title="Join a queue" subtitle="Paste the one-time invite link staff shared with you.">
      <Card>
        <InviteLinkForm />
      </Card>
    </Screen>
  );
}
