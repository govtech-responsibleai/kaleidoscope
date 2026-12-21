import { test, expect } from "@playwright/test";
import { setupApiMocks } from "../fixtures/api-mocks";

test.describe("Authentication", () => {
  test("successful login redirects to home", async ({ page }) => {
    await setupApiMocks(page);
    await page.goto("/login");

    await page.getByLabel("Username").fill("testuser");
    await page.getByLabel("Password").fill("password123");
    await page.getByRole("button", { name: "Sign In" }).click();

    await expect(page).toHaveURL("/");
  });

  test("failed login shows error alert", async ({ page }) => {
    await setupApiMocks(page, {
      "POST /auth/login": { status: 401, body: { detail: "Incorrect username or password" } },
    });
    await page.goto("/login");

    await page.getByLabel("Username").fill("baduser");
    await page.getByLabel("Password").fill("wrongpass");
    await page.getByRole("button", { name: "Sign In" }).click();

    // Filter out Next.js route announcer which also has role="alert"
    await expect(
      page.getByRole("alert").filter({ hasText: "Invalid username or password" })
    ).toBeVisible();
    await expect(page).toHaveURL("/login");
  });

  test("login refused after too many failures shows wait message", async ({ page }) => {
    await setupApiMocks(page, {
      "POST /auth/login": {
        status: 429,
        body: { detail: "Too many failed login attempts. Try again later." },
      },
    });
    await page.goto("/login");

    await page.getByLabel("Username").fill("testuser");
    await page.getByLabel("Password").fill("password123");
    await page.getByRole("button", { name: "Sign In" }).click();

    await expect(
      page.getByRole("alert").filter({ hasText: "Too many failed sign-in attempts" })
    ).toBeVisible();
  });

  test("signup with a short password shows the length rule", async ({ page }) => {
    await setupApiMocks(page);
    await page.goto("/login");
    await page.getByRole("button", { name: "Sign up", exact: true }).click();

    await page.getByLabel("Email").fill("newbie@partner.org");
    await page.getByRole("textbox", { name: "Password", exact: true }).fill("short");
    await page.getByLabel("Confirm password").fill("short");
    await page.getByRole("button", { name: "Sign Up", exact: true }).click();

    await expect(
      page.getByRole("alert").filter({ hasText: "Password must be at least 12 characters." })
    ).toBeVisible();
  });

  test("rejected signup shows one shared message", async ({ page }) => {
    await setupApiMocks(page, {
      "POST /auth/signup": { status: 403, body: { detail: "Unable to sign up with this email." } },
    });
    await page.goto("/login");
    await page.getByRole("button", { name: "Sign up", exact: true }).click();

    await page.getByLabel("Email").fill("someone@partner.org");
    await page.getByRole("textbox", { name: "Password", exact: true }).fill("long-enough-pw");
    await page.getByLabel("Confirm password").fill("long-enough-pw");
    await page.getByRole("button", { name: "Sign Up", exact: true }).click();

    await expect(
      page.getByRole("alert").filter({ hasText: "Unable to sign up with this email." })
    ).toBeVisible();
    await expect(page).toHaveURL("/login");
  });
});
