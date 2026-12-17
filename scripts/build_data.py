"""Convertit les référentiels xlsx de data/ en JSON pour le site statique.

Usage :

    pip install -r scripts/requirements.txt
    python scripts/build_data.py

Un seul rôle : lire chaque xlsx déclaré dans JEUX et écrire son JSON dans
docs/assets/data/<theme>/<fichier>.json. Seul openpyxl est nécessaire pour
lire le xlsx, et rien d'autre que la bibliothèque standard pour écrire le
JSON.

Remplacer un xlsx dans data/, relancer ce script, committer le xlsx et le
JSON regénéré : c'est tout ce qu'il faut pour mettre à jour un référentiel.

L'arrêté tarifaire (data/groupage/tarifs.xlsx) est relu tel que l'ATIH le
publie : le script y prend la feuille des GHS du secteur public, en vérifie
l'en-tête et chaque ligne, et s'arrête plutôt que de deviner — un intitulé
déplacé, un couple GHS-GHM en double, un montant illisible ou une racine
inconnue de data/groupage/racines.xlsx arrêtent la conversion.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from millesime import millesime

RACINE = Path(__file__).resolve().parent.parent
DOSSIER_DONNEES = RACINE / "data"
DOSSIER_SORTIE = RACINE / "docs" / "assets" / "data"


@dataclass(frozen=True)
class Jeu:
    theme: str  # sous-dossier commun à data/<theme>/ et docs/assets/data/<theme>/
    fichier: str  # nom du xlsx (ou csv) dans data/<theme>/
    feuille: str | None = None  # feuille du classeur à lire ; None : la feuille active
    sortie: str | None = None  # nom du JSON écrit ; None : celui du classeur


# La seule liste à tenir à jour : ajouter un référentiel, c'est ajouter une
# ligne ici (et la déclarer dans assets/js/registry.js côté site).
JEUX: tuple[Jeu, ...] = (
    Jeu("intox", "medicaments.xlsx"),
    Jeu("intox", "substances.xlsx"),
    Jeu("germes", "germes.xlsx"),
    Jeu("codes_op", "codes_op.xlsx", feuille="classement par codes O"),
    Jeu("accidents", "tableau_accidents_terrestres.xlsx", feuille="tableau accidents terrestres"),
    Jeu("complications", "liste_code_complications.xlsx", feuille="Code complications actes", sortie="complications"),
    Jeu("complications", "liste_code_complications.xlsx", feuille="Codes T", sortie="codes_t"),
    Jeu("complications", "liste_code_complications.xlsx", feuille="Code Y de circonstances", sortie="codes_y"),
    Jeu("actes", "actes.xlsx"),
    Jeu("contextes", "contextes.xlsx"),
    Jeu("acronymes", "acronymes.xlsx"),
    Jeu("groupage", "diagnostics.xlsx"),
    Jeu("groupage", "actes.xlsx"),
    Jeu("groupage", "cma.csv"),
    Jeu("groupage", "racines.xlsx"),
    Jeu("groupage", "tarifs.xlsx", feuille="Tarifs public"),
)

# Liste des CMA livrée par l'ATIH en csv (point-virgule, Windows-1252),
# codes CIM-10 sans point (« C169+0 ») et en-tête abrégé (« diag ; niv ;
# libellé ») : relue sous les noms et la graphie des autres jeux, pour que le
# site la croise code pour code avec les listes de la fonction groupage.
# L'en-tête lu doit être celui du fichier, dont le « é » de « libellé »
# arrive en caractère de substitution (0x1A).
COLONNES_CSV = {"cma.csv": {"diag": "Code", "niv": "Niveau", "libell\x1a": "Libellé"}}


def code_cim(code: str) -> str:
    """« C169+0 » → « C16.9+0 », « B24+0 » → « B24.+0 », « A09 » → « A09 »."""
    code = code.strip()
    return code if len(code) <= 3 else f"{code[:3]}.{code[3:]}"


def lire_csv(chemin: Path) -> list[dict]:
    colonnes = COLONNES_CSV[chemin.name]
    texte = chemin.read_bytes().decode("cp1252")
    lignes = list(csv.reader(texte.splitlines(), delimiter=";"))
    entete = [v.strip() for v in lignes[0]] if lignes else []
    if entete != list(colonnes):
        raise ErreurDonnees(f"{chemin.name} : en-tête inattendu {entete}, attendu {list(colonnes)}")
    noms = list(colonnes.values())
    resultat = []
    for n, ligne in enumerate(lignes[1:], start=2):
        if not any(v.strip() for v in ligne):
            continue
        if len(ligne) < 3:
            raise ErreurDonnees(f"{chemin.name}, ligne {n} : moins de 3 champs")
        code, niveau, libelle = (v.strip() for v in ligne[:3])
        try:
            niveau = int(niveau)
        except ValueError:
            raise ErreurDonnees(f"{chemin.name}, ligne {n} : niveau illisible ({niveau!r})") from None
        resultat.append({noms[0]: code_cim(code), noms[1]: niveau, noms[2]: libelle})
    return resultat

# Colonnes techniques dont un null xlsx doit se lire comme une chaîne vide et
# non comme une absence de valeur : xlsxwriter ne distingue pas une cellule
# vide d'une cellule nulle, donc le comblement se fait à la lecture.
COLONNES_TEXTE_VIDE_SI_NULLE = {"_caracteristiques"}

# Arrêté tarifaire MCO, tel que le publie l'ATIH : une soixantaine de
# feuilles (GHS, suppléments, forfaits, secteurs public et privé). Trois
# lignes de titre y précèdent l'en-tête, dont les intitulés courent sur
# plusieurs lignes (« TARIF\n(en euros) ») : ils sont relus sous des noms
# courts.
#
# Complications des actes : le classeur est celui du service, publié tel
# qu'il est travaillé. L'intitulé de la colonne A y porte une note (que le
# site affiche à part), la colonne H n'a pas d'intitulé et la feuille
# « Codes T » n'a pas de ligne d'en-tête : le script les nomme.
#
# Accidents de transport terrestre : tableau croisé du DIM, victime en
# ligne, contrepartie en colonne. La ligne 2 porte le titre commun des
# colonnes (« En collision avec ou impliquée dans : »), que le site écrit
# lui-même ; l'en-tête est en ligne 3, et son dernier intitulé court sur
# deux lignes. Saisi à la main : chaque texte y est débarrassé de ses
# espaces superflus (FEUILLES_ESPACES).
#
# COLONNES_XLSX : intitulés lus → noms publiés, par (classeur, feuille). Un
# intitulé ajouté, ôté ou déplacé arrête la conversion, plutôt que de publier
# une colonne sous le nom d'une autre.
LIGNE_ENTETE = {"tarifs.xlsx": 4, "tableau_accidents_terrestres.xlsx": 3}
COLONNES_XLSX = {
    ("tarifs.xlsx", "Tarifs public"): {
        "GHS": "GHS",
        "GHM": "GHM",
        "LIBELLE": "Libellé",
        "Bornes basses": "Borne basse",
        "Bornes hautes": "Borne haute",
        "TARIF (en euros)": "Tarif",
        "FORFAIT EXB": "Forfait EXB",
        "TARIF EXB (en euros)": "Tarif EXB",
        "TARIF EXH (en euros)": "Tarif EXH",
    },
    ("liste_code_complications.xlsx", "Code complications actes"): {
        "Libellé complication d'actes médicaux ou chirurgicaux ATTENTION les libellés des codes CIM habituels ne sont pas ici les libellé exacts": "Libellé complication",
        "Code CIM10": "Code CIM10",
        "CMA": "CMA",
        "Type de codes": "Type de codes",
        "Codes à associer systématiquement": "Codes à associer systématiquement",
        "Proposition de code plus précis le cas échéant à associer ou substituer": "Proposition de code plus précis le cas échéant à associer ou substituer",
        "Référence": "Référence",
        "": "Remarques",
    },
    ("tableau_accidents_terrestres.xlsx", "tableau accidents terrestres"): {
        "Victime et moyen de transport terrestre": "Victime et moyen de transport terrestre",
        "Piéton": "Piéton",
        "Animal monté": "Animal monté",
        "Cycle à pédales": "Cycle à pédales",
        "Véhicule à moteur à deux ou trois roues": "Véhicule à moteur à deux ou trois roues",
        "Automobile, pick-up ou camionnette": "Automobile, pick-up ou camionnette",
        "Véhicule lourd ou bus (car)": "Véhicule lourd ou bus (car)",
        "Train ou véhicule ferroviaire": "Train ou véhicule ferroviaire",
        "Autre véhicule sans moteur, y compris un véhicule à traction animale": "Autre véhicule sans moteur, y compris un véhicule à traction animale",
        "Objet fixe ou stationnaire": "Objet fixe ou stationnaire",
        "Accident de transport sans collision": "Accident de transport sans collision",
        "Autre véhicule à moteur": "Autre véhicule à moteur",
        "Accident de transport hors circulation": "Accident de transport hors circulation",
        "Accident de transport sans précision, AVP sans précision": "Accident de transport sans précision (AVP sans précision)",
    },
}
# Feuilles sans ligne d'en-tête : noms de leurs colonnes, données dès la
# première ligne.
SANS_ENTETE = {("liste_code_complications.xlsx", "Codes T"): ("Code T", "Libellé", "Précision")}
# Colonne de codes saisie à la main, dont les espaces superflus sont retirés.
COLONNES_CODES = {("liste_code_complications.xlsx", "Code complications actes"): "Code CIM10"}
# Feuilles saisies à la main dont chaque texte est débarrassé de ses espaces
# superflus, ligne par ligne (nettoyer_texte).
FEUILLES_ESPACES = {("tableau_accidents_terrestres.xlsx", "tableau accidents terrestres")}


class ErreurDonnees(Exception):
    pass


def _valeur(v: object) -> object:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def renommer(cle: tuple[str, str | None], entetes: list[str]) -> list[str]:
    """Intitulés lus → noms de COLONNES_XLSX[cle], dans le même ordre."""
    attendus = COLONNES_XLSX[cle]
    lus = [" ".join(e.split()) for e in entetes]
    # La ligne d'en-tête s'arrête à sa dernière cellule remplie : une colonne
    # sans intitulé au bout (« ») n'y est pas, des cellules vides en trop si.
    lus += [""] * (len(attendus) - len(lus))
    while len(lus) > len(attendus) and not lus[-1]:
        lus.pop()
    if lus != list(attendus):
        raise ErreurDonnees(f"{cle[0]}, feuille {cle[1]} : en-tête inattendu {lus}, attendu {list(attendus)}")
    return [attendus[e] for e in lus]


def nettoyer_code(code: str) -> str:
    """« A41.2      » → « A41.2 », « K28 .- » → « K28.- »."""
    return re.sub(r"\s+\.", ".", code.strip())


def nettoyer_texte(texte: str) -> str:
    """Espaces en bout de ligne ou doublés et lignes vides retirés, retours
    à la ligne gardés : « V83.3  (Occupant tout type) » → « V83.3 (Occupant
    tout type) », « Occupant *de :\\n » → « Occupant *de : »."""
    return "\n".join(" ".join(ligne.split()) for ligne in texte.splitlines() if ligne.strip())


# Surlignage porteur de sens, relu en colonne booléenne placée juste après
# la colonne lue : (colonne lue, couleur ARGB, colonne ajoutée).
# Correspondance codes O → P du DIM : une
# cellule « Affection / Mots-clés » en vert marque un code O qui se traduit
# d'emblée en code P ; sans surlignage, une traduction qui demande
# l'interprétation du codeur/TIM. Toute autre couleur arrête la conversion.
SURLIGNAGES = {"codes_op.xlsx": ("Affection / Mots-clés", "FF92D050", "D'emblée")}


def surlignee(cellule, couleur: str, ou: str) -> bool:
    """La cellule est-elle surlignée de `couleur` ? Sans remplissage : non ;
    un autre remplissage arrête la conversion."""
    remplissage = cellule.fill if cellule is not None else None  # EmptyCell : fill None
    if remplissage is None or remplissage.fill_type is None:
        return False
    fond = remplissage.fgColor
    if remplissage.fill_type == "solid" and fond.type == "rgb" and fond.rgb == couleur:
        return True
    raise ErreurDonnees(f"{ou} : surlignage inattendu ({remplissage.fill_type}, {fond.type} {fond.value})")


def lire(chemin: Path, nom_feuille: str | None = None) -> list[dict]:
    """Une ligne par ligne non vide de la feuille (la feuille active par
    défaut), clefs = en-têtes."""
    classeur = load_workbook(chemin, read_only=True, data_only=True)
    try:
        if nom_feuille is None:
            feuille = classeur.active
        elif nom_feuille in classeur.sheetnames:
            feuille = classeur[nom_feuille]
        else:
            raise ErreurDonnees(f"{chemin.name} : pas de feuille « {nom_feuille} » ({', '.join(classeur.sheetnames)})")
        # En lecture seule, openpyxl s'arrête à l'étendue que le classeur
        # déclare (balise <dimension>) : fausse, elle tronquerait la
        # feuille sans rien dire. On lit jusqu'à la dernière cellule.
        feuille.reset_dimensions()
        cle = (chemin.name, nom_feuille)
        if cle in SANS_ENTETE:
            ligne_entete = 0
            lignes = feuille.iter_rows()
            entetes = list(SANS_ENTETE[cle])
        else:
            ligne_entete = LIGNE_ENTETE.get(chemin.name, 1)
            lignes = feuille.iter_rows(min_row=ligne_entete)
            entetes = [str(c.value).strip() if c.value is not None else "" for c in next(lignes)]
            if cle in COLONNES_XLSX:
                entetes = renommer(cle, entetes)
        colonne_code = COLONNES_CODES.get(cle)
        espaces = cle in FEUILLES_ESPACES
        surlignage = SURLIGNAGES.get(chemin.name)
        if surlignage and surlignage[0] not in entetes:
            raise ErreurDonnees(f"{chemin.name} : pas de colonne « {surlignage[0]} » ({', '.join(entetes)})")
        resultat = []
        for n, cellules in enumerate(lignes, start=ligne_entete + 1):
            ligne = tuple(c.value for c in cellules)
            if all(v is None for v in ligne):
                continue
            # Sans étendue déclarée, une ligne s'arrête à sa dernière
            # cellule remplie : on la complète, et une valeur au-delà de
            # l'en-tête arrête la conversion au lieu d'être ignorée.
            if any(v is not None for v in ligne[len(entetes):]):
                raise ErreurDonnees(f"{chemin.name}, ligne {n} : valeur hors des colonnes de l'en-tête")
            ligne = (*ligne, *[None] * (len(entetes) - len(ligne)))
            enregistrement = {}
            for i, (entete, v) in enumerate(zip(entetes, ligne)):
                if entete in COLONNES_TEXTE_VIDE_SI_NULLE and v is None:
                    v = ""
                if entete == colonne_code and isinstance(v, str):
                    v = nettoyer_code(v)
                if espaces and isinstance(v, str):
                    v = nettoyer_texte(v)
                enregistrement[entete] = _valeur(v)
                # La colonne booléenne suit celle qu'elle relit.
                if surlignage and entete == surlignage[0]:
                    _, couleur, nom = surlignage
                    cellule = cellules[i] if i < len(cellules) else None
                    enregistrement[nom] = surlignee(cellule, couleur, f"{chemin.name}, ligne {n}")
            resultat.append(enregistrement)
        return resultat
    finally:
        classeur.close()


RE_GHM = re.compile(r"\d{2}[CKMZ]\d{2}[0-9A-Z]")  # en fullmatch : pas de « \n » final
MONTANTS = ("Tarif", "Forfait EXB", "Tarif EXB", "Tarif EXH")

# Racines de la classification qui n'ont aucun GHS dans « Tarifs public ».
# Toute autre racine sans tarif arrête la conversion : un arrêté plus ancien
# que racines.xlsx laisserait sinon ses nouvelles racines sans tarif, en
# silence. Vérifier l'arrêté avant d'ajouter une racine ici.
RACINES_SANS_TARIF = {
    "14Z08",  # Interruptions volontaires de grossesse : séjours de moins de 3 jours
    "15Z10",  # Mort-nés
    "23Z03",  # Interventions de confort et autres interventions non prises en charge par l'AMO
}


def verifier_tarifs(lignes: list[dict]) -> None:
    """Chaque ligne se lit sans rien deviner : un couple GHS-GHM unique, des
    bornes et montants lisibles et cohérents entre eux, un seul tarif par
    GHS (le même, quel que soit le GHM qu'il couvre), un seul libellé par
    GHM."""
    if not lignes:
        raise ErreurDonnees("tarifs.xlsx : aucune ligne de tarif")
    couples: set[tuple[int, str]] = set()
    par_ghs: dict[int, tuple[str, tuple]] = {}  # GHS → (premier GHM lu, bornes et montants)
    libelles: dict[str, str] = {}
    for ligne in lignes:
        ghs, ghm, libelle = ligne["GHS"], ligne["GHM"], ligne["Libellé"]
        bb, bh = ligne["Borne basse"], ligne["Borne haute"]
        ou = f"tarifs.xlsx, GHS {ghs!r}, GHM {ghm!r}"
        if isinstance(ghs, bool) or not isinstance(ghs, int) or ghs <= 0:
            raise ErreurDonnees(f"{ou} : numéro de GHS illisible")
        if not isinstance(ghm, str) or not RE_GHM.fullmatch(ghm):
            raise ErreurDonnees(f"{ou} : code GHM illisible")
        if not isinstance(libelle, str) or not libelle.strip():
            raise ErreurDonnees(f"{ou} : libellé vide")
        for borne in (bb, bh):
            if isinstance(borne, bool) or not isinstance(borne, int) or borne < 0:
                raise ErreurDonnees(f"{ou} : borne illisible ({borne!r})")
        for colonne in MONTANTS:
            v = ligne[colonne]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or round(v, 2) != v:
                raise ErreurDonnees(f"{ou} : {colonne} illisible ({v!r})")
        if ligne["Tarif"] == 0:
            raise ErreurDonnees(f"{ou} : tarif nul")
        # Une borne à 0 veut dire « pas d'extrême de ce côté » : un montant
        # d'extrême sans sa borne ne s'appliquerait à aucun séjour.
        if bh and bh <= bb:
            raise ErreurDonnees(f"{ou} : borne haute {bh} inférieure ou égale à la borne basse {bb}")
        if ligne["Tarif EXH"] and not bh:
            raise ErreurDonnees(f"{ou} : tarif EXH sans borne haute")
        if (ligne["Tarif EXB"] or ligne["Forfait EXB"]) and not bb:
            raise ErreurDonnees(f"{ou} : extrême bas sans borne basse")
        if ligne["Tarif EXB"] and ligne["Forfait EXB"]:
            raise ErreurDonnees(f"{ou} : forfait EXB et tarif EXB à la fois")
        if (ghs, ghm) in couples:
            raise ErreurDonnees(f"{ou} : couple en double")
        couples.add((ghs, ghm))
        valeurs = (bb, bh, *(ligne[c] for c in MONTANTS))
        autre, attendues = par_ghs.setdefault(ghs, (ghm, valeurs))
        if attendues != valeurs:
            raise ErreurDonnees(f"{ou} : bornes et montants {valeurs} différents de ceux du GHM {autre} {attendues}")
        attendu = libelles.setdefault(ghm, libelle)
        if attendu != libelle:
            raise ErreurDonnees(f"{ou} : libellé {libelle!r} différent de {attendu!r}")


def verifier_couverture_racines(lignes: list[dict], racines: set[str]) -> None:
    """L'arrêté couvre la classification publiée (`racines`, celles de
    racines.xlsx) : aucune racine inconnue, aucune racine sans tarif hors de
    RACINES_SANS_TARIF."""
    # Un arrêté d'un autre millésime que la classification publiée : ses
    # racines nouvelles n'auraient ni libellé ni place dans l'arbre.
    tarifees = {ligne["GHM"][:5] for ligne in lignes}
    inconnues = sorted(tarifees - racines)
    if inconnues:
        raise ErreurDonnees(f"tarifs.xlsx : {len(inconnues)} racine(s) absente(s) de racines.xlsx {inconnues[:10]}")
    sans_tarif = sorted(racines - tarifees - RACINES_SANS_TARIF)
    if sans_tarif:
        raise ErreurDonnees(f"tarifs.xlsx : {len(sans_tarif)} racine(s) de racines.xlsx sans aucun GHS {sans_tarif[:10]}")


RE_SOUS_PARAGRAPHE = re.compile(r"\d{2}\.\d{2}\.\d{2}\.\d{2}")


def verifier_actes(lignes: list[dict]) -> None:
    """Chaque sous-paragraphe a la forme « 10.01.01.00 » de la CCAM. Un
    export qui décale un point (« 1.001.01.00 ») ou laisse des niveaux vides
    (« 09.04... ») arrête la conversion."""
    fautifs = [
        f"{ligne['Code acte']} {ligne['Sous-Paragraphe']!r}"
        for ligne in lignes
        if not (isinstance(ligne["Sous-Paragraphe"], str) and RE_SOUS_PARAGRAPHE.fullmatch(ligne["Sous-Paragraphe"]))
    ]
    if fautifs:
        raise ErreurDonnees(f"actes.xlsx : {len(fautifs)} sous-paragraphe(s) hors de la forme 00.00.00.00 {fautifs[:10]}")


# Une ligne de case : une catégorie V (« V43 », « V49.9 ») ou un code W hors
# des accidents de transport (« W51 », « (W22) »), suivi au besoin d'une
# précision entre parenthèses (« V39.3 (Occupant tout type) »).
RE_CODE_ACCIDENT = re.compile(r"(V\d{2}(\.\d)?|W\d{2}|\(W\d{2}\))( \([^()]+\))?")
# Appels de note : une ligne sans case dont le libellé commence par l'un
# d'eux est une note, en bas du tableau ; une ligne du tableau y renvoie en
# le portant dans son libellé (« Piéton† »). Même liste dans
# themes/accidents.js.
APPELS_NOTE = "†*"


def case_lisible(v: object) -> bool:
    """Case vide, « - » ou un code par ligne (RE_CODE_ACCIDENT)."""
    if v is None or v == "-":
        return True
    return isinstance(v, str) and all(RE_CODE_ACCIDENT.fullmatch(ligne) for ligne in v.split("\n"))


def verifier_accidents(lignes: list[dict]) -> None:
    """Le tableau, puis ses notes.

    Une note est une ligne sans case dont le libellé commence par un appel
    de note (APPELS_NOTE) ; les notes ferment le tableau, une par appel, et
    chaque appel porté par une ligne du tableau a la sienne.

    Dans le tableau, chaque case est vide, « - » ou porte un code par ligne
    (case_lisible). Une ligne sans aucune case est un intertitre, terminé
    par « : » (« Occupant de : ») : les lignes qui le suivent, jusqu'à la
    fin du tableau ou à l'intertitre suivant, commencent par « – », et
    seules elles. Le site range ces lignes sous l'intertitre."""
    nom = "tableau_accidents_terrestres.xlsx"
    for ligne in lignes:
        victime = next(iter(ligne.values()))
        if not isinstance(victime, str) or not victime.strip():
            raise ErreurDonnees(f"{nom} : ligne sans victime {list(ligne.values())}")

    def est_note(ligne: dict) -> bool:
        victime, *cases = ligne.values()
        return victime[0] in APPELS_NOTE and all(v is None for v in cases)

    fin = len(lignes)
    while fin and est_note(lignes[fin - 1]):
        fin -= 1
    tableau, notes = lignes[:fin], [next(iter(l.values())) for l in lignes[fin:]]
    if not tableau:
        raise ErreurDonnees(f"{nom} : aucune ligne")

    dans_groupe = False  # après un intertitre
    intertitre_vide = False  # intertitre sans ligne encore
    for ligne in tableau:
        victime, *cases = ligne.values()
        if all(v is None for v in cases):
            if victime[0] in APPELS_NOTE:
                raise ErreurDonnees(f"{nom}, ligne « {victime} » : note au milieu du tableau")
            if victime.startswith("–") or not victime.rstrip().endswith(":"):
                raise ErreurDonnees(f"{nom}, ligne « {victime} » : aucune case, mais pas un intertitre terminé par « : »")
            if intertitre_vide:
                raise ErreurDonnees(f"{nom}, ligne « {victime} » : intertitre à la suite d'un intertitre")
            dans_groupe = intertitre_vide = True
            continue
        if victime.startswith("–") != dans_groupe:
            raise ErreurDonnees(
                f"{nom}, ligne « {victime} » : seules les lignes qui suivent un intertitre commencent par « – », et toutes"
            )
        intertitre_vide = False
        fautives = [v for v in cases if not case_lisible(v)]
        if fautives:
            raise ErreurDonnees(f"{nom}, ligne « {victime} » : case(s) illisible(s) {fautives}")
    if intertitre_vide:
        raise ErreurDonnees(f"{nom} : intertitre en dernière ligne du tableau")

    appels = {c for ligne in tableau for c in next(iter(ligne.values())) if c in APPELS_NOTE}
    notees = [note[0] for note in notes]
    if len(set(notees)) != len(notees) or set(notees) != appels:
        raise ErreurDonnees(f"{nom} : appels de note {sorted(appels)} dans le tableau, notes {notees} en dessous")


# Contrôles propres à un jeu, après lecture et avant écriture du JSON, par
# (thème, fichier) : data/actes/ et data/groupage/ ont chacun un actes.xlsx.
VERIFICATIONS = {
    ("groupage", "tarifs.xlsx"): verifier_tarifs,
    ("actes", "actes.xlsx"): verifier_actes,
    ("accidents", "tableau_accidents_terrestres.xlsx"): verifier_accidents,
}

# Campagne de l'arrêté tarifaire, que le classeur de l'ATIH ne nomme nulle
# part (ni titre, ni propriétés, ni feuille) : elle est déclarée ici, avec
# l'empreinte SHA-256 du classeur auquel elle se rapporte. Remplacer
# tarifs.xlsx sans mettre cette ligne à jour arrête la conversion, plutôt
# que de publier les tarifs d'une campagne sous l'année d'une autre.
CAMPAGNES = {
    "tarifs.xlsx": (2026, "f47995e2fb8ae9a846ca6119a10317f4c1fe2ff4152742a34185ef28521dda09"),
}


def campagne(source: Path) -> int:
    annee, empreinte = CAMPAGNES[source.name]
    lue = hashlib.sha256(source.read_bytes()).hexdigest()
    if lue != empreinte:
        raise ErreurDonnees(
            f"{source.name} a changé : déclarer sa campagne dans CAMPAGNES, avec son empreinte {lue}"
        )
    return annee


def convertir(jeu: Jeu) -> None:
    source = DOSSIER_DONNEES / jeu.theme / jeu.fichier
    lignes = lire_csv(source) if source.suffix == ".csv" else lire(source, jeu.feuille)
    if (jeu.theme, jeu.fichier) in VERIFICATIONS:
        VERIFICATIONS[jeu.theme, jeu.fichier](lignes)
    if jeu.fichier == "tarifs.xlsx":  # contrôle croisé avec un autre jeu
        racines = {l["ListeRacineGHM"] for l in lire(DOSSIER_DONNEES / "groupage" / "racines.xlsx")}
        verifier_couverture_racines(lignes, racines)

    dossier_sortie = DOSSIER_SORTIE / jeu.theme
    dossier_sortie.mkdir(parents=True, exist_ok=True)
    cible = dossier_sortie / f"{jeu.sortie or source.stem}.json"

    # Format colonnaire (en-têtes une fois + lignes en tableaux) plutôt
    # qu'un objet par ligne : ces jeux répètent jusqu'à 19 clefs identiques
    # sur des milliers de lignes, ce qui gonflait le JSON transféré au
    # navigateur de plus de moitié pour rien. `donnees.js` reconstitue les
    # objets à la volée au chargement, donc rien d'autre ne change côté site.
    colonnes = list(lignes[0].keys()) if lignes else []
    valeurs = [[ligne[c] for c in colonnes] for ligne in lignes]
    payload = {"millesime": millesime(source)}
    if source.name in CAMPAGNES:
        payload["campagne"] = campagne(source)
    payload |= {"colonnes": colonnes, "valeurs": valeurs}
    cible.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"{cible.relative_to(RACINE)} : {len(lignes)} lignes")


def main() -> None:
    try:
        for jeu in JEUX:
            convertir(jeu)
    except ErreurDonnees as e:
        sys.exit(f"Conversion impossible : {e}")


if __name__ == "__main__":
    main()
