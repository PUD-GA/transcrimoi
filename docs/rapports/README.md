# Rapports historiques

Ces documents conservent les essais effectivement exécutés, leurs versions, leurs
résultats et leurs limites. Les chemins de consultation ont été adaptés au rangement ;
les mesures et les artefacts locaux n’ont pas été réécrits.

| Rapport | Objet |
|---|---|
| [Essais M0–M2](validation-m1-m2.md) | Premiers SRT avec Parakeet v3, avant l’interface et Fluid. |
| [Comparaison avec Murmure](diagnostic-murmure.md) | Investigation du mélange français/anglais et essais de padding. |
| [Ultra GGUF](essai-ultra-gguf.md) | Extraits et vidéo de 1 h 22 avec Ultra F16. |
| [Photon CPU](essai-photon-cpu.md) | Comparaison expérimentale, sans dépendance Photon dans le produit. |
| [Fluid Q8 / Ultra F16](essai-fluid-speech-pro.md) | Comparaison initiale, adoption de Fluid et validation ultérieure du filtrage. |
| [Interface](validation-interface.md) | Premiers essais Linux/Windows, puis CI Fluid et premiers paquets. |
| [Rangement du dépôt](rangement-depot.md) | Migration des outils, corpus et modèles expérimentaux, avec contrôle d’intégrité. |
| [Moteur unifié — J1](moteur-unifie-j1.md) | Audit du runtime verrouillé et premiers tests de contrat, sans validation d’inférence. |
| [Moteur unifié — J2](moteur-unifie-j2.md) | Prototype natif Linux, parité avec les anciens CLI et essais de protocole sur modèles réels. |
| [Moteur unifié — J3](moteur-unifie-j3.md) | Intégration opt-in au contrôleur, checkpoints, annulation et essais Qt/CLI sous Linux. |
| [API CLI v1](api-cli-v1.md) | Progression, annulation, déconnexion et client Node, avec doubles explicites et modèles réels sous Linux. |
| [Packaging unifié — J4](moteur-unifie-j4.md) | Structure, sources de packaging et CI trois OS préparées ; tests locaux, sans annoncer les builds gelés validés. |

Un nombre de tests, une recommandation ou une « prochaine action » mentionnés dans
ces archives se rapportent à l’essai concerné. Pour l’état courant, consulter la
[documentation principale](../README.md) et les [notes de version](../../CHANGELOG.md).
Les corpus et transcriptions restent privés dans `tests/sources/` et `tests/runs/`.
