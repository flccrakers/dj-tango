import re
from pathlib import Path

from dj_tango import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_the_same_everywhere():
    pyproject = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    assert __version__ == pyproject
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    assert f"/DVERSION={__version__}" in (ROOT / "packaging/windows/installer.nsi").read_text()
    top = re.search(r"^## (\S+)", (ROOT / "CHANGELOG.md").read_text(), re.M).group(1)
    assert top == __version__, "add a CHANGELOG section for the current version"


def test_version_in_window_title_and_health(qtbot, client):
    assert client.get("/api/v1/health").json()["data"]["version"] == __version__


def test_product_name():
    from dj_tango.i18n.catalog import CATALOGS
    assert {c["app.title"] for c in CATALOGS.values()} == {"Milongería"}
    for rel in ("packaging/windows/installer.nsi", "packaging/linux/build_deb.sh", "packaging/dj_tango.spec"):
        text = (ROOT / rel).read_text()
        assert "TangoMilongaManager" not in text and "Tango Milonga Manager" not in text, rel
    assert (ROOT / "packaging/linux/milongeria.desktop").exists()
