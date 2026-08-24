import type { DuplicateGroup, MockListing } from "@/lib/listing-types";

export function groupDuplicates(listings: MockListing[]): DuplicateGroup[] {
  const groups = new Map<string, DuplicateGroup>();
  for (const listing of listings) {
    const existing = groups.get(listing.duplicateKey);
    if (existing) {
      existing.listingIds.push(listing.id);
      for (const source of listing.sources) {
        if (!existing.sources.includes(source)) existing.sources.push(source);
      }
    } else {
      groups.set(listing.duplicateKey, {
        key: listing.duplicateKey,
        listingIds: [listing.id],
        sources: [...listing.sources],
      });
    }
  }
  return Array.from(groups.values()).sort((a, b) => a.listingIds[0].localeCompare(b.listingIds[0]));
}

export function getRepresentativeListing(
  group: DuplicateGroup,
  listings: MockListing[],
): MockListing {
  const listingMap = new Map(listings.map((l) => [l.id, l]));
  const first = listingMap.get(group.listingIds[0]);
  if (!first) throw new Error(`Listing ${group.listingIds[0]} not found`);
  const allSources = group.sources;
  return { ...first, sources: allSources };
}
