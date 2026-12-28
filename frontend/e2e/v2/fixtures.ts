import type { BrowserContext } from "@playwright/test";
import { signInWithCreateSession as signIn, test as upstreamTest, type AppServer } from "../fixtures";
import { openOurScreens } from "./screens";

export * from "../fixtures";

/** Upstream's fixtures, on our app. */
export const test = upstreamTest.extend({
  context: async ({ context }, use) => {
    await openOurScreens(context);
    await use(context);
  },
});

export async function signInWithCreateSession(
  server: AppServer,
  context: BrowserContext,
  options: { fresh?: boolean } = {}
): Promise<void> {
  await signIn(server, context, options);
  await openOurScreens(context);
}
