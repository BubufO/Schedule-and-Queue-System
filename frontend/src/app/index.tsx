// Home: entry point for clients. Admin screens are only reachable by signing in as an admin.

import { useRouter } from 'expo-router';
import { Platform, Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import { InviteLinkForm } from '@/components/invite-link-form';
import { AppButton, Badge, Screen } from '@/components/ui';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/lib/theme';
import { useTheme } from '@/lib/use-theme';

// Below this width the hero and join card stack instead of sitting side by side.
const WideWidth = 900;
const LandingMaxWidth = 1100;

export default function HomeScreen() {
  const wide = useWindowDimensions().width >= WideWidth;
  return (
    <Screen maxWidth={LandingMaxWidth} footer={<LandingFooter />}>
      <View style={[styles.layout, wide && styles.layoutWide]}>
        <Hero wide={wide} />
        <View style={wide ? styles.joinColumnWide : undefined}>
          <GuestJoinCard />
        </View>
      </View>
    </Screen>
  );
}

function Hero({ wide }: { wide: boolean }) {
  const router = useRouter();
  const theme = useTheme();
  return (
    <View style={[styles.hero, wide && styles.heroWide]}>
      <ThemedText type="smallBold" style={{ color: theme.accent }}>
        QUEUESMART
      </ThemedText>
      <ThemedText accessibilityRole="header" style={[styles.headline, wide && styles.headlineWide]}>
        Queue from anywhere to anything 
      </ThemedText>
      <ThemedText themeColor="textSecondary" style={styles.lede}>
        Join a queue from anywhere, see your place in line, and get an estimated wait time, so
        you can show up right when it's your turn.
      </ThemedText>
      <View style={styles.heroActions}>
        <AppButton label="Create account" onPress={() => router.navigate('/register')} />
        <Pressable accessibilityRole="link" onPress={() => router.navigate('/login')}>
          <ThemedText type="small" themeColor="textSecondary">
            Have an account?{' '}
            <ThemedText type="smallBold" style={{ color: theme.accent }}>
              Sign in →
            </ThemedText>
          </ThemedText>
        </Pressable>
      </View>
    </View>
  );
}

function LandingFooter() {
  const router = useRouter();
  const theme = useTheme();
  return (
    <View style={[styles.footer, { borderTopColor: theme.backgroundSelected }]}>
      <ThemedText type="small" themeColor="textSecondary">
        © {new Date().getFullYear()} QueueSmart and Friends. No rights reserved.
      </ThemedText>
      <Pressable accessibilityRole="link" onPress={() => router.navigate('/login')}>
        <ThemedText type="small" themeColor="textSecondary">
          Run a service?{' '}
          <ThemedText type="smallBold" style={{ color: theme.accent }}>
            Manage your queues →
          </ThemedText>
        </ThemedText>
      </Pressable>
    </View>
  );
}

// Got an invite link from staff? Paste it here to open its join screen (no account needed).
function GuestJoinCard() {
  const theme = useTheme();
  return (
    <View style={[styles.card, { backgroundColor: theme.backgroundElement, borderColor: theme.accent }]}>
      <View style={styles.cardTop}>
        <ThemedText type="smallBold" style={styles.cardTitle}>
          Join with an invite
        </ThemedText>
        <Badge label="No account needed" tone="accent" />
      </View>
      <ThemedText type="small" themeColor="textSecondary">
        Got a one-time invite link from staff? Open it, or paste it here.
      </ThemedText>
      <InviteLinkForm />
    </View>
  );
}

const styles = StyleSheet.create({
  layout: {
    gap: Spacing.five,
  },
  layoutWide: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: Spacing.five,
  },
  joinColumnWide: {
    flexBasis: 400,
    flexShrink: 0,
  },
  hero: {
    gap: Spacing.three,
  },
  heroWide: {
    flex: 1,
  },
  headline: {
    fontSize: 36,
    lineHeight: 42,
    fontWeight: 800,
  },
  headlineWide: {
    fontSize: 48,
    lineHeight: 56,
  },
  lede: {
    fontSize: 17,
    lineHeight: 26,
    maxWidth: 520,
  },
  heroActions: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: Spacing.three,
    marginTop: Spacing.two,
  },
  card: {
    borderRadius: Spacing.three,
    borderWidth: 1.5,
    padding: Spacing.four,
    gap: Spacing.two,
    ...Platform.select({
      web: { boxShadow: '0 12px 32px rgba(37, 99, 235, 0.15)' },
      default: {
        shadowColor: '#2563EB',
        shadowOpacity: 0.15,
        shadowRadius: 16,
        shadowOffset: { width: 0, height: 8 },
        elevation: 6,
      },
    }),
  },
  cardTop: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: Spacing.two,
  },
  cardTitle: {
    fontSize: 17,
  },
  footer: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: Spacing.two,
    marginTop: Spacing.five,
    paddingTop: Spacing.three,
    borderTopWidth: StyleSheet.hairlineWidth,
  },
});
