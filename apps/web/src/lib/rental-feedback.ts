export type RentalExtractionStatus = "model" | "rules" | "unparsed" | "control";

export function formatRentalReply(reply: string, model: string, status: RentalExtractionStatus): string {
  // The server includes the bounded explanation in the persisted reply so it
  // survives both request replay and restoration from authoritative turns.
  return status === "model" ? `${reply}\n\n— ${model} AI` : reply;
}
