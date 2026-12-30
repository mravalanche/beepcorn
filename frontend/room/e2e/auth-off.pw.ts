// SPDX-License-Identifier: AGPL-3.0-only
import { expect } from "@playwright/test";
import { test } from "./fixtures";

test.use({ signIn: false });

test("@auth-off explicitly disable household sign-in and retain room protection", async ({ tabs }) => {
  await test.step("auth off", async () => {
    const { household, room } = tabs;
    await household.context().clearCookies();
    await household.reload();
    await expect(household.getByText(/No cards yet/)).toBeVisible();
    await expect(household.getByRole("button", { name: "Sign out" })).toHaveCount(0);
    await room.reload();
    await expect(room.getByLabel("Room code")).toBeVisible();
    const status = await room.evaluate(async () => (await fetch("/room/api/v1/session")).status);
    expect(status).toBe(401);
  });
});
