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
// Appels de note, comme APPELS_NOTE dans build_data.py.
const APPEL = /^[†*]/;
const APPELS = /\s*[†*]\s*/g;

/** Ligne sans aucune case : un intertitre (« Occupant de : ») ou une note. */
function estVide(ligne, contreparties) {
  return contreparties.every((c) => ligne[c] == null);
}

/** Les lignes du tableau, puis ses notes : une note est une ligne sans case
 *  dont le libellé commence par un appel (« †Les subdivisions… ») ; les
 *  notes ferment le tableau (build_data.py le vérifie). */
function decouper(lignes) {
  const [colonneVictime, ...contreparties] = Object.keys(lignes[0]);
  const estNote = (l) => APPEL.test(l[colonneVictime]) && estVide(l, contreparties);
  return {
    colonneVictime,
    contreparties,
    tableau: lignes.filter((l) => !estNote(l)),
    notes: lignes.filter(estNote).map((l) => l[colonneVictime]),
  };
}

/** Libellé sans ses appels de note : « Occupant *de : » → « Occupant de : ». */
function sansAppel(libelle) {
  return libelle.replace(APPELS, " ").trim();
}

/** Une ligne par case remplie du tableau : victime, contrepartie, code. Un
 *  intertitre préfixe les lignes de son groupe, qui commencent toutes par
 *  un tiret (build_data.py le vérifie) : « – automobile » → « Occupant de :
 *  automobile ». */
export function combinaisons(lignes) {
  const { colonneVictime, contreparties, tableau } = decouper(lignes);
  const resultat = [];
  let intertitre = null;
  for (const ligne of tableau) {
    const libelle = sansAppel(ligne[colonneVictime]);
    if (estVide(ligne, contreparties)) {
      intertitre = libelle;
      continue;
    }
    const victime = intertitre ? `${intertitre} ${libelle.replace(TIRET, "")}` : libelle;
    for (const c of contreparties) {
      if (ligne[c] == null) continue;
      resultat.push({ [VICTIME]: victime, [CONTREPARTIE]: c, [CODE]: ligne[c] });
    }
  }
  return resultat;
}

/** Note en bas du tableau : son titre, puis une subdivision par ligne en
 *  « . » ; une autre ligne continue la précédente. */
function note(texte) {
  const [titre, ...suite] = texte.split("\n");
  const subdivisions = [];
  for (const ligne of suite) {
    if (ligne.startsWith(".") || !subdivisions.length) subdivisions.push(ligne);
    else subdivisions[subdivisions.length - 1] += ` ${ligne}`;
  }
  return el(
    "div",
    { class: "note-matrice" },
    el("p", {}, titre),
    subdivisions.length ? el("ul", {}, ...subdivisions.map((s) => el("li", {}, s))) : null
  );
}

/** Le tableau tel que le DIM l'a dressé : un groupe de lignes par
 *  intertitre, ses notes en dessous. */
function matrice(lignes) {
  const { colonneVictime, contreparties, tableau, notes } = decouper(lignes);
  const groupes = [[]];
  for (const ligne of tableau) {
    if (estVide(ligne, contreparties)) groupes.push([]);
    groupes.at(-1).push(ligne);
  }
  const corps = groupes
    .filter((g) => g.length)
    .map((g) =>
      el(
        "tbody",
        {},
        ...g.map((ligne) =>
          estVide(ligne, contreparties)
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
  const zone = el(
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
  return el("div", {}, zone, ...notes.map(note));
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
      "Catégorie CIM-10 d'un accident de transport terrestre, selon la victime (en ligne) et le type d'accident (en colonne) : collision avec…, accident sans collision, hors circulation, sans précision. Le tableau va de V01 à V89, sauf V87 et V88 : accident de type précisé dont le mode de transport de la victime n'est pas connu."
    ),
    el(
      "p",
      {},
      "Une catégorie V à trois caractères se complète d'un quatrième, à lire sous la catégorie dans la CIM-10 ou dans les notes sous le tableau : selon la catégorie, accident de la circulation ou non, rôle de la victime (conducteur, passager…)."
    ),
    el(
      "p",
      {},
      "Code W : hors des accidents de transport, son quatrième caractère est le lieu de l'événement. « - » ou case vide : pas de catégorie dans le tableau."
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
