// SPDX-License-Identifier: AGPL-3.0-only
import { createAndPrint } from "./cards";
import { test } from "./fixtures";
import { firstInstallation } from "./onboarding";

test("@smoke clean household through print status", async ({ tabs }) => {
  await firstInstallation(tabs);
  await createAndPrint(tabs.household);
});
