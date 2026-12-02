import { readdir, readFile } from "node:fs/promises";
import path from "node:path";

import { expect, type Page } from "@playwright/test";

// The fake administrator created by backend/scripts/e2e_server.py in the test
// database. Keep in sync with that script.
export const ADMIN_EMAIL = "e2e.admin@example.com";
export const ADMIN_PASSWORD = "e2e only password";
export const PRINCIPAL_EMAIL = "e2e.principal@example.com";
export const TEACHER_EMAIL = "e2e.teacher@example.com";
export const SCHOOL_A = "E2E School A";
export const SCHOOL_B = "E2E School B";
// How School B appears in the home page's "Switch school" list (H1).
export const SCHOOL_B_CHOICE = "E2E School B (Mombasa)";
// School C and its two people exist for the attendance tests only.
export const ATTENDANCE_ADMIN_EMAIL = "e2e.attendance.admin@example.com";
export const ATTENDANCE_TEACHER_EMAIL = "e2e.attendance.teacher@example.com";
export const SCHOOL_C = "E2E School C";
// School C's finance officer, for the fee tests (E1).
export const FINANCE_EMAIL = "e2e.finance@example.com";

// Next.js has its own (empty) role="alert" element for page announcements,
// so error messages are looked up inside the page's main content.
export function errorMessage(page: Page) {
  return page.locator("main [role=alert]");
}

export async function logIn(page: Page, email = ADMIN_EMAIL, password = ADMIN_PASSWORD) {
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
}

// Logs in as the administrator and makes E2E School A the active school.
export async function logInToSchoolA(page: Page) {
  await page.goto("/login");
  await logIn(page);
  await expect(page.getByRole("heading", { name: "Choose a school" })).toBeVisible();
  await page.getByRole("button", { name: new RegExp(SCHOOL_A) }).click();
  await expect(page.getByRole("heading", { level: 1, name: SCHOOL_A })).toBeVisible();
}

// Creates an invitation through the API from the administrator's logged-in
// page (as a future "invite" screen will) and returns the link.
export async function invite(page: Page, email: string, role: string): Promise<string> {
  const body = await page.evaluate(
    async ([email, role]) => {
      const response = await fetch("/api/v1/school/invitations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, role }),
      });
      return { status: response.status, json: await response.json() };
    },
    [email, role],
  );
  expect(body.status).toBe(201);
  return body.json.accept_url as string;
}

export function uniqueEmail(prefix: string): string {
  return `${prefix}.${Date.now()}.${Math.floor(Math.random() * 1e6)}@example.com`;
}

// Opens the home page's "What your role allows" list (V1: closed by default,
// so its items are not visible until opened).
export async function openRoleAllows(page: Page) {
  const details = page.getByRole("main").locator("details", { hasText: "What your role allows" });
  if (!(await details.evaluate((element) => (element as HTMLDetailsElement).open))) {
    await details.locator("summary").click();
  }
}

// Emails are not sent in the browser tests: backend/scripts/e2e_server.py
// saves each one as a JSON file here. Keep in sync with that script.
const OUTBOX_DIR = path.resolve(__dirname, "../../backend/.e2e-outbox");

type SavedEmail = { to: string; subject: string; body: string };

// The newest email to `to` that arrived after `since` other emails to them,
// waiting for it to arrive.
async function latestEmail(to: string, since = 0): Promise<SavedEmail> {
  let found: SavedEmail[] = [];
  await expect
    .poll(
      async () => {
        let names: string[] = [];
        try {
          names = (await readdir(OUTBOX_DIR)).filter((name) => name.endsWith(".json")).sort();
        } catch {
          names = [];
        }
        const emails = await Promise.all(
          names.map(async (name) => JSON.parse(await readFile(path.join(OUTBOX_DIR, name), "utf8"))),
        );
        found = (emails as SavedEmail[]).filter((email) => email.to === to);
        return found.length;
      },
      { message: `an email to ${to}`, timeout: 10_000 },
    )
    .toBeGreaterThan(since);
  return found[found.length - 1];
}

export async function emailCount(to: string): Promise<number> {
  try {
    const names = (await readdir(OUTBOX_DIR)).filter((name) => name.endsWith(".json"));
    const emails = await Promise.all(
      names.map(async (name) => JSON.parse(await readFile(path.join(OUTBOX_DIR, name), "utf8"))),
    );
    return (emails as SavedEmail[]).filter((email) => email.to === to).length;
  } catch {
    return 0;
  }
}

// On the "Create your account" page: ask for a code and read it from the
// email, as the invitee would.
export async function requestCode(page: Page, email: string): Promise<string> {
  const before = await emailCount(email);
  await page.getByRole("button", { name: /Email me a code|Send a new code/ }).click();
  const message = await latestEmail(email, before);
  const code = /\b(\d{6})\b/.exec(message.body)?.[1];
  expect(code).toBeTruthy();
  return code!;
}

// Asks for a code and types it in.
export async function confirmEmail(page: Page, email: string) {
  const code = await requestCode(page, email);
  await page.getByLabel("Code from the email").fill(code);
}

// The password reset link in the newest reset email to `email`.
export async function resetLink(email: string, since = 0): Promise<string> {
  const message = await latestEmail(email, since);
  const link = message.body.split("\n").find((line) => line.includes("/reset-password#token="));
  expect(link).toBeTruthy();
  return link!.trim();
}
