# Plan d'Attaque — Refonte Audio & Stabilité

> Basé sur la documentation technique (docs/*.md)
> Priorité: Audio → Logs → Commandes → Stabilité

## Diagnostic (issu de la doc)

| Système | Status | Problème |
|---|---|---|
| Connexion Discord | ✅ | Stable |
| Slash commands | ✅ | 45 commandes sync |
| AIAgent | ✅ | deepseek-v4-flash OK |
| Sons /whip | ✅ | FFmpeg mix OK |
| **Capture audio** | ⚠️ | Paquets reçus, VAD actif, mais 0 utterance |
| **Logs** | ❌ | Non dispatchés aux salons |
| Python 3.14 | ⚠️ | 5 workarounds appliqués |

## Plan

### Phase 1: Audio — Compléter le pipeline

#### Étape 1.1: Vérifier le flux complet
- [ ] `add_socket_listener` → confirmer paquets reçus ✅ (déjà vérifié)
- [ ] RTP decode → vérifier SSRC stable (`header[4]`) ✅ 
- [ ] NaCl decrypt → vérifier `secret_key` disponible
- [ ] Opus decode → vérifier `opuslib.Decoder` fonctionnel
- [ ] Buffer → confirmer `self._buffers[0]` accumule PCM
- [ ] VAD → vérifier `_poll_silence()` tourne ✅

#### Étape 1.2: Fixer le maillon cassé
- [ ] Ajouter print après `_decrypt`: voir si decrypt retourne None
- [ ] Ajouter print après `_decode_opus`: voir si PCM est produit
- [ ] Vérifier `self._buffers[0].extend(pcm)` est bien exécuté
- [ ] Si buffer vide → le décryptage ou décodage Opus échoue
- [ ] Si buffer non vide → le VAD ne détecte pas → ajuster `ENERGY_THRESHOLD`

#### Étape 1.3: End-to-end
- [ ] Parler → voir `[VAD] rms=XXX` dans les logs
- [ ] Voir transition SPEAKING → TRAILING → FLUSH
- [ ] Voir `on_utterance` appelé
- [ ] Voir Whisper transcription
- [ ] Voir réponse AIAgent dans Discord

### Phase 2: Logs — Activer LogDispatcher

#### Étape 2.1: Config IDs
- [ ] Récupérer IDs: `LOG_CHANNEL_GENERAL=1506864461221200043`, `LOG_CHANNEL_ERRORS=1506864397585223750`
- [ ] Injecter dans `main.py`

#### Étape 2.2: Brancher LogDispatcher
- [ ] Importer `LogDispatcher` dans `main.py`
- [ ] `logs = LogDispatcher(bot, channel_ids)`
- [ ] `await logs.start()` dans `on_ready`
- [ ] Appeler `logs.dispatch()` dans `on_utterance` et handlers

### Phase 3: Stabilité — Zéro zombie

#### Étape 3.1: Process unique
- [ ] Vérifier qu'un seul `main.py` tourne
- [ ] `pkill -f main.py` avant chaque déploiement

#### Étape 3.2: Timeouts
- [ ] Timeout 120s sur `/ask`
- [ ] Timeout 30s sur commandes Hermes
- [ ] Timeout 300s sur Voice→Whisper→AIAgent

#### Étape 3.3: Graceful shutdown
- [ ] `VoiceReceiver.stop()` dans `/leave`
- [ ] Nettoyage `voice_rx.clear()`
- [ ] `voice_client.disconnect()` après reply

### Phase 4: Commandes — Complétude

#### Étape 4.1: Vérifier sync
- [ ] `/help` doit lister toutes les commandes
- [ ] Chaque commande Hermes doit répondre (même "OK")

#### Étape 4.2: Threads pour /ask
- [ ] `/ask` crée un thread dédié
- [ ] Réponses dans le thread, pas le salon principal

## Dépendances entre phases

```
Phase 1 (Audio) → dépend de rien
Phase 2 (Logs) → dépend de Phase 1 (logs audio)
Phase 3 (Stabilité) → parallèle
Phase 4 (Commandes) → parallèle
```

## Ordre d'attaque

1. **Phase 1** — Priorité absolue
2. **Phase 3** — En parallèle si possible
3. **Phase 2** — Après 1
4. **Phase 4** — Après 1
