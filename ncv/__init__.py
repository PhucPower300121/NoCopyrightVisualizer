import os
import sys

from . import envsetup  # only tkinter + stdlib: safe before the libraries are installed
from . import firstrun  # first-run welcome window (language, license); must run before i18n is imported
_first = firstrun.run(force=envsetup.needs_install())  # set up before but libraries are gone -> run the wizard again from the start
if _first and _first.get("cancel"):
    sys.exit(0)  # the license was not accepted
_mk = bool(_first and _first.get("shortcut")) or bool(os.environ.pop("NCV_MK_SHORTCUT", ""))
_mk_done = envsetup.ensure(pending_shortcut=_mk)  # missing libraries -> install them (venv if needed) + create the shortcut; frozen builds skip
from . import deps  # noqa: F401,E402  (kiểm tra thư viện + cấu hình PyOpenGL trước mọi import khác)
if _mk and not _mk_done:
    from .appicon import create_shortcut
    create_shortcut()  # libraries were already present
