package org.offerwatch.lab;

/** No network. One synthetic item and an authoritative quote in whole KRW. */
public final class Rule {
    public static final long WAIT = 12000;
    public static final long DURATION = 60000;
    public static final long MARGIN = 2200;
    public static final int LIMIT = 100000;

    public static int total(boolean before, int minimum, int fee) {
        if (minimum < 0 || fee < 0 || minimum > 150000 || fee > 150000)
            throw new IllegalArgumentException("outside demo");
        return 90000 + ((before ? 100000 : 90000) >= minimum ? 0 : fee);
    }

    public static String decide(String state, long start, long end, long now,
            boolean sameBoot, boolean allowed, int amount) {
        if (!"armed".equals(state)) return "ignore";
        if (!sameBoot || start < WAIT || end <= start || end-start != DURATION
                || now < start-WAIT || now >= end-MARGIN) return "expired";
        if (now < start) return "wait";
        if (!allowed) return "denied";
        return amount == 90000 && amount <= LIMIT ? "posting" : "declined";
    }

    public static boolean accepts(String state, long start, long end, long now, int marker, String input) {
        return "posted".equals(state) && start >= WAIT && end > start && end-start == DURATION
                && start <= now && now < end && 10 <= marker && marker <= 99
                && Integer.toString(marker).equals(input);
    }

    private Rule() {}
}
