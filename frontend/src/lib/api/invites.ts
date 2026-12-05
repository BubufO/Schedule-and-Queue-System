// One-time invite client for the FastAPI backend (backend/app/routers/invites.py).

import { apiFetch } from '@/lib/api/client';
import { toEntry, type EntryDto } from '@/lib/api/queues';
import type { CreatedInvite, InvitePreview } from '@/lib/types';

const encode = encodeURIComponent;

// Admin: create a one-time link to join this service's queue.
export function createInvite(serviceId: string) {
  return apiFetch<CreatedInvite>('POST', `/queues/${encode(serviceId)}/invites`);
}

// Public: what an invite link is for. Rejects with a 404/410 ApiError when it can't be used.
export function getInvite(token: string) {
  return apiFetch<InvitePreview>('GET', `/invites/${encode(token)}`);
}

// Public: join with the link. Signed-in clients join as themselves; guests pass a name.
export async function redeemInvite(token: string, name?: string) {
  const body = name === undefined ? {} : { name };
  return toEntry(await apiFetch<EntryDto>('POST', `/invites/${encode(token)}/redeem`, body));
}
