import { describe, expect, it } from "vitest";
import type { UpcomingRelease } from "../types";
import { mergeShared } from "./upcoming";

function rel(over: Partial<UpcomingRelease>): UpcomingRelease {
  return {
    id: 1, artist_id: 1, artist_name: "A", title: "T", mbid: null, release_date: "2026-11-13",
    normalized_date: "2026-11-13", days_until: 0, primary_type: "Album", image_url: null,
    subscription: "subscribed", notified: 0, created_at: "", ...over,
  } as UpcomingRelease;
}

describe("mergeShared", () => {
  it("shows a joint release once, with the other artist alongside", () => {
    const rows = mergeShared([
      rel({ id: 1, artist_id: 48, artist_name: "Aesop Rock", title: "Trouble Mountain", mbid: "rg" }),
      rel({ id: 2, artist_id: 269, artist_name: "Blockhead", title: "Trouble Mountain", mbid: "rg" }),
    ]);
    expect(rows).toHaveLength(1);
    expect(rows[0]!.coArtists).toEqual([{ id: 269, name: "Blockhead" }]);
  });

  it("folds one artist's record held as two release groups", () => {
    const rows = mergeShared([
      rel({ id: 1, artist_id: 239, title: "Horsepower", mbid: "rg-a", normalized_date: "2027-01-01" }),
      rel({ id: 2, artist_id: 239, title: "Horsepower", mbid: "rg-b", normalized_date: "2027-01-01" }),
    ]);
    expect(rows).toHaveLength(1);
    expect(rows[0]!.coArtists).toBeUndefined();
  });

  it("keeps different records apart", () => {
    expect(mergeShared([rel({ id: 1, title: "One" }), rel({ id: 2, title: "Two" })])).toHaveLength(2);
  });
});
