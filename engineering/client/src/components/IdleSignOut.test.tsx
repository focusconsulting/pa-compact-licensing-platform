import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";

import { useAuth } from "src/contexts/AuthContext";
import { lastRecordedActivity, recordActivity } from "src/lib/activity";
import { expectNoAxeViolations } from "src/tests/axe";
import { giveEveryElementASize } from "src/tests/page";
import { storeLastSignInEntry } from "src/tests/signIn";
import IdleSignOut from "./IdleSignOut";

const mockPush = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mockPush }) }));
vi.mock("src/contexts/AuthContext");

const mockSignOut = vi.fn();
const SECOND = 1_000;
const MINUTE = 60 * SECOND;

// The warning is a dialog, which needs something visible to focus.
beforeAll(giveEveryElementASize);

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  mockSignOut.mockResolvedValue(undefined);
  vi.mocked(useAuth).mockReturnValue({
    idToken: "token",
    signOut: mockSignOut,
  } as unknown as ReturnType<typeof useAuth>);
});

afterEach(() => {
  vi.useRealTimers();
  localStorage.clear();
});

/** Whether the "Are you still there?" warning is showing. */
const isWarningOpen = () =>
  document.getElementById("idle-warning")?.classList.contains("is-visible");

/** Moves the clock on, running the checks that fall due, and lets a sign-out finish. */
async function advanceClockBy(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/** Renders the component for a signed-in person, then records one input from them, which starts the ten idle minutes. */
function renderAndRecordFirstInput() {
  const view = render(<IdleSignOut />);
  fireEvent.pointerDown(window);
  return view;
}

describe("signing out a person who stops using the site", () => {
  it("does not warn at nine minutes and 29 seconds without input", async () => {
    renderAndRecordFirstInput();

    await advanceClockBy(9 * MINUTE + 29 * SECOND);

    expect(isWarningOpen()).toBe(false);
  });

  it("asks whether the person is still there at nine and a half minutes, with the time left", async () => {
    const { baseElement } = renderAndRecordFirstInput();

    await advanceClockBy(9 * MINUTE + 30 * SECOND);

    expect(isWarningOpen()).toBe(true);
    expect(
      screen.getByRole("heading", { name: "Are you still there?" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        "For your security, you'll be signed out in 30 seconds.",
      ),
    ).toBeInTheDocument();
    vi.useRealTimers();
    await expectNoAxeViolations(baseElement);
  });

  it("keeps the person signed in for another ten minutes when they choose to stay", async () => {
    renderAndRecordFirstInput();
    await advanceClockBy(9 * MINUTE + 45 * SECOND);

    fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    await advanceClockBy(9 * MINUTE + 29 * SECOND);

    expect(isWarningOpen()).toBe(false);
    expect(mockSignOut).not.toHaveBeenCalled();
  });

  it("lets the person stay signed in ten times in a row", async () => {
    renderAndRecordFirstInput();

    // Ten is an arbitrary number of times, enough to show that staying signed in has no limit.
    for (let extension = 0; extension < 10; extension += 1) {
      // eslint-disable-next-line no-await-in-loop -- each extension follows the warning before it
      await advanceClockBy(9 * MINUTE + 31 * SECOND);
      expect(isWarningOpen()).toBe(true);
      fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    }

    expect(mockSignOut).not.toHaveBeenCalled();
  });

  it("signs a person out once at ten minutes without input", async () => {
    renderAndRecordFirstInput();

    await advanceClockBy(10 * MINUTE);
    // The checks go on until the page leaves; none signs out a second time.
    await advanceClockBy(5 * SECOND);

    expect(mockSignOut).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["a staff member", "staff", "staff", "/login?signedOut=idle"],
    ["a PA", "PA", "pa", "/pa/login?signedOut=idle"],
  ] as const)(
    "sends %s signed out for being idle to the %s sign-in page, with the reason in the address",
    async (_person, _pageName, lastSignInEntry, signInAddress) => {
      storeLastSignInEntry(lastSignInEntry);
      renderAndRecordFirstInput();

      await advanceClockBy(10 * MINUTE);

      expect(mockPush.mock.calls).toEqual([[signInAddress]]);
    },
  );

  it("does not warn or sign out nine minutes after another tab recorded input", async () => {
    renderAndRecordFirstInput();
    await advanceClockBy(9 * MINUTE);

    // Every tab records input in the same place, so this stands for input in another tab.
    recordActivity(Date.now());
    await advanceClockBy(9 * MINUTE);

    expect(isWarningOpen()).toBe(false);
    expect(mockSignOut).not.toHaveBeenCalled();
  });

  it("signs out on the first input after the limit has passed, as when a computer wakes", async () => {
    renderAndRecordFirstInput();
    // The clock jumps, as it does after sleep, with no check run in between.
    vi.setSystemTime(Date.now() + 15 * MINUTE);

    await act(async () => {
      fireEvent.keyDown(window);
      await Promise.resolve();
    });

    expect(mockSignOut).toHaveBeenCalledTimes(1);
  });

  it("does not close the warning on input other than the button", async () => {
    renderAndRecordFirstInput();
    await advanceClockBy(9 * MINUTE + 40 * SECOND);

    fireEvent.scroll(window);
    await advanceClockBy(SECOND);

    expect(isWarningOpen()).toBe(true);
  });

  it("records repeated input at most once a second", async () => {
    renderAndRecordFirstInput();
    const firstInputRecordedAt = lastRecordedActivity();
    vi.setSystemTime(Date.now() + 500);

    fireEvent.keyDown(window);

    expect(lastRecordedActivity()).toBe(firstInputRecordedAt);
  });

  it("signs out at once when the page opens 20 minutes after the last recorded input", async () => {
    recordActivity(Date.now() - 20 * MINUTE);

    render(<IdleSignOut />);
    // Moving the clock on by nothing lets the check the page makes as it opens finish.
    await advanceClockBy(0);

    expect(mockSignOut).toHaveBeenCalledTimes(1);
  });

  it("shows nothing, and signs no one out, when no one is signed in", async () => {
    vi.mocked(useAuth).mockReturnValue({
      idToken: null,
      signOut: mockSignOut,
    } as unknown as ReturnType<typeof useAuth>);
    const { container } = render(<IdleSignOut />);
    fireEvent.pointerDown(window);

    await advanceClockBy(15 * MINUTE);

    expect(container).toBeEmptyDOMElement();
    expect(mockSignOut).not.toHaveBeenCalled();
  });
});
