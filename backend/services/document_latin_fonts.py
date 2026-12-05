"""Pinned Latin PDF faces, provisioned as immutable application assets.

R12 candidate: no system font lookup and no network fallback.
The application build must provision these exact faces plus their notice.
"""
from hashlib import sha256
import os
import stat
from pathlib import Path
from threading import RLock

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

SOURCE_VERSION = "3.10.8"
ASSET_SUBDIR = "dc-latin-v1"
NOTICE_SHA256 = "d75938dec098f06f0ac3c00853065d94f020be1c3c62ef1dc2975ba15b4d9b0e"
FAMILIES = {
    "sans": ("DCLatinSans", "DCLatinSansBold", "DCLatinSansItalic", "DCLatinSansBoldItalic"),
    "serif": ("DCLatinSerif", "DCLatinSerifBold", "DCLatinSerifItalic", "DCLatinSerifBoldItalic"),
    "mono": ("DCLatinMono", "DCLatinMonoBold", "DCLatinMonoItalic", "DCLatinMonoBoldItalic"),
}
ASSETS = {
    "DCLatinSans": ("DejaVuSans.ttf", "3fdf69cabf06049ea70a00b5919340e2ce1e6d02b0cc3c4b44fb6801bd1e0d22"),
    "DCLatinSansBold": ("DejaVuSans-Bold.ttf", "b184b89e3c1075f22f6b71575b6fc20d4972b3cfd3b23322ca6fd596dcaef167"),
    "DCLatinSansItalic": ("DejaVuSans-Oblique.ttf", "ccdf74b350f11fd3dd5774de50e5e6346a1a5da1f5b7d5fb83590665e97a5213"),
    "DCLatinSansBoldItalic": ("DejaVuSans-BoldOblique.ttf", "6edf0283160186af451cbee71e7b845f2e4cabf264bb992ce668c83c25465e6f"),
    "DCLatinSerif": ("DejaVuSerif.ttf", "107244956e9962b9e96faccdc551825e0ae0898ae13737133e1b921a2fd35ffa"),
    "DCLatinSerifBold": ("DejaVuSerif-Bold.ttf", "c3753f2ed6bc673f15846dc45addbeb3b9c872f32fb18fd53a21f1bef1ed7676"),
    "DCLatinSerifItalic": ("DejaVuSerif-Italic.ttf", "3e7994fbc54fa10ce3352a42d548fadd7d9cadb69cb1109bc9d960f6dac57f04"),
    "DCLatinSerifBoldItalic": ("DejaVuSerif-BoldItalic.ttf", "d93efec7a9d2e826768d1a2ee95b95870e15e29599a84f3484af1de1cec2e181"),
    "DCLatinMono": ("DejaVuSansMono.ttf", "602ec86b8948cfcd956482fe64f94c36c867770149ef2f791d4613f443bcecb3"),
    "DCLatinMonoBold": ("DejaVuSansMono-Bold.ttf", "baada9a5172fe20886251aff0433fc38461912d5daf07287e7bee56620a8da96"),
    "DCLatinMonoItalic": ("DejaVuSansMono-Oblique.ttf", "28052813f7a709fc89f52d192dc995ef4f0fdc5c3d7b73a49d6849b1916d0cd0"),
    "DCLatinMonoBoldItalic": ("DejaVuSansMono-BoldOblique.ttf", "a69081c15c76c827e0a27a5a7f5c74b6135c843499955495ffa8c20d3a98288b"),
}
_LOCK = RLock()


class LatinFontAssetError(RuntimeError):
    """An asset or the registered font cache cannot be trusted."""


def verified_assets(font_dir):
    font_dir = Path(font_dir).absolute()
    root = font_dir / ASSET_SUBDIR
    if font_dir.resolve() != font_dir or root.is_symlink() or not root.is_dir():
        raise LatinFontAssetError("Latin PDF assets unavailable")
    items = {name: (file, digest) for name, (file, digest) in ASSETS.items()}
    items["license"] = ("LICENSE_DEJAVU", NOTICE_SHA256)
    state = {}
    for alias, (name, expected) in items.items():
        path = root / name
        try:
            if os.name == "nt":
                from backend.services.document_issue_windows_filesystem_v15 import read_verified_asset
                raw, source = read_verified_asset(root, path)
                if not raw:
                    raise LatinFontAssetError("Empty Latin PDF asset")
            else:
                initial = path.lstat()
                if not stat.S_ISREG(initial.st_mode) or not 0 < initial.st_size <= 20 * 1024 * 1024:
                    raise LatinFontAssetError("Invalid Latin PDF asset")
                def identity(info):
                    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                source = identity(initial)
                with path.open("rb") as stream:
                    if identity(os.fstat(stream.fileno())) != source:
                        raise LatinFontAssetError("Latin PDF asset changed before read")
                    raw = stream.read(20 * 1024 * 1024 + 1)
                    if len(raw) != initial.st_size or identity(os.fstat(stream.fileno())) != source:
                        raise LatinFontAssetError("Latin PDF asset changed during read")
                if identity(path.lstat()) != source or path.is_symlink():
                    raise LatinFontAssetError("Latin PDF asset changed after read")
            digest = sha256(raw).hexdigest()
        except LatinFontAssetError:
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            raise LatinFontAssetError("Unreadable Latin PDF asset") from exc
        if digest != expected:
            raise LatinFontAssetError("Latin PDF asset digest mismatch")
        state[alias] = (path, digest, source)
    return state


def _cache_state(state):
    registered = set(pdfmetrics.getRegisteredFontNames())
    result = {}
    for alias, (_, expected, source) in state.items():
        if alias == "license":
            result[alias] = {"sha256": expected, "identity": source}
            continue
        if alias not in registered:
            raise LatinFontAssetError("Latin PDF font not registered")
        face = getattr(pdfmetrics.getFont(alias), "face", None)
        raw = getattr(face, "_ttf_data", None)
        if not isinstance(raw, bytes) or sha256(raw).hexdigest() != expected:
            raise LatinFontAssetError("Latin PDF font cache mismatch")
        result[alias] = {"sha256": expected, "identity": source}
    return result


def register_latin_fonts(font_dir):
    with _LOCK:
        state = verified_assets(font_dir)
        registered = set(pdfmetrics.getRegisteredFontNames())
        try:
            for alias, (path, _, _) in state.items():
                if alias != "license" and alias not in registered:
                    pdfmetrics.registerFont(TTFont(alias, str(path)))
            if verified_assets(font_dir) != state:
                raise LatinFontAssetError("Latin PDF assets changed during registration")
            _cache_state(state)
            for regular, bold, italic, bolditalic in FAMILIES.values():
                pdfmetrics.registerFontFamily(regular, normal=regular, bold=bold,
                                              italic=italic, boldItalic=bolditalic)
        except LatinFontAssetError:
            raise
        except Exception as exc:
            raise LatinFontAssetError("Latin PDF font registration failed") from exc
        return FAMILIES


def latin_font_state(font_dir):
    """Read-only proof context: never mutate a stale cache to bless a proof."""
    with _LOCK:
        return _cache_state(verified_assets(font_dir))
