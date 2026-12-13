# Rapports historiques

Ces documents synthétisent les essais exécutés, les choix et leurs limites.
Ils ne remplacent pas la documentation courante. Les anciens journaux détaillés
restent consultables dans l’historique Git ; les artefacts d’essai locaux ne sont
pas publiés.

| Rapport | Objet |
|---|---|
| [Essais M0–M2](validation-m1-m2.md) | Premiers SRT avec Parakeet v3, avant l’interface et Fluid. |
| [Comparaison avec Murmure](diagnostic-murmure.md) | Investigation du mélange français/anglais et essais de padding. |
| [Ultra GGUF](essai-ultra-gguf.md) | Extraits et vidéo de 1 h 22 avec Ultra F16. |
| [Photon CPU](essai-photon-cpu.md) | Comparaison expérimentale, sans dépendance Photon dans le produit. |
| [Fluid Q8 / Ultra F16](essai-fluid-speech-pro.md) | Comparaison initiale, adoption de Fluid et validation ultérieure du filtrage. |
| [Interface](validation-interface.md) | Premiers essais Linux/Windows, puis CI Fluid et premiers paquets. |
| [Rangement du dépôt](rangement-depot.md) | Migration des outils, corpus et modèles expérimentaux, avec contrôle d’intégrité. |
| [Moteur unifié](moteur-unifie.md) | Objectif, choix d’architecture, parité avec les anciens CLI, paquets et état de validation multiplateforme. |
| [API CLI v1](api-cli-v1.md) | Progression, annulation, déconnexion et client Node, avec doubles explicites et modèles réels sous Linux. |

Un nombre de tests, une recommandation ou une « prochaine action » mentionnés dans
ces archives se rapportent à l’essai concerné. Pour l’état courant, consulter la
[documentation principale](../README.md) et les [notes de version](../../CHANGELOG.md).
Les corpus et transcriptions restent privés dans `tests/sources/` et `tests/runs/`.
