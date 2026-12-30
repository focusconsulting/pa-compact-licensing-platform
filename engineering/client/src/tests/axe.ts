import axe from "axe-core";
import { expect } from "vitest";

/**
 * Fails the test if axe, an accessibility checker, finds a breach of the WCAG 2 level A or AA
 * rules in `container`. The test browser draws nothing, so it cannot measure colour contrast;
 * `pnpm a11y` checks that against the built site instead.
 */
export async function expectNoAxeViolations(container: Element): Promise<void> {
  const results = await axe.run(container, {
    runOnly: {
      type: "tag",
      values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"],
    },
    rules: { "color-contrast": { enabled: false } },
  });
  const violationSummaries = results.violations.map(
    (violation) =>
      `${violation.id}: ${violation.help} (${violation.nodes.map((node) => node.target.join(" ")).join(", ")})`,
  );
  expect(
    violationSummaries,
    `axe violations:\n${violationSummaries.join("\n")}`,
  ).toEqual([]);
}
