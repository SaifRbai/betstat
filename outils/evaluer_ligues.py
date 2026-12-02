"""Mesure honnete de la qualite des pronos, ligue par ligue.

Pour chaque ligue : predictions walk-forward (jamais le futur), puis
comparaison modele seul / marche seul / melange. Le poids du melange `a` est
choisi sur la premiere moitie chronologique des predictions et evalue sur la
seconde : aucune fuite.

Taux de reussite rendus (sur la moitie de test) :
  - 1N2 : l'issue la plus probable s'est-elle produite ?
  - DC  : la double chance la plus probable (somme de deux issues) est-elle passee ?

Usage : python outils/evaluer_ligues.py [--ligues E0 F1 ...] [--saisons 4] [--sortie f.csv]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data import resultats as resultats_module  # noqa: E402
from modele import calibration  # noqa: E402
from modele import dixon_coles as dc  # noqa: E402

LIGUES_DEFAUT = ("E0", "E1", "E2", "SC0", "SP1", "SP2", "I1", "I2", "D1", "D2",
                 "F1", "F2", "N1", "B1", "P1", "T1", "G1")
ORDRE = np.array(["1", "N", "2"])
DC_PAIRES = {"1N": (0, 1), "12": (0, 2), "N2": (1, 2)}


def _marche(predictions: pd.DataFrame) -> np.ndarray:
    sortie = np.full((len(predictions), 3), np.nan)
    for i, ligne in enumerate(predictions.itertuples()):
        cotes = (ligne.cote_1, ligne.cote_N, ligne.cote_2)
        if all(pd.notna(c) and c > 1.0 for c in cotes):
            sortie[i] = calibration.deviguer(cotes)
    return sortie


def _reussite(probas: np.ndarray, issues: np.ndarray) -> tuple[float, float]:
    """Taux de reussite du choix 1N2 et du choix double chance le plus probables."""
    choix = ORDRE[probas.argmax(axis=1)]
    r1n2 = float(np.mean(choix == issues))
    idx = np.array([{"1": 0, "N": 1, "2": 2}[s] for s in issues])
    succes = []
    for p, k in zip(probas, idx):
        nom = max(DC_PAIRES, key=lambda c: p[DC_PAIRES[c][0]] + p[DC_PAIRES[c][1]])
        succes.append(k in DC_PAIRES[nom])
    return r1n2, float(np.mean(succes))


def evaluer(ligue: str, saisons: int, frequence: int) -> dict | None:
    matchs = resultats_module.charger(ligue, saisons)
    if matchs is None or len(matchs) < 300:
        return None
    parametres = calibration.charger_hyperparametres(ligue) or {}
    cible = dc.cible_effective(matchs, dc.CIBLE_DEFAUT)
    if parametres.get("cible") not in (None, cible):
        parametres = {}
    preds = calibration.predictions_walk_forward(
        matchs, cible=cible, xi=parametres.get("xi"), poids_xg=parametres.get("w"),
        regularisation=parametres.get("regularisation"),
        frequence_reentrainement=frequence)
    if preds.empty:
        return None
    p_mar = _marche(preds)
    ok = ~np.isnan(p_mar).any(axis=1)
    preds, p_mar = preds[ok].reset_index(drop=True), p_mar[ok]
    if len(preds) < 200:
        return None
    p_mod = preds[["p_modele_1", "p_modele_N", "p_modele_2"]].to_numpy()
    issues = preds["issue"].astype(str).to_numpy()

    moitie = len(preds) // 2
    app, test = slice(0, moitie), slice(moitie, None)
    grille = np.round(np.arange(0.0, 1.01, 0.05), 2)
    pertes = [calibration.log_loss(calibration.melange_geometrique(p_mod[app], p_mar[app], a),
                                   issues[app]) for a in grille]
    a = float(grille[int(np.argmin(pertes))])
    p_mel = calibration.melange_geometrique(p_mod[test], p_mar[test], a)

    ligne = {"ligue": ligue, "n_test": len(issues[test]), "a_hors_echantillon": a}
    for nom, p in (("modele", p_mod[test]), ("marche", p_mar[test]), ("melange", p_mel)):
        r1, rdc = _reussite(p, issues[test])
        ligne[f"ll_{nom}"] = calibration.log_loss(p, issues[test])
        ligne[f"brier_{nom}"] = calibration.brier(p, issues[test])
        ligne[f"reussite_1n2_{nom}"] = r1
        ligne[f"reussite_dc_{nom}"] = rdc
    return ligne


def main() -> None:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument("--ligues", nargs="*", default=list(LIGUES_DEFAUT))
    parseur.add_argument("--saisons", type=int, default=4)
    parseur.add_argument("--frequence", type=int, default=5)
    parseur.add_argument("--sortie", type=Path)
    args = parseur.parse_args()

    lignes = []
    for ligue in args.ligues:
        try:
            ligne = evaluer(ligue, args.saisons, args.frequence)
        except Exception as erreur:  # une ligue en panne ne doit pas tout arreter
            print(f"{ligue}: ignoree ({erreur})", file=sys.stderr)
            continue
        if ligne:
            lignes.append(ligne)
            print(f"{ligue}: ll modele {ligne['ll_modele']:.4f} marche "
                  f"{ligne['ll_marche']:.4f} melange {ligne['ll_melange']:.4f} "
                  f"(a={ligne['a_hors_echantillon']}) | 1N2 {ligne['reussite_1n2_melange']:.1%}"
                  f" DC {ligne['reussite_dc_melange']:.1%}", flush=True)
    tableau = pd.DataFrame(lignes)
    if tableau.empty:
        print("Aucune ligue evaluable.")
        return
    print("\nMoyennes :")
    print(tableau.drop(columns=["ligue"]).mean(numeric_only=True).round(4).to_string())
    if args.sortie:
        tableau.to_csv(args.sortie, index=False)
        print(f"\nTableau ecrit dans {args.sortie}")


if __name__ == "__main__":
    main()
