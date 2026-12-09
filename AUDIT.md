# Audit indépendant — Voodoo Radar (9 déc. 2026)

Périmètre : `data/sections.json` du run du 9 déc. à 11:43 UTC (24 entrants), `data/items.json`, caches bruts (`data/cache/*`, `data/snapshots/*`), `config/`, `pipeline/`, `tests/`, `ui/app/`. Audit en lecture seule : aucun run lancé, aucun commit, seul ce fichier a été écrit.

## Verdict : **pas prêt à publier**

Trois problèmes bloquants, tous rapides à corriger (B1 à B3). Les chiffres sont justes : sur 10 entrants tirés au hasard, chaque nombre de la carte se retrouve dans les données brutes. Aucune clé n'a fuité.

---

## Bloquant

| # | Problème | Preuve | Correction proposée |
|---|---|---|---|
| B1 | **setlog affiche « No funding found » et le tag « no outside funding found » alors que le projet documente une levée.** | `config/owners.yaml:172` et `review/analyst_review.yaml:447` : seed de Z Venture Capital (CVC de LY Corp), 28 oct. 2026, montant non divulgué. Specter a été apparié sur le **seul nom** « New Chat Inc. » et n'a trouvé aucun tour (`no_rounds`) : ce statut écrase le tour connu. | Ajouter New Chat Inc. dans `config/funding.yaml` avec un tour vérifié (montant « undisclosed », source PR Times), ou au minimum passer son statut à `unknown`. Règle à proposer : un tour documenté à la main l'emporte sur un `no_rounds` de Specter obtenu par le nom seul. |
| B2 | **L'interface montre un autre run que le moteur.** | `ui/app/data.js` date de 10:40, `sections.json` de 11:43. Social affiche Bump, qui n'y est plus. Studios to watch montre 3 jeux qui n'y sont plus (타인의 폰, Grandma, Cơ Ngơi) et en omet 3 (Urimal, Kelimece, Brillion). Plusieurs chiffres diffèrent aussi (Fresh Today : 303,4 au lieu de 308,1 avis/jour). | Relancer `.venv/bin/python ui/build.py` juste avant de publier. Option : faire échouer le build si `generated_at` diffère de celui de `sections.json`. |
| B3 | **Bi Çay? est dans Studios to watch malgré un KO posé à la main.** | `review/analyst_review.yaml:398-404` : verdict KO avec `exclude_from_section: true`. Ce KO est enregistré sous l'id App Store 6840003543, alors que l'entrant est l'item Google Play `com.arcticalintelligence.cayocagi`, dont la fiche Play figure pourtant dans les sources du KO. `sections.review_key` ne compare que l'id App Store. La Methodology affirme pourtant « a hand review always wins ». | Ajouter la clé `googleplay:com.arcticalintelligence.cayocagi` dans `analyst_review.yaml` (correction de données). Faire aussi reconnaître le package Play par `review_key` : c'est une modification du moteur, à valider par toi. |

## À corriger

| # | Problème | Preuve | Correction proposée |
|---|---|---|---|
| C1 | **Build Mogul est dans Publishing alors qu'il a un vrai hit selon la règle écrite.** | Il est #69 du top-grossing en Turquie (`metrics.top_grossing`), ce qui compte comme vrai hit (`publishers._chart_lever`), et Publishing exige « sans vrai hit ». Le levier vient de la règle « développeur solo » (`publisher_data.lever_rule`, cache du 7 déc.), calculée quand le propriétaire était encore EMRECAN YARDIMCI. Le propriétaire est désormais le studio « Ecy Games ». Conséquence visible : le why dit « solo developer », la carte dit « Studio ». | Recalculer le levier après la résolution du propriétaire. C'est un changement du moteur (gelé) : **décision à prendre par toi**. |
| C2 | **Codes internes affichés dans l'interface.** | Le détail « How the section score is made » affiche les clés brutes des classements : `#14 gp:vn:topselling_free:GAME_ARCADE`, `#4 ph-pub-simulation`, etc. (15 entrants). Les justifications de la revue automatique citent des noms de champs : `global_ready`, `paid_traction`, `section_reason`, `publisher_measured`, `traction_measured` (environ 15 entrants). Le why de setlog contient une phrase méta : « input is thin beyond a tagline ». | Dans `app.js` : passer `score_parts.*.why` par `chartName()` (en l'étendant aux clés `gp:`) et ajouter une table champ → libellé pour les justifications. Régénérer le why de setlog. |
| C3 | **La Methodology affirme des choses fausses ou périmées.** | (a) « No press… sources the radar does not read » : faux, `press_funding.py` lit PocketGamer.biz, Mobilegamer.biz et GamesIndustry.biz, qui sont aussi des sources de la liste de référence 1. Cela ne fausse pas le rappel (ces sites ne servent qu'au financement des entrants) mais la phrase est fausse. (b) « Every number in a why is checked » : `score.unverified_rating_numbers` ne vérifie que les nombres d'avis (tolérance ±6 %) et ne fait qu'ajouter un tag. Les rangs, installs, montants et dates ne sont pas vérifiés. (c) M&A et Relationships : « Section score: the Voodoo Fit itself » est faux depuis la v1.3 (Fit recalculé avec le meilleur rang sur 7 jours, sans tendance) ; Word Tiles affiche 72 en score de section et 76 en Fit. (d) Rappel : la page dit 55 % (36/65) et 61 % (22/36) ; `data/recall.json` donne aujourd'hui 54 % (35/65) et 58 % (21/36). Stabilité : la page dit « 21 runs », il y en a 30. Le « 100 % » annoncé pour Studios to watch est démenti : 54 % de recouvrement entre 10:40 et 11:43. (e) Le top-grossing est lu dans 6 pays, pas 9. (f) « A hand review always wins » : faux, voir B3. | Reformuler (a), (b), (c) et (e). Lire les chiffres de rappel et de stabilité dans `recall.json` et `stability.json` via `build.py` au lieu de les écrire en dur. |
| C4 | **Fichiers sensibles pas exclus de git.** | 9 fichiers `data/cache/*` sont suivis par git, dont `owner_evidence.json`, qui contient des e-mails de développeurs. `data/cache/specter.json`, `data/cache/press_funding.json` et `index.html` ne sont pas suivis mais pas ignorés non plus : un `git add -A` les ajouterait. `.env` et `data/logs/` sont bien ignorés. | Ajouter `data/cache/` et `/index.html` à `.gitignore`, puis `git rm -r --cached data/cache`. Pas de dépôt distant configuré : rien n'a encore été publié. |
| C5 | **Biais pays : aucune normale par pays.** | La vitesse locale brute est comparée à la vitesse US+GB+FR ajustée au genre (`sections._velocity_points`, `genre_norm.py` : « Local velocity… is not adjusted »). Médiane des jeux de moins de 180 jours, en avis/jour : un seul store local CA 1,9, KR 1,1, AU 1,1, VN 1,0, TR 0,8, PH 0,6, contre 0,5 pour US+GB+FR réunis. Le coefficient de genre ne réduit que la base US (×0,36 pour Simulation) : la vitesse locale gagne donc plus souvent. Détail ci-dessous. | Normaliser la vitesse locale par la médiane du pays, voire par pays et genre, comme pour le genre. Changement du moteur : **décision à prendre par toi**. |
| C6 | **Propriétaires typés « Solo developer » par une simple heuristique de nom.** | `owners.looks_like_person` classe comme personne tout nom de 2 à 4 mots sans mot de société. Résultat : « Disket France » (Ghosted), « Ocean Joy » (天天拼詞王) et « FETA One » (Hırt Simulator, qui a pourtant son site feta-one.com et 5 apps) sont affichés « Solo developer ». | Afficher « inferred » sur la carte, ou faire une recherche manuelle pour ces 3 propriétaires. |

## Mineur

| # | Problème | Preuve | Correction proposée |
|---|---|---|---|
| M1 | Les why ont un jour de retard sur la carte, et les rangs cités ne sont pas datés. | Fresh Today : why 857 avis, carte 895. Yarn Loop : why « #34 GB », aujourd'hui #35. Block Out! : #24 contre #25. Tidy Room! : #54 contre #55. Obby World : #12 contre #14. Urimal : #8 contre #12. 天天拼詞王 : #8 contre #10. | Ajouter « as of » sur les rangs, ou régénérer le why quand un chiffre dérive. |
| M2 | Smash Fest! porte un tag erroné, et son why commence par le mauvais libellé. | Le tag « why cites unmeasured ratings » est un faux positif : « >100,000 » est un seuil, pas un compte. Il s'affiche pourtant comme « Check: … ». Le why commence par « M&A candidate: » alors que le jeu est dans Relationships ; la revue l'a signalé, la réécriture n'a pas été appliquée. | Exclure les seuils du contrôle des nombres et appliquer la réécriture. |
| M3 | Des noms d'outils restent visibles dans l'interface. | « iTunes Lookup » ; l'id de modèle `claude-opus-5-5` (pied de revue, lecture de la semaine) ; « Sonnet 5.5 / Opus 5.5 » dans la Methodology ; Meta Ad Library, AppKittie et Sensor Tower dans la roadmap. | Décider si « the LLM » est admis, sinon remplacer par « AI ». |
| M4 | Le chip « Sign before VCs arrive » est un impératif, donc une recommandation implicite. | Il s'affiche aussi quand l'absence de levée ne repose que sur le site du studio, une preuve plus faible (Fresh Today). | Formulation neutre, par exemple « No outside round found ». |
| M5 | Données d'éditeur périmées. | Tidy Room! : `max_app_ratings` vaut 15 348 alors que l'app a elle-même 31 950 avis (catalogue en cache 7 jours). | Aucune correction urgente. |
| M6 | La mesure « placed » du rappel n'est pas indépendante. | `analyst_review.yaml` cite des sources des listes de référence (article PocketGamer pour Top Lords, blog Sensor Tower pour setlog). La mesure « found », elle, n'est pas touchée. | Le signaler dans la Methodology. |

---

## 1. Exactitude : 10 entrants au hasard (tirage `random.seed(20261209)`)

Sources brutes : `cache/publishers.json` (avis par store, date de sortie), `snapshots/*/2026-12-09T1134` (rangs), `cache/play*.json` (installs), `cache/grossing.json`, `cache/specter.json`, `config/funding.yaml` (montants).

| Entrant | Chiffres vérifiés | Écart |
|---|---|---|
| setlog | 842 avis (668 + 99 + 75) ✓, 2,4/jour ✓, 350 jours ✓ | Financement faux (B1) ; « input is thin » (C2) |
| Kelimece | 32 334 installs ✓, 204,6/jour ✓, #21 TR Word ✓, 158 jours ✓ | — |
| Smash Fest! | 709 806 avis ✓, 48,5 M$ (46 + 2,5) ✓, tour Tencent du 2026-10-13 ✓ (PocketGamer), 358 jours ✓ | Tag faux positif (M2) |
| Tidy Room! | 31 950 avis ✓, #55 top-grossing US ✓, 25 M$ Tencent le 2026-09-24 ✓, 21 jours ✓ | Why « #54 » (M1) |
| Chơi Chữ | 11 avis US ✓, 435 VN ✓, 23 173 installs Play ✓, 150 jours ✓ | — |
| Word Tiles | 133 897 avis ✓, Find The Cat 307 114 ✓, 7 apps ✓, 25,4 M$ ✓, 134 jours ✓ | Score de section 72 contre Fit 76 (C3c) |
| Ghosted | 18 279 avis ✓ (dont 17 926 en France), 18 256 sur l'éditeur ✓, 926 jours ✓ | Type « Solo developer » (C6) |
| Fresh Today | 895 avis ✓, 5 854 PH ✓, 308,1/jour ✓, 568 099 installs ✓, #4 PH Simulation ✓ | Why daté du 8 déc. (M1) |
| Yarn Loop | 84 389 avis ✓, #33 top-grossing US ✓, 105 M$ (55 + 50, TechCrunch et tech.eu) ✓, 383 jours ✓ | Why « #34 GB » (M1) |
| Contractor Online | 16 avis ✓, 590 TR ✓, 31,1/jour ✓, 19 jours ✓ | — |

Tous les nombres des why figurent dans l'entrée envoyée au LLM (`llm.input_sent` / `traction_sent`) : aucun chiffre inventé.

## 2. Règles par entrant (24 sur 24)

- **Âge** : Publishing et Studios to watch < 180 jours (max 158) ✓ ; Social < 1 095 jours (max 926) ✓.
- **Levées** : Publishing < 5 M$ ✓ (toutes `unknown` ou `no_rounds`). Relationships, tour < 12 mois mené par un stratégique ou > 50 M$ ✓ : Flow (Tencent, 2026-10-13), Circle (Tencent, 2026-09-24), Grand (70 M$, 2026-05-11). M&A, aucun tour bloquant ✓.
- **Google Play** : 2 jeux uniquement sur Play en Publishing, plafond 2 respecté ✓ ; tous sous 10 M d'installs ✓.
- **Grands groupes** : aucun propriétaire dans `known_publishers.yaml` ✓ (Moon Active n'est qu'actionnaire minoritaire de Spyke, avec le tag correspondant).
- **Propriétaire** : tous `resolved` ✓, dont 3 par heuristique de nom (C6).
- **Écarts** : Build Mogul (C1) et Bi Çay? (B3).

## 3. Financement

- **Montants « verified »** : les 5 concordent avec leur source. Spyke 105 M$, Agave 25,425 M$, Flow 48,5 M$, Grand 103,08 M$, Circle 32,25 M$. Specter, `funding.yaml` et la presse donnent le même total.
- **« No funding found »** : 8 entrants l'affichent, tous après une vraie recherche. Soit une société Specter trouvée (Mobsmile et Fanatee par domaine, setlog par nom), soit Specter plus 3 ou 4 recherches presse (0 erreur, `cache/press_funding.json`) plus le site du studio.
- **Exception** : setlog, levée connue (B1).
- **Preuve faible** : 5 de ces 8 cas reposent sur le seul site du studio (limite déjà annoncée dans la Methodology).

## 4. Rappel

Le test ne triche pas sur la mesure « found » :
- La découverte ne lit que les classements App Store et Google Play, Product Hunt, Show HN et BetaList (`pipeline/sources/`).
- Aucun id de référence n'est injecté dans la découverte. Les 2 ids trouvés dans `owners.yaml` et `analyst_review.yaml` ne jouent que sur le placement.
- La mesure « found » se fait sur le seul `items.json` du run.
- Une seule correspondance par nom (Monster Hunter Outlanders), légitime.

Réserves : C3a et M6.

## 5. Sécurité

Recherche par **valeur** des deux clés de `.env` (sans les afficher) dans tout l'arbre (hors `.venv`), dans `data/logs/` et dans tout l'historique git (`git log --all -p`) : **0 occurrence**. Aucun motif `sk-ant-…` trouvé, `.env` n'a jamais été commité, `data/logs/` est ignoré. Restent les problèmes d'exclusion git (C4).

## 6. Textes

- **Voix de Voodoo** : aucun why ne fait parler Voodoo (motifs testés : « Voodoo would/should », « we », « sign it », etc.).
- **Codes internes** : voir C2.
- **Noms d'outils** : voir M3. Specter a bien disparu de l'interface.

## 7. Methodology

Vrai dans le code :
- 9 pays (classements gratuits et sous-genres) ;
- Google Play : 6 sous-genres plus Social, Dating et top-grossing ;
- vitesse sur des snapshots espacés d'au moins 2 jours ; tendance de rang sur au moins 3 jours ;
- moins de 5 M$, 10 M d'installs, au plus 2 jeux uniquement sur Play ;
- M&A au moins 70 ; Social moins de 3 ans avec une app mobile ;
- vitesse locale non ajustée au genre ; Play calibré et étiqueté « estimate » ;
- revue automatique sur 24 entrants sur 24 ;
- 3 statuts de financement.

Faux ou périmé : C3 (a) à (f).

## 8. Pays

**Pays du studio** (24 entrants) :

| Pays | Entrants |
|---|---|
| Inconnu | 16 |
| Türkiye | 6 (Mobsmile, Spyke, Agave, Flow, Grand, Circle) |
| USA | 1 |
| « Brazil / USA » | 1 |

**Pays de traction** :

| Origine de la traction | Entrants | Lesquels |
|---|---|---|
| Internationale (US+GB+FR) | 8 | M&A et Relationships pour l'essentiel |
| TR, store local | 4 | Build Mogul, Taxi Rank, Contractor, Draw zu |
| TR, Google Play seul | 3 | Hırt, Bi Çay?, Kelimece |
| PH | 1 | Fresh Today |
| VN | 1 | Chơi Chữ |
| Google Play seul, VN/PH/KR/US | 5 | Obby World, Keyboard Runner, 天天拼詞王, Urimal, Book Solitaire |
| Social, base US+GB+FR | 2 | setlog, Ghosted |

**Publishing : 5 entrants sur 5 doivent leur traction à TR, PH ou VN, aucun aux US.**

**Normale par pays : non.** La vitesse n'est jamais comparée à la normale de chaque pays (C5). Biais relevés :
1. **Le local est favorisé.** Un seul store local a en général une médiane plus haute que US+GB+FR réunis, et le coefficient de genre ne réduit que la base US+GB+FR.
2. **La France compte dans la base de référence.** Ghosted a 98 % de ses avis en France : sa vitesse US+GB+FR est en fait une vitesse française, sans comparaison locale, et une app sociale ne reçoit aucun tag de portée. *Rectificatif (9 déc., après correction) : un jeu classé en France peut recevoir « local hit (FR) » (seuls les US sont exclus, `score.traction_scope`), par exemple Wikicards. L'affirmation initiale « la France n'est jamais un local hit » était fausse.*
3. **Marchés non lus.** JP, IN, BR, ID et DE ne sont pas lus. setlog, dont la traction est au Japon et en Corée, est noté sur 842 avis US+GB+FR.
4. **Surreprésentation de la Turquie** : 7 entrants sur 24 tirent leur traction de TR, et les 6 studios dont on connaît le pays sur 8 y sont basés. C'est cohérent avec le choix des classements lus (TR, VN, KR, PH), mais c'est un effet de construction, pas une mesure du marché.
