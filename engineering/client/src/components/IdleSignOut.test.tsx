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
import { recordActivity } from "src/lib/activity";
import { expectNoAxeViolations } from "src/tests/axe";
import IdleSignOut from "./IdleSignOut";

const mockPush = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: mockPush }) }));
vi.mock("src/contexts/AuthContext");

const mockSignOut = vi.fn();
const SECOND = 1_000;
const MINUTE = 60 * SECOND;

// The modal's focus trap counts an element as visible only if it has layout, which jsdom never gives.
beforeAll(() => {
  vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([
    {},
  ] as unknown as DOMRectList);
});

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

const isWarningOpen = () =>
  document.getElementById("idle-warning")?.classList.contains("is-visible");

/** Moves the clock on, running the checks that fall due, and lets a sign-out finish. */
async function advanceClockBy(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function signedInAfterInput() {
  const view = render(<IdleSignOut />);
  fireEvent.pointerDown(window);
  return view;
}

describe("IdleSignOut", () => {
  it("does not warn at nine minutes and 29 seconds without input", async () => {
    signedInAfterInput();

    await advanceClockBy(9 * MINUTE + 29 * SECOND);

    expect(isWarningOpen()).toBe(false);
  });

  it("asks whether the person is still there at nine and a half minutes, with the time left", async () => {
    const { baseElement } = signedInAfterInput();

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
    signedInAfterInput();
    await advanceClockBy(9 * MINUTE + 45 * SECOND);

    fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    await advanceClockBy(9 * MINUTE + 29 * SECOND);

    expect(isWarningOpen()).toBe(false);
    expect(mockSignOut).not.toHaveBeenCalled();
  });

  it("lets the person stay signed in ten times in a row", async () => {
    signedInAfterInput();

    for (let extension = 0; extension < 10; extension += 1) {
      // eslint-disable-next-line no-await-in-loop -- each extension follows the warning before it
      await advanceClockBy(9 * MINUTE + 31 * SECOND);
      expect(isWarningOpen()).toBe(true);
      fireEvent.click(screen.getByRole("button", { name: "Stay signed in" }));
    }

    expect(mockSignOut).not.toHaveBeenCalled();
  });

  it("signs a staff member out once at ten minutes and sends them to the staff sign-in page, saying why", async () => {
    signedInAfterInput();

    await advanceClockBy(10 * MINUTE);
    // The checks go on until the page leaves; none signs out a second time.
    await advanceClockBy(5 * SECOND);

    expect(mockSignOut).toHaveBeenCalledTimes(1);
    expect(mockPush).toHaveBeenCalledWith("/login?signedOut=idle");
  });

  it("sends a PA signed out for being idle to the PA sign-in page", async () => {
    localStorage.setItem("pa-compact.signInEntry", "pa");
    signedInAfterInput();

    await advanceClockBy(10 * MINUTE);

    expect(mockPush).toHaveBeenCalledWith("/pa/login?signedOut=idle");
  });

  it("counts input in another tab", async () => {
    signedInAfterInput();
    await advanceClockBy(9 * MINUTE);

    recordActivity(Date.now());
    await advanceClockBy(9 * MINUTE);

    expect(isWarningOpen()).toBe(false);
    expect(mockSignOut).not.toHaveBeenCalled();
  });

  it("signs out, rather than counting it, the first input after the limit, as on waking a computer", async () => {
    signedInAfterInput();
    // The clock jumps, as it does after sleep, with no check run in between.
    vi.setSystemTime(Date.now() + 15 * MINUTE);

    await act(async () => {
      fireEvent.keyDown(window);
      await Promise.resolve();
    });

    expect(mockSignOut).toHaveBeenCalledTimes(1);
  });

  it("does not close the warning on input other than the button", async () => {
    signedInAfterInput();
    await advanceClockBy(9 * MINUTE + 40 * SECOND);

    fireEvent.scroll(window);
    await advanceClockBy(SECOND);

    expect(isWarningOpen()).toBe(true);
  });

  it("records repeated input at most once a second", async () => {
    signedInAfterInput();
    const recorded = localStorage.getItem("pa-compact.lastActivity");
    vi.setSystemTime(Date.now() + 500);

    fireEvent.keyDown(window);

    expect(localStorage.getItem("pa-compact.lastActivity")).toBe(recorded);
  });

  it("starts a session restored after a long absence from the last input before it, and signs it out", async () => {
    recordActivity(Date.now() - 20 * MINUTE);

    render(<IdleSignOut />);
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
