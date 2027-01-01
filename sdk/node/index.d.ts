// SPDX-License-Identifier: Apache-2.0
export type Wire = string | Uint8Array;

interface Offer {
  merchant: string;
  sku: string;
  version: number;
}

export interface HintInput extends Offer {
  eventId: string;
  /** Whole UTC seconds, e.g. 2030-01-01T00:00:00Z. */
  timestamp: string;
}

export interface QuoteInput extends Offer {
  /** Delivered total in KRW, including mandatory charges. */
  total: number;
  stock: boolean;
  /** Exclusive expiry in Unix seconds. */
  valid_until: number;
}

/** Private state. Keep locally and check again at commit. */
export interface Watch {
  merchant: string;
  sku: string;
  ceiling: number;
  expires: number;
  seen: number;
  announced: number;
  active: boolean;
  completed: boolean;
  duplicate: boolean;
}

export interface Observation {
  hint: Wire;
  quote: Wire;
  watch: Watch;
  /** Unix seconds. */
  now: number;
}

export interface Example {
  hint: {
    eventId: string;
    name: "offer.changed";
    timestamp: string;
    data: Offer;
  };
  quote: QuoteInput & { currency: "KRW" };
  watch: Watch;
  now: number;
}

export type Decision =
  | { decision: "candidate"; reason: "eligible" }
  | { decision: "retry"; reason: "behind" }
  | {
      decision: "silent";
      reason:
        | "revoked"
        | "completed"
        | "grant-expired"
        | "duplicate"
        | "expired"
        | "sold-out"
        | "over-budget";
    }
  | {
      decision: "reject";
      reason: "json" | "packet" | "hint" | "quote" | "watch" | "scope" | "time";
    };

export type Validation =
  | { decision: "valid"; reason: "hint" | "quote" }
  | { decision: "reject"; reason: "json" | "hint" | "quote" };

export function makeHint(input: HintInput): string;
export function makeQuote(input: QuoteInput): string;
/** Validate the wire format only. */
export function validate(raw: Wire, kind: "hint" | "quote"): Validation;
/** Classify a serialized synthetic local packet. */
export function check(raw: Wire): Decision;
/** Use authenticated messages and an explicit private grant. */
export function evaluate(input: Observation): Decision;
/** Return a fresh synthetic packet, including the private fields. */
export function example(): Example;
