# Icône et intégration au bureau

L’image originale est conservée dans [`icones/`](../icones/README.md).
La présence du PNG dans le dépôt ne suffit pas à lui faire attribuer l’icône d’une
application par le système d’exploitation.

## Prise en compte

- **Interface Qt** : icône de l’application et de sa fenêtre, chargée depuis les
  ressources du module `transcrimoi`, indépendamment du dossier de travail ou des modèles.
- **Windows** : ICO multi-résolutions intégré dans `Transcrimoi.exe`. Une identité
  AppUserModelID explicite permet le regroupement dans la barre des tâches.
  Un raccourci pointant vers cet exécutable peut alors reprendre son icône.
- **macOS** : ICNS multi-résolutions intégré à `transcrimoi.app` par PyInstaller,
  utilisé par Finder et le Dock. Déplacer l’application dans Applications si souhaité.
- **Linux** : icône de fenêtre Qt ; un lanceur utilisateur `.desktop` est nécessaire
  pour une entrée durable dans le menu des applications.

Les paquets restent portables, sans création automatique de raccourcis lors du lancement.
L’icône ne constitue ni une signature éditeur, ni une notarisation, ni un installateur.

## Ajouter le paquet Linux au menu des applications

Après extraction, placer le dossier complet de l’application à son emplacement définitif,
puis exécuter depuis ce dossier :

```bash
./transcrimoi --install-desktop
```

Cette commande ne lance pas de transcription et ne demande pas les droits administrateur.
Elle écrit uniquement :

- `$XDG_DATA_HOME/applications/transcrimoi.desktop` ;
- `$XDG_DATA_HOME/icons/hicolor/512x512/apps/transcrimoi.png`.

Si `XDG_DATA_HOME` est absent ou relatif, sa valeur par défaut est `~/.local/share`.
Le lanceur contient le chemin absolu de l’exécutable ; ne pas déplacer ensuite le paquet
sans relancer la commande. Les espaces, accents, guillemets et signes `%` sont pris en charge.
Pour retirer l’entrée, supprimer ces deux fichiers. Cette option est réservée au paquet
autonome, pas à l’interpréteur Python d’une installation source.

## Construire et vérifier

Après un changement du PNG original :

```bash
python scripts/prepare_icons.py
```

Les dérivés Windows, macOS et Qt sont conservés dans le dépôt. Le diagnostic gelé
vérifie que la fenêtre peut réellement charger son icône et inscrit `icon_loaded: true`
dans son rapport. La construction et la préparation de release refusent un diagnostic
sans cette validation. Les contrôles natifs de l’icône dans Explorer, Finder et les menus
Linux restent à effectuer sur les plateformes concernées.

`AUTHORS.md` est inclus dans la distribution source, la roue Python (documentation)
et les notices du paquet autonome. Les métadonnées Python indiquent également l’auteur.

L’icône et ces intégrations sont distribuées à partir de la **0.5.0**. Les archives
0.4.0 déjà publiées restent inchangées ; ne pas remplacer silencieusement les fichiers
d’une release existante ni déplacer son tag.
