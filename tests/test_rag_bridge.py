import sys
import types

from personal_agent.tools import rag


def _fake_rag(monkeypatch, tmp_path):
    pkg = tmp_path / "checkout" / "src" / "bureaucracy_rag"
    pkg.mkdir(parents=True)
    module = types.ModuleType("bureaucracy_rag")
    module.__file__ = str(pkg / "__init__.py")
    monkeypatch.setitem(sys.modules, "bureaucracy_rag", module)
    return tmp_path / "checkout"


def test_index_is_found_in_the_rag_checkout(monkeypatch, tmp_path):
    checkout = _fake_rag(monkeypatch, tmp_path)
    monkeypatch.delenv("CHROMA_DIR", raising=False)
    assert rag.chroma_dir() == checkout / ".chroma"
    monkeypatch.setenv("CHROMA_DIR", ".index")  # relative: still inside the checkout
    assert rag.chroma_dir() == checkout / ".index"
    monkeypatch.setenv("CHROMA_DIR", str(tmp_path / "elsewhere"))
    assert rag.chroma_dir() == tmp_path / "elsewhere"
