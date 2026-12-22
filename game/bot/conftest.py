"""Les tests tournent parfois dans le conteneur du jeu : ils ne doivent rien lire ni toucher de réel."""
import pytest

import dvm


@pytest.fixture(autouse=True)
def rien_de_reel(monkeypatch, tmp_path):
    # la vraie mémoire du conteneur, au-dessus du seuil, faisait redémarrer le vrai navigateur (22/12 10:47)
    monkeypatch.setattr(dvm, "CGROUP", str(tmp_path / "cgroup"))
