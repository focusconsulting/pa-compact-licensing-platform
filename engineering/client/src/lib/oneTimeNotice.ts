/**
 * Returns functions to leave a notice for another page and to take it there. The notice is kept
 * under `storageKey` in the browser tab's session storage, so it survives the move to that page
 * and is gone when the tab closes. Taking it also forgets it, so it is shown once.
 */
export function createOneTimeNotice<Notice>(storageKey: string) {
  return {
    leave: (notice: Notice) =>
      window.sessionStorage.setItem(storageKey, JSON.stringify(notice)),
    /** The notice that was left, or null when there is none. */
    take: (): Notice | null => {
      const kept = window.sessionStorage.getItem(storageKey);
      if (kept === null) return null;
      window.sessionStorage.removeItem(storageKey);
      return JSON.parse(kept) as Notice;
    },
  };
}
