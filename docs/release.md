# Préparer et publier une release

## Type de version

La version publique **0.5.0** est affichée comme **Latest** sur GitHub après demande
explicite de promotion. Ce statut ne signifie ni signature éditeur ni qualification
complète d’une 1.0. Les anciennes préversions 0.3.0
(`preview-v0.3.0-43883841129-1`) et 0.4.0 (`v0.4.0`) restent publiées ; ne pas les
remplacer ni déplacer leurs tags.

Les nouvelles releases utilisent un tag lisible `v<version>`, par exemple `v0.5.0`.
La version doit être identique dans `pyproject.toml`, `transcrimoi/__init__.py`, les
notes de `CHANGELOG.md`, les noms d’archives et les diagnostics embarqués.

## Points à résoudre avant publication publique

- Vérifier la présence de [LICENSE](../LICENSE) (Apache 2.0) et de [NOTICE](../NOTICE)
  dans les distributions. La licence du code original est déclarée dans les métadonnées
  Python ; elle ne remplace pas les licences des composants tiers.
- Vérifier les obligations de redistribution et les notices des modèles, de Qt,
  de FFmpeg et de ses dépendances. Les builds système collectés par OS ne sont pas
  nécessairement couverts par la même configuration/licence.
- Vérifier le succès de la CI du **commit exact** à publier, puis des builds natifs
  et des diagnostics gelés sur les trois plateformes.
- Tester la nouvelle progression sur parole réelle, notamment un média comportant
  plus de 16 segments VAD, et vérifier que les exports restent identiques.
- Relire les limites dans les notes de version et vérifier les archives finales.
- Vérifier le chargement de l’icône (`icon_loaded: true`),
  son affichage dans le système et la présence de `AUTHORS.md` dans les notices.

La licence du projet est **Apache 2.0**. Ce choix ne vaut pas validation de la
redistribution des modèles, de Qt ou de FFmpeg. La présence d’un ancien paquet public
ou la création d’un brouillon ne clôt pas cet audit. Relire ces réserves avant
chaque décision de publication ; une préversion publique ne doit pas être présentée
comme une validation complète de la redistribution ou de la qualité.

Une signature éditeur, la notarisation macOS, les essais sur machines propres,
la qualification des CPU anciens, des autres langues et des entretiens de deux heures
restent des limites explicites de la préversion. Elles doivent être levées pour une
distribution stable qualifiée, sans être annoncées comme déjà acquises.

## Vérification locale du dépôt

Depuis un environnement propre avec Qt et FFmpeg :

```bash
python -m pip install -e '.[gui]'
python -m unittest discover -s tests -v
python tests/tools/check_repository.py --list
git diff --check
```

La suite vérifie aussi la séparation du produit/des tests/des données locales,
la cohérence des versions et les liens locaux de la documentation. Les cas du
corpus privé sont ignorés lorsqu’il est absent. Aucun média utilisateur ni poids
n’est ajouté au dépôt pour publier une release.

Inspecter également une roue et une archive source Python : elles ne doivent
contenir ni environnement, ni corpus, ni résultats privés, ni binaire ou poids local.
Le correctif natif `.patch` doit en revanche être présent dans l’archive source.

## Publication explicite par tag

Pousser un tag `v<version>` est une demande explicite de publication de la préversion.
Cela ne nécessite pas GitHub CLI : le workflow utilise le jeton GitHub Actions avec
le droit d’écriture limité au job de release.

Après les vérifications, sur le commit à publier :

```bash
git push origin main
git tag -a v0.5.0 -m "transcrimoi 0.5.0 — préversion"
git push origin v0.5.0
```

Le workflow refuse un tag ne correspondant pas à la version du code, puis construit
et teste les trois plateformes. Il vérifie les archives, les empreintes et les diagnostics,
téléverse les neuf pièces jointes dans un brouillon, puis rend la préversion publique
uniquement si toutes ces opérations ont réussi. Un build échoué ou une plateforme
sans runner ne produit pas de release publique incomplète.

`scripts/publish_release.py` vérifie aussi que le tag distant désigne le commit testé.
Il ne déplace aucun tag et n’écrase jamais une release existante. Les utilisateurs
accèdent à la page `/releases/tag/v0.5.0` et aux liens directs du README. Le raccourci
`/releases/latest` ne vise une version qu’après sa promotion explicite, décrite ci-dessous.

## Afficher une release publique comme Latest

Le workflow **Afficher une release comme Latest** (`promote-release.yml`) permet de
promouvoir explicitement une release existante, en fournissant son tag et le SHA complet
du commit testé. Il vérifie le tag, le commit et les neuf pièces jointes, puis retire
`prerelease` et définit `make_latest=true`. Le titre devient `transcrimoi <version>` ;
les notes, leurs avertissements et les archives restent inchangés. Aucun tag n’est déplacé.

Le lancement par push est limité au marqueur d’amorçage explicite de la 0.5.0 ; les
promotions ultérieures demandent un lancement manuel. Le workflow de construction
continue à publier des préversions par défaut. Après promotion, `/releases/latest`
et l’encart Releases pointent vers la version retenue.

## Construire un brouillon sans publication automatique

1. Terminer les modifications, relire les notes de `CHANGELOG.md`, commiter et pousser
   le commit choisi sur `main`. Vérifier sa CI. Ne pas créer de tag pour ce mode manuel.
2. Dans GitHub → Actions → **Desktop CPU** → **Run workflow**, sélectionner `main`
   et activer **`release=true`**. Cela implique les modèles réels et le packaging.
3. Le workflow teste les trois OS, recompile les moteurs avec les correctifs, construit
   les paquets et lance leur diagnostic avant de préparer la Release.
4. `scripts/prepare_release.py` exige les trois archives, leurs tailles/SHA-256 et
   des diagnostics gelés réussis de la bonne version, avec le protocole de progression
   et l’icône chargée.
   Les notes sont tirées de `CHANGELOG.md` et leurs liens pointent sur le tag construit.
5. Le job crée un **brouillon de préversion**, ciblant le commit testé, avec les neuf
   pièces jointes (trois archives, trois empreintes, trois diagnostics).

Avec GitHub CLI, après authentification explicite :

```bash
gh auth login
gh workflow run desktop.yml --repo PUD-GA/transcrimoi --ref main -f release=true
gh run list --repo PUD-GA/transcrimoi --workflow desktop.yml
```

En mode manuel, un tag ou une Release de cette version déjà présents font échouer
la création. En mode tag, le tag poussé est accepté uniquement sur le commit testé ;
une Release déjà présente n’est jamais écrasée. Aucun tag n’est déplacé.
En cas de relance, examiner le brouillon existant avant de décider de le conserver,
de le supprimer explicitement ou de préparer une nouvelle version.

## Publier après vérification

Depuis le brouillon dans **Releases** :

- confirmer le tag/commit et le statut **préversion** ;
- vérifier qu’il s’agit des archives autonomes, pas seulement des « Source code » ;
- relire les notes, les limites, les attributions et les instructions d’ouverture ;
- télécharger et vérifier au moins le paquet de la plateforme pilote, puis confirmer
  explicitement la publication quand les points bloquants sont levés.

Le lancement manuel ne publie jamais automatiquement son brouillon ; seul le push
explicite d’un tag versionné demande la publication après validation complète.
Une connexion Git permettant un push suffit à cette route par tag, mais ne signifie
pas que GitHub CLI est authentifié pour lancer manuellement Actions ou éditer une release.
Les [instructions d’installation](paquets-autonomes.md) distinguent les archives de
Release des rapports et artefacts temporaires d’Actions.
