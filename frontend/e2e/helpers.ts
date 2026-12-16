import { expect, type Page } from "@playwright/test";

export const MAILPIT = process.env.MAILPIT_URL ?? "http://127.0.0.1:8025";
export const PASSWORD = "Corr3ct-Horse-Battery!";
export const RUN = Math.random().toString(36).slice(2, 8);
export const SHOTS = process.env.E2E_SCREENSHOTS ?? "e2e-screenshots";

export const email = (tag: string) => `ui-${RUN}-${tag}@example.com`;

const LINK_PATH = { verify: "verify-email", reset: "reset-password", invite: "accept-invite" } as const;

/** Poll Mailpit for the newest email to `to` and return the token from its link. */
export async function mailToken(to: string, kind: keyof typeof LINK_PATH): Promise<string> {
  const re = new RegExp(`/${LINK_PATH[kind]}\\?token=([A-Za-z0-9_\\-]+)`);
  for (let i = 0; i < 40; i++) {
    const list = await (await fetch(`${MAILPIT}/api/v1/search?query=${encodeURIComponent(`to:"${to}"`)}`)).json();
    for (const m of list.messages ?? []) {
      const msg = await (await fetch(`${MAILPIT}/api/v1/message/${m.ID}`)).json();
      const hit = re.exec(`${msg.Text ?? ""}${msg.HTML ?? ""}`);
      if (hit) return hit[1]!;
    }
    await new Promise((r) => setTimeout(r, 300));
  }
  throw new Error(`No ${kind} email for ${to}`);
}

export async function shot(page: Page, name: string) {
  await page.waitForTimeout(350); // let entrance animations settle
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
}

export async function signIn(page: Page, address: string, password = PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("Work email").fill(address);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** Register through the UI and verify via the emailed link. */
export async function registerAndVerify(page: Page, name: string, address: string, org: string) {
  await page.goto("/register");
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Organization").fill(org);
  await page.getByLabel("Work email").fill(address);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page.getByRole("heading", { name: "Check your inbox" })).toBeVisible();
  const token = await mailToken(address, "verify");
  await page.goto(`/verify-email?token=${token}`);
  await expect(page.getByRole("heading", { name: "Email verified" })).toBeVisible();
}
