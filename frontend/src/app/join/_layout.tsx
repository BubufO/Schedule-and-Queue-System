// Invite links: /join/<token> opens the join screen; /join on its own asks for a link.
// Public on purpose: people without an account join through these screens.

import { Slot } from 'expo-router';

export default function JoinLayout() {
  return <Slot />;
}
