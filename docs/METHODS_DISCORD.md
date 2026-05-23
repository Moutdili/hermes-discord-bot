# Référence des Méthodes — Discord.py

## Connexion au Gateway Discord

### `commands.Bot.__init__(command_prefix, intents)`
```python
bot = commands.Bot(command_prefix='!', intents=intents)
```
- `command_prefix`: Préfixe pour commandes texte (non utilisé, requis par l'API)
- `intents`: Définit les événements auxquels le bot s'abonne
- **Pourquoi:** `commands.Bot` gère les slash commands via `bot.tree`

### `discord.Intents`
```python
intents = discord.Intents.default()      # Intents de base (guilds, messages)
intents.message_content = True           # Lire le contenu des messages
intents.voice_states = True              # Événements d'état vocal
```
- **message_content**: Privileged Intent — doit être activé dans le portail Discord
- **voice_states**: Nécessaire pour `on_voice_state_update`

## Commandes Slash

### `@bot.tree.command(name, description)`
```python
@bot.tree.command(name='ask', description='Parler a Hermes')
async def ask(interaction: discord.Interaction, message: str):
    ...
```
- Enregistre une commande slash dans le CommandTree
- Le paramètre `message` devient une option Discord automatiquement
- **Sync:** `await bot.tree.sync(guild=g)` synchronise avec Discord

### `interaction.response.defer(thinking=True)`
```python
await interaction.response.defer(thinking=True)
```
- Indique à Discord que le bot traite la commande
- Affiche "Hermes réfléchit..." pendant le traitement
- **Timeout:** 15 minutes après defer

### `interaction.followup.send(content)`
```python
await interaction.followup.send("Réponse")
```
- Envoie la réponse après un defer
- Limite: 2000 caractères par message

## Événements

### `on_ready()`
```python
@bot.event
async def on_ready():
    ...
```
- Appelé quand le bot est connecté au gateway
- C'est ici qu'on fait `bot.tree.sync(guild=g)`

### `on_voice_state_update(member, before, after)`
```python
@bot.event
async def on_voice_state_update(member, before, after):
    if member.bot: return  # Ignorer le bot lui-même
    if after.channel and not before.channel:
        # L'utilisateur REJOINT un VC
        # → Démarrer VoiceReceiver
```
- `member`: L'utilisateur concerné
- `before.channel`: Salon vocal AVANT
- `after.channel`: Salon vocal APRÈS
- **Détection join:** `after.channel and not before.channel`
- **Détection leave:** `before.channel and not after.channel`

## Connexion Vocale

### `VoiceChannel.connect()`
```python
vc = await member.voice.channel.connect()
```
- Connecte le bot au salon vocal
- Retourne un `VoiceClient`

### `VoiceClient.play(source)`
```python
vc.play(discord.FFmpegPCMAudio('son.mp3', before_options='-nostdin', options='-vn'))
```
- Joue un fichier audio dans le VC
- `before_options='-nostdin'`: Évite que ffmpeg lise stdin
- `options='-vn'`: Désactive la vidéo

### `VoiceClient.disconnect()`
```python
await guild.voice_client.disconnect()
```
- Déconnecte le bot du VC

## Gestion des Erreurs

### `@bot.tree.error`
```python
async def _tree_noop(*a, **kw): pass
bot.tree.on_error = _tree_noop
```
- Capture les erreurs du CommandTree silencieusement
- **Important:** Doit être async (Python 3.14)
