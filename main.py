#!/usr/bin/env python3
"""Hermes Discord Bot — Clean Refactor. AIAgent + Tree + Voice + Handoff."""
import asyncio, os, sys, threading, time, json, logging, uuid
sys.path.insert(0, os.path.expanduser('~/.hermes/hermes-agent'))
import discord, yaml
from discord.ext import commands
from run_agent import AIAgent
from src.voice_receiver import VoiceReceiver
from src.whisper_transcriber import WhisperTranscriber
from src.holepunch import holepunch_and_read
from src.log_dispatcher import LogDispatcher
import ctypes.util
discord.opus.load_opus(ctypes.util.find_library("opus"))

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(msg)s', datefmt='%H:%M:%S')
L = logging.getLogger('hbot')

# Config
cfg = yaml.safe_load(open(os.path.expanduser('~/.hermes/config.yaml')))
M = 'deepseek-v4-flash'
P = cfg['model'].get('provider', 'deepseek')
U = cfg['model'].get('base_url', 'https://api.deepseek.com/v1')
K = os.getenv('DEEPSEEK_API_KEY', '')
T = os.getenv('DISCORD_TOKEN', '') or os.getenv('DISCORD_BOT_TOKEN', '')
WK = os.getenv('OPENAI_API_KEY', '')
if not WK:
    try:
        for line in open(os.path.join(os.path.dirname(__file__), '.env')):
            if 'OPENAI_API_KEY' in line and '=' in line:
                WK = line.split('=', 1)[1].strip().strip('"').strip("'")
                if WK and WK != '***':
                    break
    except: pass

# Read log channel IDs from .env
LC = {'general': 0, 'errors': 0, 'tasks': 0}
try:
    for line in open(os.path.join(os.path.dirname(__file__), '.env')):
        if 'LOG_CHANNEL_GENERAL' in line and '=' in line:
            LC['general'] = int(line.split('=', 1)[1].strip())
        if 'LOG_CHANNEL_ERRORS' in line and '=' in line:
            LC['errors'] = int(line.split('=', 1)[1].strip())
        if 'LOG_CHANNEL_TASKS' in line and '=' in line:
            LC['tasks'] = int(line.split('=', 1)[1].strip())
except: pass

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True
bot = commands.Bot(command_prefix='!', intents=intents)
voice_rx = {}
transcriber = None
log_dispatch = None

def _dispatch(category: str, line: str):
    """Send a classified log line to the appropriate Discord channel."""
    if log_dispatch:
        try:
            asyncio.create_task(log_dispatch.dispatch(category, line))
        except Exception:
            pass

# ---- TTS (Text-to-Speech) ----
def _speak(text: str, vc):  # vc is a discord.VoiceClient
    """Convert text to speech via OpenAI TTS and play in voice channel."""
    try:
        import urllib.request, json as _json
        clean = text[:1000]
        clean = __import__('re').sub(r'[*_~`#>\[\]()\-]', '', clean)
        if not clean.strip():
            return
        data = _json.dumps({
            'model': 'tts-1',
            'input': clean,
            'voice': _tts_voice,
            'response_format': 'mp3',
            'speed': 1.0,
        }).encode()
        req = urllib.request.Request(
            'https://api.openai.com/v1/audio/speech',
            data=data,
            headers={'Authorization': f'Bearer {WK}', 'Content-Type': 'application/json'}
        )
        resp = urllib.request.urlopen(req, timeout=30)
        mp3_path = '/tmp/hermes_tts.mp3'
        with open(mp3_path, 'wb') as f:
            f.write(resp.read())
        # Play in voice channel via bot's event loop
        if vc and vc.is_connected():
            def _play():
                source = discord.FFmpegPCMAudio(mp3_path, before_options='-nostdin', options='-vn')
                if not vc.is_playing():
                    vc.play(discord.PCMVolumeTransformer(source, volume=0.8), after=lambda e: print(f'[TTS] done' if not e else f'[TTS] err: {e}', flush=True))
            bot.loop.call_soon_threadsafe(_play)
        else:
            print(f'[TTS] vc not connected', flush=True)
    except Exception as e:
        print(f'[TTS] error: {e}', flush=True)

# ---- AIAgent ----
_shared_agent = None
_shared_agent_lock = threading.Lock()

def _get_shared_agent():
    """Lazy-init a persistent AIAgent shared across /ask, voice, and background calls."""
    global _shared_agent
    if _shared_agent is not None:
        return _shared_agent
    with _shared_agent_lock:
        if _shared_agent is not None:
            return _shared_agent
        _shared_agent = AIAgent(
            model=M, provider=P, base_url=U, api_key=K, max_iterations=90,
            quiet_mode=True, platform='discord',
            load_soul_identity=True,
            session_id=session_id,
            reasoning_config={'enabled': True, 'effort': 'low'},
            tool_start_callback=lambda name, args: _dispatch('tool_call', f'🔧 {name}'),
            tool_complete_callback=lambda name, result: _dispatch('tool_call', f'✅ {name} ({len(str(result))} chars)'),
            reasoning_callback=lambda text: _dispatch('general', f'💭 {text[:500]}'),
        )
        return _shared_agent

def run_agent(msg, timeout=120, use_history=True, goal_context=False):
    rv = {'r': '', 'done': False}
    def _r():
        try:
            a = _get_shared_agent()
            history = conversation_history if use_history else None
            res = a.run_conversation(user_message=msg, conversation_history=history)
            rv['r'] = res.get('final_response', '') if res else ''
            rv['done'] = True
            # Clean ANSI escapes and control chars for Discord
            if rv['r']:
                import re as _re
                rv['r'] = _re.sub(r'\x1b\[[0-9;]*m', '', rv['r'])
                rv['r'] = _re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', rv['r'])
        except Exception as e:
            _dispatch('error', f'Agent error: {e}')
            rv['r'] = f'Error: {e}'
            rv['done'] = True
    t = threading.Thread(target=_r); t.start(); t.join(timeout)
    if not rv['done']:
        return '⏰ *Encore en train de réfléchir...* (timeout, je continue en arrière-plan)\nRedemande-moi dans quelques secondes.'
    result = rv['r'] or '🤔 *Je n\'ai pas de réponse pour le moment.*'
    # Force-correct Emio→Mio (model sometimes ignores SOUL.md)
    if result:
        result = __import__('re').sub(r'\bEmio\b', 'Mio', result, flags=__import__('re').IGNORECASE)
    return result

# ---- Session & History Tracking ----
session_id = str(uuid.uuid4())[:12]  # Unique session ID for this bot run
conversation_history = []            # List of {"role": ..., "content": ...}

def _get_session_db():
    """Lazy-load SessionDB from hermes_state."""
    try:
        from hermes_state import SessionDB
        return SessionDB()
    except Exception as e:
        L.warning('SessionDB not available: %s', e)
        return None

def _save_to_state_db(title: str = '') -> str:
    """Save current conversation history to state.db. Returns session_id."""
    global session_id
    db = _get_session_db()
    if not db:
        return session_id
    try:
        # Create session row with source info (idempotent — creates if not exists)
        title = title or f'discord-{session_id}'
        db.create_session(session_id, 'discord')
        db.set_session_title(session_id, title)
        # Store messages
        for msg in conversation_history:
            role = msg.get('role', 'user')
            content = msg.get('content', '')
            db.append_message(session_id, role, content=content)
        L.info('Session %s saved to state.db (%d messages)', session_id, len(conversation_history))
    except Exception as e:
        L.warning('Failed to save to state.db: %s', e)
    return session_id

def _handle_handoff(platform: str = '') -> str:
    """Hand off this Discord session to another platform (CLI, another chat, etc.).

    Flow:
      1. Save current conversation to state.db.
      2. If platform is 'cli': mark handoff as completed directly so CLI /resume works.
      3. If platform is another gateway platform: request handoff (pending → gateway picks up).
    """
    global session_id, conversation_history
    if not platform:
        return (
            '**Usage**: `/handoff <platform>`\n'
            'Transfer this session to another platform.\n'
            'Examples:\n'
            '  `/handoff cli` — Resume on the CLI with `/resume`\n'
            '  `/handoff discord` — Transfer to another Discord channel (via gateway)\n'
            '  `/handoff telegram` — Transfer to Telegram (via gateway)'
        )

    platform = platform.lower().strip()

    # Save current history to state.db
    title = f'discord-handoff-{session_id[:8]}'
    _save_to_state_db(title)

    db = _get_session_db()
    if not db:
        return f'⚠️ Session DB unavailable. Session ID: `{session_id}`. Use `/resume {session_id}` on CLI.'

    try:
        row = db.get_session(session_id)
        if row:
            display = row.get('title') or session_id[:8]
        else:
            display = session_id[:8]
    except Exception:
        display = session_id[:8]

    if platform == 'cli':
        # Mark as completed directly — CLI has no watcher, user resumes manually
        try:
            db.request_handoff(session_id, 'cli')
            db.complete_handoff(session_id)
            return (
                f'🧵 **Session handed off to CLI**\n'
                f'Session: `{display}`\n'
                f'ID: `{session_id}`\n\n'
                f'On your CLI, run:\n'
                f'`/resume {display}`  or  `/resume {session_id}`'
            )
        except Exception as e:
            return f'⚠️ Handoff error: {e}\nSession ID: `{session_id}`'

    # For other platforms (discord, telegram, etc.), request via gateway
    try:
        ok = db.request_handoff(session_id, platform)
        if not ok:
            return (
                f'⚠️ Session is already in handoff. Wait for it to settle.\n'
                f'Session ID: `{session_id}`'
            )

        # Poll briefly for gateway to pick it up (non-blocking in Discord context)
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                state = db.get_handoff_state(session_id)
                current = (state or {}).get('state')
                if current == 'running':
                    time.sleep(1)
                    continue
                elif current == 'completed':
                    return (
                        f'✅ **Session transferred to {platform}!**\n'
                        f'Session `{display}` is now active on {platform}.\n'
                        f'Resume on CLI later with `/resume {display}`.'
                    )
                elif current == 'failed':
                    err = (state or {}).get('error', 'unknown')
                    return f'⚠️ Handoff failed: {err}\nSession ID: `{session_id}`'
            except Exception:
                pass
            time.sleep(0.5)

        return (
            f'⏳ **Handoff queued for {platform}**\n'
            f'Session `{display}` is pending. The gateway should pick it up shortly.\n'
            f'If not, resume manually: `/resume {display}` on CLI.'
        )

    except Exception as e:
        return f'⚠️ Handoff error: {e}\nSession ID: `{session_id}`'

# ---- Voice ----
async def on_utterance(user_id, pcm_data, duration):
    global transcriber
    if not transcriber and WK:
        transcriber = WhisperTranscriber(api_key=WK)
    if not transcriber: return
    text = await transcriber.transcribe(pcm_data, user_id)
    if not text: return
    # Filter background noise / subtitle credits
    NOISE = ['amara.org', 'sous-titres réalisés', 'sous-titre réalisé',
             'subtitles by', 'community of amara', 'www.amara.org',
             'sous-titres', 'sous-titre', 'amara', 'crédit', 'crédits']
    if any(n in text.lower() for n in NOISE):
        return
    # Filter single punctuation / empty noise
    if text.strip() in ('!', '?', '.', '!!', '?!', '...', '…', ''):
        return
    # Fix common Whisper errors
    text = text.replace('Emio', 'Mio').replace('emio', 'mio').replace('Émio', 'Mio')
    user = bot.get_user(user_id) if user_id and user_id > 0 else None
    name = user.display_name if user else 'Voice'
    L.info('VOICE: %s: %s', name, text)
    _dispatch('general', f'🎤 {name}: {text[:300]}')
    # Track in conversation history
    prompt = f'[Voice from {name}]: {text}'
    conversation_history.append({'role': 'user', 'content': prompt})
    # Find target channel for response + typing indicator
    target_ch = None
    for g in bot.guilds:
        for ch in g.text_channels:
            if ch.permissions_for(g.me).send_messages:
                target_ch = ch
                break
        if target_ch:
            break
    if target_ch:
        async with target_ch.typing():
            r = await asyncio.get_running_loop().run_in_executor(None, run_agent, prompt, 300)
    else:
        r = await asyncio.get_running_loop().run_in_executor(None, run_agent, prompt, 300)
    conversation_history.append({'role': 'assistant', 'content': r})
    if r and target_ch:
        try:
            await target_ch.send(f'**{name}** (voice): {text}\n>>> {r[:1900]}')
        except Exception as e:
            print(f'[TTS] send error: {e}', flush=True)
    # Play TTS response in voice channel
    print(f'[TTS] r={bool(r)} WK={bool(WK)} target_ch={bool(target_ch)}', flush=True)
    if r and WK and target_ch:
        guild = target_ch.guild
        vc = guild.voice_client if guild else None
        if not vc:
            # Fallback: find any voice client for this guild
            for v in bot.voice_clients:
                if v.guild.id == guild.id:
                    vc = v
                    break
        print(f'[TTS] vc={vc is not None} guild={guild is not None} r_len={len(r)}', flush=True)
        if vc and vc.is_connected():
            threading.Thread(target=_speak, args=(r, vc), daemon=True).start()

@bot.event
async def on_voice_state_update(member, before, after):
    if member.bot: return
    gid = member.guild.id
    vc = member.guild.voice_client
    if after.channel and not before.channel and vc and gid not in voice_rx:
        rx = VoiceReceiver(vc)
        rx.on_utterance(on_utterance)
        rx.start()
        voice_rx[gid] = rx
        asyncio.create_task(holepunch_and_read(vc, rx))
        L.info('VC listen: %s', after.channel.name)

@bot.event
async def on_ready():
    L.info('ONLINE: %s', bot.user)
    # Start log dispatcher to Discord channels
    global log_dispatch
    if not log_dispatch:
        try:
            if LC['general'] or LC['errors'] or LC['tasks']:
                class _Cfg:
                    channel_general = LC['general']
                    channel_errors = LC['errors']
                    channel_tasks = LC['tasks']
                log_dispatch = LogDispatcher(bot, _Cfg())
                await log_dispatch.start()
                print(f'[LOG] Dispatcher started: general={LC["general"]} errors={LC["errors"]} tasks={LC["tasks"]}', flush=True)
            else:
                print('[LOG] No log channels configured', flush=True)
        except Exception as e:
            print(f'[LOG] Failed: {e}', flush=True)
    cmds = bot.tree.get_commands()
    print(f'[SYNC] tree has {len(cmds)} cmds', flush=True)
    # Build payloads for HTTP fallback
    import json as _json
    payloads = []
    for cmd in cmds:
        p = {"name": cmd.name, "description": str(cmd.description) if cmd.description else cmd.name, "type": 1}
        if cmd._params:
            opts = []
            for param in cmd._params.values():
                opt = {"name": param.name, "description": str(param.description) if param.description else param.name, "type": 3, "required": param.required}
                opts.append(opt)
            if opts:
                p["options"] = opts
        payloads.append(p)
    # Attempt global sync via tree.sync first (may be broken on Py 3.14)
    try:
        synced = await bot.tree.sync()
        print(f'[SYNC] tree.sync returned {len(synced) if synced else 0} cmds', flush=True)
    except Exception as e:
        print(f'[SYNC] tree.sync error: {e}', flush=True)
    # Always use raw HTTP fallback for reliable guild registration
    token = os.getenv('DISCORD_TOKEN') or T
    # Wait for bot.application_id to be available
    app_id = bot.application_id
    for _ in range(20):
        if app_id:
            break
        await asyncio.sleep(0.5)
        app_id = bot.application_id
    guild_ids = [g.id for g in bot.guilds]
    print(f'[SYNC] app_id={app_id}, guilds={guild_ids}, cmds={len(payloads)}', flush=True)
    if app_id and guild_ids and payloads:
        threading.Thread(target=_sync_commands, args=(token, app_id, guild_ids, payloads), daemon=True).start()
    else:
        print(f'[SYNC] skipping HTTP sync: app_id={app_id}, guilds={len(guild_ids)}, payloads={len(payloads)}', flush=True)

def _sync_commands(token, app_id, guild_ids, payloads):
    import urllib.request, json as _json, time as _time
    headers = {'Authorization': f'Bot {token}', 'Content-Type': 'application/json'}
    for gid in guild_ids:
        url = f'https://discord.com/api/v10/applications/{app_id}/guilds/{gid}/commands'
        try:
            # Clear
            req = urllib.request.Request(url, headers=headers)
            existing = _json.loads(urllib.request.urlopen(req, timeout=10).read())
            for cmd in existing:
                dreq = urllib.request.Request(f'{url}/{cmd["id"]}', headers=headers, method='DELETE')
                urllib.request.urlopen(dreq, timeout=10)
            # Register
            ok = 0
            for p in payloads:
                data = _json.dumps(p).encode()
                creq = urllib.request.Request(url, data=data, headers=headers)
                try:
                    resp = urllib.request.urlopen(creq, timeout=10)
                    if resp.status in (200, 201):
                        ok += 1
                except Exception as e:
                    if '429' in str(e):
                        _time.sleep(3)
                        resp2 = urllib.request.urlopen(creq, timeout=10)
                        if resp2.status in (200, 201):
                            ok += 1
                _time.sleep(0.3)
            print(f'[SYNC] {ok}/{len(payloads)} registered', flush=True)
        except Exception as e:
            print(f'[SYNC] failed: {e}', flush=True)

# ---- Helpers ----
async def _defer(i): await i.response.defer(thinking=True)
async def _reply(i, txt):
    try: await i.followup.send(str(txt)[:1990])
    except: await i.response.send_message(str(txt)[:1990])

# ---- Custom Slash Commands ----
@bot.tree.command(name='ask', description='Parler a Hermes')
async def ask(i: discord.Interaction, message: str):
    await _defer(i)
    conversation_history.append({'role': 'user', 'content': message})
    r = await asyncio.get_running_loop().run_in_executor(None, run_agent, message, 120)
    conversation_history.append({'role': 'assistant', 'content': r})
    await _reply(i, r if r else 'OK')

@bot.tree.command(name='join', description='Rejoindre ton VC')
async def join(i: discord.Interaction):
    await _defer(i)
    if not i.user.voice:
        await _reply(i, 'Rejoins un VC'); return
    vc = await i.user.voice.channel.connect()
    gid = i.guild.id
    if gid not in voice_rx:
        rx = VoiceReceiver(vc)
        rx.on_utterance(on_utterance)
        rx.start()
        voice_rx[gid] = rx
        asyncio.create_task(holepunch_and_read(vc, rx))
        L.info('VC listen on join: %s', vc.channel.name)
    await _reply(i, f'Connecte: {vc.channel.name}')

@bot.tree.command(name='leave', description='Quitter VC')
async def leave(i: discord.Interaction):
    try:
        await i.response.defer(thinking=False, ephemeral=True)
    except Exception:
        pass
    for rx in voice_rx.values(): rx.stop()
    voice_rx.clear()
    # Disconnect ALL voice clients for this guild
    try:
        guild = i.guild
        if guild:
            for vc in bot.voice_clients:
                if vc.guild.id == guild.id:
                    await vc.disconnect()
                    print(f'[leave] disconnected from {vc.channel.name}', flush=True)
    except Exception as e:
        print(f'[leave] error: {e}', flush=True)
    try:
        await i.followup.send('🔇 Déconnecté', ephemeral=True)
    except Exception:
        try:
            await i.response.send_message('🔇 Déconnecté', ephemeral=True)
        except Exception:
            pass

@bot.tree.command(name='whip', description='Son (retry/goal/both)')
async def whip(i: discord.Interaction, sound: str):
    await _defer(i)
    s = sound.lower()
    vc = i.guild.voice_client if i.guild else None
    if not vc or not vc.is_connected():
        await _reply(i, 'Pas dans VC. /join'); return
    adir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'audio')
    wp = f'{adir}/fouet.mp3'; gp = f'{adir}/goal.mp3'
    if s == 'retry' and os.path.exists(wp):
        vc.play(discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(wp, before_options='-nostdin', options='-vn'), volume=1.0))
        await _reply(i, 'Funny Whip!')
    elif s == 'goal' and os.path.exists(gp):
        vc.play(discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(gp, before_options='-nostdin', options='-vn'), volume=1.0))
        await _reply(i, 'Jamal!')
    elif s == 'both':
        os.system(f'ffmpeg -y -i {wp} -i {gp} -filter_complex amix=inputs=2:duration=longest -q:a 5 /tmp/mix.mp3 2>/dev/null')
        if os.path.exists('/tmp/mix.mp3'):
            vc.play(discord.PCMVolumeTransformer(discord.FFmpegPCMAudio('/tmp/mix.mp3', before_options='-nostdin', options='-vn'), volume=1.0))
        await _reply(i, 'Both!')
    else:
        await _reply(i, 'retry/goal/both')

@bot.tree.command(name='kill', description='Tuer processus')
async def kill(i: discord.Interaction, target: str = 'all'):
    await _defer(i)
    t = target.lower()
    import subprocess as sp
    if t == 'list':
        r = sp.run('ps aux|grep -E "hermes|simple|bot"|grep -v grep', shell=True, capture_output=True, text=True)
        procs = r.stdout.strip().split('\n')
        out = [f'{idx}. {" ".join(p.split()[10:13])}' for idx, p in enumerate(procs[:10], 1)]
        await _reply(i, '\n'.join(out) if out else 'Rien')
        return
    if t in ('vc', 'voice'):
        sp.run('ps aux|grep -E "voice|Voice|Whisper|simple"|grep -v grep|awk "{print $2}"|xargs kill -9 2>/dev/null', shell=True)
        await _reply(i, 'VC killed')
        return
    if t == 'all':
        sp.run('pkill -9 -f hermes 2>/dev/null; pkill -9 -f run_agent 2>/dev/null; pkill -9 -f simple 2>/dev/null', shell=True)
        await _reply(i, 'All dead')
        return
    if t.isdigit():
        r = sp.run('ps aux|grep -E "hermes|simple|bot"|grep -v grep|awk "{print $2}"', shell=True, capture_output=True, text=True)
        pids = r.stdout.strip().split()
        n = int(t) - 1
        if 0 <= n < len(pids):
            sp.run(f'kill -9 {pids[n]}', shell=True)
            await _reply(i, f'PID {pids[n]} killed')
            return
    await _reply(i, 'Usage: /kill list|1|2|vc|all')

@bot.tree.command(name='stat', description='Status')
async def stat(i: discord.Interaction):
    await _defer(i)
    import subprocess as sp
    r = sp.run('ps aux|grep -E "hermes|simple"|grep -v grep|wc -l', shell=True, capture_output=True, text=True)
    await _reply(i, f'Processes: {r.stdout.strip()} | Voice RX: {len(voice_rx)}')

# ---- Hermes Commands (full registry from hermes_cli/commands.py) ----
GENERIC = {
    'new':        'Nouvelle session (alias: reset)',
    'topic':      'Sessions Telegram DM par sujet',
    'clear':      'Nouvelle session + clear ecran',
    'redraw':     'Re-dessiner le TUI',
    'history':    'Historique de la conversation',
    'save':       'Sauvegarder la conversation',
    'retry':      'Relancer le dernier message',
    'undo':       'Supprimer le dernier echange',
    'title':      'Titrer la session',
    'handoff':    'Transferer la session vers une plateforme',
    'branch':     'Brancher la session (alias: fork)',
    'compress':   'Compresser le contexte',
    'rollback':   'Restaurer un checkpoint fichier',
    'snapshot':   'Snapshot de config/etat (alias: snap)',
    'stop':       'Arreter tous les processus de fond',
    'background': 'Tache de fond (alias: bg, btw)',
    'agents':     'Agents actifs et taches (alias: tasks)',
    'queue':      'File d attente (alias: q)',
    'steer':      'Injecter un message apres le prochain tool call',
    'goal':       'Objectif permanent',
    'subgoal':    'Gerer les sous-objectifs',
    'status':     'Infos de session',
    'resume':     'Reprendre une session',
    'sessions':   'Parcourir les sessions',
    'config':     'Voir la configuration',
    'model':      'Changer de modele (alias: provider)',
    'personality':'Changer de personnalite',
    'verbose':    'Mode verbeux (off/new/all/verbose)',
    'yolo':       'Mode automatique sans confirmation',
    'reasoning':  'Gerer le raisonnement',
    'fast':       'Mode rapide',
    'tools':      'Gerer les outils',
    'toolsets':   'Lister les toolsets',
    'skills':     'Gerer les skills',
    'bundles':    'Lister les bundles de skills',
    'cron':       'Taches planifiees',
    'curator':    'Maintenance des skills',
    'kanban':     'Tableau multi-agent',
    'reload':     'Recharger .env',
    'reload-mcp': 'Recharger les serveurs MCP',
    'reload-skills':'Re-scanner les skills',
    'browser':    'Connecter le navigateur',
    'plugins':    'Lister les plugins',
    'commands':   'Browse les commandes et skills',
    'help':       'Aide et commandes dispo',
    'restart':    'Redemarrer le gateway',
    'usage':      'Tokens et rate limits',
    'insights':   'Analyses d utilisation',
}

# ---- Command option extraction helper ----
def _get_opts(i: discord.Interaction) -> dict:
    """Extract options from a slash command interaction."""
    opts = {}
    try:
        if hasattr(i, 'data') and 'options' in (i.data or {}):
            opts = {o['name']: o.get('value', '') for o in i.data['options']}
    except: pass
    return opts

# ---- Specific command handlers (real behavior, not chat messages) ----
def _handle_stop():
    """Kill all hermes-related running processes."""
    import subprocess as sp
    sp.run('pkill -9 -f run_agent 2>/dev/null; pkill -9 -f hermes 2>/dev/null', shell=True)
    return '✅ All Hermes processes stopped.'

def _handle_agents():
    """Show active background processes."""
    import subprocess as sp
    r = sp.run('ps aux|grep -E "run_agent|hermes"|grep -v grep', shell=True,
               capture_output=True, text=True)
    lines = [l for l in r.stdout.strip().split('\n') if l]
    if not lines:
        return 'No active Hermes processes.'
    out = [f'**{len(lines)} active process(es):**']
    for idx, line in enumerate(lines[:10], 1):
        parts = line.split()
        pid = parts[1] if len(parts) > 1 else '?'
        cmd = ' '.join(parts[10:])[:60] if len(parts) > 10 else ''
        out.append(f'{idx}. PID {pid}: {cmd}')
    return '\n'.join(out)

_bg_channel_map = {}  # task_num -> (channel_id, guild_id) for result delivery

def _deliver_to_discord(channel_id: int, guild_id: int, text: str):
    """Thread-safe delivery of a message to a Discord channel."""
    try:
        guild = bot.get_guild(guild_id) if guild_id else None
        channel = None
        if guild:
            channel = guild.get_channel(channel_id)
        if not channel:
            channel = bot.get_channel(channel_id)
        if channel and hasattr(channel, 'send'):
            future = asyncio.run_coroutine_threadsafe(
                channel.send(f'>>> {text[:1990]}'), bot.loop
            )
            future.result(timeout=15)
    except Exception as e:
        L.warning('BG deliver failed: %s', e)

def _handle_background(prompt: str, channel_id: int = None, guild_id: int = None) -> str:
    """Run a prompt in a background agent thread. Delivers result to Discord when done."""
    if not prompt:
        return 'Usage: /background <prompt>\nExample: /background Summarize HN'
    task_num[0] += 1
    tn = task_num[0]
    if channel_id:
        _bg_channel_map[tn] = (channel_id, guild_id)
    def _bg():
        try:
            a = _get_shared_agent()
            history = list(conversation_history) if conversation_history else None
            res = a.run_conversation(user_message=prompt, conversation_history=history)
            r = res.get('final_response', '') if res else ''
            if r:
                import re as _re
                r = _re.sub(r'\x1b\[[0-9;]*m', '', r)
                r = _re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', r)
            result = r or '(empty)'
            bg_results[tn] = result
            # Deliver result to Discord if channel known
            ch_info = _bg_channel_map.pop(tn, None)
            if ch_info:
                ch_id, g_id = ch_info
                _deliver_to_discord(ch_id, g_id, f'**Task #{tn} done:**\n{result}')
        except Exception as e:
            err = f'Error: {e}'
            bg_results[tn] = err
            ch_info = _bg_channel_map.pop(tn, None)
            if ch_info:
                _deliver_to_discord(ch_info[0], ch_info[1], f'**Task #{tn} failed:**\n{err}')
    threading.Thread(target=_bg, daemon=True).start()
    return f'🔄 Background task #{tn} started. Results will be posted here when done.'

def _handle_model(model_name: str = '') -> str:
    """Switch the active model."""
    global M, P, U, K
    if not model_name:
        return f'Current model: **{M}** (provider: {P})\nUsage: /model <name>'
    # Try to resolve provider from known prefixes
    model_lower = model_name.lower()
    new_provider = P
    new_base_url = U
    new_key = K
    if model_lower.startswith('gpt') or model_lower.startswith('o1') or model_lower.startswith('o3'):
        new_provider = 'openai'
        new_base_url = 'https://api.openai.com/v1'
        new_key = os.getenv('OPENAI_API_KEY', WK)
    elif model_lower.startswith('claude'):
        new_provider = 'anthropic'
        new_base_url = 'https://api.anthropic.com/v1'
        new_key = os.getenv('ANTHROPIC_API_KEY', '')
    elif model_lower.startswith('gemini'):
        new_provider = 'google'
        new_base_url = 'https://generativelanguage.googleapis.com/v1beta'
        new_key = os.getenv('GEMINI_API_KEY', '')
    if not new_key:
        return f'⚠️ No API key found for model **{model_name}**. Set the appropriate env var.'
    M = model_name
    P = new_provider
    U = new_base_url
    K = new_key
    return f'✅ Switched to **{M}** (provider: {P})'

_goal_loop_thread = None
_goal_loop_stop = threading.Event()

def _goal_loop(channel_id: int = None, guild_id: int = None):
    """Background thread that repeatedly works on the active goal."""
    iteration = 0
    while not _goal_loop_stop.is_set():
        goal_text = goal_state.get('text', '')
        status = goal_state.get('status', '')
        if not goal_text or status != 'active':
            time.sleep(2)
            continue
        iteration += 1
        L.info('Goal loop iteration %d: %s', iteration, goal_text[:80])
        try:
            a = _get_shared_agent()
            prompt = (
                f'[GOAL #{iteration}] You are working on a persistent goal. '
                f'Make incremental progress and report what you did.\n\n'
                f'Goal: {goal_text}\n\n'
                f'Report your progress concisely. Include any files created/modified and next steps.'
            )
            history = list(conversation_history) if conversation_history else None
            res = a.run_conversation(user_message=prompt, conversation_history=history)
            r = res.get('final_response', '') if res else ''
            if r:
                import re as _re
                r = _re.sub(r'\x1b\[[0-9;]*m', '', r)
                r = _re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', r)
        except Exception as e:
            r = f'Goal error: {e}'
        if r and channel_id:
            _deliver_to_discord(channel_id, guild_id,
                f'**Goal progress #{iteration}:**\n{r[:1900]}')
        time.sleep(30)  # Wait between iterations

def _handle_goal(prompt: str = '', channel_id: int = None, guild_id: int = None) -> str:
    """Set or manage a standing goal. Starts a background loop when a goal is set."""
    global _goal_loop_thread, _goal_loop_stop
    goal_text = goal_state.get('text', '')
    if not prompt:
        if goal_text:
            status = goal_state.get('status', 'active')
            return f'**Goal**: {goal_text}\n**Status**: {status}'
        return 'No active goal. Usage: /goal <text> | status | pause | resume | clear'
    lower = prompt.lower().strip()
    if lower == 'status':
        if goal_text:
            return f'**Goal**: {goal_text}\n**Status**: {goal_state.get("status", "active")}'
        return 'No active goal.'
    if lower == 'pause':
        if goal_text:
            goal_state['status'] = 'paused'
            return f'⏸ Goal paused: {goal_text}'
        return 'No active goal to pause.'
    if lower == 'resume':
        if goal_text:
            goal_state['status'] = 'active'
            return f'▶ Goal resumed: {goal_text}'
        return 'No goal to resume.'
    if lower in ('clear', 'stop', 'done'):
        if goal_text:
            old = goal_text
            goal_state.clear()
            _goal_loop_stop.set()
            return f'✓ Goal cleared: {old}'
        return 'No active goal.'
    # Set new goal — stop old loop first if running
    if _goal_loop_thread and _goal_loop_thread.is_alive():
        _goal_loop_stop.set()
    _goal_loop_stop.clear()
    goal_state['text'] = prompt
    goal_state['status'] = 'active'
    # Start goal loop thread
    _goal_loop_thread = threading.Thread(
        target=_goal_loop, args=(channel_id, guild_id), daemon=True
    )
    _goal_loop_thread.start()
    return f'⊙ Goal set: **{prompt}**\nGoal loop started. Progress will be posted here.\nUse /goal status|pause|resume|clear to manage.'

def _handle_steer(prompt: str = '') -> str:
    """Inject a steer message (runs as immediate agent instruction)."""
    if not prompt:
        return 'Usage: /steer <prompt>\nInjects a message for the agent to consider.'
    # In Discord context without persistent agent, run as a quick agent call
    instruction = (
        f'[SYSTEM NOTE: This is a /steer message — the user is injecting feedback mid-task. '
        f'Respond concisely to this specific feedback:]\n\n{prompt}'
    )
    r = run_agent(instruction, 60)
    return r if r else 'Steer processed.'

def _handle_status() -> str:
    """Show current session info."""
    import subprocess as sp
    r = sp.run('ps aux|grep -E "run_agent|hermes"|grep -v grep|wc -l', shell=True,
               capture_output=True, text=True)
    count = r.stdout.strip()
    goal_line = ''
    if goal_state.get('text'):
        goal_line = f'\n**Goal**: {goal_state["text"][:80]} ({goal_state.get("status", "active")})'
    return (
        f'**Model**: {M}\n'
        f'**Provider**: {P}\n'
        f'**Processes**: {count}{goal_line}'
    )

def _handle_config() -> str:
    """Show current configuration."""
    return (
        f'**Model**: {M}\n'
        f'**Provider**: {P}\n'
        f'**Base URL**: {U}'
    )

def _handle_help() -> str:
    """Show available commands."""
    lines = ['**Available Commands:**']
    for name, desc in GENERIC.items():
        lines.append(f'`/{name}` — {desc}')
    return '\n'.join(lines[:25])  # Discord message limit

def _handle_retry() -> str:
    """Retry with a generic continuation prompt."""
    r = run_agent('(retry — please continue from where you left off)', 120)
    return r if r else 'Retry complete.'

# ---- YOLO mode toggle ----
yolo_mode = [False]  # Mutable list so both closure and function see same state

def _handle_yolo() -> str:
    """Toggle auto-approve dangerous commands."""
    yolo_mode[0] = not yolo_mode[0]
    status = 'ON ☠️' if yolo_mode[0] else 'OFF'
    # Also update the shared agent if it exists
    if _shared_agent is not None:
        try:
            _shared_agent.auto_approve = yolo_mode[0]
        except Exception:
            pass
    return f'**YOLO mode: {status}**\nDangerous command confirmations: {"SKIPPED" if yolo_mode[0] else "REQUIRED"}'

def _handle_new() -> str:
    """Reset session: new session ID + clear history."""
    global session_id, conversation_history
    session_id = str(uuid.uuid4())[:12]
    conversation_history.clear()
    return f'🆕 Nouvelle session: {session_id}\nConversation réinitialisée.'

def _handle_usage() -> str:
    """Show token usage and cost stats."""
    import subprocess as sp
    # Basic process count for activity gauge
    r = sp.run('ps aux|grep -E "run_agent|hermes"|grep -v grep|wc -l', shell=True,
               capture_output=True, text=True)
    count = r.stdout.strip()
    # Check for token tracking in state.db if available
    usage_lines = []
    db = _get_session_db()
    if db:
        try:
            # Try to get aggregate usage if the schema supports it
            rows = db.execute('SELECT SUM(total_tokens), SUM(prompt_tokens), SUM(completion_tokens) FROM usage', fetch=True)
            if rows and rows[0][0]:
                total, prompt, completion = rows[0]
                usage_lines.append(f'**Total tokens**: {total:,}')
                usage_lines.append(f'**Prompt tokens**: {prompt:,}')
                usage_lines.append(f'**Completion tokens**: {completion:,}')
        except Exception:
            pass
    usage_section = ''
    if usage_lines:
        usage_section = '\n' + '\n'.join(usage_lines)
    return (
        f'**Model**: {M}\n'
        f'**Provider**: {P}\n'
        f'**Base URL**: {U}\n'
        f'**Active processes**: {count}'
        f'{usage_section}\n'
        f'**Session ID**: `{session_id}`\n'
        f'**History length**: {len(conversation_history)} messages'
    )

def _handle_compress(focus: str = '') -> str:
    """Compress conversation context by summarizing history."""
    if len(conversation_history) < 6:
        return 'Context is small (< 6 messages) — no compression needed.'
    # Build compression prompt from current history
    focus_instruction = f'\nFocus on preserving: {focus}.' if focus else ''
    history_text = ''
    for msg in conversation_history:
        role = msg.get('role', 'user')
        content = msg.get('content', '')
        history_text += f'[{role}]: {content}\n'
    compress_prompt = (
        f'Summarize the following conversation history into a concise summary, '
        f'preserving key decisions, files created or modified, and action items.'
        f'{focus_instruction}\n\n'
        f'=== CONVERSATION HISTORY ===\n{history_text}\n=== END HISTORY ===\n\n'
        f'Provide a structured summary with sections: Key Decisions, Files, Action Items, Context.'
    )
    # Run a quick compression agent call
    # Save original length before clearing
    original_count = len(conversation_history)
    r = run_agent(compress_prompt, 60)
    if not r:
        return 'Compression failed — no response from agent.'
    # Replace history with compressed version
    conversation_history.clear()
    conversation_history.append({'role': 'user', 'content': 'Context compressed from previous conversation.'})
    conversation_history.append({'role': 'assistant', 'content': r})
    return f'✅ **Context compressed.**\nNew history: 2 messages (~{len(r)} chars).\nOriginal had {original_count} messages.'

# Shared state for goal and background tasks
task_num = [0]
bg_results = {}
goal_state = {}

# ---- Command dispatch table ----
COMMAND_IMPLS = {
    'stop':       lambda opts: _handle_stop(),
    'agents':     lambda opts: _handle_agents(),
    'background': lambda opts: _handle_background(opts.get('text', '') or opts.get('message', '') or opts.get('prompt', '')),
    'model':      lambda opts: _handle_model(opts.get('text', '') or opts.get('model', '') or opts.get('name', '')),
    'goal':       lambda opts: _handle_goal(opts.get('text', '') or opts.get('goal', '') or opts.get('message', '')),
    'steer':      lambda opts: _handle_steer(opts.get('text', '') or opts.get('message', '') or opts.get('prompt', '')),
    'status':     lambda opts: _handle_status(),
    'config':     lambda opts: _handle_config(),
    'help':       lambda opts: _handle_help(),
    'retry':      lambda opts: _handle_retry(),
    'handoff':    lambda opts: _handle_handoff(opts.get('text', '') or opts.get('platform', '') or opts.get('message', '')),
    'yolo':       lambda opts: _handle_yolo(),
    'usage':      lambda opts: _handle_usage(),
    'new':        lambda opts: _handle_new(),
    'compress':   lambda opts: _handle_compress(opts.get('text', '') or opts.get('message', '') or opts.get('focus', '')),
}

def _mk_handler(cmd):
    async def h(i: discord.Interaction):
        await _defer(i)
        opts = _get_opts(i)
        # Use specific implementation if available
        if cmd in COMMAND_IMPLS:
            try:
                r = await asyncio.get_running_loop().run_in_executor(None, COMMAND_IMPLS[cmd], opts)
            except Exception as e:
                r = f'Error: {e}'
        else:
            # For remaining commands, send to agent with proper instruction
            inst = f'[Hermes command: /{cmd}] Execute the /{cmd} command.'
            r = await asyncio.get_running_loop().run_in_executor(None, run_agent, inst, 30)
        await _reply(i, r if r else 'OK')
    return h

# ---- Register GENERIC commands (skip ones with specific handlers) ----
CRITICAL_COMMANDS = {'goal', 'background', 'model', 'steer', 'stop', 'status', 'agents', 'config', 'help', 'retry', 'handoff', 'yolo', 'usage', 'compress', 'new'}
for name, desc in GENERIC.items():
    if name in CRITICAL_COMMANDS:
        continue  # Registered with specific params below
    bot.tree.command(name=name, description=desc)(_mk_handler(name))

# ---- Also register specific commands with proper params ----
@bot.tree.command(name='goal', description='Set or manage a standing goal (text|status|pause|resume|clear)')
async def goal_cmd(i: discord.Interaction, text: str = ''):
    await _defer(i)
    ch_id = i.channel_id if i.channel else None
    g_id = i.guild_id if i.guild else None
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_goal, text, ch_id, g_id)
    await _reply(i, r)

@bot.tree.command(name='background', description='Run a prompt in a background session (aliases: bg, btw)')
async def background_cmd(i: discord.Interaction, text: str):
    await _defer(i)
    ch_id = i.channel_id if i.channel else None
    g_id = i.guild_id if i.guild else None
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_background, text, ch_id, g_id)
    await _reply(i, r)

@bot.tree.command(name='model', description='Switch the active model (aliases: provider)')
async def model_cmd(i: discord.Interaction, model: str = ''):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_model, model)
    await _reply(i, r)

# ---- TTS voice selection ----
_tts_voice = os.getenv('TTS_VOICE', 'nova')
VOICES = ['alloy','echo','fable','onyx','nova','shimmer','coral','ash','sage']

@bot.tree.command(name='voice', description='Choisir la voix TTS (alloy/echo/fable/onyx/nova/shimmer/coral/ash/sage)')
async def voice_cmd(i: discord.Interaction, voice: str = ''):
    global _tts_voice
    if not voice:
        vl = ', '.join(f'**{v}**' if v == _tts_voice else v for v in VOICES)
        await i.response.send_message(f'🎙️ Voix TTS disponibles : {vl}\nActuelle : **{_tts_voice}**', ephemeral=True)
        return
    voice = voice.lower().strip()
    if voice not in VOICES:
        await i.response.send_message(f'❌ Voix inconnue. Choix : {", ".join(VOICES)}', ephemeral=True)
        return
    _tts_voice = voice
    # Also update .env
    try:
        env_path = os.path.join(os.path.dirname(__file__), '.env')
        content = open(env_path).read()
        import re as _re
        if 'TTS_VOICE=' in content:
            content = _re.sub(r'TTS_VOICE=.*', f'TTS_VOICE={voice}', content)
        else:
            content += f'\nTTS_VOICE={voice}\n'
        open(env_path, 'w').write(content)
    except: pass
    await i.response.send_message(f'🎙️ Voix changée : **{voice}**', ephemeral=True)

@bot.tree.command(name='steer', description='Inject a feedback message for the agent')
async def steer_cmd(i: discord.Interaction, text: str):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_steer, text)
    await _reply(i, r)

@bot.tree.command(name='stop', description='Kill all running Hermes background processes')
async def stop_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_stop)
    await _reply(i, r)

@bot.tree.command(name='status', description='Show current session status and active processes')
async def status_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_status)
    await _reply(i, r)

@bot.tree.command(name='agents', description='Show active background agents and tasks (aliases: tasks)')
async def agents_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_agents)
    await _reply(i, r)

@bot.tree.command(name='config', description='Show current configuration')
async def config_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_config)
    await _reply(i, r)

@bot.tree.command(name='help', description='Show available commands')
async def help_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_help)
    await _reply(i, r)

@bot.tree.command(name='retry', description='Retry the last agent operation')
async def retry_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_retry)
    await _reply(i, r)

@bot.tree.command(name='handoff', description='Transferer la session vers une plateforme (cli, discord, telegram...)')
async def handoff_cmd(i: discord.Interaction, platform: str = ''):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_handoff, platform)
    await _reply(i, r)

@bot.tree.command(name='yolo', description='Toggle auto-approve dangerous commands (YOLO mode)')
async def yolo_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_yolo)
    await _reply(i, r)

@bot.tree.command(name='usage', description='Show token usage and cost statistics')
async def usage_cmd(i: discord.Interaction):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_usage)
    await _reply(i, r)

@bot.tree.command(name='compress', description='Compress conversation context (optional focus text)')
async def compress_cmd(i: discord.Interaction, text: str = ''):
    await _defer(i)
    r = await asyncio.get_running_loop().run_in_executor(None, _handle_compress, text)
    await _reply(i, r)

# ---- Message Routing: route non-command channel messages through Hermes ----
@bot.event
async def on_message(message: discord.Message):
    # Ignore bot messages
    if message.author.bot:
        return

    # Always process commands (prefix commands like !cmd)
    await bot.process_commands(message)

    # Only route text messages in guild channels (not DMs) that mention the bot
    # or are in designated Hermes channels
    if not message.guild:
        return  # Skip DMs for now

    # Route messages that mention the bot OR are in a thread the bot is active in
    is_mention = bot.user in message.mentions
    is_reply_to_bot = False
    if message.reference and message.reference.resolved:
        ref = message.reference.resolved
        is_reply_to_bot = hasattr(ref, 'author') and ref.author == bot.user

    # Skip if message starts with / (slash commands are handled separately)
    if message.content.startswith('/'):
        return

    # Skip if message starts with ! (prefix commands)
    if message.content.startswith('!'):
        return

    if not (is_mention or is_reply_to_bot):
        return

    # Clean the message (remove bot mention)
    content = message.content
    if is_mention:
        # Remove the @bot mention
        for m in message.mentions:
            if m == bot.user:
                content = content.replace(f'<@{m.id}>', '').replace(f'<@!{m.id}>', '')
                break
        content = content.strip()

    if not content:
        return

    # Show typing indicator
    async with message.channel.typing():
        L.info('MSG: %s: %s', message.author.display_name, content[:100])
        prompt = f'[Discord from {message.author.display_name}]: {content}'
        conversation_history.append({'role': 'user', 'content': prompt})
        r = await asyncio.get_running_loop().run_in_executor(None, run_agent, prompt, 300)
        conversation_history.append({'role': 'assistant', 'content': r})

    if r:
        # Split long responses
        if len(r) > 1900:
            chunks = [r[i:i+1900] for i in range(0, len(r), 1900)]
            for chunk in chunks:
                await message.reply(chunk)
        else:
            await message.reply(r)
    else:
        await message.add_reaction('✅')

bot.run(T)
