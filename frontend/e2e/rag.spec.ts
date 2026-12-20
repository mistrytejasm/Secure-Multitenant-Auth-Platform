import { expect, test, type Page } from "@playwright/test";
import { email, PASSWORD, registerAndVerify, shot } from "./helpers";

/** Sign in once the login form has finished restoring the session (typing earlier can be wiped). */
async function signIn(page: Page, address: string) {
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await page.getByLabel("Work email").fill(address);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await expect(page.getByLabel("Work email")).toHaveValue(address);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/app/);
}

/**
 * End-to-end RAG flow in a real browser against the real stack (API, worker,
 * outbox relay, Postgres, Qdrant, MinIO, Ollama, reranker):
 *   register -> create knowledge base -> upload -> watch processing -> ask ->
 *   answer with a citation -> "not found" for an unanswerable question ->
 *   another organization can't see any of it.
 *
 * Answers come from a local LLM, so the test waits generously and checks for
 * the fact (a number from the document), not exact wording.
 */
test.describe.configure({ mode: "serial" });
test.setTimeout(240_000);
// Record every run so the whole flow can be watched afterwards (test-results/**/video.webm).
test.use({ video: { mode: "on", size: { width: 1360, height: 860 } } });

const owner = email("rag-owner");
const outsider = email("rag-outsider");
const POLICY = [
  "# Travel Policy",
  "",
  "## Hotels",
  "",
  "The maximum hotel rate is 180 EUR per night in capital cities and 120 EUR elsewhere.",
  "",
  "## Meals",
  "",
  "Employees receive a daily meal allowance of 35 EUR while travelling.",
].join("\n");
let kbUrl = "";

test("create a knowledge base, upload a document and watch it get processed", async ({ page }) => {
  await registerAndVerify(page, "Rita Owner", owner, `RAG Org ${Date.now()}`);
  await signIn(page, owner);
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByText("Get started")).toBeVisible();
  await shot(page, "rag-00-overview");

  await page.getByRole("link", { name: "Knowledge bases", exact: true }).click();
  await expect(page.getByText("No knowledge bases yet")).toBeVisible();
  await shot(page, "rag-01-empty");
  await page.getByRole("button", { name: "Create your first knowledge base" }).click();
  await page.getByLabel("Name", { exact: true }).fill("Travel");
  await page.getByLabel(/Description/).fill("Company travel rules");
  await shot(page, "rag-01b-create-dialog");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByRole("heading", { name: /Travel/ })).toBeVisible();
  kbUrl = page.url();

  await page.locator('input[type="file"]').setInputFiles({ name: "travel_policy.md", mimeType: "text/markdown", buffer: Buffer.from(POLICY) });
  await expect(page.getByText(/1 file uploaded/)).toBeVisible({ timeout: 30_000 });
  await shot(page, "rag-02-processing");
  const row = page.getByRole("row", { name: /travel_policy\.md/ });
  await expect(row.getByText("Ready")).toBeVisible({ timeout: 120_000 });
  await shot(page, "rag-03-ready");

  // same file again is recognised as a duplicate, not processed twice
  await page.locator('input[type="file"]').setInputFiles({ name: "travel_policy.md", mimeType: "text/markdown", buffer: Buffer.from(POLICY) });
  await expect(page.getByText(/Already in this knowledge base/)).toBeVisible({ timeout: 30_000 });

  // document details: processing steps and chunks
  await row.click();
  await expect(page.getByText("Processing steps")).toBeVisible();
  await expect(page.getByText("Create embeddings")).toBeVisible();
  await page.getByRole("tab", { name: /Chunks/ }).click();
  await expect(page.getByText(/180 EUR per night/)).toBeVisible();
  await shot(page, "rag-04-document");
  await page.keyboard.press("Escape");

  // access and settings tabs (owner can manage)
  await page.getByRole("tab", { name: "Access" }).click();
  await expect(page.getByText("Give someone access")).toBeVisible();
  await shot(page, "rag-04b-access");
  await page.getByRole("tab", { name: "Settings" }).click();
  await expect(page.getByText("How documents are processed")).toBeVisible();
  await shot(page, "rag-04c-settings");
});

test("ask a question, get a cited answer, and a clear 'not found'", async ({ page }) => {
  await signIn(page, owner);
  await page.goto(kbUrl);
  await page.getByRole("link", { name: "Ask questions" }).click();
  await expect(page.getByRole("heading", { name: "Ask your documents" })).toBeVisible();

  const box = page.getByLabel("Your question");
  await box.fill("What is the daily meal allowance when travelling?");
  await box.press("Enter");
  await expect(page.getByText(/Searching your documents/)).toBeVisible();
  await shot(page, "rag-05-thinking");
  const answer = page.locator(".msg-ai").last();
  await expect(answer.locator(".msg-foot")).toBeVisible({ timeout: 180_000 });
  await expect(answer.locator(".md")).toContainText("35");
  await expect(answer.locator(".source-card").first()).toContainText("travel_policy.md");
  await answer.locator(".cite").first().click();
  await expect(answer.locator(".source-card.on")).toBeVisible();
  await shot(page, "rag-06-answer");

  await box.fill("Who is the CEO of the company?");
  await box.press("Enter");
  const second = page.locator(".msg-ai").last();
  await expect(second.locator(".msg-foot")).toBeVisible({ timeout: 180_000 });
  await expect(second.getByText("Not found in your documents")).toBeVisible();
  await shot(page, "rag-07-not-found");

  // the conversation is saved in history and reloads with its citations
  await page.reload();
  await expect(page.locator(".msg-user").first()).toContainText("daily meal allowance");
  await expect(page.locator(".source-card").first()).toContainText("travel_policy.md");
  await shot(page, "rag-07b-history");

  // search: passages and scores without an AI answer
  await page.getByRole("link", { name: "Search", exact: true }).click();
  await page.getByLabel("Search query").fill("hotel rate in capital cities");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.locator(".chunk").first()).toContainText("180 EUR", { timeout: 120_000 });
  await shot(page, "rag-07c-search");

  // usage: tokens per step and per document
  await page.getByRole("link", { name: "Usage", exact: true }).click();
  await expect(page.getByText("Where tokens go")).toBeVisible();
  await shot(page, "rag-07d-usage");
});

test("another organization can't see the knowledge base or its answers", async ({ page }) => {
  await registerAndVerify(page, "Oscar Outsider", outsider, `Other Org ${Date.now()}`);
  await signIn(page, outsider);
  await page.getByRole("link", { name: "Knowledge bases", exact: true }).click();
  await expect(page.getByText("No knowledge bases yet")).toBeVisible();
  await page.goto(kbUrl); // guessing the URL doesn't help
  await expect(page.getByText("Knowledge base not found")).toBeVisible();
  await page.goto("/app/chat");
  await expect(page.getByText("Nothing to ask about yet")).toBeVisible();
  await shot(page, "rag-08-isolated");
});
