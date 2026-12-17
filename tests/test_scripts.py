"""Tests des fonctions pures des scripts de conversion.

    pip install -r scripts/requirements.txt
    python -m unittest discover tests
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_arbre  # noqa: E402
import build_cma  # noqa: E402
import build_data  # noqa: E402
import build_smr  # noqa: E402


class CodeCim(unittest.TestCase):
    def test_point_apres_la_categorie(self):
        self.assertEqual(build_data.code_cim("C169+0"), "C16.9+0")
        self.assertEqual(build_data.code_cim("B24+0"), "B24.+0")
        self.assertEqual(build_data.code_cim(" A09 "), "A09")
        self.assertEqual(build_smr.code_cim("C169+0"), "C16.9+0")


class Sorties(unittest.TestCase):
    def test_un_json_par_jeu(self):
        cibles = [(j.theme, j.sortie or Path(j.fichier).stem) for j in build_data.JEUX]
        self.assertEqual(len(cibles), len(set(cibles)))


class EnteteTarifs(unittest.TestCase):
    CLE = ("tarifs.xlsx", "Tarifs public")
    ATTENDU = list(build_data.COLONNES_XLSX[CLE])

    def test_intitules_sur_plusieurs_lignes_et_cellules_vides_au_bout(self):
        lus = [e.replace("TARIF (en euros)", "TARIF\n(en euros)") for e in self.ATTENDU] + ["", ""]
        self.assertEqual(build_data.renommer(self.CLE, lus)[5], "Tarif")

    def test_colonne_deplacee(self):
        with self.assertRaises(build_data.ErreurDonnees):
            build_data.renommer(self.CLE, self.ATTENDU[1:] + self.ATTENDU[:1])


class EnteteComplications(unittest.TestCase):
    CLE = ("liste_code_complications.xlsx", "Code complications actes")
    LUS = list(build_data.COLONNES_XLSX[CLE])[:-1]  # la colonne H, sans intitulé, n'est pas lue

    def test_colonne_sans_intitule_au_bout(self):
        noms = build_data.renommer(self.CLE, self.LUS)
        self.assertEqual((noms[0], noms[-1]), ("Libellé complication", "Remarques"))

    def test_colonne_ajoutee(self):
        with self.assertRaises(build_data.ErreurDonnees):
            build_data.renommer(self.CLE, self.LUS + ["Spécialité"])


class NettoyerCode(unittest.TestCase):
    def test_espaces_superflus(self):
        self.assertEqual(build_data.nettoyer_code("A41.2            "), "A41.2")
        self.assertEqual(build_data.nettoyer_code("K28 .-               "), "K28.-")
        self.assertEqual(build_data.nettoyer_code("G62.8 +G72.8"), "G62.8 +G72.8")


def ligne_tarif(**remplace):
    ligne = {
        "GHS": 22, "GHM": "01C031", "Libellé": "Craniotomies", "Borne basse": 0, "Borne haute": 30,
        "Tarif": 10000.5, "Forfait EXB": 0, "Tarif EXB": 0, "Tarif EXH": 300.0,
    }
    return ligne | remplace


class VerifierTarifs(unittest.TestCase):
    def verifier(self, *lignes):
        with self.assertRaises(build_data.ErreurDonnees) as e:
            build_data.verifier_tarifs(list(lignes))
        return str(e.exception)

    def test_couple_en_double(self):
        self.assertIn("couple en double", self.verifier(ligne_tarif(), ligne_tarif()))

    def test_borne_haute_sous_la_borne_basse(self):
        self.assertIn("borne haute", self.verifier(ligne_tarif(**{"Borne basse": 30, "Borne haute": 30})))

    def test_extreme_bas_sans_borne_basse(self):
        self.assertIn("extrême bas sans borne basse", self.verifier(ligne_tarif(**{"Tarif EXB": 50.0})))

    def test_montant_au_dela_du_centime(self):
        self.assertIn("Tarif illisible", self.verifier(ligne_tarif(Tarif=10.001)))

    def test_meme_ghs_deux_tarifs(self):
        self.assertIn("différents", self.verifier(ligne_tarif(), ligne_tarif(GHM="01C032", Tarif=1.0)))

    def test_ligne_valide(self):
        build_data.verifier_tarifs([ligne_tarif()])


class CouvertureRacines(unittest.TestCase):
    def test_racine_inconnue(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"absente\(s\) de racines.xlsx \['01C03'\]"):
            build_data.verifier_couverture_racines([ligne_tarif()], {"01C04"} | build_data.RACINES_SANS_TARIF)

    def test_racine_sans_tarif(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"sans aucun GHS \['01C04'\]"):
            build_data.verifier_couverture_racines([ligne_tarif()], {"01C03", "01C04"})

    def test_racines_sans_tarif_connues(self):
        build_data.verifier_couverture_racines([ligne_tarif()], {"01C03"} | build_data.RACINES_SANS_TARIF)


class VerifierActes(unittest.TestCase):
    def test_sous_paragraphe_valide(self):
        build_data.verifier_actes([{"Code acte": "KCQM001", "Sous-Paragraphe": "10.01.01.00"}])

    def test_point_decale(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"KCQM001 '1.001.01.00'"):
            build_data.verifier_actes([{"Code acte": "KCQM001", "Sous-Paragraphe": "1.001.01.00"}])

    def test_niveaux_vides(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"1 sous-paragraphe"):
            build_data.verifier_actes([{"Code acte": "JQCB001", "Sous-Paragraphe": "09.04..."}])

    def test_sous_paragraphe_absent(self):
        with self.assertRaises(build_data.ErreurDonnees):
            build_data.verifier_actes([{"Code acte": "KCQM001", "Sous-Paragraphe": None}])


def ligne_accident(victime, *cases):
    return {"Victime": victime} | {f"C{i}": v for i, v in enumerate(cases)}


class VerifierAccidents(unittest.TestCase):
    def test_codes_et_intertitres(self):
        build_data.verifier_accidents([
            ligne_accident("Piéton", "W51 (sans chute)\nW03 (avec chute)", "V01", "-"),
            ligne_accident("Occupant de :", None, None, None),
            ligne_accident("– automobile", "V40", "V49.9", "V49.3 (Occupant tout type)"),
            ligne_accident("Conducteur de :", None, None, None),
            ligne_accident("– autobus", "(W22)", None, "V78"),
        ])

    def test_notes(self):
        build_data.verifier_accidents([
            ligne_accident("Piéton†", "V01", "V02"),
            ligne_accident("Occupant *de :", None, None),
            ligne_accident("– automobile", "V40", "V41"),
            ligne_accident("†Subdivisions de V01-V06 :\n.0 Hors circulation", None, None),
            ligne_accident("*Subdivisions de V30-V38 :\n.0 Conducteur", None, None),
        ])

    def test_appel_sans_note(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"appels de note \['\*', '†'\]"):
            build_data.verifier_accidents([
                ligne_accident("Piéton†", "V01", "V02"),
                ligne_accident("Occupant *de :", None, None),
                ligne_accident("– automobile", "V40", "V41"),
                ligne_accident("†Subdivisions de V01-V06 :", None, None),
            ])

    def test_note_sans_appel(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"notes \['†'\]"):
            build_data.verifier_accidents([
                ligne_accident("Piéton", "V01", "V02"),
                ligne_accident("†Subdivisions de V01-V06 :", None, None),
            ])

    def test_note_au_milieu_du_tableau(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "« †Subdivisions de V01-V06 : »"):
            build_data.verifier_accidents([
                ligne_accident("Piéton†", "V01", "V02"),
                ligne_accident("†Subdivisions de V01-V06 :", None, None),
                ligne_accident("Cycliste", "V11", "V12"),
            ])

    def test_precision_sans_parentheses(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"'V39.3 Occupant tout type'"):
            build_data.verifier_accidents([ligne_accident("Cycliste", "V10", "V39.3 Occupant tout type")])

    def test_ligne_sans_code_ni_deux_points(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "« Quadricycle »"):
            build_data.verifier_accidents([
                ligne_accident("Occupant de :", None, None),
                ligne_accident("– véhicule à moteur à trois roues", "V30", "V31"),
                ligne_accident("Quadricycle", None, None),
                ligne_accident("– automobile", "V40", "V41"),
            ])

    def test_case_illisible(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"« Cycliste ».*'V1 3'"):
            build_data.verifier_accidents([ligne_accident("Cycliste", "V10", "V1 3", "V19")])

    def test_ligne_vide_entre_deux_codes(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, r"'W51\\n\\nW03'"):
            build_data.verifier_accidents([ligne_accident("Piéton", "W51\n\nW03", "V01")])

    def test_ligne_sans_victime(self):
        with self.assertRaises(build_data.ErreurDonnees):
            build_data.verifier_accidents([ligne_accident(None, "V20", "V21", "V29")])

    def test_aucune_ligne(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "aucune ligne"):
            build_data.verifier_accidents([])

    def test_ligne_sans_code_au_milieu_du_groupe(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "« – quadricycle »"):
            build_data.verifier_accidents([
                ligne_accident("Occupant de :", None, None),
                ligne_accident("– automobile", "V40", "V41"),
                ligne_accident("– quadricycle", None, None),
                ligne_accident("– camionnette ou pick-up", "V50", "V51"),
            ])

    def test_note_en_bas_du_tableau(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "« Source : CIM-10 »"):
            build_data.verifier_accidents([
                ligne_accident("Occupant de :", None, None),
                ligne_accident("– automobile", "V40", "V41"),
                ligne_accident("Source : CIM-10", None, None),
            ])

    def test_intertitre_en_derniere_ligne(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "dernière ligne"):
            build_data.verifier_accidents([
                ligne_accident("Occupant de :", None, None),
                ligne_accident("– automobile", "V40", "V41"),
                ligne_accident("Conducteur *de :", None, None),
                ligne_accident("*Note", None, None),
            ])

    def test_ligne_sans_tiret_apres_l_intertitre(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "« Cavalier »"):
            build_data.verifier_accidents([
                ligne_accident("Occupant de :", None, None),
                ligne_accident("– automobile", "V40", "V41"),
                ligne_accident("Cavalier", "V80.1", "V80.2"),
            ])

    def test_trait_d_union_au_lieu_du_tiret(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "« - automobile »"):
            build_data.verifier_accidents([
                ligne_accident("Occupant de :", None, None),
                ligne_accident("- automobile", "V40", "V41"),
            ])

    def test_deux_intertitres_de_suite(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "à la suite d'un intertitre"):
            build_data.verifier_accidents([
                ligne_accident("Occupant de :", None, None),
                ligne_accident("Conducteur de :", None, None),
                ligne_accident("– automobile", "V40", "V41"),
            ])

    def test_tiret_hors_groupe(self):
        with self.assertRaisesRegex(build_data.ErreurDonnees, "« – automobile »"):
            build_data.verifier_accidents([ligne_accident("– automobile", "V40", "V41")])


class RegleCombinee(unittest.TestCase):
    def test_tranches_continues(self):
        self.assertEqual(
            build_smr.lire_regle_combinee("age 18_70 -> B; age 71_plus --> A;", "t"),
            [[18, 70, "B"], [71, None, "A"]],
        )

    def test_tranches_discontinues(self):
        with self.assertRaises(build_smr.ErreurDonnees):
            build_smr.lire_regle_combinee("age 18_70 -> B; age 72_plus -> A", "t")

    def test_tranches_sans_fin(self):
        with self.assertRaises(build_smr.ErreurDonnees):
            build_smr.lire_regle_combinee("age 18_70 -> B", "t")


class CellulesSmr(unittest.TestCase):
    def test_drapeau(self):
        self.assertTrue(build_smr.drapeau("x", "t"))
        self.assertFalse(build_smr.drapeau(None, "t"))
        with self.assertRaises(build_smr.ErreurDonnees):
            build_smr.drapeau("peut-être", "t")

    def test_nombre(self):
        self.assertEqual(build_smr.nombre(3.0, "t", entier=True), 3)
        self.assertIsNone(build_smr.nombre("  ", "t", vide=True))
        with self.assertRaises(build_smr.ErreurDonnees):
            build_smr.nombre(3.5, "t", entier=True)
        with self.assertRaises(build_smr.ErreurDonnees):
            build_smr.nombre("12", "t")


class ListesAnnexe5(unittest.TestCase):
    def test_listes_recollees(self):
        lignes = ["Texte explicatif", "1 A00 B01-", "B02", "2 C00"]
        self.assertEqual(
            build_cma.listes_numerotees(lignes, build_cma.RE_ELEMENT_DP, "t"),
            {1: ["A00", "B01-B02"], 2: ["C00"]},
        )

    def test_numerotation_qui_saute(self):
        with self.assertRaises(build_cma.ErreurExtraction):
            build_cma.listes_numerotees(["1 A00", "3 C00"], build_cma.RE_ELEMENT_DP, "t")


class NiveauxCma(unittest.TestCase):
    def test_csv_absent(self):
        with mock.patch.object(build_cma, "CSV_CMA", Path(__file__).parent / "absent" / "cma.csv"):
            with self.assertRaisesRegex(build_cma.ErreurExtraction, "cma.csv introuvable"):
                build_cma.verifier([["A00.0", 2, None, None]], {}, {})


class ArbreSansBoucle(unittest.TestCase):
    def test_boucle(self):
        noeuds = {"a": {"suite": {"vers": "b"}}, "b": {"sinon": {"vers": "a"}}}
        with self.assertRaises(build_arbre.ErreurExtraction):
            build_arbre.verifier_sans_boucle(noeuds)

    def test_noeud_rejoint_par_deux_chemins(self):
        noeuds = {"a": {"branches": [{"vers": "c"}], "sinon": {"vers": "b"}}, "b": {"suite": {"vers": "c"}}, "c": {}}
        build_arbre.verifier_sans_boucle(noeuds)


def objet(oid: str, page: int, genre: str, texte: str = "") -> build_arbre.Objet:
    rect = build_arbre.Rect(0, 0, 10, 10)
    textes = [build_arbre.Texte(0, 0, 10, 10, texte, False, False, 8)] if texte else []
    return build_arbre.Objet(oid, page, genre, None, False, rect, textes)


class RenvoisDePage(unittest.TestCase):
    """Un test page 10 mène au sablier « 1 » en bas de page ; le sablier
    « 1 » de la page 11 reprend vers une case de GHM."""

    def renvois(self, avec_suite: bool = True) -> build_arbre.Renvois:
        objets = {o.id: o for o in [objet("t", 10, "test"), objet("r10", 10, "renvoi_page", "1"), objet("g", 11, "ghm")]}
        sorties = {("t", "droite"): [build_arbre.Branche("DP dans D-001", "r10", False, 50, "haut")]}
        if avec_suite:
            objets["r11"] = objet("r11", 11, "renvoi_page", "1")
            sorties[("r11", "bas")] = [build_arbre.Branche("", "g", True, 80, "gauche")]
        cmd_de = {oid: "01" for oid in objets}
        return build_arbre.Renvois(
            objets,
            cmd_de,
            sorties,
            build_arbre.entrees_de_page(objets, cmd_de, sorties),
            build_arbre.entrees_de_cmd(objets, cmd_de, sorties),
        )

    def test_suit_le_sablier_jusqu_a_la_page_suivante(self):
        renvois = self.renvois()
        arrivee = renvois.resoudre(renvois.sorties[("t", "droite")][0])
        self.assertEqual(arrivee, build_arbre.Branche("DP dans D-001", "g", True, 80, "gauche"))

    def test_sablier_sans_suite(self):
        renvois = self.renvois(avec_suite=False)
        with self.assertRaisesRegex(build_arbre.ErreurExtraction, "sans suite"):
            renvois.resoudre(renvois.sorties[("t", "droite")][0])


class Rejoints(unittest.TestCase):
    def test_le_trait_a_pointe_de_fleche_rejoint(self):
        oui, non = {"vers": "c"}, {"vers": "b"}
        suite = {"vers": "c"}
        noeuds = {
            "a": {"genre": "test", "branches": [oui], "sinon": non},
            "b": {"genre": "sans_relation", "suite": suite},
            "c": {"genre": "test", "branches": [], "sinon": None},
        }
        aretes = [
            build_arbre.Arete("a", "c", True, "oui", "gauche", oui),
            build_arbre.Arete("a", "b", False, "non", "haut", non),
            build_arbre.Arete("b", "c", False, "suite", "haut", suite),
        ]
        build_arbre.marquer_rejoints(noeuds, aretes, ["a"])
        self.assertEqual(oui, {"vers": "c", "rejoint": True})
        self.assertEqual(suite, {"vers": "c"})


if __name__ == "__main__":
    unittest.main()
