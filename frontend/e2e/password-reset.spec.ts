import { expect, test, type Browser } from "@playwright/test";

import {
  SCHOOL_A,
  confirmEmail,
  emailCount,
  errorMessage,
  invite,
  logIn,
  logInToSchoolA,
  resetLink,
  uniqueEmail,
} from "./helpers";

// A made-up person, created during the test in the test database only.
const OLD_PASSWORD = "the first long password";
const NEW_PASSWORD = "a second long password";

async function newTeacher(browser: Browser, email: string) {
  const admin = await (await browser.newContext()).newPage();
  await logInToSchoolA(admin);
  const link = await invite(admin, email, "teacher");
  const joiner = await (await browser.newContext()).newPage();
  await joiner.goto(link);
  await confirmEmail(joiner, email);
  await joiner.getByLabel("Full name").fill("Forgetful Teacher");
  await joiner.getByLabel("Password", { exact: true }).fill(OLD_PASSWORD);
  await joiner.getByLabel("Type the password again").fill(OLD_PASSWORD);
  await joiner.getByRole("button", { name: "Create account and join" }).click();
  await expect(joiner.getByRole("heading", { level: 1, name: SCHOOL_A })).toBeVisible();
  return joiner;
}

test("a forgotten password is reset through an emailed link", async ({ page, browser }) => {
  const email = uniqueEmail("forgetful.teacher");
  // Logged in on another device: the reset must sign it out.
  const otherDevice = await newTeacher(browser, email);

  await page.goto("/login");
  await page.getByRole("link", { name: "Forgot your password?" }).click();
  await expect(page).toHaveURL("/forgot-password");
  const before = await emailCount(email);
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", { name: "Email me a link" }).click();
  await expect(page.getByText("If an account uses that email address")).toBeVisible();

  const link = await resetLink(email, before);
  const requested: string[] = [];
  page.on("request", (request) => requested.push(request.url()));
  const response = await page.goto(link);
  expect(response?.headers()["referrer-policy"]).toBe("no-referrer");
  await expect(page.getByRole("heading", { name: "Choose a new password" })).toBeVisible();
  // The token is removed from the address bar and never sent in a URL.
  expect(page.url()).toBe("http://127.0.0.1:3100/reset-password");
  const token = link.split("#token=")[1];
  expect(requested.some((url) => url.includes(token))).toBe(false);

  await page.getByLabel("New password").fill("too short");
  await page.getByLabel("Type the password again").fill("too short");
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(errorMessage(page)).toHaveText("Choose a password of 12 to 128 characters.");

  await page.getByLabel("New password").fill(NEW_PASSWORD);
  await page.getByLabel("Type the password again").fill(NEW_PASSWORD);
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByRole("heading", { name: "Password changed" })).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("sms.password_reset_token"))).toBeNull();

  // The other device was signed out.
  await otherDevice.reload();
  await expect(otherDevice).toHaveURL(/\/login/);

  // The old password no longer works; the new one does.
  await page.goto("/login");
  await logIn(page, email, OLD_PASSWORD);
  await expect(errorMessage(page)).toHaveText("Invalid email or password.");
  await logIn(page, email, NEW_PASSWORD);
  await expect(page.getByRole("heading", { level: 1, name: SCHOOL_A })).toBeVisible();

  // The link works only once.
  const again = await (await browser.newContext()).newPage();
  await again.goto(link);
  await again.getByLabel("New password").fill("a third long password");
  await again.getByLabel("Type the password again").fill("a third long password");
  await again.getByRole("button", { name: "Save new password" }).click();
  await expect(again.getByRole("heading", { name: "This link is not valid" })).toBeVisible();
});

test("an unknown address gets the same answer and no email", async ({ page }) => {
  const email = uniqueEmail("nobody");

  await page.goto("/forgot-password");
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", { name: "Email me a link" }).click();

  await expect(page.getByText("If an account uses that email address")).toBeVisible();
  expect(await emailCount(email)).toBe(0);
});
