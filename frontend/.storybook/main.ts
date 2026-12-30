// SPDX-License-Identifier: AGPL-3.0-only
import type { StorybookConfig } from "@storybook/react-vite";

const config: StorybookConfig = {
  framework: "@storybook/react-vite",
  stories: ["../src/**/*.stories.tsx", "../room/**/*.stories.tsx"],
};

export default config;
