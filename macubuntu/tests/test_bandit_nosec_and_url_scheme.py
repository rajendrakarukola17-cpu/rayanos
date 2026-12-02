"""Issue #39: bandit must report no Medium findings under `-ll`.

Two distinct defects were behind the failing gate, and they need different fixes:

1. `# nosec B108` in `self_heal.py` was on the *closing-paren* line. bandit
   reports the line the literal is on and only reads a nosec marker from that
   same line, so the suppression was inert. (A marker on the line *above* does
   not work either — verified against bandit directly.) Fixed by moving it onto
   the literal's line.

2. Eight `B310` findings appeared from urlopen/urlretrieve. Those are only safe
   if the URL cannot be attacker- or environment-controlled:
     - `llama_server.py` builds `http://127.0.0.1:{port}` from an int  -> safe
     - `download_models.py` uses a fixed huggingface.co https template   -> safe
     - `llm/llama_client.py` reads CELINA_LLAMA_SERVER_URL / a caller argument
       with **no scheme check** -> a real weakness (`file:///etc/shadow` would
       be followed). Annotating that as safe would have been disabling a real
       check, so the scheme is validated instead.
"""

import re
import subprocess
from pathlib import Path

import pytest

MACUBUNTU_DIR = Path(__file__).resolve().parent.parent
CELINA = MACUBUNTU_DIR / "features" / "celina"
PKG = CELINA / "celina_pkg"


def _has_bandit() -> bool:
    import shutil

    return shutil.which("bandit") is not None


@pytest.mark.skipif(not _has_bandit(), reason="bandit not installed")
def test_bandit_ll_is_clean():
    """The issue's stated reproduction, now with the Medium threshold it names."""
    r = subprocess.run(
        ["bandit", "-r", str(PKG), "-ll", "-q", "-f", "custom", "--msg-template", "{test_id}"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    findings = [ln for ln in r.stdout.splitlines() if ln.strip() and not ln.startswith("[")]
    assert findings == [], f"bandit -ll reported {len(findings)} Medium+ findings: {findings[:5]}"


class TestNosecPlacement:
    """A nosec on the wrong line is worse than none: it looks suppressed."""

    def test_self_heal_b108_nosec_is_on_the_literal_line(self):
        src = (PKG / "plugins" / "self_heal.py").read_text().splitlines()
        literal = next(
            (i for i, ln in enumerate(src) if '"/tmp/celina_screenshot.png"' in ln), None
        )
        assert literal is not None, "the screenshot default path moved; update this test"
        assert "nosec B108" in src[literal], (
            "nosec must be on the same line as the flagged literal; "
            f"line {literal + 1} is: {src[literal]!r}"
        )

    def test_no_nosec_dangles_on_a_bare_closing_paren(self):
        """The original bug: a suppression written on `) -> T:` suppresses nothing."""
        offenders = []
        for py in PKG.rglob("*.py"):
            for i, ln in enumerate(py.read_text(errors="replace").splitlines()):
                stripped = ln.strip()
                if "nosec" in ln and re.match(r"^\)\s*(->.*)?:?\s*#\s*nosec", stripped):
                    offenders.append(f"{py.relative_to(MACUBUNTU_DIR)}:{i + 1}")
        assert offenders == [], f"nosec marker on a closing paren suppresses nothing: {offenders}"


class TestLlamaClientSchemeValidation:
    """The B310 that was a real weakness, now fixed rather than annotated."""

    @pytest.mark.parametrize(
        "url", ["file:///etc/shadow", "gopher://example.com/x", "ftp://h/x", "data:text/plain,x"]
    )
    def test_non_http_schemes_are_refused(self, url):
        from celina_pkg.llm.llama_client import LlamaCppClient

        with pytest.raises(ValueError, match="http"):
            LlamaCppClient(base_url=url)

    @pytest.mark.parametrize("url", ["http://127.0.0.1:8080", "https://llama.internal:8443"])
    def test_http_and_https_still_work(self, url):
        from celina_pkg.llm.llama_client import LlamaCppClient

        assert LlamaCppClient(base_url=url).base_url == url

    def test_env_var_is_validated_too(self, monkeypatch):
        from celina_pkg.llm.llama_client import LlamaCppClient

        monkeypatch.setenv("CELINA_LLAMA_SERVER_URL", "file:///etc/shadow")
        with pytest.raises(ValueError, match="http"):
            LlamaCppClient()

    def test_default_is_loopback_http(self, monkeypatch):
        from celina_pkg.llm.llama_client import LlamaCppClient

        monkeypatch.delenv("CELINA_LLAMA_SERVER_URL", raising=False)
        assert LlamaCppClient().base_url == "http://127.0.0.1:8080"


class TestAnnotatedSitesAreGenuinelyFixed:
    """Every `nosec B310` must be justified by a non-caller-controlled URL."""

    def test_llama_server_url_is_a_loopback_literal(self):
        src = (PKG / "llama_server.py").read_text()
        assert 'self.base_url = f"http://127.0.0.1:{self.port}"' in src
        # and the annotation says why
        assert "loopback" in src.lower()

    def test_download_models_url_is_a_fixed_https_template(self):
        src = (PKG / "download_models.py").read_text()
        assert 'f"https://huggingface.co/{repo}/resolve/main/{hf_path}"' in src
