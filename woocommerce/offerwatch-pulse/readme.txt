=== OfferWatch Pulse — Local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Requires Plugins: woocommerce, offerwatch-delivery
Stable tag: 0.1.0
License: GPL-2.0-or-later

For a disposable, single-site WordPress test shop on a local POSIX filesystem.
Use only synthetic catalog data. No network endpoint, queue or customer profile.

1. The test site's environment type must already be local. Leave real sites
   alone. Activate WooCommerce and OfferWatch Delivery. Follow Delivery's
   setup and cart checks. Keep its fixed OFFERWATCH_DELIVERY declaration,
   with 1 to 100 approved product IDs and matching SKUs, valid for up to a day.
2. Prepare an empty dedicated directory outside the document root, WordPress
   and all publicly served paths. Use mode 0700, owned by the local PHP user.
   The reader runs as the same user. No symlinks, web aliases or shared mounts.
   Before WordPress loads, set the absolute path in the test configuration.
   For example, replace the placeholder with the actual path.

define( 'OFFERWATCH_PULSE_DIR', '/private/path/to/offerwatch-pulse' );

3. Install and activate this ZIP. Check for pulse.json with mode 0600.
   Do not serve it on the web. It contains only version ow-pulse-1, a random
   32-character hexadecimal tag, generation time at, declaration expiry until,
   the sorted approved ids and the next known future sale start or end next
   (Unix seconds, 0 if none). Treat schedules as private. A keyed digest of
   the declaration and path is kept in one WordPress option to detect edits.
4. Try a product price or flat-rate change. After the request ends, a new tag
   asks the reader to check all approved IDs against the live Store API.
   It cannot guarantee availability or price. Also check on startup, at next,
   periodically, and before acting. A later WP request advances an elapsed
   next. No timer, price activation or durable event log is provided.
   Direct database writes, custom hooks, races, crashes or I/O failures can
   leave stale data. Reject expired or invalid files. Never extend consent.
5. Deactivate Pulse before moving the directory or changing its permissions
   or the site environment. This removes the file and scope digest. Check the
   dedicated directory, including after abnormal termination. Then deactivate
   Delivery and remove the local test settings.
