# Référence des Méthodes — AIAgent + Python 3.14

## AIAgent (run_agent.py)

### `AIAgent.__init__(...)`
```python
a = AIAgent(
    model='deepseek-v4-flash',
    provider='deepseek',
    base_url='https://api.deepseek.com/v1',
    api_key=os.getenv('DEEPSEEK_API_KEY'),
    max_iterations=90,
    quiet_mode=True,
    platform='discord',
    reasoning_config={'effort': 'minimal'},
    enabled_toolsets=['hermes-cli', 'delegation', 'memory'],
)
```
- `model`: Nom du modèle LLM
- `provider`: Fournisseur API (deepseek, openai, anthropic...)
- `base_url`: Endpoint API
- `max_iterations`: Nombre max d'appels outil (90)
- `quiet_mode`: Supprime les logs verbeux
- `platform`: Identifiant plateforme ("discord")
- `reasoning_config`: {'effort': 'minimal'} pour économiser les tokens
- `enabled_toolsets`: Outils activés (terminal, browser, skills...)

### `run_conversation(user_message) -> dict`
```python
result = a.run_conversation(user_message="Bonjour")
response = result.get('final_response', '')
```
- Exécute la boucle agent complète (synchrone, bloquant)
- Retourne un dict avec `final_response` + `messages`
- À exécuter dans un thread séparé via `run_in_executor`

### Exécution thread-safe
```python
def _run():
    a = AIAgent(...)
    return a.run_conversation(user_message=msg)

loop = asyncio.get_running_loop()
result = await loop.run_in_executor(None, _run)
```
- `run_in_executor` exécute la fonction synchrone dans un thread
- Le thread pool par défaut est utilisé (pas de limite stricte)

## Python 3.14 Workarounds

### 1. asyncio.get_event_loop() → RuntimeError
```python
# ❌ Python 3.14
loop = asyncio.get_event_loop()  # RuntimeError

# ✅ Alternative
task = asyncio.create_task(coroutine())  # Utilise la boucle courante
# ou
loop = asyncio.new_event_loop()
asyncio.set_event_loop(loop)
```

### 2. socket.recvfrom read-only
```python
# ❌ Python 3.14 — Monkey-patch impossible
sock.recvfrom = custom_recvfrom  # AttributeError

# ✅ Alternative — API native discord.py
conn.add_socket_listener(callback)
```

### 3. FlowControlMixin(reader=) removed
```python
# ❌ Python 3.14
FlowControlMixin(reader=reader)  # TypeError

# ✅ Alternative — Pas de PTY
# Utiliser AIAgent directement au lieu de hermes chat PTY
```

### 4. Unicode in logging %s format
```python
# ❌ Crash silencieux
logger.info("emoji: %s", "💥")  # ValueError

# ✅ Alternative
logger.info("emoji: " + "BOOM")  # Concaténation
# ou utiliser f-strings
```

### 5. threading.Thread.join(timeout)
```python
t = threading.Thread(target=fn)
t.start()
t.join(timeout=120)  # Timeout en secondes
if t.is_alive():
    return 'Timeout'  # Le thread tourne encore
```
