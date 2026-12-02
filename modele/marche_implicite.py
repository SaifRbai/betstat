"""Buts attendus implicites du marche, tires des cotes d'un match deja joue.

Les cotes 1N2 et plus/moins 2.5 d'un match resument tout ce que le marche
savait avant le coup d'envoi (compositions, forme, blessures). On les inverse
en deux intensites de Poisson (lambda_dom, lambda_ext) : le couple qui
reproduit au mieux P(1), P(2) et P(plus de 2.5) de-vigges.

Ces buts implicites servent de cible d'entrainement au modele (cible
"marche"), exactement comme les xG : une mesure moins bruitee que le score.
Aucune fuite du futur : seules les cotes des matchs DEJA joues entrent dans
l'entrainement ; le match a predire n'apporte jamais ses propres cotes.

Mesure walk-forward sur 4 saisons, log-loss 1N2, modele sur buts -> cible
marche (w = 0.8, xi = 0.004, r = 0.3) : F1 0.9872->0.9790, SP1 0.9764->0.9679,
I1 0.9694->0.9610, D1 0.9987->0.9838, N1 0.9988->0.9869, E0 1.0095->1.0102.
Le marche reste devant (F1 0.9661, SP1 0.9537, I1 0.9462, D1 0.9711).

Depuis : cible tiree des cotes de CLOTURE des matchs joues (Pinnacle, sinon
moyenne), w = 0.9, xi = 0.006, r = 0.1. Meme protocole, six championnats :
moyenne 0.9825 -> 0.9808 (D1 0.9830, E0 1.0120, F1 0.9794, I1 0.9560,
N1 0.9888, SP1 0.9657). Le marche de cloture reste devant (~0.968).

Methode : grille de couples (lambda, mu) de 0.15 a 4.00 par pas de 0.01,
probabilites calculees une fois, puis plus proche voisin (arbre k-d) dans
l'espace (P1, P2, Pplus2.5). La precision de 0.01 but est tres en dessous du
bruit de la cible.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Sequence

import numpy as np
from scipy.spatial import cKDTree
from scipy.stats import poisson

PAS = 0.01
MINIMUM = 0.15
MAXIMUM = 4.0
_TAILLE = 12


@lru_cache(maxsize=1)
def _probabilites() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Valeurs de lambda, indices des couples, et P1, P2, Pplus2.5 de chaque couple."""
    valeurs = np.round(np.arange(MINIMUM, MAXIMUM + PAS / 2, PAS), 2)
    buts = np.arange(_TAILLE)
    pmf = poisson.pmf(buts[None, :], valeurs[:, None])            # (g, 12)
    i_lam, i_mu = np.meshgrid(np.arange(len(valeurs)), np.arange(len(valeurs)),
                              indexing="ij")
    i_lam, i_mu = i_lam.ravel(), i_mu.ravel()
    ecart = buts[:, None] - buts[None, :]
    total = buts[:, None] + buts[None, :]
    # P1 = sum_ij pmf_lam[i] pmf_mu[j] [i>j], calcule sans materialiser (N,12,12).
    gagne = (ecart > 0).astype(float)
    perd = (ecart < 0).astype(float)
    plus = (total > 2.5).astype(float)
    a, b = pmf[i_lam], pmf[i_mu]
    p1 = np.einsum("ni,ij,nj->n", a, gagne, b)
    p2 = np.einsum("ni,ij,nj->n", a, perd, b)
    po = np.einsum("ni,ij,nj->n", a, plus, b)
    return valeurs, i_lam, i_mu, p1, p2, po


@lru_cache(maxsize=1)
def _grille() -> tuple[np.ndarray, np.ndarray, np.ndarray, cKDTree]:
    """Arbre de recherche dans l'espace (P1, P2, Pplus2.5)."""
    valeurs, i_lam, i_mu, p1, p2, po = _probabilites()
    return valeurs, i_lam, i_mu, cKDTree(np.c_[p1, p2, po])


@lru_cache(maxsize=1)
def _grille_1n2() -> tuple[np.ndarray, np.ndarray, np.ndarray, cKDTree]:
    """Arbre de recherche dans l'espace (P1, P2), quand le plus/moins manque."""
    valeurs, i_lam, i_mu, p1, p2, _ = _probabilites()
    return valeurs, i_lam, i_mu, cKDTree(np.c_[p1, p2])


def _normaliser(*cotes: np.ndarray) -> np.ndarray:
    inverses = np.column_stack([1.0 / c for c in cotes])
    return inverses / inverses.sum(axis=1, keepdims=True)


def buts_implicites(
    cote_1: Sequence[float], cote_n: Sequence[float], cote_2: Sequence[float],
    cote_plus25: Sequence[float], cote_moins25: Sequence[float],
) -> tuple[np.ndarray, np.ndarray]:
    """(lambda_dom, lambda_ext) implicites, NaN quand une cote 1N2 manque ou est invalide.

    Sans plus/moins 2.5 valide, on inverse le 1N2 seul (P1, P2) : c'est le cas
    de tous les championnats « hors Europe » de football-data (Japon, Bresil,
    Norvege...). Le total de buts y est moins bien cerne, mais l'ecart de
    niveau entre les deux equipes est celui du marche.

    De-vig multiplicatif : sur ces marches a 2 ou 3 issues, l'ecart avec Shin
    est de l'ordre du centieme de but, sans effet mesurable sur le modele.
    """
    colonnes = [np.asarray(c, dtype=float)
                for c in (cote_1, cote_n, cote_2, cote_plus25, cote_moins25)]
    with np.errstate(divide="ignore", invalid="ignore"):
        bonnes = [np.isfinite(c) & (c > 1.0) for c in colonnes]
        avec_1n2 = np.all(bonnes[:3], axis=0)
        valides = avec_1n2 & np.all(bonnes[3:], axis=0)
        seul_1n2 = avec_1n2 & ~valides
        trois = _normaliser(*colonnes[:3])
        deux = _normaliser(*colonnes[3:])
    lam = np.full(len(colonnes[0]), np.nan)
    mu = np.full(len(colonnes[0]), np.nan)
    if valides.any():
        valeurs, i_lam, i_mu, arbre = _grille()
        cibles = np.c_[trois[valides, 0], trois[valides, 2], deux[valides, 0]]
        _, plus_proche = arbre.query(cibles)
        lam[valides] = valeurs[i_lam[plus_proche]]
        mu[valides] = valeurs[i_mu[plus_proche]]
    if seul_1n2.any():
        valeurs, i_lam, i_mu, arbre = _grille_1n2()
        _, plus_proche = arbre.query(np.c_[trois[seul_1n2, 0], trois[seul_1n2, 2]])
        lam[seul_1n2] = valeurs[i_lam[plus_proche]]
        mu[seul_1n2] = valeurs[i_mu[plus_proche]]
    return lam, mu
