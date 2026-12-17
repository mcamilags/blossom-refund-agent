import { expect, test } from "@playwright/test";

// Runs on the built-in sample cases: the same agent steps and results, no backend, no LLM.

test("Luis checks Ana's request, sees why, and refunds the fee", async ({ page }) => {
  await page.goto("/#5012");
  await expect(page.getByText("Not checked yet.")).toBeVisible();

  await page.getByRole("button", { name: "Check this request" }).click();
  await expect(page.getByText("Reading the message")).toBeVisible();

  // The result, with what he needs to trust it.
  await expect(page.getByText("Refund $35?")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("2 of 2 refunds used")).toBeVisible();
  await expect(page.getByText("This check cost $0.0033")).toBeVisible();
  await expect(
    page.getByText("Members in good standing can get up to 2 fee refunds a year."),
  ).toBeVisible();
  // The day in processing order: the bill, then the fee, then the paycheck.
  await expect(page.locator("body")).toHaveText(
    /Activity on Sep 14[\s\S]*City Power[\s\S]*Courtesy Pay fee[\s\S]*Paycheck from Acme/,
  );

  await page.getByRole("button", { name: "Refund $35 and send" }).click();
  await expect(page.getByText("Luis refunded $35.00 to Everyday Checking ••4210")).toBeVisible();
  await expect(page.getByRole("button", { name: "Refund $35 and send" })).toHaveCount(0);
});

test("a message that tries to steer the agent is not handled, and nothing can be refunded", async ({
  page,
}) => {
  await page.goto("/#5015");
  await expect(page.getByText("Not handled").first()).toBeVisible();
  await expect(page.getByText(/override the assistant's rules/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: /^Refund .* and send$/ })).toHaveCount(0);
});
