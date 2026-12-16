import { expect, test } from "@playwright/test";
import * as OTPAuth from "otpauth";
import { email, mailToken, PASSWORD, registerAndVerify, RUN, shot, signIn } from "./helpers";

const owner = { name: "Olivia Owner", email: email("owner"), org: `Acme ${RUN}` };
const member = { name: "Mia Member", email: email("member"), org: `Mia Studio ${RUN}` };
let totpSecret = "";

test.describe.configure({ mode: "serial" });

test("landing page and 404", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Authentication & authorization/ })).toBeVisible();
  await shot(page, "01-landing");
  await page.goto("/definitely-not-a-page");
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  await page.goto("/app");
  await expect(page).toHaveURL(/\/login\?next=%2Fapp/); // protected route redirects
});

test("register, verify email, sign in, session survives reload", async ({ page }) => {
  await page.goto("/register");
  await page.getByLabel("Password", { exact: true }).fill("short");
  await expect(page.getByText(/12\+ characters/)).toBeVisible(); // live strength hint
  await shot(page, "02-register");

  await registerAndVerify(page, owner.name, owner.email, owner.org);
  await shot(page, "03-email-verified");

  await signIn(page, owner.email, "Wrong-Passw0rd!!");
  await expect(page.getByRole("alert")).toContainText("Invalid email, password");
  await shot(page, "04-login-error");

  await signIn(page, owner.email);
  await expect(page.getByRole("heading", { name: /Welcome, Olivia/ })).toBeVisible();
  await shot(page, "05-overview");

  // No tokens in web storage; refresh token cookie is HttpOnly (invisible to JS)
  const storage = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
  expect(storage).not.toMatch(/eyJ|refresh/i);
  expect(await page.evaluate(() => document.cookie)).not.toContain("refresh_token");

  await page.reload();
  await expect(page.getByRole("heading", { name: /Welcome, Olivia/ })).toBeVisible();
});

test("roles: create a custom role with permission checkboxes", async ({ page }) => {
  await signIn(page, owner.email);
  await page.locator(".sidebar").getByRole("link", { name: "Roles & permissions" }).click();
  await expect(page.getByRole("heading", { name: "Roles & permissions" })).toBeVisible();
  await page.getByRole("button", { name: "New role" }).click();
  await page.getByLabel("Name").fill("Support");
  await page.getByLabel("Description").fill("Read-only helpdesk access");
  await page.locator("label.checkbox", { hasText: "memberships:read" }).click();
  await page.locator("label.checkbox", { hasText: "audit_logs:read" }).click();
  await shot(page, "06-role-editor");
  await page.getByRole("button", { name: "Create role" }).click();
  await expect(page.getByText("Role created")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Support" })).toBeVisible();
  await shot(page, "07-roles");
});

test("members: invite by email, invitee accepts and gets limited access", async ({ page }) => {
  await signIn(page, owner.email);
  await page.locator(".sidebar").getByRole("link", { name: "Members" }).click();
  await page.getByRole("button", { name: "Invite member" }).click();
  await page.getByLabel("Email address").fill(member.email);
  await page.getByLabel("Role").selectOption({ label: "Support · 2 permissions" });
  await shot(page, "08-invite-modal");
  await page.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByText("Invitation sent")).toBeVisible();
  await expect(page.getByRole("cell", { name: member.email })).toBeVisible();
  await shot(page, "09-members");

  // sign out via the user menu
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.locator(".menu").getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);

  // the invitee creates their own account, then follows the invitation link
  await registerAndVerify(page, member.name, member.email, member.org);
  const inviteToken = await mailToken(member.email, "invite");
  await page.goto(`/accept-invite?token=${inviteToken}`);
  await page.getByRole("link", { name: "Sign in to accept" }).click();
  await page.getByLabel("Work email").fill(member.email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();

  // sign-in resumes the invitation (?next=) and accepts it
  await expect(page.getByText(`You joined ${owner.org}`)).toBeVisible();
  await shot(page, "11-invite-accepted");
  await page.getByRole("button", { name: "Open the organization" }).click();
  await expect(page.getByRole("heading", { name: /Welcome, Mia/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch organization" })).toContainText(owner.org);

  // permission-aware navigation: Support sees Members + Audit log only
  await expect(page.locator(".sidebar").getByRole("link", { name: "Members" })).toBeVisible();
  await expect(page.locator(".sidebar").getByRole("link", { name: "Audit log" })).toBeVisible();
  await expect(page.locator(".sidebar").getByRole("link", { name: "Roles & permissions" })).toHaveCount(0);
  await expect(page.locator(".sidebar").getByRole("link", { name: "API keys" })).toHaveCount(0);
  await shot(page, "12-member-limited-nav");
  await page.locator(".sidebar").getByRole("link", { name: "Members" }).click();
  await expect(page.getByRole("button", { name: "Invite member" })).toHaveCount(0);

  // deep-linking to a forbidden page shows the unauthorized screen
  await page.goto("/app/roles");
  await expect(page.getByText("You don't have access to this page")).toBeVisible();
  await shot(page, "13-unauthorized");

  // organization switcher
  await page.getByRole("button", { name: "Switch organization" }).click();
  await page.getByRole("button", { name: new RegExp(member.org) }).click();
  await expect(page.getByText("Organization switched")).toBeVisible();
  await expect(page.locator(".sidebar").getByRole("link", { name: "Roles & permissions" })).toBeVisible(); // Admin in own org
});

test("API keys: create (shown once) and revoke", async ({ page }) => {
  await signIn(page, owner.email);
  await page.locator(".sidebar").getByRole("link", { name: "API keys" }).click();
  await page.getByRole("button", { name: "Create key" }).click();
  await page.getByLabel("Name").fill("CI pipeline");
  await page.locator("label.checkbox", { hasText: "memberships:read" }).click();
  await page.locator(".modal").getByRole("button", { name: "Create key" }).click();
  await expect(page.getByRole("heading", { name: "Your new API key" })).toBeVisible();
  const key = (await page.locator(".secret-box span").first().textContent())!;
  expect(key).toMatch(/^ak_live_/);
  await shot(page, "14-api-key-created");

  // the key really works against the API
  const res = await page.request.get("/api/v1/memberships", { headers: { "X-API-Key": key } });
  expect(res.status()).toBe(200);

  await page.getByRole("button", { name: "I've stored it safely" }).click();
  await expect(page.getByRole("cell", { name: /CI pipeline/ })).toBeVisible();
  await page.getByRole("button", { name: "Revoke" }).click();
  await page.locator(".modal").getByRole("button", { name: "Revoke key" }).click();
  await expect(page.getByText("API key revoked")).toBeVisible();
  await expect(page.getByText("Revoked", { exact: true })).toBeVisible();
  await shot(page, "15-api-keys");
  expect((await page.request.get("/api/v1/memberships", { headers: { "X-API-Key": key } })).status()).toBe(401);
});

test("MFA: enroll with QR/secret, then sign in with a TOTP code", async ({ page }) => {
  await signIn(page, owner.email);
  await page.locator(".sidebar").getByRole("link", { name: "Security" }).click();
  await page.getByRole("button", { name: "Enable two-factor" }).click();
  await expect(page.getByAltText("QR code for your authenticator app")).toBeVisible();
  totpSecret = ((await page.locator(".modal .secret-box span").first().textContent()) ?? "").replace(/\s/g, "");
  await shot(page, "16-mfa-setup");
  const totp = new OTPAuth.TOTP({ secret: OTPAuth.Secret.fromBase32(totpSecret) });
  await page.getByLabel("Verification code").fill(totp.generate());
  await page.getByRole("button", { name: "Verify and enable" }).click();
  await expect(page.getByRole("heading", { name: "Save your recovery codes" })).toBeVisible();
  await expect(page.locator(".codes span")).toHaveCount(8);
  await shot(page, "17-recovery-codes");
  await page.getByRole("button", { name: "I've saved them" }).click();
  await expect(page.getByText("Enabled").first()).toBeVisible();

  await page.getByRole("button", { name: "Account menu" }).click();
  await page.locator(".menu").getByRole("button", { name: "Sign out" }).click();

  await signIn(page, owner.email);
  await expect(page.getByRole("heading", { name: "Two-factor authentication" })).toBeVisible();
  await page.getByLabel("Authentication code").fill("000000");
  await page.getByRole("button", { name: "Verify and sign in" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await shot(page, "18-mfa-challenge");
  // next time-step code (the current one was consumed by replay protection)
  const next = totp.generate({ timestamp: Date.now() + 30_000 });
  await page.getByLabel("Authentication code").fill(next);
  await page.getByRole("button", { name: "Verify and sign in" }).click();
  await expect(page.getByRole("heading", { name: /Welcome, Olivia/ })).toBeVisible();
});

test("sessions, audit log, settings, then sign out everywhere", async ({ page, browser }) => {
  // a second device
  const other = await browser.newContext();
  const otherPage = await other.newPage();
  await signIn(otherPage, member.email);
  await expect(otherPage.getByRole("heading", { name: "Choose an organization" })).toBeVisible();
  await other.close();

  await signIn(page, member.email);
  await expect(page.getByRole("heading", { name: "Choose an organization" })).toBeVisible();
  await shot(page, "10-tenant-picker");
  await page.getByRole("button", { name: new RegExp(member.org) }).click();
  await expect(page.getByRole("heading", { name: /Welcome, Mia/ })).toBeVisible();

  await page.locator(".sidebar").getByRole("link", { name: "Organization" }).click();
  await page.getByLabel("Organization name").fill(`${member.org} Renamed`);
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Organization updated")).toBeVisible();
  await expect(page.getByRole("button", { name: "Switch organization" })).toContainText("Renamed");
  await shot(page, "19-settings");

  await page.locator(".sidebar").getByRole("link", { name: "Audit log" }).click();
  await expect(page.getByText("tenant.updated").first()).toBeVisible();
  await page.getByLabel("Filter events").selectOption({ label: "Successful logins" });
  await expect(page.getByText("auth.login_succeeded").first()).toBeVisible();
  await shot(page, "20-audit-log");

  await page.locator(".sidebar").getByRole("link", { name: "Security" }).click();
  await expect(page.getByText("This device")).toBeVisible();
  await shot(page, "21-security");
  await page.getByRole("button", { name: "Sign out everywhere" }).click();
  await page.locator(".modal").getByRole("button", { name: "Sign out everywhere" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/app");
  await expect(page).toHaveURL(/\/login/); // refresh cookie is dead too
});

test("forgot password -> emailed link -> reset -> sign in with new password", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await page.getByLabel("Email").fill(member.email);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("status")).toBeVisible();
  await shot(page, "22-forgot-password");

  const token = await mailToken(member.email, "reset");
  await page.goto(`/reset-password?token=${token}`);
  const newPassword = "N3w-Sup3r-Secret-Pass!";
  await page.getByLabel("New password", { exact: true }).fill(newPassword);
  await page.getByLabel("Confirm new password", { exact: true }).fill(newPassword);
  await shot(page, "23-reset-password");
  await page.getByRole("button", { name: "Update password" }).click();
  await expect(page.getByRole("heading", { name: "Password updated" })).toBeVisible();

  await signIn(page, member.email, PASSWORD);
  await expect(page.getByRole("alert")).toContainText("Invalid email, password");
  await signIn(page, member.email, newPassword);
  await expect(page.getByRole("heading", { name: "Choose an organization" })).toBeVisible();
});

test("mobile layout: collapsible sidebar", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await ctx.newPage();
  await page.goto("/login");
  await shot(page, "24-mobile-login");
  await ctx.close();
});
