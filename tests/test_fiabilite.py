"""Garde-fous des corrections de fiabilite (melange, double chance, backtest)."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from modele import backtest, calibration
from paris import quotidien


def test_le_backtest_joue_la_cote_moyenne_pas_la_meilleure() -> None:
    ligne = SimpleNamespace(cote_1=2.00, cote_1_max=2.40)
    assert backtest._cote_disponible(ligne, "1") == 2.00
    sans_moyenne = SimpleNamespace(cote_1=np.nan, cote_1_max=2.40)
    assert backtest._cote_disponible(sans_moyenne, "1") == 2.40


def test_un_seul_pari_par_match() -> None:
    predictions = pd.DataFrame([{
        "date": pd.Timestamp("2025-01-01"), "dom": "A", "ext": "B", "issue": "1",
        "cote_1": 3.0, "cote_N": 4.0, "cote_2": 5.0,
        "cote_1_max": 3.0, "cote_N_max": 4.0, "cote_2_max": 5.0}])
    p = np.array([[0.40, 0.30, 0.30]])          # 3 issues a esperance positive
    paris = backtest.simuler_paris(predictions, p, p, mise_fixe=10.0)
    assert len(paris) == 1
    assert paris.iloc[0]["selection"] == "2"    # esperance maximale : 0.30*5-1


def test_le_poids_du_melange_est_juge_hors_echantillon() -> None:
    rng = np.random.default_rng(0)
    n = 400
    marche = rng.dirichlet([4, 3, 3], size=n)
    issues = np.array([rng.choice(["1", "N", "2"], p=m) for m in marche])
    bruit = rng.dirichlet([1, 1, 1], size=n)        # modele sans information
    cotes = 1.0 / (marche * 1.05)
    predictions = pd.DataFrame({
        "date": pd.date_range("2024-01-01", periods=n),
        "p_modele_1": bruit[:, 0], "p_modele_N": bruit[:, 1], "p_modele_2": bruit[:, 2],
        "cote_1": cotes[:, 0], "cote_N": cotes[:, 1], "cote_2": cotes[:, 2],
        "issue": issues})
    resultat = calibration.calibrer_poids_melange(predictions, afficher=False)
    assert resultat["a"] == 0.0                     # un modele de bruit ne pese rien
    assert not resultat["melange_bat_marche"]


def test_la_double_chance_garde_le_nombre_de_bookmakers_du_1n2() -> None:
    consensus = pd.DataFrame({
        "date": ["d"] * 3, "dom": ["A"] * 3, "ext": ["B"] * 3,
        "selection": ["1", "N", "2"], "p_marche": [0.5, 0.3, 0.2],
        "nb_bookmakers": [8, 8, 8]})
    cotes = pd.DataFrame({
        "date": ["d"], "dom": ["A"], "ext": ["B"], "marche": ["double_chance"],
        "selection": ["1N"], "cote": [1.22], "bookmaker": ["un_seul"]})
    dc = quotidien._double_chance(consensus, cotes)
    ligne = dc[dc["selection"] == "1N"].iloc[0]
    assert ligne["p_marche"] == pytest.approx(0.8)
    assert ligne["nb_bookmakers"] == 8


def _match(dom, ext, finales, cotes, reserves=()):
    from paris import confiance
    marche = {("1N2", s): v for s, v in finales.items()}
    prediction = {"1N2": dict(finales), "double_chance": {}}
    prono = confiance.prono_1n2(prediction, dom, ext, marche, cotes,
                                list(reserves), a_melange=0.0)
    return {"date": "2026-12-03 20:00:00", "dom": dom, "ext": ext,
            "meilleures_cotes": cotes, "prono_1n2": prono, "statut": "a_venir"}


def test_paris_du_jour_un_par_categorie() -> None:
    import web
    a = _match("A", "B", {"1": 0.70, "N": 0.18, "2": 0.12}, {"1": 1.35, "N": 5.0, "2": 7.5})
    c = _match("C", "D", {"1": 0.45, "N": 0.35, "2": 0.20}, {"1": 2.1, "N": 2.8, "2": 4.8})
    r = _match("E", "F", {"1": 0.90, "N": 0.06, "2": 0.04}, {"1": 1.25, "N": 9, "2": 15},
               reserves=["peu de donnees"])
    pronos = [{"dom": "A", "ext": "B", "cote_reelle": True, "sans_reserve": True},
              {"dom": "G", "ext": "H", "cote_reelle": True, "sans_reserve": True,
               "probabilite": 0.75}]
    paris = web._paris_du_jour([("F1", a), ("F1", c), ("F1", r)], pronos, {}, [])
    assert paris["1n2"]["dom"] == "A" and paris["1n2"]["selection"] == "1"
    assert paris["1n2"]["probabilite"] == pytest.approx(0.70)
    # 1N de C.vs D : 0.80, cote 1/(1/2.1+1/2.8) = 1.20 ; 1N de A : 0.88 mais 1.16 < 1.20
    assert paris["double_chance"]["dom"] == "C"
    assert paris["double_chance"]["selection"] == "1N"
    assert paris["double_chance"]["probabilite"] == pytest.approx(0.80)
    assert paris["melange"]["dom"] == "G"          # jamais un match deja retenu


def test_un_cache_de_cotes_vide_ne_casse_pas_la_page(tmp_path) -> None:
    from data import cotes
    vide = tmp_path / "CIT.json"
    vide.write_text("", encoding="utf-8")
    assert cotes._lire_cache_cotes(vide) == []
    cotes._ecrire_cache_cotes(vide, [{"id": 1}])
    assert cotes._lire_cache_cotes(vide) == [{"id": 1}]
    assert not (tmp_path / "CIT.json.tmp").exists()
