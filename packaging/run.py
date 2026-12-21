import sys

if "--tray-helper" in sys.argv:  # the tray helper, started by the program itself (see trayium/helper.py)
    from trayium.helper import main as hold_tray

    sys.exit(hold_tray([a for a in sys.argv[1:] if a != "--tray-helper"]))

from trayium.main import main

sys.exit(main())
