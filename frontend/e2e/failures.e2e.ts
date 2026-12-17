import { expect, test, type Page } from "@playwright/test";
import { mockApi } from "../src/api/mock";

// The real client, with the network under the test's control: no backend runs here.

const json = (body: unknown, status = 200) => ({
  status,
  contentType: "application/json",
  body: JSON.stringify(body),
});

async function serve(page: Page, run: () => object | null) {
  const cases = await mockApi.listCases();
  const ana = await mockApi.getCase(5012);
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/cases") return route.fulfill(json(cases));
      if (path === "/api/cases/5012") return route.fulfill(json(ana));
      if (path === "/api/cases/5012/run") return route.fulfill(run() ?? json({}, 202));
      return route.fulfill(json({ error: "We couldn't find that." }, 404));
    },
  );
}

test("when the API can't be reached, Luis is told so instead of a blank page", async ({ page }) => {
  await page.route(
    (url) => url.pathname.startsWith("/api/"),
    (route) => route.abort(),
  );
  await page.goto("/");
  await expect(page.getByText(/couldn't reach/i).first()).toBeVisible({ timeout: 15_000 });
});

test("when the check fails, the reason shows under the button and nothing is sent", async ({
  page,
}) => {
  await serve(page, () => json({ error: "The assistant isn't available right now." }, 503));
  await page.goto("/#5012");
  await page.getByRole("button", { name: "Check this request" }).click();
  await expect(page.getByRole("alert")).toHaveText("The assistant isn't available right now.");
  await expect(page.getByRole("button", { name: "Check this request" })).toBeEnabled();
});
