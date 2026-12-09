# Notes de version

## 0.4.0 — préversion

Cette version est destinée aux premiers essais utilisateurs. La publication ne doit
pas être présentée comme une version stable qualifiée ni comme un installateur signé.
Voir les [conditions de publication](docs/release.md).

### Ajouts depuis la préversion 0.3.0

- Barre globale indiquant les étapes terminées sur sept.
- Progression détaillée pendant les phases longues : segments encodés et transcrits,
  durée audio analysée pour la distinction des locuteurs.
- Correctif natif reproductible, mesures structurées sur stderr et remontée vers Qt.
- Conservation de la dernière mesure après erreur ou annulation, remise à zéro au
  lancement suivant et compatibilité avec les anciens moteurs.
- Exemples des formats dans les infobulles du sélecteur.

### Préparation de la release

- Code et documentation originaux sous [Apache 2.0](LICENSE), avec [notices](NOTICE)
  incluses dans les distributions ; les composants tiers gardent leurs propres licences.
- Retrait du plan de construction réalisé ; documentation de l’architecture actuelle.
- Séparation des guides actifs et des rapports historiques dans `docs/rapports/`.
- Contrôles de cohérence des versions, des liens documentaires et des diagnostics de release.
- Publication de la préversion depuis le tag `v0.4.0`, uniquement après les trois builds validés ;
  le lancement manuel conserve le mode brouillon.
- Liens directs vers les applications Windows, Linux et macOS depuis le README et les notes.

### Fonctionnalités incluses

- Transcription et distinction des locuteurs locales sur CPU, sans compte ni envoi
  du média : Fluid Speech Pro Q8_0, Silero VAD et Nemotron via parakeet.cpp/GGML.
- Neuf restitutions : SRT SonalPi2 par défaut, SRT simple, WebVTT, texte brut,
  texte avec locuteurs, texte horodaté et exports tabulés dont NVivo/ELAN.
- Audio ou vidéo, chemins Unicode, protection des documents existants, annulation
  et reprise des phases compatibles ; réexport CLI d’un résultat sans nouvelle inférence.
- Paquets autonomes Windows x86-64, Linux x86-64 et macOS Apple Silicon avec Python,
  Qt, FFmpeg et modèles embarqués ; contrôles d’intégrité et diagnostics associés.

### Limites connues

- Audit de redistribution des composants tiers à terminer avant publication.
- Paquets non signés pour distribution, macOS non notarié, Mac Intel non pris en charge.
- Compatibilité des anciens CPU x86 et des machines propres non qualifiée.
- Progression native à valider sur parole réelle et médias de plus de 16 segments ;
  les tests sans modèles ne constituent pas une mesure de qualité ASR.
- Les 25 langues annoncées en amont ne sont pas toutes qualifiées ici ; les essais
  portent principalement sur le français.
- Imports des exports tabulés, cas SRT sans locuteur et entretiens de deux heures
  encore à qualifier. Les transcriptions doivent être relues.
- Le moteur charge encore l’audio en mémoire ; ni mémoire bornée ni temps restant
  précis ne sont promis. Les checkpoints ne sont pas nettoyés automatiquement.

## 0.3.0 — préversion publique antérieure

Tag historique : `preview-v0.3.0-43883841129-1`.

- Neuf formats de restitution et adaptation de l’extension de destination.
- Réexport d’un `result.json` existant sans relancer les modèles.
- Paquets autonomes et diagnostics sur les trois plateformes.

Les résultats des anciens essais 0.1/0.2, v3, Ultra et Photon restent consultables
dans les [rapports historiques](docs/rapports/README.md).
