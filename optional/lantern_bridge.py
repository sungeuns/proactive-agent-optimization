"""Local WooCommerce fixture for the restored host exercise."""

import sys

from examples.lantern import directory, merchant

from . import lantern_mcp

if __name__ == "__main__":
    if sys.argv[1:] != ["--lab"]:
        sys.exit("Disposable shop only")
    directory.configure(merchant, "ko")
    # 111 reads in the three timing trials. Release after the first control.
    lantern_mcp.store(release_before=113)
