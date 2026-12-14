// Accidents de transport terrestre — tableau croisé du DIM (victime ×
// contrepartie → catégorie CIM-10), puis recherche d'une combinaison.

import { chargerJeu } from "../donnees.js";
import * as recherche from "../recherche.js";
import { el, fraicheur, champMotsClefs, resultats } from "../interface.js";

// Titre commun des colonnes, en ligne 2 du classeur (non relue par
// build_data.py).
const CONTREPARTIE = "En collision avec ou impliquée dans";
const VICTIME = "Victime et moyen de transport";
const CODE = "Code CIM-10";
const TIRET = /^–\s*/;

/** Ligne sans aucune case : un intertitre (« Occupant de : »). */
function estIntertitre(ligne, contreparties) {
  return contreparties.every((c) => ligne[c] == null);
}

/** Une ligne par case du tableau : victime, contrepartie, code. Un
 *  intertitre préfixe les lignes de son groupe, qui commencent toutes par
 *  un tiret (build_data.py le vérifie) : « – automobile » → « Occupant de :
 *  automobile ». */
export function combinaisons(lignes) {
  const [colonneVictime, ...contreparties] = Object.keys(lignes[0]);
  const resultat = [];
  let intertitre = null;
  for (const ligne of lignes) {
    const libelle = ligne[colonneVictime];
    if (estIntertitre(ligne, contreparties)) {
      intertitre = libelle;
      continue;
    }
    const victime = intertitre ? `${intertitre} ${libelle.replace(TIRET, "")}` : libelle;
    for (const c of contreparties) {
      resultat.push({ [VICTIME]: victime, [CONTREPARTIE]: c, [CODE]: ligne[c] });
    }
  }
  return resultat;
}

/** Le tableau tel que le DIM l'a dressé : un groupe de lignes par
 *  intertitre. */
function matrice(lignes) {
  const [colonneVictime, ...contreparties] = Object.keys(lignes[0]);
  const groupes = [[]];
  for (const ligne of lignes) {
    if (estIntertitre(ligne, contreparties)) groupes.push([]);
    groupes.at(-1).push(ligne);
  }
  const corps = groupes
    .filter((g) => g.length)
    .map((g) =>
      el(
        "tbody",
        {},
        ...g.map((ligne) =>
          estIntertitre(ligne, contreparties)
            ? el(
                "tr",
                {},
                el("th", { scope: "rowgroup" }, ligne[colonneVictime]),
                el("td", { colspan: String(contreparties.length) })
              )
            : el(
                "tr",
                {},
                el("th", { scope: "row" }, ligne[colonneVictime]),
                ...contreparties.map((c) => el("td", { class: "code" }, ligne[c]))
              )
        )
      )
    );
  return el(
    "div",
    // Focalisable : le clavier fait défiler les colonnes masquées.
    { class: "zone-tableau", tabindex: "0", role: "region", "aria-label": "Tableau des accidents de transport terrestre" },
    el(
      "table",
      { class: "matrice" },
      el(
        "thead",
        {},
        el(
          "tr",
          {},
          el("th", { scope: "col", rowspan: "2" }, colonneVictime),
          el("th", { scope: "colgroup", colspan: String(contreparties.length) }, `${CONTREPARTIE} :`)
        ),
        el("tr", {}, ...contreparties.map((c) => el("th", { scope: "col" }, c)))
      ),
      ...corps
    )
  );
}

export async function rendre(conteneur) {
  const jeu = await chargerJeu(
    "accidents",
    "tableau_accidents_terrestres",
    "tableau des accidents de transport terrestre"
  );
  if (!jeu._combinaisons) {
    jeu._combinaisons = recherche.indexer(combinaisons(jeu.lignes), [VICTIME, CONTREPARTIE, CODE]);
  }
  const lignes = jeu._combinaisons;

  conteneur.innerHTML = "";
  conteneur.append(
    el("h1", {}, "Accidents de transport terrestre"),
    fraicheur([{ libelle: jeu.libelle, millesime: jeu.millesime }]),
    el(
      "p",
      {},
      "Catégorie CIM-10 d'un accident de transport terrestre, selon la victime (en ligne) et le type d'accident (en colonne) : collision avec…, accident sans collision, autre et sans précision. Le tableau s'arrête à V80 : l'occupant d'un train, d'un tramway ou d'un véhicule spécial (V81-V86) et les accidents où le mode de transport de la victime ou le type de véhicule n'est pas connu (V87-V89) n'y figurent pas."
    ),
    el(
      "p",
      {},
      "Une catégorie V à trois caractères se complète d'un quatrième, à lire sous la catégorie dans la CIM-10 : selon la catégorie, accident de la circulation ou non, rôle de la victime (conducteur, passager…). Pour les catégories en 9 (V09, V19… V79), il distingue aussi la collision avec un véhicule à moteur autre ou sans précision (colonne « Autre véhicule à moteur ») de l'accident autre ou sans précision (dernière colonne), qui portent la même catégorie."
    ),
    el(
      "p",
      {},
      "Entre parenthèses : un code hors des accidents de transport, dont le quatrième caractère est le lieu de l'événement. « - » : pas de catégorie dans le tableau."
    ),
    el("hr", { class: "separateur" }),
    matrice(jeu.lignes)
  );

  const zoneResultats = el("div", {});
  const champ = champMotsClefs({
    id: "accidents_recherche",
    exemple: "ex. : piéton train",
    onInput: (valeur) => afficher(valeur),
  });

  // Rien à imprimer ici : le tableau croisé porte déjà chaque combinaison.
  conteneur.append(
    el(
      "section",
      { class: "recherche-combinaison" },
      el("hr", { class: "separateur" }),
      el("h2", {}, "Chercher une combinaison"),
      el("div", { class: "barre-outils" }, champ),
      zoneResultats
    )
  );

  function afficher(requete) {
    const filtre = recherche.filtre(requete);
    resultats(zoneResultats, lignes.filter(filtre), { total: lignes.length });
  }
  afficher("");
}
