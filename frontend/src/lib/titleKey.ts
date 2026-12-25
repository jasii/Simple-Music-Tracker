// Mirrors app/exclusives._track_key, for the rare release with no MusicBrainz
// id: release labels and featured credits dropped, everything that marks a
// different recording (a remix, a live take) kept.
const NOISE_SUFFIX =
  /\s*[([-]\s*(?:\d{4}\s+)?(?:digital\s+|\d{4}\s+)?(?:re-?master(?:ed)?(?:\s+version)?(?:\s+\d{4})?|explicit(?:\s+version)?|clean(?:\s+version)?|bonus(?:\s+track)?|album\s+version|original\s+version|mono|stereo|deluxe(?:\s+edition)?|anniversary(?:\s+edition)?|reissue)\s*[)\]]?\s*$/i;
// A credit is a word of its own, never a part of one ("Left Behind").
const FEATURING =
  /(?:[([]\s*(?:featuring|feat|ft)\.?\s+[^)\]]*[)\]]?|(?<=\s)(?:featuring|feat|ft)\.?\s+(?:(?!\s-\s)[^()[\]])*)/gi;

export function titleKey(text: string): string {
  let key = (text || "").trim();
  for (;;) {
    const trimmed = key.replace(NOISE_SUFFIX, "").trim();
    if (trimmed === key || !trimmed) break;
    key = trimmed;
  }
  key = key.replace(FEATURING, " ");
  return key.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
}
