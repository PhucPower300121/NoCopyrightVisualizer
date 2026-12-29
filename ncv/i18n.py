"""UI language support. Source strings are Vietnamese; T() returns the English text when the UI language is English.

The language is read once at start-up (settings.json key "lang": "vi" | "en" | "ja" | "auto"; env NCV_LANG overrides),
so changing it in Settings takes effect after a restart.
"""
import json
import locale
import os
import sys

LANGS = (("vi", "Tiếng Việt"), ("en", "English"), ("ja", "日本語"))


def _settings_path():
    if sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Application Support")
    else:
        base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "NCV", "settings.json")


def _system_lang():
    try:
        loc = (locale.getlocale()[0] or os.environ.get("LANG", "") or "").lower()
    except Exception:
        loc = ""
    return "vi" if loc.startswith("vi") else "ja" if loc.startswith("ja") else "en"


def _detect():
    v = os.environ.get("NCV_LANG", "").strip().lower()
    if not v:
        try:
            with open(_settings_path(), "r", encoding="utf-8") as f:
                v = str(json.load(f).get("lang", "")).strip().lower()
        except Exception:
            v = ""
    if v == "auto":
        return _system_lang()
    return v if v in ("vi", "en", "ja") else "vi"


LANG = _detect()
_EN = {}
if LANG != "vi":
    from .lang_en import CANON_KEYS as _CK  # noqa: E402
    if LANG == "en":
        from .lang_en import EN as _EN  # noqa: E402
    else:
        from .lang_ja import JA as _EN  # noqa: E402
    from .lang_extra import X as _X  # noqa: E402
    _i = 0 if LANG == "en" else 1
    _EN.update({k: v[_i] for k, v in _X.items()})
    _CK = list(_CK) + list(_X)


def T(s):
    """Translate a Vietnamese source string (format placeholders are kept: translate first, then apply %)."""
    if LANG != "vi":
        return _EN.get(s, s)
    for a, b in (("File > ", "Tệp tin > "), ("Edit > ", "Chỉnh sửa > "), ("Help > ", "Trợ giúp > ")):
        s = s.replace(a, b)
    return s


_REV = {}


def canon(s):
    """Display text -> original (Vietnamese) key; used when a combobox stores the canonical value."""
    if LANG == "vi":
        return s
    if not _REV:
        _REV.update({_EN[k]: k for k in _CK})
    return _REV.get(s, s)


def install_tk_shim(ttk):
    """English UI: comboboxes keep their original (Vietnamese) values in code but show the English text.
    values/set() are translated for display and get() maps back, so presets and comparisons stay language independent."""
    if LANG == "vi" or getattr(ttk.Combobox, "_ncv_i18n", False):
        return
    C = ttk.Combobox
    o_init, o_conf, o_set, o_get = C.__init__, C.configure, C.set, C.get

    def tv(v):
        return tuple(T(x) if isinstance(x, str) else x for x in v) if isinstance(v, (list, tuple)) else v

    def init(self, master=None, **kw):
        if "values" in kw:
            kw["values"] = tv(kw["values"])
        o_init(self, master, **kw)

    def conf(self, cnf=None, **kw):
        if "values" in kw:
            kw["values"] = tv(kw["values"])
        if isinstance(cnf, dict) and "values" in cnf:
            cnf = dict(cnf, values=tv(cnf["values"]))
        return o_conf(self, cnf, **kw)

    C.__init__, C.configure, C.config = init, conf, conf
    C.set = lambda self, v: o_set(self, T(v) if isinstance(v, str) else v)
    C.get = lambda self: canon(o_get(self))
    C._ncv_i18n = True
