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
