// SPDX-License-Identifier: AGPL-3.0-only
import type { Reporter, TestCase, TestResult, TestStep } from "@playwright/test/reporter";

// Never echo error text, the page, URLs, attachment contents or fill arguments.
export default class RoomReporter implements Reporter {
  private stage = "launch";
  private file = "";
  private line = 0;
  private failed = false;

  printsToStdio() { return true; }

  onTestBegin() {
    this.stage = "launch";
    this.file = "";
    this.line = 0;
    this.failed = false;
  }

  onStepBegin(_test: TestCase, _result: TestResult, step: TestStep) {
    if (this.failed) return;
    if (step.category === "test.step" && [
      "private inputs", "two tabs", "room access", "claim", "login",
      "settings", "navigation", "isolation", "auth off", "mutation guard",
      "home assistant", "plex", "catalogue scope", "cards", "poster",
      "upload", "queue", "a4", "letter", "print status",
      "physical reports", "manual playback", "device connection", "clean reset",
      "two readers", "resume stream",
      "writer setup", "writing", "verification", "visual idle", "visual held", "visual writing",
      "visual playing", "visual failure", "visual inspector", "visual modal", "visual reset",
      "print after pairing", "destinations", "playback", "natural end", "restart",
      "record", "import", "replay", "rotated access",
      "offline cache", "mobile switch",
      "film defaults", "series choices", "episode budget", "play on",
      "reader rejects", "phone pairing", "partial batch", "unrelated stream", "two destinations", "reader confirmation",
    ].includes(step.title)) this.stage = step.title;
    if (step.location?.line) {
      const file = step.location.file.split("/").at(-1);
      if (file && /^(?:(?:auth-off|controls|household|journey|mobile|policies|boundaries|recovery|timeline|visual|workbench)\.pw|cards|fixtures|onboarding|pairing|room)\.ts$/.test(file)) {
        this.file = file;
        this.line = step.location.line;
      }
    }
  }

  onStepEnd(_test: TestCase, _result: TestResult, step: TestStep) {
    if (step.error && step.category === "test.step") this.failed = true;
  }

  onTestEnd(test: TestCase, result: TestResult) {
    const project = test.parent.project()?.name;
    const browser = project === "chromium" || project === "webkit" ? project : "unknown";
    console.log(JSON.stringify({
      browser, status: result.status, step: this.stage, file: this.file, line: this.line,
      durationMs: result.duration,
    }));
  }

  onError() {
    console.error("Room test runner error. Raw details withheld.");
  }
}
