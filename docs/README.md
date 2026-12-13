# Documentation

## Utiliser et comprendre la version actuelle

- [Installation et utilisation](../README.md)
- [Interface de bureau](interface-minimale.md)
- [Neuf formats d’export](formats-export.md)
- [Contrat SRT SonalPi2 et attribution des locuteurs](contrat-srt.md)
- [Progression du traitement](progression-traitement.md)
- [Architecture du produit](architecture.md)

## Développer et publier

- [Tests, corpus locaux et expériences](../tests/README.md)
- [Paquets autonomes et diagnostics](paquets-autonomes.md)
- [Icône et intégration au bureau](icone-application.md)
- [Auteurs et contributions](../AUTHORS.md)
- [Procédure et points à valider avant release](release.md)
- [Licence Apache 2.0 du projet](../LICENSE) et [notices](../NOTICE)
- [Composants tiers et obligations de redistribution](composants-tiers.md)
- [Notes de version](../CHANGELOG.md)

## Travaux expérimentaux et planifiés

- [Moteur natif unifié : plan de réalisation](plan-moteur-natif-unifie.md)
  — cible de développement, non livrée.
- [Contrat expérimental du moteur unifié](contrat-moteur-unifie.md)
  et [premier audit J1](rapports/moteur-unifie-j1.md).
- [Prototype natif et essais réels J2](rapports/moteur-unifie-j2.md)
  — validation Linux, sans intégration aux paquets publics.
- [Contrôleur, reprise et interfaces J3](rapports/moteur-unifie-j3.md)
  — intégration opt-in sous Linux.
- [API CLI v1 et exemple SonalPi/Electron](api-cli.md)
  — progression en direct, annulation et JSON vérifiable ;
  [essais Python/Node](rapports/api-cli-v1.md), sans nouvelle release publique.
- [Packaging unifié GUI + CLI/API](paquets-unifies.md)
  — sources et workflow trois OS préparés ; qualification CI encore attendue.
  [Audit J4 avant commit](rapports/moteur-unifie-j4.md).

## Historique

Les [rapports d’essais](rapports/README.md) conservent les mesures et les limites des
versions testées. Ils ne décrivent pas nécessairement le modèle ou le comportement
courant. Les anciens plans de travaux réalisés ont été retirés : leur historique
reste disponible dans Git, sans dupliquer les contrats et guides actuels.
