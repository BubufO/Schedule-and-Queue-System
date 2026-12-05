// The shareable address for a one-time invite: <web app>/join/<token>.
//
// Set EXPO_PUBLIC_WEB_URL (e.g. https://queuesmart.example.edu) to fix the address. Otherwise
// the web app uses the address it was opened at, so a link copied on http://192.168.1.25:8081
// works for others on that network; the native app falls back to its own deep link.

import * as Linking from 'expo-linking';
import { Platform } from 'react-native';

export function inviteUrl(token: string) {
  const path = `/join/${encodeURIComponent(token)}`;
  const configured = process.env.EXPO_PUBLIC_WEB_URL?.trim().replace(/\/+$/, '');
  if (configured) return configured + path;
  if (Platform.OS === 'web' && typeof window !== 'undefined') return window.location.origin + path;
  return Linking.createURL(path);
}
